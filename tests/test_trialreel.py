import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

from aidaily import desk
from aidaily import instagram as IG
from aidaily import trialreel as TR
from aidaily import videogate

UTC = timezone.utc
WINDOW = TR.WINDOW  # the lane's real hours; the other tests run on a fixed early window, so their clock reads do not move with it


def at(h, m=0, day=8, month=12):
    return datetime(2026, month, day, h, m, tzinfo=UTC)


def reel(when, post="p", **kw):
    return dict({"id": f"r-{post}", "post": post, "attempted": when.isoformat(timespec="seconds"), "published": when.isoformat(timespec="seconds"), "narrated": True}, **kw)


class Env(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        from aidaily import metaguard
        self.patches = [mock.patch.object(metaguard, "blocked_until", return_value=None), mock.patch.object(metaguard, "ig_over_cap", return_value=False),
                        mock.patch.object(desk, "STATE", Path(self.tmp)), mock.patch.object(TR, "WINDOW", (6, 23)), mock.patch.object(desk, "growth", return_value=True),
                        mock.patch.object(desk, "paused", return_value=False), mock.patch.object(desk, "cooldown_until", return_value=None),
                        mock.patch.object(videogate, "check", return_value=[])]  # the fake mp4s here are not videos: the gate has its own tests (test_videogate.py)
        for p in self.patches:
            p.start()
        self.addCleanup(lambda: [p.stop() for p in self.patches])

    def state(self, **kw):
        st = {"reels": [], "ramp": {"level": 8, "day": "2026-12-08", "error_days": []}}   # a lane already at its ceiling; the ramp has its own tests
        st.update(kw)
        TR._save(st)
        return st


class Limits(Env):
    @mock.patch.dict(desk.CONFIG["growth"], {"trial_reels_per_day": 8, "trial_reels_start": 8})  # the spacing rule, whatever the setting
    def test_the_first_slot_opens_at_the_start_of_the_window_and_the_next_one_two_hours_on(self):
        self.state()
        self.assertTrue(TR.due(at(6, 5))[0])
        self.state(reels=[reel(at(6, 10))])
        self.assertFalse(TR.due(at(7, 0))[0])                         # slot 2 of 8 opens at 08:07, and the gap is under 90 minutes
        self.assertTrue(TR.due(at(8, 30))[0])

    def test_never_more_than_the_day_s_number(self):
        self.state(reels=[reel(at(6 + 2 * i, 10), post=f"p{i}") for i in range(8)])
        ok, why = TR.due(at(22, 50))
        self.assertFalse(ok)
        self.assertIn("done", why)

    def test_the_number_a_day_follows_the_setting(self):
        self.state(reels=[reel(at(6, 10))])
        with mock.patch.object(TR, "cfg", side_effect=lambda n, d: 1 if n == "trial_reels_per_day" else d):
            self.assertFalse(TR.due(at(12, 0))[0])

    def test_never_more_than_240_in_a_calendar_month(self):
        rows = [reel(at(6, 10, day=1 + i // 8), post=f"p{i}") for i in range(240)]
        self.state(reels=rows)
        ok, why = TR.due(at(12, 0, day=31))
        self.assertFalse(ok)
        self.assertIn("limit", why)
        self.assertTrue(TR.due(at(12, 0, day=2, month=1).replace(year=2027))[0])   # a new month counts from zero

    def test_nothing_outside_the_posting_hours(self):
        self.state()
        self.assertFalse(TR.due(at(3, 0))[0])
        self.assertFalse(TR.due(at(23, 30))[0])

    @mock.patch.dict(desk.CONFIG["growth"], {"trial_reels_per_day": 8, "trial_reels_start": 8})  # the spacing rule, whatever the setting
    def test_two_are_never_closer_than_ninety_minutes(self):
        self.state(reels=[reel(at(10, 0), post="a"), reel(at(12, 0), post="b")])
        self.assertFalse(TR.due(at(13, 0))[0])
        self.assertTrue(TR.due(at(13, 31))[0])

    def test_the_switch_off_or_a_paused_desk_builds_nothing(self):
        self.state()
        with mock.patch.object(desk, "growth", return_value=False):
            self.assertFalse(TR.due(at(8, 0))[0])
        with mock.patch.object(desk, "paused", return_value=True):
            self.assertFalse(TR.due(at(8, 0))[0])


def post(pid, topic="Business", hours_ago=2, score=5, **kw):
    return dict({"id": pid, "status": "published", "topic": topic, "headlines": [f"Headline {pid}"], "caption": f"Caption {pid} #a #b #c",
                 "published": (at(12) - timedelta(hours=hours_ago)).isoformat(timespec="seconds"), "score": score}, **kw)


class UsHours(Env):
    def setUp(self):
        super().setUp()
        p = mock.patch.object(TR, "WINDOW", WINDOW)
        p.start()
        self.addCleanup(p.stop)
        self.state()

    def test_nothing_goes_up_while_new_york_sleeps(self):
        self.assertFalse(TR.due(at(6, 30))[0])                        # 01:30 in New York
        self.assertFalse(TR.due(at(10, 55))[0])
        self.assertTrue(TR.due(at(11, 5))[0])                         # 06:05
        self.assertTrue(TR.due(at(23, 30))[0])                        # 18:30

    def test_a_full_day_of_slots_still_keeps_the_minimum_gap(self):
        self.assertGreaterEqual((WINDOW[1] - WINDOW[0]) * 60 / TR.ceiling(), TR.MIN_GAP_MINUTES)


class Ramp(Env):
    # the ramp's mechanics at a start of two; desk.json may set another start (trial_reels_start), tested on its own below
    def setUp(self):
        super().setUp()
        p = mock.patch.object(TR, "start_level", return_value=2)
        p.start()
        self.addCleanup(p.stop)
        g = mock.patch.dict(desk.CONFIG["growth"], {"trial_reels_per_day": 8})  # the ceiling the steps below climb to, whatever the setting
        g.start()
        self.addCleanup(g.stop)

    def test_a_stored_level_under_the_start_is_raised_to_it(self):
        """11 Dec 2026: the start went from 2 to 4 (one Reel for every Short); a lane stored at 2 must not wait days to reach it."""
        TR._save({"reels": [], "ramp": {"level": 2, "day": "2026-12-10", "error_days": []}})
        with mock.patch.object(TR, "start_level", return_value=4):
            self.assertEqual(TR.ramp_level(TR._state(), at(10, day=11)), 4)

    def test_the_lane_starts_at_two_a_day(self):
        TR._save({"reels": []})
        st = TR._state()
        self.assertEqual(TR.ramp_level(st, at(10)), 2)
        TR._save({"reels": [reel(at(6, 10), post="a"), reel(at(9, 0), post="b")]})
        self.assertFalse(TR.due(at(12, 0))[0])                         # two done: the third waits for the ramp

    def test_each_clean_day_adds_one_up_to_the_ceiling(self):
        reels = [reel(at(8, day=d), post=f"p{d}") for d in range(1, 12)]       # a trial Reel and no error on each of 11 days
        TR._save({"reels": reels, "ramp": {"level": 2, "day": "2026-12-01", "error_days": []}})
        self.assertEqual(TR.ramp_level(TR._state(), at(10, day=2)), 3)
        self.assertEqual(TR.ramp_level(TR._state(), at(10, day=4)), 5)
        self.assertEqual(TR.ramp_level(TR._state(), at(10, day=12)), 8)        # the ceiling, growth.trial_reels_per_day

    def test_a_day_with_no_trial_reel_adds_nothing(self):
        TR._save({"reels": [reel(at(8, day=1), post="a")], "ramp": {"level": 2, "day": "2026-12-01", "error_days": []}})
        self.assertEqual(TR.ramp_level(TR._state(), at(10, day=5)), 3)         # day 1 was clean; days 2-4 had none

    def test_a_meta_error_resets_the_level_to_two(self):
        TR._save({"reels": [reel(at(8, day=d), post=f"p{d}") for d in range(1, 6)], "ramp": {"level": 2, "day": "2026-12-01", "error_days": []}})
        st = TR._state()
        self.assertEqual(TR.ramp_level(st, at(10, day=6)), 7)
        TR.mark_error(st, at(10, day=6), "trial refused")
        self.assertEqual(TR.ramp_level(st, at(11, day=6)), 2)
        self.assertEqual(TR.ramp_level(st, at(10, day=7)), 2)                  # an error day is not clean: no step up the next morning
        self.assertEqual(TR.ramp_level(st, at(10, day=8)), 2)

    def test_a_failed_send_or_a_refusal_marks_the_day_and_resets(self):
        TR._save({"reels": [], "ramp": {"level": 6, "day": "2026-12-08", "error_days": []}, "pending": {"id": "i", "post": "p", "caption": "c", "built": at(8).isoformat()}})

        class Boom:
            def reel(self, *a, **k):
                raise RuntimeError("(#4) rate limit")
        with mock.patch.object(desk, "note_block", return_value=False):
            TR.send(Boom(), at(9, 0))
        st = TR._state()
        self.assertEqual(st["ramp"]["level"], 2)
        self.assertIn("2026-12-08", st["ramp"]["error_days"])

    def test_an_instagram_cooldown_resets_the_ramp(self):
        TR._save({"reels": [], "ramp": {"level": 6, "day": "2026-12-08", "error_days": []}})
        with mock.patch.object(desk, "cooldown_until", return_value=at(23)):
            self.assertFalse(TR.due(at(10, 0))[0])
        self.assertEqual(TR._state()["ramp"]["level"], 2)

    def test_the_ceiling_follows_the_setting(self):
        TR._save({"reels": [], "ramp": {"level": 8, "day": "2026-12-08", "error_days": []}})
        with mock.patch.object(TR, "cfg", side_effect=lambda n, d: 4 if n == "trial_reels_per_day" else d):
            self.assertEqual(TR.ramp_level(TR._state(), at(10)), 4)


class Candidates(Env):
    def test_recent_non_sport_stories_not_repeated_and_not_set_aside(self):
        self.state(reels=[reel(at(9, 0), post="used")], set_aside={"aside": at(10, 0).isoformat()})
        rows = [post("good"), post("used"), post("aside"), post("sport", topic="Sport"), post("old", hours_ago=40), post("best", score=9)]
        with mock.patch.object(desk, "posts", return_value=[(p, None) for p in rows]), mock.patch.object(desk, "video_allowed", return_value=True):
            got = TR.candidates(TR._state(), at(12))
        self.assertEqual([p["id"] for p in got], ["best", "good"])

    def test_a_story_the_desk_holds_footage_of_comes_first_and_needs_no_photo(self):
        # 15 Dec 2026: the EU sanctions story had the EU Audiovisual Service's footage and no photo; the Reel lane never saw it
        self.state()
        rows = [post("best", score=9), post("desk", hours_ago=20)]
        allowed = lambda p: p["id"] != "desk"  # noqa: E731  "no visual: the cover shows no picture"
        with mock.patch.object(desk, "posts", return_value=[(p, None) for p in rows]), mock.patch.object(desk, "video_allowed", side_effect=allowed), \
                mock.patch.object(desk, "social_blocks", side_effect=lambda p: iter(["no visual: the cover shows no picture"])), \
                mock.patch("aidaily.videodesk.load_picks", return_value={"desk": {"id": "c"}}):
            got = TR.candidates(TR._state(), at(12))
        self.assertEqual([p["id"] for p in got], ["desk", "best"])


class OneFormatPerStory(Env):
    def test_a_story_on_the_instagram_feed_or_queued_for_it_gets_no_reel(self):
        self.state()
        rows = [dict(post("feed"), media_id="m1"), dict(post("queued"), status="queued", tier="instagram"), dict(post("web1"), status="web", tier="web")]
        with mock.patch.object(desk, "posts", return_value=[(p, None) for p in rows]), mock.patch.object(desk, "video_allowed", return_value=True):
            got = TR.candidates(TR._state(), at(12))
        self.assertEqual([p["id"] for p in got], ["web1"])

    def test_an_uploaded_short_of_a_feed_story_is_not_a_trial_reel_either(self):
        from aidaily import autoshort
        self.state()
        rows = [dict(post("feed-short"), media_id="m1")]
        with mock.patch.object(desk, "posts", return_value=[(p, None) for p in rows]), mock.patch.object(desk, "video_allowed", return_value=True), \
                mock.patch.object(autoshort, "uploaded_shorts", return_value=["feed-short"]), mock.patch.object(autoshort, "shared", return_value=None):
            self.assertEqual(TR.candidates(TR._state(), at(12)), [])

    def test_the_stories_the_reel_lane_took_are_the_ones_the_feed_skips(self):
        self.state(reels=[reel(at(9, 0), post="took")], pending={"id": "i", "post": "pending", "caption": "c"})
        self.assertEqual(TR.taken_ids(), {"took", "pending"})


class WebOnlyStories(Env):
    def test_most_of_a_day_s_stories_are_web_only_and_still_get_a_trial_reel(self):
        self.state()
        rows = [post("pub"), dict(post("web1", score=9), status="web"), dict(post("held"), status="held"), dict(post("exp"), status="expired")]
        with mock.patch.object(desk, "posts", return_value=[(p, None) for p in rows]), mock.patch.object(desk, "video_allowed", return_value=True):
            got = TR.candidates(TR._state(), at(12))
        self.assertEqual([p["id"] for p in got], ["web1", "pub"])

    def test_the_shorts_lane_plans_the_top_candidate_as_a_story_when_no_old_look_structure_fits(self):
        from aidaily import replay, shorts
        from aidaily import shortforms as SF
        p = post("top", score=9.0)
        with mock.patch.object(shorts, "candidates", return_value=[p]), mock.patch.object(shorts, "_state", return_value={}), \
                mock.patch.object(SF, "post_structures", return_value=[]), mock.patch.object(replay, "plan", return_value=None), \
                mock.patch.object(shorts, "facts", return_value=[]), mock.patch.object(shorts.desk, "growth", return_value=False):
            jobs = shorts.plan_jobs({})
        self.assertEqual([(j["structure"], j["key"]) for j in jobs], [("story", "top")])   # a score under the breaking bar no longer blocks it


class CaptionRules(Env):
    def test_a_foreign_closing_ask_is_cut_and_the_caption_then_passes(self):
        cap = ("Headline\n\nA body sentence.\n\nReported by BBC.\nFull article and sources: boardread.news/s/x\n\n"
               "Send this to a colleague who follows policy.\n\n#politics #government #politicalnews\n\nWritten by AI from named newsrooms.")
        p = dict(post("x"), caption=cap, headlines=["Headline"])
        out = TR.caption_for(p)
        self.assertNotIn("Send this to a colleague", out)
        self.assertIn("A body sentence.", out)
        self.assertTrue(out.rstrip().endswith("Written by AI from named newsrooms."))


class ShortsFirst(Env):
    def test_every_uploaded_short_is_a_trial_reel_before_any_new_video_and_counts_in_the_day(self):
        from aidaily import autoshort
        self.state()
        rows = [post("new", score=9), post("short-a", score=1), post("short-b", score=2)]
        with mock.patch.object(desk, "posts", return_value=[(p, None) for p in rows]), mock.patch.object(desk, "video_allowed", return_value=True), \
                mock.patch.object(autoshort, "uploaded_shorts", return_value=["short-b", "short-a"]), mock.patch.object(autoshort, "shared", return_value=None):
            got = TR.candidates(TR._state(), at(12))
        self.assertEqual([p["id"] for p in got], ["short-b", "short-a", "new"])

    def test_a_short_already_posted_as_a_trial_reel_is_not_posted_again(self):
        from aidaily import autoshort
        self.state(reels=[reel(at(9, 0), post="short-a")])
        rows = [post("short-a"), post("short-b")]
        with mock.patch.object(desk, "posts", return_value=[(p, None) for p in rows]), mock.patch.object(desk, "video_allowed", return_value=True), \
                mock.patch.object(autoshort, "uploaded_shorts", return_value=["short-a", "short-b"]), mock.patch.object(autoshort, "shared", return_value=None):
            got = TR.candidates(TR._state(), at(12))
        self.assertEqual([p["id"] for p in got], ["short-b"])

    def test_the_short_s_video_is_registered_for_the_trial_lane_and_found(self):
        from aidaily import autoshort
        with tempfile.TemporaryDirectory() as t:
            media, state = Path(t) / "media", Path(t) / "state"
            (media / "x").mkdir(parents=True)
            state.mkdir()
            (media / "x" / "short.mp4").write_bytes(b"v")
            with mock.patch.object(desk, "MEDIA", media), mock.patch.object(desk, "STATE", state):
                autoshort.register("p1", "x/short.mp4", {"narrated": True}, lane="short")
                autoshort.register("p2", "x/short.mp4", {"narrated": True})            # a trial-built video is not a Short
                self.assertEqual(autoshort.uploaded_shorts(), ["p1"])


class Building(Env):
    def _posts(self, *rows):
        return mock.patch.object(desk, "posts", return_value=[(p, None) for p in rows])

    def test_a_story_whose_build_fails_is_set_aside_and_the_next_is_built(self):
        self.state()
        from aidaily import autoshort
        calls = []

        def fake_build(p, dest, info=None, **kw):
            calls.append(p["id"])
            if p["id"] == "bad":
                raise RuntimeError("no picture")
            Path(dest).write_bytes(b"x")
            info.update(narrated=True, seconds=20.0)
            return Path(dest), "Photo: X"
        with self._posts(post("bad", score=9), post("good", score=5)), mock.patch.object(desk, "video_allowed", return_value=True), \
                mock.patch.object(desk, "MEDIA", Path(self.tmp) / "media"), mock.patch.object(autoshort, "build", fake_build), \
                mock.patch.object(autoshort, "shared", return_value=None), mock.patch.object(autoshort, "register"), \
                mock.patch.object(TR, "caption_for", side_effect=lambda p: "cap"):
            rec = TR.build(at(8, 30))
        self.assertEqual(calls, ["bad", "good"])
        self.assertEqual(rec["post"], "good")
        self.assertIn("bad", TR._state()["set_aside"])
        self.assertEqual(TR._state()["pending"]["post"], "good")

    def test_when_every_story_fails_the_lane_counts_it_and_goes_on_next_tick(self):
        self.state()
        from aidaily import autoshort
        with self._posts(post("a")), mock.patch.object(desk, "video_allowed", return_value=True), \
                mock.patch.object(autoshort, "build", side_effect=RuntimeError("no")), mock.patch.object(autoshort, "shared", return_value=None), \
                mock.patch.object(TR, "caption_for", side_effect=lambda p: "cap"), mock.patch.object(desk, "MEDIA", Path(self.tmp) / "m"):
            self.assertIsNone(TR.build(at(8, 30)))
        self.assertEqual(TR._state()["failed_ticks"]["n"], 1)

    def test_a_tick_with_nothing_to_build_is_not_a_failed_build(self):
        """12 Dec 2026: six ticks with no candidate shut the lane for the day ("builds failed repeatedly today")."""
        self.state()
        with self._posts(), mock.patch.object(desk, "MEDIA", Path(self.tmp) / "m"):
            self.assertIsNone(TR.build(at(8, 30)))
        self.assertFalse(TR._state().get("failed_ticks"))

    def test_a_video_the_judge_fails_gives_way_to_the_next_story(self):
        self.state()
        from aidaily import autoshort, qa

        def fake_build(p, dest, info=None, **kw):
            Path(dest).write_bytes(b"x")
            info.update(narrated=True, seconds=20.0)
            return Path(dest), "Photo: X"
        with self._posts(post("bad", score=9), post("good", score=5)), mock.patch.object(desk, "video_allowed", return_value=True), \
                mock.patch.object(desk, "MEDIA", Path(self.tmp) / "media"), mock.patch.object(autoshort, "build", fake_build), \
                mock.patch.object(autoshort, "shared", return_value=None), mock.patch.object(autoshort, "register") as reg, \
                mock.patch.object(videogate, "check", return_value=[]), mock.patch.object(TR, "caption_for", side_effect=lambda p: "cap"), \
                mock.patch.object(qa, "judge_video", side_effect=lambda p, *a: "trees, no sign" if p["id"] == "bad" else ""):
            rec = TR.build(at(8, 30))
        self.assertEqual(rec["post"], "good")
        self.assertIn("bad", TR._state()["set_aside"])
        self.assertEqual([c.args[0] for c in reg.call_args_list], ["good"])

    def test_a_video_the_gate_refuses_is_forgotten_rebuilt_once_and_then_the_story_is_set_aside(self):
        self.state()
        from aidaily import autoshort
        built = []

        def fake_build(p, dest, info=None, **kw):
            built.append(p["id"])
            Path(dest).write_bytes(p["id"].encode())
            info.update(narrated=True, seconds=20.0)
            return Path(dest), "Photo: X"
        refuse = lambda path, info=None: ["one picture holds 20.0 s"] if Path(path).read_bytes() == b"bad" else []  # noqa: E731  only the first story's file
        with self._posts(post("bad", score=9), post("good", score=5)), mock.patch.object(desk, "video_allowed", return_value=True), \
                mock.patch.object(desk, "MEDIA", Path(self.tmp) / "media"), mock.patch.object(autoshort, "build", fake_build), \
                mock.patch.object(autoshort, "shared", return_value=None), mock.patch.object(autoshort, "register") as reg, \
                mock.patch.object(autoshort, "unregister") as unreg, mock.patch.object(videogate, "check", side_effect=refuse), \
                mock.patch.object(TR, "caption_for", side_effect=lambda p: "cap"):
            rec = TR.build(at(8, 30))
        self.assertEqual(built[:2], ["bad", "bad"])           # built, refused, built once more
        unreg.assert_called_with("bad")
        self.assertEqual(rec["post"], "good")                  # the lane went on to the next story
        self.assertIn("bad", TR._state()["set_aside"])
        self.assertEqual([c.args[0] for c in reg.call_args_list], ["good"])  # the refused story was never registered for the other lane
        self.assertEqual(videogate.health(at(9))[0][0], "videogate")

    def test_the_video_already_built_for_the_short_is_posted_not_rendered_again(self):
        self.state()
        from aidaily import autoshort
        src = Path(self.tmp) / "short.mp4"
        src.write_bytes(b"video")
        with self._posts(post("a")), mock.patch.object(desk, "video_allowed", return_value=True), \
                mock.patch.object(autoshort, "shared", return_value=(src, {"narrated": True, "seconds": 22.0})), \
                mock.patch.object(autoshort, "build", side_effect=AssertionError("rendered twice")), \
                mock.patch.object(TR, "caption_for", side_effect=lambda p: "cap"), mock.patch.object(desk, "MEDIA", Path(self.tmp) / "media"):
            rec = TR.build(at(8, 30))
        self.assertTrue(rec["narrated"])
        self.assertEqual((Path(self.tmp) / "media" / rec["id"] / "reel.mp4").read_bytes(), b"video")


class Refused(Env):
    def test_a_pending_reel_of_a_refused_story_is_dropped_before_it_is_sent(self):
        from aidaily import autoshort
        self.state(pending={"id": "x-trial-p", "post": "p", "built": at(8, 30).isoformat(), "caption": "c"})
        autoshort.refuse("p", "wrong map")
        client = mock.Mock()
        self.assertIsNone(TR.send(client, at(8, 40)))
        with mock.patch.object(desk, "now", return_value=desk.now() + timedelta(hours=30)):   # the story may come back, the file may not
            self.assertEqual(autoshort.refused("p"), "")
            self.assertIsNone(TR.send(client, desk.now()))
        client.reel.assert_not_called()
        self.assertIsNone(TR._state()["pending"])
        self.assertEqual(TR._state()["reels"], [])

    def test_a_reel_the_judge_refuses_keeps_the_story_from_the_shorts_too(self):
        from aidaily import autoshort

        def fake_build(p, dest, info=None, **kw):
            Path(dest).write_bytes(b"x")
            return Path(dest), "Photo: X"
        with mock.patch.object(desk, "posts", return_value=[(post("p", score=9), None)]), mock.patch.object(desk, "video_allowed", return_value=True), \
                mock.patch.object(desk, "MEDIA", Path(self.tmp) / "media"), mock.patch.object(autoshort, "build", fake_build), \
                mock.patch.object(TR.qa, "judge_video", return_value="wrong map"), mock.patch.object(TR, "caption_for", return_value="cap"):
            self.assertIsNone(TR.build(at(8, 30)))
        self.assertEqual(autoshort.refused("p"), "wrong map")
        self.assertIsNone(TR._state().get("pending"))


class Sending(Env):
    def pending(self):
        return {"id": "2026-12-08-0830-trial-p", "post": "p", "built": at(8, 30).isoformat(), "narrated": True, "caption": "cap"}

    def test_a_reel_is_recorded_before_the_call_and_goes_out_as_a_trial(self):
        self.state(pending=self.pending())
        seen = {}

        class Client:
            def reel(self, url, caption, **kw):
                seen.update(kw, url=url, on_disk=len(TR._state()["reels"]))
                return "m1", "https://instagram.com/reel/x"

            def media_insights(self, *a, **k):
                return {}
        self.assertEqual(TR.send(Client(), at(8, 40)), "m1")
        self.assertEqual(seen["trial"], "SS_PERFORMANCE")
        self.assertTrue(seen["trial_only"])
        self.assertEqual(seen["on_disk"], 1)                          # the attempt was already in the state: the count and "never twice"
        r = TR._state()["reels"][0]
        self.assertEqual((r["media_id"], r["graduated"]), ("m1", None))

    @mock.patch.dict(desk.CONFIG["growth"], {"trial_reels_per_day": 8, "trial_reels_start": 8})  # the lane goes on after a refusal, whatever the setting
    def test_a_refusal_posts_the_same_video_as_a_normal_reel_and_switches_the_mode(self):
        self.state(pending=self.pending())
        calls = []

        class Refusing:
            def reel(self, url, cap, **k):
                calls.append(k.get("trial"))
                if k.get("trial"):
                    raise IG.TrialRefused("(#10) Application does not have permission for this action")
                return "m1", "https://instagram.com/reel/n"

            def media_insights(self, *a, **k):
                return {}
        with mock.patch("builtins.print") as pr:
            self.assertEqual(TR.send(Refusing(), at(8, 40)), "m1")
        self.assertEqual(calls, ["SS_PERFORMANCE", ""])              # one refused container, then the same video as a normal Reel
        st = TR._state()
        self.assertEqual(st["mode"], "normal")
        self.assertEqual(st["reels"][0]["mode"], "normal")
        self.assertEqual(len(st["reels"]), 1)                         # one Reel, one count
        self.assertIn("permission", st["refused"]["why"])
        self.assertIn("trial unavailable", " ".join(str(c) for c in pr.call_args_list))
        self.assertEqual(st["trial_probe"]["next_at"], (at(8, 40) + timedelta(days=7)).isoformat(timespec="seconds"))
        self.assertTrue(TR.due(at(12, 0))[0])                         # the lane goes on, on the same ramp and spacing

    def test_in_normal_mode_the_reels_go_out_normal_with_no_trial_call_until_the_weekly_probe(self):
        self.state(pending=self.pending(), mode="normal", refused={"at": at(1).isoformat(), "why": "x"},
                   trial_probe={"next_at": (at(8, 40) + timedelta(days=3)).isoformat()})
        calls = []

        class C:
            def reel(self, url, cap, **k):
                calls.append(k.get("trial"))
                return "m", ""

            def media_insights(self, *a, **k):
                return {}
        TR.send(C(), at(8, 40))
        self.assertEqual(calls, [""])
        self.assertEqual(TR._state()["mode"], "normal")

    def test_the_weekly_probe_goes_out_as_a_trial_and_an_accepted_one_switches_back_to_trial_mode(self):
        self.state(pending=self.pending(), mode="normal", refused={"at": at(1).isoformat(), "why": "x"}, trial_probe={"next_at": at(8).isoformat()})
        calls = []

        class Ok:
            def reel(self, url, cap, **k):
                calls.append(k.get("trial"))
                return "m2", ""

            def media_insights(self, *a, **k):
                return {}
        TR.send(Ok(), at(9, 0))
        self.assertEqual(calls, ["SS_PERFORMANCE"])
        st = TR._state()
        self.assertEqual((st["mode"], st["reels"][0]["mode"]), ("trial", "trial"))
        self.assertNotIn("refused", st)
        self.assertNotIn("trial_probe", st)

    def test_a_refused_probe_stays_normal_posts_normal_and_waits_another_week(self):
        self.state(pending=self.pending(), mode="normal", refused={"at": at(1).isoformat(), "why": "x"}, trial_probe={"next_at": at(8).isoformat()})
        calls = []

        class No:
            def reel(self, url, cap, **k):
                calls.append(k.get("trial"))
                if k.get("trial"):
                    raise IG.TrialRefused("no")
                return "m3", ""

            def media_insights(self, *a, **k):
                return {}
        TR.send(No(), at(9, 0))
        self.assertEqual(calls, ["SS_PERFORMANCE", ""])
        st = TR._state()
        self.assertEqual(st["mode"], "normal")
        self.assertEqual(st["trial_probe"]["next_at"], (at(9, 0) + timedelta(days=7)).isoformat(timespec="seconds"))
        self.assertEqual(st["refused"]["at"], at(1).isoformat())      # the first refusal's time is kept

    def test_health_says_trial_unavailable_posting_normal_reels(self):
        self.state(mode="normal", refused={"at": at(1).isoformat(), "why": "Application does not have permission"}, trial_probe={"next_at": at(8, 30).isoformat()})
        msg = dict(TR.health(at(9)))["trial-unavailable"]
        self.assertIn("Trial unavailable, posting normal Reels", msg)
        self.assertEqual(dict(TR.health(at(9))).get("trial-refused"), None)
        self.state()
        self.assertNotIn("trial-unavailable", dict(TR.health(at(9))))

    def test_the_meta_block_and_the_instagram_api_cap_hold_the_lane(self):
        from aidaily import metaguard
        self.state()
        with mock.patch.object(metaguard, "blocked_until", return_value=at(12)):
            self.assertEqual(TR.due(at(8, 5)), (False, "Meta block"))
        with mock.patch.object(metaguard, "ig_over_cap", return_value=True):
            self.assertEqual(TR.due(at(8, 5)), (False, "Instagram API publish cap"))

    def test_the_lane_s_reels_count_toward_the_instagram_api_cap(self):
        from aidaily import metaguard
        now = desk.now()
        TR._save({"reels": [reel(now - timedelta(hours=2), media_id="m1"), reel(now - timedelta(hours=30), media_id="m2")]})
        with mock.patch.object(desk, "published_last_24h", return_value=3), mock.patch.object(desk, "stories_last_24h", return_value=2):
            from aidaily import reel as daily
            with mock.patch.object(daily, "_state", return_value={}):
                self.assertEqual(metaguard.ig_total_24h(), 6)             # 3 posts + 2 stories + the lane's one Reel in the last 24 h

    def test_the_client_never_falls_back_to_a_normal_reel_in_trial_only_mode(self):
        calls = []

        class C(IG.Client):
            def __init__(self):
                self.user_id = "1"

            def call(self, method, path, params=None):
                calls.append(dict(params or {}))
                raise IG.IGError("no trial")
        with self.assertRaises(IG.TrialRefused):
            C().reel("https://x/v.mp4", "cap", trial="SS_PERFORMANCE", trial_only=True)
        self.assertEqual(len(calls), 1)                               # one container attempt, no second without trial_params

    def test_the_old_behaviour_for_feed_reels_is_unchanged(self):
        calls = []

        class C(IG.Client):
            def __init__(self):
                self.user_id = "1"

            def call(self, method, path, params=None):
                calls.append(dict(params or {}))
                if len(calls) == 1:
                    raise IG.IGError("no trial")
                raise IG.IGError("stop")
        with self.assertRaises(IG.VideoRejected):
            C().reel("https://x/v.mp4", "cap", trial="SS_PERFORMANCE")
        self.assertEqual(len(calls), 2)

    def test_insights_are_read_for_published_reels_and_stored(self):
        self.state(reels=[reel(at(6, 0), media_id="m1")])

        class C:
            def media_insights(self, mid, metrics=()):
                return {"views": 120, "reach": 90}
        got = TR.refresh_insights(C(), at(9, 0))
        self.assertEqual(len(got), 1)
        self.assertEqual(TR._state()["reels"][0]["metrics"], {"views": 120, "reach": 90})
        self.assertEqual(TR.refresh_insights(C(), at(9, 30)), [])      # not again for six hours


class RecordingClient(IG.Client):
    """The real reel() with the network replaced: every container's params are kept; `refuse` is the error the first container gets."""
    def __init__(self, refuse=None):
        self.user_id, self.containers, self.refuse, self.published = "1", [], refuse, []

    def call(self, method, path, params=None):
        self.containers.append(dict(params or {}))
        if self.refuse and len(self.containers) == 1:
            raise IG.IGError(self.refuse)
        return {"id": f"c{len(self.containers)}"}

    def _video_ready(self, c, sleep):
        return "FINISHED"

    def publish(self, c):
        self.published.append(c)
        return "m1"

    def permalink(self, media):
        return "https://instagram.com/reel/x"

    def media_insights(self, *a, **k):
        return {}


class AILabel(Env):
    def pending(self, narrated=True):
        return {"id": "2026-12-08-0830-trial-p", "post": "p", "built": at(8, 30).isoformat(), "narrated": narrated, "caption": "cap"}

    def test_a_voiced_reel_carries_is_ai_generated_true_on_its_container(self):
        self.state(pending=self.pending())
        c = RecordingClient()
        self.assertEqual(TR.send(c, at(8, 40)), "m1")
        self.assertEqual(len(c.containers), 1)
        self.assertEqual(c.containers[0]["is_ai_generated"], "true")
        self.assertIn("trial_params", c.containers[0])
        self.assertNotIn("ai_label_error", TR._state()["reels"][0])

    def test_a_silent_reel_carries_no_label(self):
        self.state(pending=self.pending(narrated=False))
        c = RecordingClient()
        TR.send(c, at(8, 40))
        self.assertNotIn("is_ai_generated", c.containers[0])

    def test_the_switch_off_sends_no_label(self):
        self.state(pending=self.pending())
        c = RecordingClient()
        with mock.patch.object(desk, "growth", side_effect=lambda name: name != "meta_ai_label"):
            TR.send(c, at(8, 40))
        self.assertNotIn("is_ai_generated", c.containers[0])

    def test_a_refused_label_holds_the_reel_and_flags_it(self):
        self.state(pending=self.pending())
        c = RecordingClient(refuse="POST 1/media: HTTP 400: (#100) Invalid parameter is_ai_generated")
        with mock.patch("builtins.print"):
            self.assertIsNone(TR.send(c, at(8, 40)))                  # nothing is published
        self.assertEqual(c.published, [])
        self.assertEqual(len(c.containers), 2)                        # the second only tells a refused label from any other refusal
        self.assertNotIn("is_ai_generated", c.containers[1])
        self.assertIn("trial_params", c.containers[1])                # it drops the label only
        st = TR._state()
        self.assertEqual(st.get("mode", "trial"), "trial")            # a label refusal is not a trial refusal
        self.assertIn("is_ai_generated", st["reels"][0]["ai_label_error"])
        self.assertIn("held, not posted", dict(TR.health(at(9)))["ai-label-refused"])
        self.assertNotIn("ai-label-refused", dict(TR.health(at(9) + timedelta(days=2))))

    def test_a_trial_refusal_is_not_taken_for_a_label_refusal(self):
        self.state(pending=self.pending())

        class C(RecordingClient):
            def call(self, method, path, params=None):
                self.containers.append(dict(params or {}))
                if "trial_params" in (params or {}):
                    raise IG.IGError("(#10) Application does not have permission for this action")
                return {"id": "c"}
        c = C()
        with mock.patch("builtins.print"):
            TR.send(c, at(8, 40))
        self.assertEqual([("trial_params" in p, p.get("is_ai_generated")) for p in c.containers], [(True, "true"), (False, "true")])
        st = TR._state()
        self.assertEqual(st["mode"], "normal")
        self.assertNotIn("ai_label_error", st["reels"][0])

    def test_every_short_s_reel_carries_the_label_when_the_short_was_voiced(self):
        # the Reel for every Short: the registered Short's own record decides, from build() through send()
        from aidaily import autoshort
        media, state = Path(self.tmp) / "media", Path(self.tmp)
        (media / "s").mkdir(parents=True)
        (media / "s" / "short.mp4").write_bytes(b"video")
        sent = {}
        for pid, narrated in (("voiced", True), ("silent", False)):
            self.state()
            with mock.patch.object(desk, "MEDIA", media), mock.patch.object(desk, "STATE", state), \
                    mock.patch.object(desk, "posts", return_value=[(post(pid), None)]), mock.patch.object(desk, "video_allowed", return_value=True), \
                    mock.patch.object(autoshort, "uploaded_shorts", return_value=[pid]), \
                    mock.patch.object(autoshort, "build", side_effect=AssertionError("rendered twice")), \
                    mock.patch.object(TR, "caption_for", side_effect=lambda p: "cap"), mock.patch("builtins.print"):
                autoshort.register(pid, "s/short.mp4", {"narrated": narrated, "seconds": 22.0}, lane="short")
                self.assertEqual(TR.build(at(8, 30))["post"], pid)
                c = RecordingClient()
                TR.send(c, at(8, 40))
            sent[pid] = c.containers[0].get("is_ai_generated")
        self.assertEqual(sent, {"voiced": "true", "silent": None})

    def test_feed_reels_send_no_label_by_default(self):
        c = RecordingClient()
        c.reel("https://x/v.mp4", "cap")
        self.assertNotIn("is_ai_generated", c.containers[0])


class Health(Env):
    def test_used_up_voice_credits_are_reported(self):
        self.state()
        desk._save(desk.STATE / "voice.json", {"exhausted_at": at(8).isoformat()})
        self.assertIn("voice-credits", [k for k, _ in TR.health(at(9))])
        self.assertNotIn("voice-credits", [k for k, _ in TR.health(at(9) + timedelta(days=2))])


class EveryReelIsATrial(unittest.TestCase):
    def test_every_layout_gets_the_trial_when_video_trial_all_is_on(self):
        with mock.patch.object(desk, "video_cfg", side_effect=lambda n, d=None: {"trial": "SS_PERFORMANCE", "trial_all": True}.get(n, d)):
            self.assertEqual(desk.reel_trial("anything"), "SS_PERFORMANCE")
            self.assertEqual(desk.reel_trial(None), "SS_PERFORMANCE")
        with mock.patch.object(desk, "video_cfg", side_effect=lambda n, d=None: {"trial": "SS_PERFORMANCE", "trial_layouts": ["plain"]}.get(n, d)):
            self.assertEqual(desk.reel_trial("photo"), "")


if __name__ == "__main__":
    unittest.main()
