"""No publish-path step fails silently (WP7b, 2 Dec 2026): desk.step() records a swallowed failure and the health
check names it; a later clean run closes it. Fixtures use the real step names of publish()."""
import json
import re
import unittest
from datetime import timedelta
from pathlib import Path
from unittest import mock

from aidaily import desk, liveness, status
from test_liveness import Base, T, ago


class Boom(Exception):
    pass


def raising(*a, **k):
    raise Boom("slot fill: 0825-1 not readable")


class Step(Base):
    def rec(self):
        return json.loads((desk.STATE / desk.STEP_FAILURES).read_text())["steps"]

    def test_a_raising_step_leaves_a_record_and_an_alarm_and_the_run_goes_on(self):
        with mock.patch("builtins.print"):
            out = desk.step("slot fill", raising)
        self.assertIsNone(out)
        r = self.rec()["slot fill"]
        self.assertEqual((r["error_class"], r["count"]), ("Boom", 1))
        self.assertIn("Boom", r["trace"])
        self.assertIn("0825-1", r["message"])
        got = liveness.step_failures(T)
        self.assertEqual([k for k, _ in got], ["step-slot-fill"])
        self.assertIn("'slot fill'", got[0][1])

    def test_the_alarm_reaches_status_problems(self):
        with mock.patch("builtins.print"):
            desk.step("recovery", raising)
        self.assertIn("step-recovery", [k for k, _ in liveness.problems(T, [])])

    def test_a_clean_run_closes_the_alarm_but_keeps_the_history(self):
        with mock.patch("builtins.print"):
            desk.step("restyle", raising)
        later = T + timedelta(minutes=35)
        with mock.patch.object(desk, "now", lambda: later):
            self.assertEqual(desk.step("restyle", lambda: 7), 7)
        self.assertEqual(liveness.step_failures(later), [])
        self.assertIn("ok_at", self.rec()["restyle"])

    def test_a_streak_counts_and_a_cleared_streak_starts_over(self):
        with mock.patch("builtins.print"):
            for _ in range(3):
                desk.step("web posts", raising)
            self.assertEqual(self.rec()["web posts"]["count"], 3)
            with mock.patch.object(desk, "now", lambda: T + timedelta(minutes=5)):
                desk.step("web posts", lambda: None)
            with mock.patch.object(desk, "now", lambda: T + timedelta(minutes=10)):
                desk.step("web posts", raising)
        self.assertEqual(self.rec()["web posts"]["count"], 1)

    def test_an_old_failure_lapses_and_a_clean_step_writes_nothing(self):
        with mock.patch("builtins.print"):
            desk.step("telegram quiz", raising)
        self.assertEqual(liveness.step_failures(T + timedelta(hours=desk.STEP_ALARM_HOURS + 1)), [])
        (desk.STATE / desk.STEP_FAILURES).unlink()
        desk.step("evening digest", lambda: None)
        self.assertFalse((desk.STATE / desk.STEP_FAILURES).exists())

    def test_the_record_is_bounded_and_scrubbed(self):
        class Big(Exception):
            pass
        with mock.patch("builtins.print"):
            for i in range(desk.STEP_KEEP + 15):
                with mock.patch.object(desk, "now", lambda i=i: T + timedelta(minutes=i)):
                    desk.step(f"s{i:03d}", lambda: (_ for _ in ()).throw(Big("x" * 5000 + " ghp_" + "a" * 36)))
        rows = self.rec()
        self.assertEqual(len(rows), desk.STEP_KEEP)
        self.assertIn("s054", rows)
        self.assertNotIn("s000", rows)
        text = (desk.STATE / desk.STEP_FAILURES).read_text()
        self.assertNotIn("ghp_" + "a" * 36, text)
        self.assertLess(max(len(r["message"]) for r in rows.values()), 301)
        self.assertLess(max(len(r["trace"]) for r in rows.values()), 801)

    def test_a_broken_or_old_record_file_never_stops_a_step_or_the_health_check(self):
        (desk.STATE).mkdir(parents=True, exist_ok=True)
        (desk.STATE / desk.STEP_FAILURES).write_text("{not json")
        self.assertEqual(liveness.step_failures(T), [])
        with mock.patch("builtins.print"):
            self.assertIsNone(desk.step("mirror posts", raising))  # unreadable file is replaced, not fatal
        self.assertEqual(self.rec()["mirror posts"]["count"], 1)
        (desk.STATE / desk.STEP_FAILURES).write_text(json.dumps(["old", "shape"]))
        self.assertEqual(liveness.step_failures(T), [])

    def test_a_record_that_cannot_be_written_still_lets_the_run_continue(self):
        with mock.patch.object(desk, "_save", side_effect=OSError("disk full")), mock.patch("builtins.print"):
            self.assertIsNone(desk.step("daily metrics", raising))

    def test_exit_signals_pass_through(self):
        def stop():
            raise KeyboardInterrupt
        with self.assertRaises(KeyboardInterrupt):
            desk.step("x", stop)


class PublishPath(Base):
    def test_every_publish_side_step_failing_is_recorded_and_publish_still_returns(self):
        names = ["reaudit_held", "fill_feed_slot", "mirror_social", "bluesky_bot_label", "telegram_invites", "daily_metrics",
                 "fb_stories", "web_social", "nothing_sent_report", "retry_unchecked", "evening_digest", "telegram_quiz_reveal",
                 "telegram_quiz", "lead_social"]
        with mock.patch.object(desk, "_publish", return_value=0), mock.patch.object(desk, "lead_active", return_value=True), \
                mock.patch.object(desk, "paused", return_value=False), mock.patch("builtins.print"), \
                mock.patch.dict("os.environ", {"DESK_PUBLISH": "0"}):
            ps = [mock.patch.object(desk, n, raising) for n in names]
            for p in ps:
                p.start()
                self.addCleanup(p.stop)
            self.assertEqual(desk.publish(None, False), 0)
        got = {k for k, _ in liveness.step_failures(T)}
        self.assertEqual(len(got), len(names))
        self.assertIn("step-slot-fill", got)
        self.assertIn("step-re-audit", got)

    def test_no_print_only_crash_handler_is_left_in_the_publish_path(self):
        src = (Path(desk.__file__)).read_text()
        self.assertEqual(len(re.findall(r"crashed: ", src)), 0)


if __name__ == "__main__":
    unittest.main()
