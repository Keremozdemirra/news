"""The clip that plays its own sound (aidaily/clipshort.py, Kerem's rule of 15 Dec 2026) and the lanes around it: which speech is shared,
what sends the clip to the reading design instead, and that a story with footage never gets the narrator."""
import shutil
import subprocess
import tempfile
import json
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

from aidaily import autoshort as AS
from aidaily import clipshort as C
from aidaily import trialreel as TR
from aidaily import videogate as G


def tok(text, a, b, p=0.9):
    return {"text": text, "offsets": {"from": int(a * 1000), "to": int(b * 1000)}, "p": p}


def seg(text, a, b, p=0.9):
    """A whisper segment whose words are spread evenly over a..b."""
    ws = text.split()
    step = (b - a) / len(ws)
    toks = [tok("[_BEG_]", a, a, 1.0)] + [tok(" " + w, a + k * step, a + (k + 1) * step, p) for k, w in enumerate(ws)]
    return {"offsets": {"from": int(a * 1000), "to": int(b * 1000)}, "text": " " + text, "tokens": toks}


SENT = "We will defend the rules that protect our people and the markets they rely on every day."  # 17 words


def speech(a, n, length=4.0, gap=0.8, text=SENT, p=0.9):
    """n segments of SENT, each `length` s, `gap` s apart, from a."""
    return [seg(text, a + k * (length + gap), a + k * (length + gap) + length, p) for k in range(n)]


class Words(unittest.TestCase):
    def test_a_word_is_its_tokens_and_special_tokens_are_dropped(self):
        s = {"tokens": [tok("[_BEG_]", 0, 0), tok(" Dig", 0.0, 0.2), tok("ital", 0.2, 0.4), tok(" Services", 0.4, 0.9), tok(".", 0.9, 0.95)]}
        self.assertEqual([w[0] for w in C.words_of(s)], ["Digital", "Services."])
        self.assertEqual(C.words_of(s)[0][1:3], (0.0, 0.4))

    def test_english_and_not(self):
        self.assertTrue(C.english("Today, the Commission found Meta in breach of the Digital Services Act for scam ads."))
        self.assertFalse(C.english("J'invite maintenant Thomas à me rejoindre sur le podium pour une annonce."))
        self.assertFalse(C.english("pour une annonce relative à la législation sur les services numériques"))
        self.assertFalse(C.english("Oggi la Commissione ha adottato una proposta per il bilancio"))

    def test_each_check_names_what_failed(self):
        segs = C.segments({"transcription": [
            seg("We'll see you next time.", 0, 19, 0.07), seg("[Music]", 20, 24), seg(SENT, 25, 29, 0.3), seg(SENT, 30, 30.5),
            seg("pour une annonce relative à la législation sur les services numériques", 31, 35), seg(SENT, 36, 40)]})
        self.assertEqual([s["why"].split(" ")[0] for s in segs], ["invented", "music", "unsure", "rate", "not", ""])


class Passage(unittest.TestCase):
    def test_the_longest_run_of_checked_speech_within_the_bounds(self):
        segs = C.sentences(C.segments({"transcription": speech(0.0, 10)}))  # 10 x 4.8 s: 47.2 s in all, more than 45
        i, j = C.choose(segs, "rules markets")
        span = segs[j]["b"] - segs[i]["a"]
        self.assertTrue(C.MIN_SECONDS <= span <= C.MAX_SECONDS, span)

    def test_a_long_pause_or_a_failed_segment_breaks_the_run(self):
        doc = {"transcription": speech(0.0, 3) + speech(20.0, 3)}  # two runs of 13.6 s, 6 s apart
        self.assertIsNone(C.choose(C.sentences(C.segments(doc))))
        doc = {"transcription": speech(0.0, 3) + [seg("We'll see you next time.", 14.4, 15.0)] + speech(15.8, 3)}
        self.assertIsNone(C.choose(C.sentences(C.segments(doc))))

    def test_a_passage_starts_and_ends_on_a_sentence(self):
        """Whisper's segments end where time says: "a great Canadian." opened the first render of 15 Dec 2026."""
        doc = {"transcription": [seg("Tonight I mourn a principled prime minister,", 0.0, 3.0), seg("a great Canadian. Over nine years he", 3.2, 6.0)]
               + speech(6.2, 5, length=4.0, gap=0.4) + [seg("He secured the pension plan and", 29.0, 31.0)]}
        units = C.sentences(C.segments(doc))
        i, j = C.choose(units)
        self.assertTrue(units[i]["text"][0].isupper() and units[j]["text"].endswith("."), (units[i]["text"], units[j]["text"]))
        self.assertNotIn("He secured", " ".join(u["text"] for u in units[i:j + 1]))  # the open sentence at the end never closes a passage

    def test_the_cut_walks_to_the_silence_around_the_words(self):
        """Carney, 15 Dec 2026: "Over" starts at 14.80 s after a pause, whisper's segment at 14.92; the cut is a tenth before the voice."""
        db = [-52.0] * int(14.8 / 0.05) + [-14.0] * 200 + [-52.0] * 20 + [-15.0] * 10
        a, b = C.edges(db, -52.0, 14.92, 24.5)
        self.assertAlmostEqual(a, 14.7, places=2)
        self.assertAlmostEqual(b, 24.95, places=2)   # the voice stops at 24.8, a breath after it
        # no silence within reach: the word's own time, with a breath
        self.assertAlmostEqual(C.edges([-14.0] * 1000, -52.0, 20.0, 30.0)[0], 19.8, places=2)


def frames(level_words, level_pause, segs, seconds, frame=0.05):
    words = [(w[1], w[2]) for s in segs for w in s["words"]]
    return [level_words if any(x <= k * frame + frame / 2 <= y for x, y in words) else level_pause for k in range(int(seconds / frame))]


class Limit(unittest.TestCase):
    def test_a_pass_over_its_limit_is_named_and_not_a_crash(self):
        """22 Dec 2026: a passage already judged to be news was lost to a bare TimeoutExpired after 200 s."""
        seen = {}

        def slow(cmd, **k):
            seen.update(k)
            raise C.subprocess.TimeoutExpired(cmd, k["timeout"])
        with mock.patch.object(C, "whisper_paths", return_value=("/bin/sh", "careful.bin", "scan.bin", "vad.bin")), \
             mock.patch.object(C.subprocess, "run", side_effect=slow):
            with self.assertRaisesRegex(C.Unusable, "careful pass was not done after 480 s"):
                C.transcribe("x.wav", "/tmp/x", detector=False, limit=480)
        self.assertEqual(seen["timeout"], 480)


class Bed(unittest.TestCase):
    def setUp(self):
        # five sentences with a real pause between them: words fill each segment, the pause is 1.2 s
        self.segs = C.segments({"transcription": speech(0.0, 5, length=5.0, gap=1.2)})

    def test_a_clean_recording_is_30_db_under_the_words_in_its_pauses(self):
        self.assertEqual(C.bed(frames(-20, -50, self.segs, 31), 0, 31), (-20, -50))

    def test_a_bed_under_the_speech_is_refused(self):
        with mock.patch.object(C, "levels", return_value=frames(-20, -31, self.segs, 31)), \
             mock.patch.object(C, "whisper_paths", return_value=("w", "m", "m", "v")), \
             mock.patch.object(C, "cut", side_effect=lambda w, a, b, d: d), \
             mock.patch.object(C, "transcribe", return_value={"transcription": speech(0.0, 5, length=5.0, gap=1.2)}):
            with self.assertRaisesRegex(C.Unusable, "steady sound under the speech"):
                C.plan("x.wav", "/tmp/x")

    def test_a_press_rooms_hum_is_no_bed_when_the_title_says_talk(self):
        with mock.patch.object(C, "levels", return_value=frames(-25, -44, self.segs, 31)), \
             mock.patch.object(C, "whisper_paths", return_value=("w", "m", "m", "v")), \
             mock.patch.object(C, "cut", side_effect=lambda w, a, b, d: d), \
             mock.patch.object(C, "transcribe", return_value={"transcription": speech(0.0, 5, length=5.0, gap=1.2)}):
            with self.assertRaisesRegex(C.Unusable, "steady sound"):
                C.plan("x.wav", "/tmp/x")
            self.assertTrue(C.plan("x.wav", "/tmp/x", talk=True)["words"])
        self.assertFalse(C.TALK.search("Arrival of leaders at the G20 Summit"))

    def test_the_passage_with_its_words_from_zero(self):
        with mock.patch.object(C, "levels", return_value=frames(-20, -50, self.segs, 31)), \
             mock.patch.object(C, "whisper_paths", return_value=("w", "m", "m", "v")), \
             mock.patch.object(C, "cut", side_effect=lambda w, a, b, d: d), \
             mock.patch.object(C, "transcribe", return_value={"transcription": speech(0.0, 5, length=5.0, gap=1.2)}):
            p = C.plan("x.wav", "/tmp/x", "rules markets")
        self.assertGreaterEqual(p["end"] - p["start"], C.MIN_SECONDS)
        self.assertGreaterEqual(p["words"][0][1], 0)
        self.assertLessEqual(p["words"][0][1], 0.3)  # at most a breath before the first word
        self.assertEqual(p["words"][0][0], "We")

    def test_words_whisper_put_on_one_instant_are_laid_over_the_voice(self):
        """The Commission, 15 Dec 2026: "Thank you, Arianna. So today" all at 9.66 s; the sound has a pause before "Thank" and another
        before "So". Laid over the voiced frames, "So" starts after the second pause, and no word starts inside one."""
        db = [-53.0] * 11 + [-20.0] * 10 + [-53.0] * 17 + [-20.0] * 40   # 9.66: pause 0.55 s, voice 0.5 s, pause 0.85 s, voice 2 s
        db = [-53.0] * int(9.66 / 0.05) + db
        words = [(w, 9.66, 9.66, 0.99) for w in ("Thank", "you,", "Arianna.", "So", "today,", "the", "Commission")]
        seg = {"a": 9.66, "b": 13.6, "text": "", "words": words, "p": 0.99, "ok": True, "why": ""}
        timed = C.retime([seg], db, -53.0)[0]["words"]
        at = {w: a for w, a, b, _ in timed}
        self.assertAlmostEqual(at["Thank"], 10.2, delta=0.06)
        self.assertGreaterEqual(at["So"], 11.55 - 0.06)
        voice = [k * 0.05 for k, v in enumerate(db) if v > -41]
        self.assertTrue(all(any(abs(a - t) < 0.051 for t in voice) for _, a, _, _ in timed))

    def test_silence_is_no_sound_to_share(self):
        with mock.patch.object(C, "levels", return_value=[-80.0] * 400):
            with self.assertRaisesRegex(C.Unusable, "no sound to share"):
                C.plan("x.wav", "/tmp/x")

    def test_the_careful_pass_decides_what_the_scan_found(self):
        """The scan hears English where the careful model hears French (the Commission's briefing, 15 Dec 2026): the careful one wins."""
        french = "J'invite maintenant Thomas à me rejoindre sur le podium pour une annonce relative à la législation sur les services numériques"
        scan = {"transcription": speech(0.0, 5, length=5.0, gap=1.2)}
        careful = {"transcription": [seg(french, 0.0, 5.0)] + speech(6.2, 2, length=5.0, gap=1.2)}

        def hear(wav, base, model=None, detector=True, limit=200):
            return scan if model == "small" else careful
        with mock.patch.object(C, "levels", return_value=frames(-20, -50, self.segs, 31)), \
             mock.patch.object(C, "whisper_paths", return_value=("w", "turbo", "small", "v")), \
             mock.patch.object(C, "cut", side_effect=lambda w, a, b, d: d), mock.patch.object(C, "transcribe", side_effect=hear):
            with self.assertRaisesRegex(C.Unusable, "careful pass"):
                C.plan("x.wav", "/tmp/x")


class Label(unittest.TestCase):
    def test_who_where_when_and_no_credit(self):
        clip = {"author": "European Union", "alt": "Press conference in Brussels on the Digital Services Act", "date": "2026-12-12",
                "licence": "CC BY 4.0"}
        self.assertEqual(C.label_text(clip), "European Union · Brussels · 12 Dec 2026")
        clip = {"author": "Mark Carney", "alt": "Statement", "date": "2026-12-13"}
        self.assertEqual(C.label_text(clip, "Mark Carney"), "Mark Carney · 13 Dec 2026")
        # the story's person is named only when the clip names them
        self.assertEqual(C.who_of({"author": "European Union", "alt": "Meta found in breach"}), "European Union")


class Subtitles(unittest.TestCase):
    """A clip that writes its own speech out (Carney's videos): ours are not drawn a second time under them."""
    SAID = "Over the course of a nine-year tenure he balanced the books for the first time in a generation."

    def look(self, eye, reply="", band=""):
        with mock.patch.object(C.N, "run"), mock.patch("aidaily.photoeye.enabled", return_value=eye), \
             mock.patch("aidaily.qa.ask_vision", return_value=(reply, {})), mock.patch("aidaily.qa.small", return_value=b""), \
             mock.patch.object(C, "_read_band", return_value=band), mock.patch.object(C.shutil, "which", return_value="/usr/bin/tesseract"):
            return C.own_subtitles("seg.mp4", self.SAID, 30.0, tempfile.mkdtemp())

    def test_the_picture_model_decides_where_it_is_on(self):
        self.assertTrue(self.look(True, '{"subtitles": true, "why": "white lines under the speaker"}')[0])
        self.assertFalse(self.look(True, '{"subtitles": false, "why": "a name strap only"}', band="balanced books generation first")[0])

    def test_tesseract_holds_the_words_on_screen_against_the_speech(self):
        self.assertTrue(self.look(False, band="| greattanadian balanced the books for the first time ~")[0])
        self.assertFalse(self.look(False, band="European Commission europeenne")[0])


class Lanes(unittest.TestCase):
    CLIP = {"id": "ecav-i-1", "source": "ecav", "age": "event", "desk": True}

    def test_no_clip_leaves_the_story_to_the_usual_build(self):
        with mock.patch.object(AS, "footage_of", return_value=None):
            self.assertEqual(AS.clip_with_sound({"id": "s"}, "o.mp4"), (None, None))

    def test_a_clip_with_sound_is_the_video(self):
        with mock.patch.object(AS, "footage_of", return_value=self.CLIP):
            self.assertEqual(AS.clip_with_sound({"id": "s"}, "o.mp4", build_fn=lambda *a, **k: ("o.mp4", "credit")), ("o.mp4", "credit"))

    def test_an_unusable_sound_is_a_reason_and_a_failed_render_too(self):
        def refuse(*a, **k):
            raise C.Unusable("no speech in the clip")

        def crash(*a, **k):
            raise OSError("disk full")
        with mock.patch.object(AS, "footage_of", return_value=self.CLIP):
            self.assertEqual(AS.clip_with_sound({"id": "s"}, "o.mp4", build_fn=refuse), (None, "no speech in the clip"))
            self.assertIn("disk full", AS.clip_with_sound({"id": "s"}, "o.mp4", build_fn=crash)[1])

    def test_a_story_with_footage_never_gets_the_narrator(self):
        """The clip's sound failed: the reading design is built, the narrator and the voice are never asked."""
        post = {"id": "s1", "headlines": ["EU finds Meta in breach"], "dek": "One. Two.", "body": "Three. Four."}
        built = {"beats": [[0, 3, 0]], "seconds": 3.0}
        with mock.patch.object(AS, "clip_with_sound", return_value=(None, "no speech in the clip")), \
             mock.patch.object(AS.narration, "ready", side_effect=AssertionError("the narrator was asked")), \
             mock.patch.object(AS, "voice_for", side_effect=AssertionError("the voice was asked")), \
             mock.patch.object(AS, "script_for", return_value=["One sentence here.", "Another sentence there."]), \
             mock.patch.object(AS, "gather", return_value=[{"path": "p.jpg", "credit": "c", "kind": "place", "name": "p"}]), \
             mock.patch.object(AS, "map_for", return_value=None), mock.patch.object(AS, "silent_beats", return_value=[]), \
             mock.patch.object(AS.N, "build_silent", return_value=built) as silent, \
             mock.patch.object(AS, "beat_keys", return_value=["k"]), mock.patch.object(AS.shutil, "which", return_value="/x"):
            info = {}
            AS.build(post, Path(tempfile.mkdtemp()) / "o.mp4", info=info)
        silent.assert_called_once()
        self.assertFalse(info["narrated"])
        self.assertTrue(info["silent_build"])
        self.assertEqual(info["sound"], "no speech in the clip")


def ff(*args):
    subprocess.run(["ffmpeg", "-v", "error", "-y", *args], check=True, capture_output=True, timeout=120)


class CaptionPages(unittest.TestCase):
    def test_every_word_gets_its_own_picture_from_a_few_pages(self):
        said = [(None, [(f"w{k}", k, k + 1)], 0) for k in range(C.SHEET + 5)]
        shots, cuts = [], []
        with mock.patch.object(C.N.CV, "shoot_layer", lambda html, png, w, h: shots.append((html, h))), \
                mock.patch.object(C.N, "run", lambda cmd, **k: cuts.append(cmd)):
            C.caption_pictures(Path("/d"), said)
        self.assertEqual(sorted(h for _, h in shots), [5 * C.N.CAP_BAND, C.SHEET * C.N.CAP_BAND])
        self.assertEqual(sorted(c[c.index("-start_number") + 1] for c in cuts), ["0", str(C.SHEET)])
        # the shared page style is one screen tall and hides the rest: the captions below it were cut out empty
        self.assertTrue(all("html,body{height:auto;overflow:visible}" in html for html, _ in shots))


@unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "needs ffmpeg")
class Gate(unittest.TestCase):
    """A clip beat may run past MAX_HOLD while it moves; it may not stand still, and its sound must be there."""

    @classmethod
    def setUpClass(cls):
        cls.dir = Path(tempfile.mkdtemp())
        cls.moving = cls.dir / "moving.mp4"
        cls.frozen = cls.dir / "frozen.mp4"
        cls.quiet = cls.dir / "quiet.mp4"
        loud = ["-f", "lavfi", "-i", "sine=frequency=220:sample_rate=48000"]
        enc = ["-t", "12", "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest"]
        ff("-f", "lavfi", "-i", "testsrc2=s=1080x1920:r=10", *loud, *enc, str(cls.moving))
        ff("-f", "lavfi", "-i", "mandelbrot=s=1080x1920:r=10:end_scale=3:start_scale=3", *loud, *enc, str(cls.frozen))
        ff("-f", "lavfi", "-i", "testsrc2=s=1080x1920:r=10", "-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo", *enc, str(cls.quiet))

    def info(self, seconds=12.0):
        return {"layout": "clipshort", "seconds": seconds, "narrated": False, "clip_audio": True, "silent_build": False,
                "beats": [[0.0, seconds, 0]], "beat_keys": ["clip:ecav-i-1"]}

    def test_moving_footage_with_its_sound_passes(self):
        self.assertEqual([w for w in G.check(self.moving, self.info()) if "bright shape" not in w], [])

    def test_footage_that_stands_still_is_a_held_picture(self):
        self.assertTrue(any("stands still" in w for w in G.check(self.frozen, self.info())))

    def test_the_clips_sound_must_be_there(self):
        self.assertTrue(any("its own sound" in w for w in G.check(self.quiet, self.info())))

    def test_a_picture_beat_is_still_held_to_max_hold(self):
        info = dict(self.info(), beat_keys=["photo:x.jpg"])
        self.assertTrue(any("holds" in w for w in G.check(self.moving, info)))


class ContextCard(unittest.TestCase):
    NOW = datetime(2026, 12, 15, 12, 0, tzinfo=timezone.utc)
    switch = True

    def run_card(self, post, rec_info=None):
        client = mock.Mock()
        client.story.return_value = "story1"
        rec = {"post": post["id"], "gate_info": rec_info if rec_info is not None else {"clip_audio": True}}
        with mock.patch.object(TR.desk, "posts", return_value=[(post, None)]), mock.patch.object(TR, "_save"), \
             mock.patch.object(TR.desk, "growth", side_effect=lambda n: n == "reel_context_card" and self.switch), \
             mock.patch.object(TR.desk, "_over_story_quota", return_value=False), \
             mock.patch.object(TR.desk, "media_url", side_effect=lambda i, n: f"https://m/{i}/{n}"):
            TR.context_card(client, {}, rec, self.NOW)
        return client, rec

    def test_after_a_clip_sound_reel_the_storys_card_follows(self):
        old = (self.NOW - timedelta(hours=30)).isoformat()
        client, rec = self.run_card({"id": "s1", "story": "story.jpg", "story_attempted": old})
        client.story.assert_called_once_with("https://m/s1/story.jpg")
        self.assertEqual(rec["context_card"], "story1")

    def test_not_twice_while_the_storys_own_card_is_up(self):
        recent = (self.NOW - timedelta(hours=3)).isoformat()
        client, rec = self.run_card({"id": "s1", "story": "story.jpg", "story_attempted": recent})
        client.story.assert_not_called()
        self.assertIn("still up", rec["context_card"])

    def test_off_until_its_switch_is_on(self):
        self.switch = False
        client, rec = self.run_card({"id": "s1", "story": "story.jpg"})
        client.story.assert_not_called()
        self.assertFalse(TR.desk.growth("reel_context_card"), "desk.json ships the card off")

    def test_a_narrated_or_reading_reel_gets_no_card(self):
        client, rec = self.run_card({"id": "s1", "story": "story.jpg"}, rec_info={"narrated": True})
        client.story.assert_not_called()


def unit(a, b, text, ok=True):
    return {"a": a, "b": b, "text": text, "ok": ok, "whole": True}


class Editor(unittest.TestCase):
    """The passage is the news, chosen by the editor model and found again by its words (the G20 statement, 14 Dec 2026)."""
    UNITS = [unit(0, 9, "Dear Donald, thank you for your welcome in Miami."), unit(9.5, 18, "One member of this G20 stands in the way."),
             unit(18.5, 27, "President Putin, you can end it any day."), unit(27.2, 29, "Why not today?")]

    def ask(self, reply):
        return C.pick_by_model(self.UNITS, "Von der Leyen tells Putin he can end the war", ask=lambda q: reply)

    def test_the_run_the_model_names_is_used(self):
        self.assertEqual(self.ask('{"first": 1, "last": 3, "why": "the challenge"}'), (1, 3))

    def test_a_run_that_breaks_the_rules_or_no_answer_falls_back(self):
        for reply in ('{"first": 3, "last": 3}', '{"first": 1, "last": 9}', '{"first": "1", "last": 3}', "no json"):
            self.assertIsNone(self.ask(reply), reply)

    def test_a_speaker_is_named_only_from_the_recordings_own_title(self):
        for said, title, want in (("Ursula von der Leyen", "Statement by President von der Leyen (European Union)", "Ursula von der Leyen"),
                                  ("Donald Trump", "Statement by President von der Leyen (European Union)", None), (None, "Leyen meets Zelenskyy", None)):
            found = {}
            C.pick_by_model(self.UNITS, "h", ask=lambda q: json.dumps({"first": 1, "last": 3, "speaker": said}), title=title, found=found)
            self.assertEqual(found.get("speaker"), want)
        self.assertNotIn("speaking", C.words_layer("H", "Video: European Union", "", False))
        self.assertIn("speaking", C.words_layer("H", "Ursula von der Leyen", "", True))

    def test_words_that_are_not_the_story_drop_the_clip(self):
        with self.assertRaises(C.NotTheStory):
            self.ask('{"first": null, "why": "a welcome only"}')
        with self.assertRaises(C.Unusable) as e:  # on the story, but dull: the clip may still play without its sound
            self.ask('{"first": null, "about": true, "why": "procedure"}')
        self.assertNotIsInstance(e.exception, C.NotTheStory)

    def test_the_careful_pass_is_matched_by_words_not_by_time(self):
        late = [unit(u["a"] + 13, u["b"] + 13, u["text"]) for u in self.UNITS]
        self.assertEqual(C.same_run(late, self.UNITS[1:]), (1, 3))
        joined = late[:2] + [unit(31.5, 42, "President Putin, you can end it any day. Why not today?")]
        self.assertEqual(C.same_run(joined, self.UNITS[1:]), (1, 2))
        self.assertIsNone(C.same_run(late[:3], self.UNITS[1:]))  # the last line was not heard: no other passage stands in for it

    def test_an_aligned_word_is_timed_where_it_is_said(self):
        toks = [{"text": " Why", "t_dtw": 100, "p": .9, "offsets": {"from": 0, "to": 100}}, {"text": " not", "t_dtw": 160, "p": .9, "offsets": {"from": 100, "to": 200}},
                {"text": "?", "t_dtw": 400, "p": .9, "offsets": {"from": 200, "to": 400}}]
        words = C.words_of({"tokens": toks, "offsets": {"from": 0, "to": 4000}})
        self.assertEqual([w[0] for w in words], ["Why", "not?"])
        self.assertAlmostEqual(words[0][1], 1 - C.LEAD, places=2)
        self.assertLess(words[1][2], 2)  # the full stop's own time, in the pause, does not hold the word


if __name__ == "__main__":
    unittest.main()
