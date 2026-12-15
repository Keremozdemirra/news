"""The pre-post video gate (aidaily/videogate.py) on small synthetic videos made with ffmpeg: what it refuses and what it lets through."""
import shutil
import subprocess
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

from aidaily import desk
from aidaily import newsshort as N
from aidaily import videogate as G

FF = ["ffmpeg", "-v", "error", "-y"]
SIZE = "1080x1920"
AUDIO_LOUD = ["-f", "lavfi", "-i", "sine=frequency=220:sample_rate=48000"]
AUDIO_SILENT = ["-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo"]


def ff(*args):
    subprocess.run([*FF, *args], check=True, capture_output=True, timeout=120)


def still_video(out, seconds, audio):
    """One picture for `seconds`: the 2026-12-09 Reel."""
    png = Path(out).with_suffix(".png")
    ff("-f", "lavfi", "-i", f"mandelbrot=s={SIZE}:r=10", "-frames:v", "1", str(png))
    ff("-loop", "1", "-framerate", "10", "-i", str(png), *audio, "-t", str(seconds), "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p",
       "-c:a", "aac", "-shortest", str(out))


def beats_video(out, audio, beats=4, each=3):
    """`beats` different pictures of `each` seconds: a picture, its negative, its mirror image, the mirror's negative."""
    fx = ["null", "negate", "hflip", "hflip,negate", "vflip", "vflip,negate"]
    base = f"mandelbrot=s={SIZE}:r=10:start_scale=%s:end_scale=%s,format=gray"
    ins, parts = [], []
    for i in range(beats):
        ins += ["-f", "lavfi", "-i", base % (3 - i * 0.4, 2.9 - i * 0.4) if False else f"mandelbrot=s={SIZE}:r=10:start_x=-0.{i + 3}:start_y=0.{i}:start_scale=3:end_scale=2.9:maxiter=60"]
        parts.append(f"[{i}:v]trim=duration={each},setpts=PTS-STARTPTS,{fx[i % len(fx)]},format=yuv420p[v{i}]")
    chain = ";".join(parts) + ";" + "".join(f"[v{i}]" for i in range(beats)) + f"concat=n={beats}:v=1:a=0[v]"
    ff(*ins, *audio, "-filter_complex", chain, "-map", "[v]", "-map", f"{beats}:a", "-t", str(beats * each), "-c:v", "libx264", "-preset", "ultrafast",
       "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", str(out))


def plan(beats=4, each=3):
    return [(i * each, (i + 1) * each, i) for i in range(beats)]


@unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "needs ffmpeg")
class Videos(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.dir = Path(tempfile.mkdtemp())
        cls.good = cls.dir / "good.mp4"
        cls.still = cls.dir / "still.mp4"
        cls.silent = cls.dir / "silent.mp4"
        beats_video(cls.good, AUDIO_LOUD)
        still_video(cls.still, 20, AUDIO_LOUD)
        beats_video(cls.silent, AUDIO_SILENT)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.dir, ignore_errors=True)

    def info(self, **kw):
        return dict({"layout": "test", "narrated": True, "beats": plan(), "beat_keys": [f"photo:{i}.jpg" for i in range(4)]}, **kw)

    def test_a_proper_multi_beat_video_passes(self):
        self.assertEqual(G.check(self.good, self.info()), [])

    def test_a_proper_video_passes_on_its_frames_alone_too(self):
        self.assertEqual(G.check(self.good, {"narrated": True}), [])

    def test_twenty_seconds_of_one_still_fails_by_the_beat_plan(self):
        why = G.check(self.still, {"layout": "test", "narrated": True, "beats": [(0, 20, 0)], "beat_keys": ["photo:a.jpg"]})
        self.assertTrue(any("holds 20.0 s" in w for w in why), why)

    def test_twenty_seconds_of_one_still_fails_on_its_frames_with_no_plan(self):
        why = G.check(self.still, {"narrated": True})
        self.assertTrue(any("one picture holds longer" in w for w in why), why)

    def test_a_narrated_video_with_a_silent_track_fails(self):
        why = G.check(self.silent, self.info(narrated=True))
        self.assertTrue(any("narrated, but the audio" in w for w in why), why)

    def test_full_mix_reports_all_long_gaps_even_with_good_average_level(self):
        path = self.dir / "gaps.mp4"
        ff("-i", str(self.good), "-af", "volume=0:enable='between(t,2,4)+between(t,7,9)'", "-c:v", "copy", "-c:a", "aac", str(path))
        why = G.check(path, self.info())
        self.assertEqual(len([w for w in why if "silent for at least" in w]), 2, why)

    def test_short_or_missing_audio_cannot_pass_as_narration(self):
        path = self.dir / "truncated.mp4"
        ff("-i", str(self.good), "-af", "atrim=duration=8", "-c:v", "copy", "-c:a", "aac", str(path))
        self.assertTrue(any("vs picture" in w for w in G.check(path, self.info())))
        ff("-i", str(self.good), "-an", "-c:v", "copy", str(path))
        self.assertTrue(any("audio is missing" in w for w in G.check(path, self.info())))

    def test_overdriven_mix_fails_true_peak(self):
        path = self.dir / "over.mp4"
        ff("-i", str(self.good), "-af", "volume=20", "-c:v", "copy", "-c:a", "aac", str(path))
        self.assertTrue(any("true peak" in w for w in G.check(path, self.info())))

    def test_decoding_or_meter_failure_is_not_a_pass(self):
        _, video, tracks = G.probe(self.good)
        with mock.patch.object(G, "_run", return_value=subprocess.CompletedProcess([], 1)):
            self.assertIn("full audio decode failed", G.audio_faults(self.good, video, tracks, True))
        with mock.patch.object(G, "_run", return_value=subprocess.CompletedProcess([], 0, stderr=b"")):
            with self.assertRaisesRegex(ValueError, "missing audio measurement"):
                G.audio_faults(self.good, video, tracks, True)

    def test_a_silent_video_must_come_from_the_silent_design(self):
        self.assertEqual(G.check(self.silent, self.info(narrated=False, layout="newsshort", silent_build=True)), [])
        why = G.check(self.silent, self.info(narrated=False, layout="newsshort", silent_build=False))
        self.assertTrue(any("silent design" in w for w in why), why)

    def test_the_same_picture_in_two_neighbouring_beats_fails(self):
        keys = ["photo:a.jpg", "photo:a.jpg", "photo:b.jpg", "photo:c.jpg"]
        why = G.check(self.good, self.info(beat_keys=keys))
        self.assertTrue(any("beats 1 and 2 show the same picture" in w for w in why), why)

    def test_a_length_outside_eight_to_sixty_seconds_fails(self):
        short = self.dir / "short.mp4"
        beats_video(short, AUDIO_LOUD, beats=2, each=3)
        why = G.check(short, {"narrated": True, "beats": plan(2), "beat_keys": ["a", "b"]})
        self.assertTrue(any("length 6.0 s" in w for w in why), why)

    def test_a_black_stretch_fails_but_a_black_last_frame_does_not(self):
        black = self.dir / "black.mp4"
        ff("-f", "lavfi", "-i", f"color=c=black:s={SIZE}:r=10:d=1", "-f", "lavfi", "-i", f"mandelbrot=s={SIZE}:r=10:start_scale=3:end_scale=2.9:maxiter=60",
           *AUDIO_LOUD, "-filter_complex", "[1:v]trim=duration=5,setpts=PTS-STARTPTS[a];[0:v][a][0:v]concat=n=3:v=1:a=0[v]", "-map", "[v]", "-map", "2:a",
           "-t", "11", "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", str(black))
        why = G.check(black, {"narrated": True})
        self.assertTrue(any("empty frame for 1.0 s" in w for w in why), why)
        tail = self.dir / "tail.mp4"
        ff("-f", "lavfi", "-i", f"mandelbrot=s={SIZE}:r=10:start_scale=3:end_scale=2.9:maxiter=60", "-f", "lavfi", "-i", f"color=c=black:s={SIZE}:r=10:d=0.1",
           *AUDIO_LOUD, "-filter_complex", "[0:v]trim=duration=9,setpts=PTS-STARTPTS[a];[a][1:v]concat=n=2:v=1:a=0[v]", "-map", "[v]", "-map", "2:a",
           "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", str(tail))
        self.assertFalse([w for w in G.check(tail, {"narrated": True}) if "empty frame" in w])

    def test_a_wordmark_that_stays_in_the_top_rows_fails(self):
        marked = self.dir / "marked.mp4"
        ff("-i", str(self.good), "-vf", "drawbox=x=80:y=62:w=420:h=60:color=white@1:t=fill", "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", "-c:a", "copy", str(marked))
        why = G.check(marked, self.info())
        self.assertTrue(any("top 250 px" in w for w in why), why)
        low = self.dir / "low.mp4"
        ff("-i", str(self.good), "-vf", "drawbox=x=80:y=360:w=420:h=60:color=white@1:t=fill", "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", "-c:a", "copy", str(low))
        self.assertEqual(G.check(low, self.info()), [])   # where the build puts its wordmark (y 360) is clear of the overlay

    def test_the_builds_layout_constants_are_checked_against_the_overlay_rows(self):
        info = self.info(layout="newsshort", narrated=True)
        self.assertEqual(G.check(self.good, info), [])
        with mock.patch.object(N, "WORDMARK_TOP", 62):
            self.assertTrue(any("wordmark at y 62" in w for w in G.check(self.good, info)))
        with mock.patch.object(N, "CAP_BOTTOM", 1700):
            self.assertTrue(any("CAP_BOTTOM 1700" in w for w in G.check(self.good, info)))

    def test_a_file_that_is_not_a_video_is_no_pass(self):
        bad = self.dir / "bad.mp4"
        bad.write_bytes(b"not a video")
        self.assertTrue(G.check(bad, {}))


class Guard(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.patches = [mock.patch.object(desk, "STATE", Path(self.tmp))]
        for p in self.patches:
            p.start()
        self.addCleanup(lambda: [p.stop() for p in self.patches])
        self.addCleanup(lambda: shutil.rmtree(self.tmp, ignore_errors=True))

    def test_a_file_that_passes_is_returned_untouched(self):
        with mock.patch.object(G, "check", return_value=[]):
            info = {"a": 1}
            self.assertEqual(G.guard("trial", "p", "f.mp4", info, None), ("f.mp4", info))

    def test_a_refused_file_is_forgotten_and_rebuilt_once(self):
        results = iter([["one picture holds 20.0 s"], []])
        with mock.patch.object(G, "check", side_effect=lambda *a: next(results)), mock.patch("aidaily.autoshort.unregister") as unreg:
            path, info = G.guard("short", "p", "f.mp4", {}, lambda: ("g.mp4", {"new": 1}))
        unreg.assert_called_once_with("p")
        self.assertEqual((path, info), ("g.mp4", {"new": 1}))
        self.assertEqual(G.health(), [])                                  # rebuilt and clean: nothing for the health report

    def test_a_second_failure_sets_the_story_aside_and_the_health_report_says_why(self):
        with mock.patch.object(G, "check", return_value=["silent, but not built by the silent design (build_silent)"]), mock.patch("aidaily.autoshort.unregister"):
            with self.assertRaises(G.Refused) as cm:
                G.guard("trial", "story-1", "f.mp4", {}, lambda: ("f.mp4", {}))
        self.assertIn("silent design", cm.exception.reasons[0])
        row = G.health()
        self.assertEqual(row[0][0], "videogate")
        self.assertIn("trial story-1", row[0][1])
        self.assertIn("silent design", row[0][1])

    def test_a_rebuild_that_raises_is_a_second_failure_not_a_crash(self):
        def boom():
            raise RuntimeError("no picture left")
        with mock.patch.object(G, "check", return_value=["x"]), mock.patch("aidaily.autoshort.unregister"):
            with self.assertRaises(G.Refused) as cm:
                G.guard("short", "p", "f.mp4", {}, boom)
        self.assertIn("rebuild failed", cm.exception.reasons[0])

    def test_with_nothing_to_rebuild_the_refusal_is_at_once(self):
        with mock.patch.object(G, "check", return_value=["x"]), mock.patch("aidaily.autoshort.unregister"):
            with self.assertRaises(G.Refused):
                G.guard("short", "p", "f.mp4", {}, None)

    def test_old_refusals_leave_the_health_report(self):
        with mock.patch.object(G, "check", return_value=["x"]), mock.patch("aidaily.autoshort.unregister"):
            with self.assertRaises(G.Refused):
                G.guard("trial", "p", "f.mp4", {}, None)
        later = desk.now().replace(tzinfo=timezone.utc) if desk.now().tzinfo is None else desk.now()
        self.assertTrue(G.health(later))
        from datetime import timedelta
        self.assertEqual(G.health(later + timedelta(hours=25)), [])


if __name__ == "__main__":
    unittest.main()
