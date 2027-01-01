"""Slot audit of 1 Dec 2026: AI and Tech in the Telegram and Bluesky lanes, a failed send that does not close its slot,
Facebook's two daily posts spread over [10, 15] UTC, and the nothing-sent report that never printed on a live clock."""
import io
import json
from contextlib import redirect_stdout
from datetime import datetime, timedelta, timezone
from pathlib import Path
import unittest
from unittest import mock

from aidaily import desk, liveness
from tests.busyslots import BUSY
from tests.test_desk import Tmp

REAL = json.loads(Path(__file__).resolve().parent.parent.joinpath("desk.json").read_text())
DAY = datetime(2026, 12, 1, tzinfo=timezone.utc)


def at(hour, minute=0, day=DAY):
    return day.replace(hour=hour, minute=minute)


def setUpModule():
    gate = mock.patch.dict(desk.CONFIG["growth"], {"qa_gate": False})   # no post here carries a verdict; the gate has tests/test_qa.py
    gate.start()
    unittest.addModuleCleanup(gate.stop)


class Base(Tmp):
    def setUp(self):
        super().setUp()
        keys = ("platform_daily_max", "platform_slots_utc", "platform_topics", "story_repeat_hours",
                "instagram_feed_daily_max", "bluesky_link_cards_daily_max", "platform_min_score", "subject_repeat_hours")
        real = mock.patch.dict(desk.CONFIG, {**{k: REAL[k] for k in keys}, **BUSY})
        real.start()
        self.addCleanup(real.stop)
        self.n = 0

    def put(self, platforms, **kw):
        self.n += 1
        pid = f"s{self.n}"
        path = self.write_post(pid, headlines=[f"Distinct headline {pid} about subject {pid}"], urls=[f"https://x/{pid}"],
                               platforms=platforms, **kw)
        return pid, path

    def failed(self, name, when, **extra):
        return self.put({name: {"attempted": when.isoformat(), "error": "telegram sendPhoto: HTTP 500", **extra}})

    def open_at(self, name, when):
        with mock.patch.object(desk, "now", return_value=when):
            return desk.slot_open(name)


class Lanes(Base):
    def test_politics_world_and_business_are_in_both_lanes_and_culture_is_not(self):
        for name in ("telegram", "bluesky"):
            self.assertEqual(REAL["platform_topics"][name], ["Politics", "World", "Business", "Markets", "Economy", "AI", "Tech"])
            for topic in ("Politics", "World", "AI", "Tech", "Business", "Markets", "Economy"):
                self.assertTrue(desk.topic_allowed({"topic": topic}, name), (name, topic))
            for topic in ("Culture",):
                self.assertFalse(desk.topic_allowed({"topic": topic}, name), (name, topic))
        self.assertTrue(desk.topic_allowed({"topic": "World"}, "threads"))  # Threads has no lane


class FailedSend(Base):
    def test_a_failed_send_leaves_the_slot_open_for_another_post(self):
        pid, path = self.failed("telegram", at(21, 1))
        self.assertTrue(self.open_at("telegram", at(21, 14)))
        # the failed post stays marked: the retry picks a different one
        self.assertTrue(desk._slot_done(json.loads(path.read_text()), "telegram"))

    def test_an_attempt_with_no_error_still_counts(self):
        self.put({"telegram": {"attempted": at(21, 1).isoformat()}})
        self.assertFalse(self.open_at("telegram", at(21, 14)))

    def test_a_send_with_an_id_counts_even_when_an_error_is_recorded_beside_it(self):
        self.put({"telegram": {"id": "9", "at": at(21, 1).isoformat(), "error": "reply failed"}})
        self.assertFalse(self.open_at("telegram", at(21, 14)))

    def test_two_failures_in_one_slot_close_it(self):
        self.failed("telegram", at(21, 1))
        self.assertTrue(self.open_at("telegram", at(21, 20)))
        self.failed("telegram", at(21, 15))
        self.assertFalse(self.open_at("telegram", at(21, 20)))
        with mock.patch.object(desk, "now", return_value=at(21, 20)):
            self.assertEqual(desk.platform_room("telegram"), 0)

    def test_failure_then_success_closes_the_slot(self):
        self.failed("telegram", at(21, 1))
        self.put({"telegram": {"id": "5", "at": at(21, 15).isoformat()}})
        self.assertFalse(self.open_at("telegram", at(21, 20)))

    def test_success_then_failure_stays_closed(self):
        self.put({"telegram": {"id": "5", "at": at(21, 2).isoformat()}})
        self.failed("telegram", at(21, 15))
        self.assertFalse(self.open_at("telegram", at(21, 20)))

    def test_failures_of_the_last_slot_do_not_close_the_next_one(self):
        self.failed("telegram", at(17, 5))
        self.failed("telegram", at(17, 40))  # closed slot 17
        with mock.patch.object(desk, "now", return_value=at(17, 50)):
            self.assertFalse(desk.slot_open("telegram"))
        self.assertTrue(self.open_at("telegram", at(21, 0, DAY)))  # the 21:00 slot is fresh

    def test_failure_near_the_end_of_a_slot_does_not_leak_into_the_next(self):
        self.failed("bluesky", at(17, 59, DAY))  # slot 15, bluesky's next is 18
        self.failed("bluesky", at(17, 58, DAY))
        self.assertFalse(self.open_at("bluesky", at(17, 59, DAY)))
        self.assertTrue(self.open_at("bluesky", at(18, 0, DAY)))

    def test_a_failure_in_the_last_slot_at_midnight_rolls_over_cleanly(self):
        self.failed("threads", at(23, 55))  # Threads' 22:00 slot, the last one
        self.assertTrue(self.open_at("threads", at(23, 58)))
        nxt = DAY + timedelta(days=1)
        self.assertFalse(self.open_at("threads", at(0, 5, nxt)))  # before the first slot nothing goes
        self.assertTrue(self.open_at("threads", at(9, 0, nxt)))  # yesterday's failure does not touch the new day's slot
        self.failed("threads", at(23, 50))
        self.assertFalse(self.open_at("threads", at(23, 58)))  # two failures in the last slot close it until the next day

    def test_a_failure_from_before_the_slot_began_is_not_this_slot_s(self):
        self.failed("telegram", at(20, 55))
        self.failed("telegram", at(20, 58))
        self.assertTrue(self.open_at("telegram", at(21, 1)))

    def test_daily_max_still_counts_failures_on_a_platform_without_slots(self):
        """Without slots the rolling cap is the only pacing: a platform that keeps failing is not hammered."""
        with mock.patch.dict(desk.CONFIG, {"platform_slots_utc": {}, "platform_daily_max": {"bluesky": 2}}):
            self.failed("bluesky", at(8, 0))
            self.failed("bluesky", at(9, 0))
            with mock.patch.object(desk, "now", return_value=at(10, 0)):
                self.assertEqual(desk.platform_room("bluesky"), 0)

    def test_a_refusal_with_no_marker_was_already_free_and_is_not_counted_as_a_failure(self):
        self.put({"telegram": {"error": "HTTP 400", "refused": at(21, 1).isoformat(), "refusals": 1}})
        self.put({"telegram": {"error": "HTTP 400", "refused": at(21, 5).isoformat(), "refusals": 1}})
        self.assertTrue(self.open_at("telegram", at(21, 20)))


class FacebookHours(Base):
    def owed_at(self, hour, sent_hours):
        for h in sent_hours:
            self.put({"facebook": {"id": "f", "at": at(h, 10).isoformat()}})
        with mock.patch.object(desk, "now", return_value=at(hour, 30)):
            return desk.facebook_owed(), desk.facebook_needs_web(), desk.facebook_min_score_now()

    def test_the_config_spreads_the_two_posts(self):
        self.assertEqual(REAL["facebook_floor_hours"], [12, 17])
        self.assertTrue(all(h >= 11 for h in REAL["facebook_floor_hours"]))  # 11:00 UTC is 06:00 in New York
        self.assertNotIn("facebook_floor_hour", REAL)
        self.assertEqual(REAL["facebook_daily_min"], 2)

    def test_one_is_owed_from_ten_and_the_second_only_from_fifteen(self):
        with mock.patch.dict(desk.CONFIG, {"facebook_floor_hours": [10, 15], "facebook_daily_min": 2, "facebook_min_score": 12,
                                           "facebook_floor_score": 7.0}):
            self.assertEqual(self.owed_at(9, []), (False, False, 12))
            self.assertEqual(self.owed_at(10, []), (True, True, 7.0))
            # the 1 Dec pattern: sent at 11:10 and 12:10 earlier than the plan wanted; now the second one waits
            self.put({"facebook": {"id": "f1", "at": at(11, 10).isoformat()}})
            self.assertEqual(self.owed_at(12, []), (False, False, 12))  # one sent, second not due until 15
            self.assertEqual(self.owed_at(15, []), (True, True, 7.0))
            self.put({"facebook": {"id": "f2", "at": at(15, 10).isoformat()}})
            self.assertEqual(self.owed_at(16, []), (False, False, 12))

    def test_a_missed_first_post_is_made_up_so_two_are_owed_by_fifteen(self):
        with mock.patch.dict(desk.CONFIG, {"facebook_floor_hours": [10, 15], "facebook_daily_min": 2}):
            self.assertTrue(self.owed_at(15, [])[0])
            self.put({"facebook": {"id": "f1", "at": at(15, 10).isoformat()}})
            self.assertTrue(self.owed_at(15, [])[0])  # one of two due: still owed
            self.put({"facebook": {"id": "f2", "at": at(15, 20).isoformat()}})
            self.assertFalse(self.owed_at(15, [])[0])

    def test_daily_min_caps_a_longer_hour_list(self):
        with mock.patch.dict(desk.CONFIG, {"facebook_floor_hours": [10, 15, 18], "facebook_daily_min": 2}):
            self.put({"facebook": {"id": "f1", "at": at(11, 10).isoformat()}})
            self.put({"facebook": {"id": "f2", "at": at(15, 10).isoformat()}})
            self.assertFalse(self.owed_at(19, [])[0])

    def test_the_old_single_hour_key_still_works_when_the_new_one_is_absent(self):
        cfg = {k: v for k, v in desk.CONFIG.items() if k != "facebook_floor_hours"}
        cfg.update(facebook_floor_hour=10, facebook_daily_min=2)
        with mock.patch.object(desk, "CONFIG", cfg):
            self.assertEqual(desk.facebook_floor_hours(), [10, 10])
            self.assertEqual(self.owed_at(9, []), (False, False, cfg["facebook_min_score"]))
            self.assertTrue(self.owed_at(10, [])[0])
            self.put({"facebook": {"id": "f1", "at": at(10, 10).isoformat()}})
            self.assertTrue(self.owed_at(11, [])[0])  # both were due from 10: the old behaviour
            self.put({"facebook": {"id": "f2", "at": at(11, 20).isoformat()}})
            self.assertFalse(self.owed_at(12, [])[0])

    def test_no_minimum_means_never_owed(self):
        with mock.patch.dict(desk.CONFIG, {"facebook_floor_hours": [10, 15], "facebook_daily_min": 0}):
            self.assertFalse(self.owed_at(20, [])[0])

    def test_liveness_alarms_per_floor_hour(self):
        rows = [{"platforms": {"facebook": {"id": "x", "at": at(11, 0).isoformat()}}}]
        with mock.patch.dict(desk.CONFIG, {"facebook_floor_hours": [10, 15], "facebook_daily_min": 2}), \
                mock.patch.object(liveness, "_cooling", return_value=None), \
                mock.patch.object(liveness, "last_sends", return_value={"facebook": at(11, 0)}):
            self.assertEqual(liveness.facebook_plan(rows, at(13)), [])  # the first is due by 14:00 and is in
            self.assertEqual(liveness.facebook_plan(rows, at(18, 59)), [])  # the second is due by 19:00
            got = liveness.facebook_plan(rows, at(19))
            self.assertIn("1 of its 2", got[0][1])
            self.assertIn("19:00", got[0][1])
            self.assertEqual(liveness.facebook_plan([], at(14)), [("silent-facebook", "Facebook has sent 0 of its 1 posts today (due by 14:00 UTC).")])


class NothingSentOnALiveClock(Base):
    def test_the_report_prints_when_the_clock_moves_between_calls(self):
        """It compared _lead_slot() (never earlier than the call) with a `t` taken before it: always "between spacing" on
        a live clock, so no publish log ever carried the line. Tests and a local replay froze the clock."""
        base = at(21, 40)
        self.write_post("w1", headlines=["Copper edges higher"], urls=["u1"], topic="Culture", status="web", tier="web",
                        score=9, published=(base - timedelta(hours=1)).isoformat(timespec="seconds"))
        ticks = iter(base + timedelta(milliseconds=i) for i in range(10_000))
        with mock.patch.object(desk, "now", side_effect=lambda: next(ticks)), mock.patch.dict(desk.CONFIG, {"platforms": {"telegram": True}, "platform_topic_fallback": {}}), \
                redirect_stdout(io.StringIO()) as out:
            got = desk.nothing_sent_report(["telegram"], before={"telegram": None})
        self.assertIn("telegram: slot open, nothing sent", out.getvalue())
        self.assertEqual(got["telegram"], {"outside its lane": 1})

    def test_a_platform_inside_its_spacing_still_says_nothing_on_a_live_clock(self):
        base = at(21, 40)
        self.put({"telegram": {"id": "1", "at": (base - timedelta(minutes=5)).isoformat()}})
        ticks = iter(base + timedelta(milliseconds=i) for i in range(10_000))
        with mock.patch.object(desk, "now", side_effect=lambda: next(ticks)), mock.patch.dict(desk.CONFIG, {"platforms": {"telegram": True}}), \
                redirect_stdout(io.StringIO()) as out:
            desk.nothing_sent_report(["telegram"], before={"telegram": base - timedelta(minutes=5)})
        self.assertEqual(out.getvalue(), "")


class WriterRejectionLog(Base):
    def test_each_rejection_is_logged_with_its_reasons_and_class(self):
        from aidaily.__main__ import rejection_lines
        got = rejection_lines([("Chip maker cuts jobs", ["report too thin (0 sentences)"]),
                               ("Bank raises rates", ["something no check names", "second reason"])])
        self.assertEqual(got[0], "copy rejected [thin]: Chip maker cuts jobs: report too thin (0 sentences)")
        self.assertEqual(got[1], "copy rejected [other]: Bank raises rates: something no check names | second reason")
        self.assertEqual(rejection_lines([]), [])
class MirrorDelayLabel(unittest.TestCase):
    def test_a_post_inside_its_mirror_delay_is_not_called_unpicked(self):
        """12 Dec 2026: three platforms reported 'eligible, not picked' while each waited its delay after Instagram."""
        from datetime import datetime, timezone
        from unittest import mock
        from aidaily import desk
        t = datetime(2026, 12, 12, 22, 51, tzinfo=timezone.utc)
        post = {"id": "2026-12-12-2233-1", "status": "published", "published": "2026-12-12T22:41:38+00:00", "score": 12.4,
                "headlines": ["Trump signs stopgap bill"], "topic": "Politics", "platforms": {}}
        with mock.patch.object(desk, "now", return_value=t), mock.patch.object(desk, "posts", return_value=[(post, None)]), \
             mock.patch.object(desk, "social_allowed", return_value=True), mock.patch.object(desk, "_last_sent", return_value=None), \
             mock.patch.object(desk, "platform_cooldown", return_value=None), mock.patch.object(desk, "platform_room", return_value=1), \
             mock.patch.object(desk, "platform_skip", return_value=""), mock.patch.dict(desk.CONFIG["platforms"], {"bluesky": True}):
            got = desk.nothing_sent_report(["bluesky"], {"bluesky": None})
        self.assertEqual(got["bluesky"], {"waiting its delay after Instagram": 1})


