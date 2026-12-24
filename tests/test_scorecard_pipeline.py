"""scripts/scorecard_checks/f_pipeline.py: the measuring functions for 6a, 6b, 6c, 6d and 6f, on the real cases of 1 to 2 Dec 2026."""
import importlib.util
import json
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from tests.busyslots import BUSY

ROOT = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("f_pipeline", ROOT / "scripts" / "scorecard_checks" / "f_pipeline.py")
F = importlib.util.module_from_spec(spec)
spec.loader.exec_module(F)

NOW = datetime(2026, 12, 2, 9, 0, tzinfo=timezone.utc)
# every Instagram feed post since 1 Dec 2026, as the post records hold them (id, kind, published)
REAL_FEED = [("2026-12-01-0959-2", None, "2026-12-01T10:11:14+00:00"), ("2026-12-01-0959-3", None, "2026-12-01T12:20:33+00:00"),
             ("2026-12-01-1216-1", None, "2026-12-01T14:01:29+00:00"), ("2026-12-01-data", "data", "2026-12-01T17:30:41+00:00"),
             ("2026-12-01-1359-1", None, "2026-12-01T21:00:39+00:00"), ("2026-12-01-2011-1", None, "2026-12-01T23:42:09+00:00"),
             ("2026-12-02-0318-1", None, "2026-12-02T07:51:30+00:00")]


def posts(rows):
    return [{"id": i, "kind": k, "published": p, "media_id": "1", "status": "published"} for i, k, p in rows]


def ctx(rows=(), live=False, root=ROOT, now=NOW):
    return SimpleNamespace(posts=posts(rows), root=root, live=live, now=now)


class Slots(unittest.TestCase):
    def test_the_real_first_of_december_fills_two_of_six_slots(self):
        """10:11 and 14:01 are on time; 12:20 (+20), the 17:30 data carousel, 21:00 (+60 on the 20:00 slot) and 07:00 are not."""
        td = tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        root = Path(td.name)
        (root / "desk.json").write_text(json.dumps(BUSY))  # the hours of that day
        with mock.patch.object(F, "DAYS", 1):
            met, ev = F.check_6c(ctx(REAL_FEED, root=root))
        self.assertFalse(met)
        self.assertIn("2 of 6 Instagram feed slots", ev)
        self.assertIn("12-02 07:00", ev)   # 07:51 is not within 15 minutes
        self.assertIn("12-01 20:00", ev)

    def test_seven_days_of_slots_each_filled_three_minutes_late_is_met(self):
        hours = json.loads((ROOT / "desk.json").read_text())["platform_slots_utc"]["instagram"]
        rows = []
        for d in range(9):
            day = (NOW - timedelta(days=d)).replace(hour=0, minute=0, second=0, microsecond=0)
            rows += [(f"p{d}-{h}", None, (day + timedelta(hours=h, minutes=3)).isoformat()) for h in hours]
        met, ev = F.check_6c(ctx(rows))
        self.assertTrue(met, ev)
        self.assertRegex(ev, r"^(\d+) of \1 Instagram feed slots")

    def test_a_slot_whose_grace_is_not_over_is_not_judged_and_stories_do_not_fill_a_slot(self):
        now = datetime(2026, 12, 2, 10, 5, tzinfo=timezone.utc)   # the 10:00 slot has 10 minutes left
        story = [("s", "story", "2026-12-02T10:02:00+00:00")]
        with mock.patch.object(F, "DAYS", 1):
            _, with_story = F.check_6c(ctx(story, now=now))
            _, none = F.check_6c(ctx([], now=now))
        self.assertEqual(with_story.split(" Instagram")[0], none.split(" Instagram")[0])
        self.assertNotIn("12-02 10:00", none)

    def test_a_missing_slot_list_or_no_posts_is_not_met(self):
        with tempfile.TemporaryDirectory() as td:
            self.assertFalse(F.check_6c(ctx(root=Path(td)))[0])
        self.assertFalse(F.check_6c(ctx([]))[0])


class Ci(unittest.TestCase):
    def runs(self, concl):
        return [{"conclusion": c, "status": "completed" if c else "in_progress", "headSha": "ab" * 20, "databaseId": 100 + i, "createdAt": "x"} for i, c in enumerate(concl)]

    def test_offline_is_not_measurable(self):
        met, ev = F.check_6a(ctx())
        self.assertFalse(met)
        self.assertIn("not measurable", ev)

    def test_ten_green_runs_with_a_cancelled_one_between_are_met(self):
        c = ["success"] * 4 + ["cancelled"] + ["success"] * 7
        with mock.patch.object(F, "_gh", return_value=self.runs(c)):
            self.assertTrue(F.check_6a(ctx(live=True))[0])

    def test_the_eight_red_runs_of_2_dec_are_not(self):
        c = ["failure"] * 8 + ["success"] * 4
        with mock.patch.object(F, "_gh", return_value=self.runs(c)):
            met, ev = F.check_6a(ctx(live=True))
        self.assertFalse(met)
        self.assertIn("8 of the last 10", ev)

    def test_fewer_than_ten_or_a_failing_gh_is_not_met(self):
        with mock.patch.object(F, "_gh", return_value=self.runs(["success"] * 5)):
            self.assertFalse(F.check_6a(ctx(live=True))[0])
        with mock.patch.object(F, "_gh", side_effect=RuntimeError("gh unavailable")):
            self.assertIn("not measurable", F.check_6a(ctx(live=True))[1])


class Dispatch(unittest.TestCase):
    def test_every_workflow_with_a_cron_is_dispatched_on_this_checkout(self):
        met, ev = F.check_6b(ctx())
        self.assertIn("7 dispatched by the tick", ev.replace("workflows with a cron, ", ""))
        self.assertNotIn("not dispatched", ev)
        self.assertFalse(met)   # offline: the 7-day run counts are still missing
        self.assertIn("needs live", ev)

    def test_a_scheduled_workflow_the_tick_does_not_start_is_named(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            (root / ".github" / "workflows").mkdir(parents=True)
            (root / "scripts").mkdir()
            (root / "scripts" / "tick_step.py").write_text((ROOT / "scripts" / "tick_step.py").read_text())
            (root / ".github" / "workflows" / "orphan.yml").write_text("name: orphan\non:\n  schedule:\n    - cron: '1 * * * *'\n")
            met, ev = F.check_6b(ctx(root=root))
        self.assertFalse(met)
        self.assertIn("not dispatched: orphan", ev)

    def test_live_counts_pass_only_when_the_jobs_ran(self):
        def gh(*a):
            name = a[a.index("--workflow") + 1][:-4]
            n = {"feeds": 7, "sourcewatch": 7, "corrections": 150, "weekly": 1}[name]
            return [{"createdAt": (datetime(2026, 12, 8, 12, 0, tzinfo=timezone.utc) - timedelta(hours=1 + 160 / n * i)).strftime("%Y-%m-%dT%H:%M:%SZ"), "conclusion": "success"} for i in range(n)]
        with mock.patch.object(F, "_gh", side_effect=gh):
            met, ev = F.check_6b(ctx(live=True, now=datetime(2026, 12, 8, 12, 0, tzinfo=timezone.utc)))
        self.assertTrue(met, ev)

        def sparse(*a):
            return [] if "feeds.yml" in a else gh(*a)
        with mock.patch.object(F, "_gh", side_effect=sparse):
            met, ev = F.check_6b(ctx(live=True, now=datetime(2026, 12, 8, 12, 0, tzinfo=timezone.utc)))
        self.assertFalse(met)
        self.assertIn("feeds", ev)


class DeskHold(unittest.TestCase):
    def test_this_checkout_passes_the_static_part_and_waits_for_live_numbers(self):
        met, ev = F.check_6d(ctx())
        self.assertFalse(met)
        self.assertIn("tools cache hand-over present", ev)
        self.assertNotIn("above 15", ev)
        self.assertIn("needs live", ev)

    def test_a_desk_job_with_a_long_timeout_or_no_cache_hand_over_fails(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            (root / ".github" / "workflows").mkdir(parents=True)
            (root / "scripts").mkdir()
            (root / "scripts" / "ensure-tools.sh").write_text("apt-get install ffmpeg\n")
            (root / ".github" / "workflows" / "daily.yml").write_text("concurrency:\n  group: desk\njobs:\n  daily:\n    timeout-minutes: 30\n")
            met, ev = F.check_6d(ctx(root=root))
        self.assertFalse(met)
        self.assertIn("above 15: daily", ev)
        self.assertIn("MISSING", ev)

    def test_live_the_28_minute_daily_and_a_missing_cache_are_named(self):
        def gh(*a):
            if a[0] == "api" and a[1].endswith("per_page=100"):
                return {"actions_caches": []}
            if a[0] == "api":
                return {"jobs": [{"started_at": "2026-12-01T19:45:20Z", "completed_at": "2026-12-01T20:13:30Z",
                                  "steps": [{"name": "Tools", "started_at": "2026-12-01T19:45:30Z", "completed_at": "2026-12-01T20:06:56Z"}]}]}
            return [{"databaseId": 46729848358, "conclusion": "success"}]
        with mock.patch.object(F, "_gh", side_effect=gh):
            met, ev = F.check_6d(ctx(live=True))
        self.assertFalse(met)
        self.assertIn("no tools-* cache exists yet", ev)
        self.assertIn("over 10 min", ev)
        self.assertIn("Tools steps over 60 s", ev)


class OncePerPeriod(unittest.TestCase):
    def test_the_replayed_monday_runs_every_once_a_period_job_once(self):
        met, ev = F.check_6f(ctx(now=datetime(2026, 12, 7, 12, 0, tzinfo=timezone.utc)))
        self.assertFalse(met)   # offline: the real Monday is still to be counted
        self.assertIn("every once-a-period job starts exactly once", ev)
        self.assertIn("(needs live)", ev)

    def test_live_the_real_monday_of_30_nov_with_eight_runs_fails(self):
        def gh(*a):
            if a[0] == "run":
                return [{"createdAt": f"2026-11-30T{h}:00:00Z"} for h in ("06", "10", "12", "14", "15", "16", "18", "20")]
            return [{"title": "Weekly health 2026-W49", "createdAt": "2026-11-30T06:05:00Z"}] * 8
        with mock.patch.object(F, "_gh", side_effect=gh):
            met, ev = F.check_6f(ctx(live=True, now=datetime(2026, 12, 2, 12, 0, tzinfo=timezone.utc)))
        self.assertFalse(met)
        self.assertIn("8 weekly run(s), 8 'Weekly health 2026-W49' issue(s)", ev)

    def test_live_one_run_and_one_issue_is_met(self):
        def gh(*a):
            if a[0] == "run":
                return [{"createdAt": "2026-12-07T06:00:03Z"}]
            return [{"title": "Weekly health 2026-W50", "createdAt": "2026-12-07T06:05:00Z"}]
        with mock.patch.object(F, "_gh", side_effect=gh):
            met, ev = F.check_6f(ctx(live=True, now=datetime(2026, 12, 8, 12, 0, tzinfo=timezone.utc)))
        self.assertTrue(met, ev)

    def test_a_tick_that_does_not_refetch_its_rules_fails(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            (root / ".github" / "workflows").mkdir(parents=True)
            (root / "scripts").mkdir()
            (root / "scripts" / "tick_step.py").write_text((ROOT / "scripts" / "tick_step.py").read_text())
            (root / ".github" / "workflows" / "tick.yml").write_text("name: tick\n")
            met, ev = F.check_6f(ctx(root=root))
        self.assertFalse(met)
        self.assertIn("does not fetch", ev)


class Interface(unittest.TestCase):
    def test_checks_are_keyed_by_criterion_and_return_a_bool_and_a_string(self):
        self.assertEqual(sorted(F.CHECKS), ["6a", "6b", "6c", "6d", "6f"])
        for fn in F.CHECKS.values():
            met, ev = fn(ctx())
            self.assertIsInstance(met, bool)
            self.assertIsInstance(ev, str)


if __name__ == "__main__":
    unittest.main()
