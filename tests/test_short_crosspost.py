"""The hand-made Shorts lane: a video on YouTube goes once to each other platform, with its credits and disclosure."""
import hashlib
import importlib.util
import json
import re
import shutil
import subprocess
import tempfile
import unittest
from contextlib import redirect_stdout
from datetime import timedelta
from io import StringIO
from pathlib import Path
from unittest import mock

from aidaily import desk, metaguard, platforms

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("short_crosspost", ROOT / "scripts" / "short_crosspost.py")
S = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(S)
FLOW = (ROOT / ".github" / "workflows" / "short-crosspost.yml").read_text()
SHA = hashlib.sha256(b"video").hexdigest()
TITLE = "A hand-made Short about Cuba"
DISCLOSURE = "The narration is a synthetic voice. BoardRead, boardread.news"
CREDITS = ("Pictures and video\n"
           "Old Havana streets, March 2016: The White House video, public domain, via Wikimedia Commons. https://commons.wikimedia.org/a\n"
           "Havana port, 2018 by kuhnmi, CC BY 2.0, via Wikimedia Commons (cropped). https://commons.wikimedia.org/File:Havana_(2).jpg")
DESCRIPTION = ("The first sentence of the story. " + "Another sentence follows it with more detail. " * 12 + "\n\n"
               "Sources\nNPR https://www.npr.org/x\n\n" + CREDITS + "\n\n" + DISCLOSURE + "\n#Cuba #Havana")
GOOD = {"streams": [{"codec_type": "video", "codec_name": "h264", "width": 1080, "height": 1920, "pix_fmt": "yuv420p", "r_frame_rate": "25/1"},
                    {"codec_type": "audio", "codec_name": "aac", "sample_rate": "48000", "channels": 2}], "format": {"duration": "26.0"}}
ALL = list(S.NAMES)


class Workflow(unittest.TestCase):
    def test_dispatch_only_dry_by_default_and_the_secrets_in_the_send_step_alone(self):
        triggers = FLOW.split("\non:\n")[1].split("\npermissions:")[0]
        self.assertEqual(re.findall(r"(?m)^  (\w+):", triggers), ["workflow_dispatch"])
        self.assertIn("default: true", triggers.split("dry_run:")[1])
        send = FLOW.split("- name: Send\n")[1]
        self.assertEqual(FLOW.count("secrets."), send.count("secrets."))
        for name in ("Video to the media branch", "Send"):
            self.assertIn("if: ${{ !inputs.dry_run }}", FLOW.split(f"- name: {name}\n")[1].split("run:")[0])
        for block in re.findall(r"run: (\|\n(?:          .*\n)+|.*)", FLOW):
            self.assertNotIn("${{", block)


class Captions(unittest.TestCase):
    def build(self, name, description=DESCRIPTION):
        return S.build_caption(name, TITLE, description, "https://youtu.be/vid")

    def test_every_platform_keeps_the_disclosure_and_the_credits_within_its_limit(self):
        for name in ALL:
            text = self.build(name)
            self.assertLessEqual(S.size(name, text), S.LIMITS[name], name)
            self.assertIn(DISCLOSURE, text, name)
            self.assertTrue("CC BY 2.0" in text or "credits: https://youtu.be/vid" in text, name)
            self.assertNotIn("#Cuba", text)
            body = text.split("\n\n")[1]
            if body.startswith("The first"):
                self.assertTrue(body.endswith("."), "cut inside a sentence")
        self.assertIn(CREDITS, self.build("instagram"))
        self.assertIn("Footage and photo credits: https://youtu.be/vid", self.build("bluesky"))

    def test_the_credits_lose_their_addresses_before_they_lose_their_names(self):
        long = "\n".join(f"Picture {i} by Someone, CC BY 4.0 https://commons.wikimedia.org/wiki/File:{'x' * 150}{i}" for i in range(14))
        text = self.build("instagram", "A short lede.\n\nPictures\n" + long + "\n\n" + DISCLOSURE)
        self.assertLessEqual(len(text), 2200)
        self.assertIn("Picture 13 by Someone, CC BY 4.0", text)
        self.assertNotIn("commons.wikimedia", text)
        self.assertNotIn(").jpg", "\n".join(S._compact(S.parts(DESCRIPTION)[1], "l")))
        self.assertIn("Full credits and links: https://youtu.be/vid", text)

    def test_a_voice_line_that_closes_the_credits_does_not_drag_them_along(self):
        description = "Lede.\n\nVideo: kremlin.ru, CC BY 4.0.\n" + "Photos by Someone, CC BY 2.0.\n" * 20 + "The narration uses a synthetic voice."
        for name in ALL:
            text = self.build(name, description)
            self.assertLessEqual(S.size(name, text), S.LIMITS[name])
            self.assertIn("The narration uses a synthetic voice.", text)

    def test_a_bluesky_link_is_clickable_without_the_full_stop_after_it(self):
        facet = S._link_facets("é See https://youtu.be/vid.")[0]
        self.assertEqual(facet["features"][0]["uri"], "https://youtu.be/vid")
        self.assertEqual((facet["index"]["byteStart"], facet["index"]["byteEnd"]), (7, 27))

    def test_a_long_title_is_cut_at_a_word(self):
        text = S.build_caption("bluesky", "word " * 100, DESCRIPTION, "https://youtu.be/vid")
        self.assertLessEqual(len(text), 300)
        self.assertTrue(text.split("\n\n")[0].endswith("word…"))


class Lane(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        self.state, self.inp, self.out = self.dir / "state", self.dir / "in", self.dir / "out"
        for d in (self.state, self.inp, self.out, self.dir / "queue"):
            d.mkdir()
        for name, value in (("STATE", self.state), ("QUEUE", self.dir / "queue"), ("PAUSED", self.dir / "PAUSED")):
            patch = mock.patch.object(desk, name, value)
            patch.start()
            self.addCleanup(patch.stop)
        (self.inp / "video.mp4").write_bytes(b"video")
        (self.inp / "thumbnail.jpg").write_bytes(b"jpg")
        (self.out / "reel.mp4").write_bytes(b"video")
        (self.out / "media_id").write_text("2026-12-29-1200-cross-abcd\n")
        self.meta()
        self.record()
        probe = mock.patch.object(S, "probe", return_value=GOOD)
        probe.start()
        self.addCleanup(probe.stop)
        self.log, self.failing = [], set()

    def meta(self, description=DESCRIPTION, privacy="public"):
        (self.inp / "yt_meta.json").write_text(json.dumps(
            {"snippet": {"title": TITLE, "description": description}, "status": {"containsSyntheticMedia": True, "privacyStatus": privacy}}))

    def record(self, **over):
        row = {"title": TITLE, "release": "long-upload-x", "video_id": "vid", **over}
        (self.state / "long-uploads.json").write_text(json.dumps({"attempted": {SHA: row}}))

    def client(self, name):
        test = self

        class Fake:
            ai_label_refused = ""

            def reel(self, url, caption, **kw):
                return self.post_video(None, None, **kw), "https://ig/1"

            def post_video(self, post, v, **kw):
                test.log.append(("send", name))
                if name in test.failing:
                    raise platforms.PlatformError(f"{name}: HTTP 500: boom")
                got = {"id": "1", "url": f"https://{name}/1"}
                return got["id"] if name == "instagram" else got
        return Fake()

    def commit(self, message):
        self.log.append(("commit", message.split(",")[0].rsplit(" ", 1)[-1]))

    def send(self, names=ALL):
        with redirect_stdout(StringIO()) as out:
            failed = S.send(self.inp, self.out, SHA, names, self.client, self.commit, lambda url: True)
        return failed, out.getvalue()

    def sent(self):
        return [n for kind, n in self.log if kind == "send"]

    def rows(self):
        return S._ledger()["videos"].get(SHA, {}).get("platforms", {})

    def test_an_unknown_file_or_one_not_on_youtube_is_refused(self):
        with self.assertRaisesRegex(SystemExit, "not the file named"):
            S.check(self.inp, "0" * 64, ALL)
        (self.state / "long-uploads.json").write_text(json.dumps({"attempted": {}}))
        with self.assertRaisesRegex(SystemExit, "does not record"):
            self.send()
        self.record(video_id=None)
        with self.assertRaisesRegex(SystemExit, "does not record"):
            self.send()
        self.record()
        self.meta(privacy="private")
        with self.assertRaisesRegex(SystemExit, "public"):
            self.send()
        self.assertEqual(self.log, [])

    def test_each_claim_is_committed_before_its_send_and_a_second_run_is_refused(self):
        failed, _ = self.send()
        self.assertEqual(failed, [])
        self.assertEqual(self.sent(), ALL)
        for name in ALL:
            i = self.log.index(("send", name))
            self.assertEqual(self.log[i - 1], ("commit", "claimed"))
        with self.assertRaisesRegex(SystemExit, "already sent"):
            self.send()
        self.assertEqual(self.sent(), ALL)

    def test_one_platform_failing_leaves_the_others_and_stays_claimed(self):
        self.failing = {"instagram", "threads"}
        failed, _ = self.send()
        self.assertEqual(failed, ["instagram", "threads"])
        self.assertEqual(self.sent(), ALL)
        self.assertIn("boom", self.rows()["threads"]["error"])
        self.assertTrue(self.rows()["telegram"]["id"])
        with self.assertRaisesRegex(SystemExit, "already sent"):
            self.send()

    def test_a_claim_that_cannot_be_committed_sends_nothing(self):
        def commit(message):
            raise subprocess.CalledProcessError(1, "commit.sh")
        self.commit = commit
        with self.assertRaises(subprocess.CalledProcessError):
            self.send()
        self.assertEqual(self.sent(), [])

    def test_a_missing_disclosure_is_refused(self):
        self.meta(DESCRIPTION.replace(DISCLOSURE, "BoardRead, boardread.news"))
        with self.assertRaisesRegex(SystemExit, "no disclosure"):
            self.send()
        self.meta()
        (self.inp / "social.json").write_text(json.dumps({"bluesky": "Cuba, CC BY pictures."}))
        with self.assertRaisesRegex(SystemExit, "bluesky caption: the AI or synthetic-voice disclosure"):
            self.send()
        (self.inp / "social.json").write_text(json.dumps({"threads": "Cuba. The narration is a synthetic voice."}))
        with self.assertRaisesRegex(SystemExit, "credits"):
            self.send()
        self.assertEqual(self.log, [])

    def test_hand_written_captions_are_used(self):
        own = "Cuba. Pictures: kuhnmi, CC BY 2.0. The narration is a synthetic voice."
        (self.inp / "social.json").write_text(json.dumps({"caption": own, "bluesky": own}))
        with redirect_stdout(StringIO()):
            texts = S.check(self.inp, SHA, ALL)[2]
        self.assertEqual({texts["instagram"], texts["bluesky"], texts["telegram"]}, {own})
        self.assertIn(DISCLOSURE, texts["threads"])

    def test_a_dry_run_touches_nothing(self):
        (self.out / "media_id").unlink()
        before = {p: p.read_bytes() for p in self.state.rglob("*") if p.is_file()}
        boom = mock.Mock(side_effect=AssertionError("a dry run must not"))
        env = {"SHA256": SHA, "RELEASE": "long-upload-x", "PLATFORMS": "", "DRY_RUN": "true"}
        deliver = lambda src, dest, seconds: shutil.copyfile(src, dest)
        with mock.patch.object(S, "deliver", deliver), mock.patch.object(S, "_commit", boom), \
             mock.patch.object(S, "_client", boom), redirect_stdout(StringIO()) as out:
            S.main(["prepare", str(self.inp), str(self.out)], env)
            with self.assertRaisesRegex(SystemExit, "dry run"):
                S.main(["send", str(self.inp), str(self.out)], env)
        self.assertEqual({p: p.read_bytes() for p in self.state.rglob("*") if p.is_file()}, before)
        self.assertFalse((self.out / "media_id").exists())
        self.assertIn(DISCLOSURE, out.getvalue())
        self.assertIn("nothing sent, claimed or pushed", out.getvalue())

    def test_the_instagram_cap_spacing_and_cooldown_hold_it_back_unclaimed(self):
        for patch in (mock.patch.object(metaguard, "ig_over_cap", return_value=True),
                      mock.patch.object(desk, "cooldown_until", return_value=desk.now() + timedelta(hours=3)),
                      mock.patch.object(desk, "last_ig_action", return_value=desk.now() - timedelta(minutes=5))):
            with patch:
                _, out = self.send(["instagram"])
                self.assertIn("not now", out)
        self.assertEqual((self.log, self.rows()), ([], {}))

    def test_the_other_caps_switches_and_the_pause_hold_it_back(self):
        at = (desk.now() - timedelta(hours=2)).isoformat(timespec="seconds")
        (self.state / "short-crossposts.json").write_text(json.dumps(
            {"videos": {str(i): {"platforms": {"threads": {"at": at}}} for i in range(2)}}))
        self.assertIn("platform_daily_max", S.blocked("threads"))
        with mock.patch.dict(desk.CONFIG["platforms"], {"bluesky": False}):
            self.assertIn("switched off", S.blocked("bluesky"))
        with mock.patch.dict(desk.CONFIG["video"], {"instagram": False}):
            self.assertIn("switched off", S.blocked("instagram"))
        (self.dir / "PAUSED").write_text("")
        self.assertIn("paused", S.blocked("telegram"))

    def test_its_sends_count_against_the_desks_own_cap_and_spacing(self):
        before = metaguard.ig_total_24h()
        self.send(["instagram", "bluesky"])
        self.assertEqual(metaguard.ig_total_24h(), before + 1)
        self.assertIsNotNone(desk.last_ig_action())
        self.assertIsNotNone(desk._last_sent("bluesky"))

    def test_a_video_that_is_not_a_vertical_short_with_sound_is_refused(self):
        for over in ({"width": 1920, "height": 1080}, {"codec_name": "vp9"}):
            bad = {**GOOD, "streams": [{**GOOD["streams"][0], **over}, GOOD["streams"][1]]}
            self.assertTrue(S.video_problem(bad, 100))
        self.assertEqual(S.video_problem({**GOOD, "streams": GOOD["streams"][:1]}, 100), "no audio stream")
        self.assertTrue(S.video_problem({**GOOD, "format": {"duration": "200"}}, 100))
        self.assertTrue(S.video_problem(GOOD, 300_000_001))
        self.assertEqual(S.video_problem(GOOD, 100), "")


class Clients(unittest.TestCase):
    def test_threads_sends_the_given_text_with_the_ai_label_and_no_reply(self):
        calls = []
        env = {"THREADS_TOKEN": "tok-123456", "THREADS_USER_ID": "me"}
        with mock.patch.dict("os.environ", env):
            client = platforms.Threads()
        client.call = lambda method, path, params: calls.append((method, path, params)) or {"id": "c", "status": "FINISHED", "permalink": "p"}
        got = client.post_video({"id": "x"}, {"url": "https://v"}, text="caption", made_with_ai=True)
        self.assertEqual(got, {"id": "c", "url": "p"})
        posts = [p for m, _, p in calls if m == "POST"]
        self.assertEqual(posts[0], {"media_type": "VIDEO", "video_url": "https://v", "text": "caption", "is_made_with_ai": "true"})
        self.assertEqual(len(posts), 2)  # the container and its publish, no reply


@unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "ffmpeg not installed")
class Delivery(unittest.TestCase):
    def test_the_sound_goes_along_unchanged_also_when_the_picture_is_encoded_again(self):
        with tempfile.TemporaryDirectory() as tmp:
            src, dest = Path(tmp) / "in.mp4", Path(tmp) / "out.mp4"
            subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc=size=1080x1920:rate=25:duration=3", "-f", "lavfi",
                            "-i", "sine=duration=3:sample_rate=48000", "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p",
                            "-c:a", "aac", "-shortest", str(src)], check=True, capture_output=True)
            for limit in (S.FETCH_BYTES, 500_000):  # copied, then encoded again
                with mock.patch.object(S, "FETCH_BYTES", limit):
                    S.deliver(src, dest, 3.0)  # exits if the sound's packets differ
                self.assertEqual(S.video_problem(S.probe(dest), dest.stat().st_size), "")


if __name__ == "__main__":
    unittest.main()
