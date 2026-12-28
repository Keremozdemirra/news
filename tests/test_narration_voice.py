"""The "Curious" narrations (aidaily/narration.py) and what the voiced video does with few pictures (newsshort.relieve, sync_cards)."""
import tempfile
import unittest
from datetime import timedelta
from pathlib import Path
from unittest import mock

from aidaily import autoshort as A
from aidaily import desk
from aidaily import narration as V
from aidaily import newsshort as N

POST = {"id": "2026-12-11-1-1", "headlines": ["Rates rise"], "dek": "The Fed raised rates.", "body": "", "sources": ["CNBC"]}


def words(text, pace=0.35, t=0.0):
    out = []
    for w in text.split():
        out.append((w, round(t, 3), round(t + pace - 0.05, 3)))
        t += pace
    return out


class Saying(unittest.TestCase):
    def test_figures_money_and_symbols_are_said(self):
        for text, said in {
            "Amazon paid $21.5 billion, up 3.2% from 2025.": "Amazon paid twenty-one point five billion dollars, up three point two percent from twenty twenty-five.",
            "The 25th deal, worth $1,200, in 1906.": "The twenty-fifth deal, worth one thousand two hundred dollars, in nineteen oh six.",
            "It ruled 2-1 for Sen. Kelly in the 1990s.": "It ruled two to one for Senator Kelly in the nineteen nineties.",
            "A 1 km radius, 11 km away.": "A one kilometer radius, eleven kilometers away.",
        }.items():
            self.assertEqual(V.say(text), said)

    def test_what_came_back_is_judged_by_its_letters(self):
        self.assertEqual(V.heard("Eighty million dollars in 2027.", "$80 million in twenty twenty-seven"), 1.0)
        self.assertLess(V.heard("Rates held at four percent.", "Rates fell to nine."), V.MATCH)

    def test_every_word_gets_its_time_in_order(self):
        got = V.align("The CIA spent eighty million dollars on Ratcliffe.", [(" The", 0, .2), (" CIA", .2, .8), (" spent", .8, 1.1), (" $80", 1.1, 1.7),
                                                                             (" million", 1.7, 2.2), (" on", 2.2, 2.4), (" Radcliffe.", 2.4, 3.0)], 3.1)
        self.assertEqual([w for w, _, _ in got], "The CIA spent eighty million dollars on Ratcliffe.".split())
        self.assertTrue(all(a < b for _, a, b in got) and all(x[1] < y[1] for x, y in zip(got, got[1:])))
        self.assertAlmostEqual(got[-1][1], 2.4, places=1)


class Files(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))

    def plan(self, post=POST):
        with mock.patch.object(A, "shared", return_value=None):
            return V.plan(self.root, [post], write=lambda p: ("The Fed raised rates on Friday. It was late to do it.", []))

    def speak(self, good=True):
        def take(text, seed, wav):
            Path(wav).write_bytes(b"x")
            return len(V.letters(text)) / 14

        def hear(wav):
            i = int(Path(wav).stem.rsplit("-", 2)[1])
            text = V._read(self.root / POST["id"])["sentences"][i] if good else "something else entirely"
            return text, words(text)
        with mock.patch.object(V.subprocess, "run", side_effect=lambda cmd, **k: Path(cmd[-1]).write_bytes(b"a")):
            return V.voice(self.root, models=(take, hear))

    def test_a_planned_story_is_spoken_once_and_then_ready(self):
        self.assertEqual(self.plan(), [POST["id"]])
        self.assertIsNone(V.ready(POST, self.root))
        self.assertEqual(self.speak(), [POST["id"]])
        rec = V.ready(POST, self.root)
        self.assertEqual(len(rec["lines"]), len(rec["sentences"]))
        self.assertEqual((self.plan(), V.unspoken(self.root)), ([], []))
        out, timed = V.speaker(rec)(rec["sentences"][0], self.root / "v.mp3")
        self.assertTrue(out.exists())
        self.assertEqual(" ".join(w for w, _, _ in timed), rec["sentences"][0])

    def test_a_corrected_story_is_never_read_in_its_old_words(self):
        self.plan()
        self.speak()
        fixed = dict(POST, dek="The Fed kept rates.")
        self.assertIsNone(V.ready(fixed, self.root))
        self.assertEqual(self.plan(fixed), [POST["id"]])

    def test_a_sentence_no_take_gets_right_leaves_the_story_unvoiced(self):
        self.plan()
        self.assertEqual(self.speak(good=False), [])
        self.assertIsNone(V.ready(POST, self.root))
        self.speak(good=False)
        self.assertEqual(V.unspoken(self.root), [])  # two tries, not for ever

    def test_old_narrations_are_dropped(self):
        self.plan()
        V.prune(self.root, desk.now() + timedelta(hours=V.KEEP_HOURS + 1))
        self.assertEqual(list(self.root.iterdir()), [])

    def test_the_free_voice_uses_up_none_of_the_days_elevenlabs_voices(self):
        day = desk.now().isoformat()
        with mock.patch.object(A.desk, "_load", return_value={"reels": [{"post": "a", "narrated": True, "voice": "curious", "attempted": day},
                                                                        {"post": "b", "narrated": True, "attempted": day}]}), \
                mock.patch("aidaily.shorts._state", return_value={}):
            self.assertEqual(A.narrated_today(), 1)


class FewPictures(unittest.TestCase):
    TEXT = ("Kelly spoke to the troops in a video last year. The court said that was no order to disobey, and it ruled for him on Friday. "
            "Trump called it a crime at the time. Kelly may run for president in two years.")

    def run_plan(self, pics, beats):
        self.tmp = self.enterContext(tempfile.TemporaryDirectory())
        spec = {"pics": [dict(path=f"{i}.jpg", solo=True, **p) for i, p in enumerate(pics)]}
        with mock.patch.object(N, "card_background"):
            out = N.sync_cards(N.relieve([dict(pic=p, t0=a, t1=b, callout=None) for p, a, b in beats], spec, words(self.TEXT), self.tmp), spec, words(self.TEXT), self.tmp)
        return out, spec["pics"]

    def check(self, out):
        self.assertTrue(all(sh["t1"] - sh["t0"] <= N.HOLD + 1e-6 for sh in out), out)
        self.assertTrue(all(a["pic"] != b["pic"] and abs(a["t1"] - b["t0"]) < 1e-6 for a, b in zip(out, out[1:])), out)

    def test_one_picture_never_holds_past_the_gate(self):
        out, pics = self.run_plan([{}], [(0, 0.0, 15.0)])
        self.check(out)
        self.assertEqual((out[0]["t0"], out[-1]["t1"]), (0.0, 15.0))

    def test_a_card_shows_what_is_being_said(self):
        out, pics = self.run_plan([{}, {"card": True, "type_text": "Something said much earlier", "kicker": "THE DETAIL"}, {}], [(0, 0.0, 3.5), (1, 3.5, 7.7), (2, 7.7, 12.0)])
        self.check(out)
        shown = pics[out[1]["pic"]]["type_text"]
        self.assertTrue(shown.startswith("The court said"), shown)

    def test_a_card_does_not_end_on_a_word_that_waits_for_its_noun(self):
        line = words("The regulator set final rules so life insurers' balance sheets capture the risks of these long and complicated funded reinsurance deals far more fully.")
        self.assertEqual(" ".join(N.passage(line, 0.0, line[7][2])), "The regulator set final rules")

    def test_the_storys_footage_comes_back_before_any_still(self):
        # 14 Dec 2026: the Paul Martin Short played the Prime Minister's video for its first 4.6 s only
        out, pics = self.run_plan([{"clip": {"path": "c.mp4", "seconds": 24.0}}, {}], [(0, 0.0, 3.0), (1, 3.0, 15.0)])
        self.check(out)
        self.assertGreaterEqual(sum(1 for sh in out if pics[sh["pic"]].get("clip")), 2, out)  # a long photo beat is relieved by the footage

    def test_a_face_is_not_shown_while_somebody_else_is_named(self):
        out, pics = self.run_plan([{"who": "Mark Kelly"}, {"who": "President Trump"}, {}], [(0, 0.0, 3.5), (2, 3.5, 7.9), (1, 7.9, 11.2), (2, 11.2, 11.3), (1, 11.3, 14.0)])
        self.assertEqual(pics[out[-1]["pic"]].get("who"), "Mark Kelly")


class Attribution(unittest.TestCase):
    def quotes(self, line, person="Mark Kelly", body=None):
        post = {"person": person, "dek": "", "body": line if body is None else body}
        return [c for c in A.card_candidates(["x y.", line], post) if c[1] == "quote"]

    def test_a_quote_card_needs_the_persons_own_direct_words(self):
        for line in ('Kelly said "this court has done its job well".', 'Mark Kelly told reporters: "This court has done its job well."',
                     '"This court has done its job well," Kelly said.'):
            self.assertEqual([c[3] for c in self.quotes(line)], ["Mark Kelly"], line)

    def test_reported_speech_somebody_elses_words_and_scare_quotes_get_no_quote_card(self):
        for line in ('President Trump called it "a crime that should be punished by law".',
                     'Trump said Kelly is "a man who broke the law".',
                     'Stubb said Kelly told him "it was only a technical fault".',
                     'According to Stubb, Kelly said "it was only a technical fault".',
                     'Kelly said the ruling was "a great and total victory".',
                     'Kelly said "witch hunt".',
                     'The bill is known as the "Clean Air For All Act".'):
            self.assertEqual(self.quotes(line), [], line)
        self.assertEqual(self.quotes('Kelly said "words the published copy never carried at all".', body="Kelly won in court."), [])

    def test_an_institution_is_not_pinned_on_the_map(self):
        with mock.patch.object(A, "place_coords", side_effect=lambda n: None if n == "Bank" else (1.0, 2.0, n)):
            self.assertIsNone(A.map_for({}, ["A court ruled against the Pentagon.", "The Bank of England set rules.", "He is a Navy captain."]))
            self.assertEqual(A.map_for({}, ["The tiger fled into Tamil Nadu."])[2], "Tamil Nadu")


class Workflow(unittest.TestCase):
    def test_the_job_that_runs_the_voice_model_holds_no_secret(self):
        text = (desk.HERE / ".github" / "workflows" / "narrate.yml").read_text()
        voice = text[text.index("\n  voice:"):]
        self.assertNotIn("secrets.", voice)
        self.assertNotIn("github.token", voice)
        self.assertIn("--require-hashes", voice)


if __name__ == "__main__":
    unittest.main()
