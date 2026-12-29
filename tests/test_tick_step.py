"""The tick's rules (scripts/tick_step.py), the loop that fetches them (tick.yml) and the desk-group job lengths.

Real cases behind these tests (2 Dec 2026 audit, area pipeline):
 - weekly.yml ran 8 times on Monday 30 Nov 2026 (06:00, 10:40, 12:35, 14:50, 15:40, 16:45, 18:20 from cron, 20:45): the
   "ran today" count looked at the repository's last 100 runs, which span 1.8 to 4.7 hours.
 - feeds, benchmark, sourcewatch and corrections had only a cron, which GitHub did not fire (0, 0, 1 of 6, 2 of ~150 runs).
 - the tick's script was frozen for its 340 minutes, so rules added at 15:06 and 15:32 on 1 Dec reached the clock at 21:05.
 - the tools cache never saved ("../../../apt-archives/lock: Cannot open: Permission denied"), daily held the desk group 28 min.
"""
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import tick_step as T  # noqa: E402
FLOWS = ROOT / ".github" / "workflows"


def utc(s):
    return datetime.strptime(s, "%Y-%m-%d %H:%M").replace(tzinfo=timezone.utc)


def run(created, status="completed", conclusion="success"):
    return {"createdAt": created, "status": status, "conclusion": conclusion if status == "completed" else ""}


class Fake:
    """gh, as the tick calls it: the repository's recent runs, each workflow's own runs, and what was started."""

    def __init__(self, by_wf=None, waiting=(), fail_list=(), fail_start=(), fail_all=False):
        self.by_wf = {k: list(v) for k, v in (by_wf or {}).items()}
        self.waiting, self.fail_list, self.fail_start, self.fail_all = list(waiting), set(fail_list), set(fail_start), fail_all
        self.started = []
        self.calls = 0
        self.now = utc("2026-12-02 11:05")
        self.cancelled, self.forced, self.cancel_error = [], [], ""

    def __call__(self, *a):
        self.calls += 1
        if a[:2] == ("run", "list"):
            if "--workflow" in a:
                name = a[a.index("--workflow") + 1][:-4]
                if name in self.fail_list:
                    raise T.GhError("boom")
                return json.dumps(self.by_wf.get(name, []))
            if self.fail_all:
                raise T.GhError("rate limited")
            # a hundred ordinary runs, plus whatever waits: the real list is mostly publish, engage and ci
            rows = [{"workflowName": "ci", "status": "completed"} for _ in range(100)]
            # a waiting entry is (workflow, minutes old) or just a workflow name (five minutes old)
            ws = [w if isinstance(w, tuple) else (w, 5) for w in self.waiting]
            return json.dumps([{"databaseId": 1000 + i, "workflowName": w, "status": "queued",
                                "createdAt": (self.now - timedelta(minutes=age)).strftime("%Y-%m-%dT%H:%M:%SZ")}
                               for i, (w, age) in enumerate(ws)] + rows)
        if a[:2] == ("run", "cancel"):
            self.cancelled.append(a[2])
            if self.cancel_error:
                raise T.GhError(self.cancel_error)
            return ""
        if a[0] == "api":
            self.forced.append(a[-1])
            return ""
        if a[:2] == ("workflow", "run"):
            name = a[2][:-4]
            if name in self.fail_start:
                raise T.GhError("422")
            fields = [a[i + 1] for i, x in enumerate(a) if x == "-f"]
            self.started.append((name, *fields))
            return ""
        raise AssertionError(a)


def at(when, fake, **kw):
    """One pass at `when`; returns (exit code, [started names], log lines)."""
    lines = []
    fake.started = []
    fake.now = utc(when)
    code = T.Tick(utc(when), call=fake, say=lines.append).step()
    return code, [s[0] for s in fake.started], lines


def desk_started(started):
    return [s for s in started if s in T.DESK]


class Weekly(unittest.TestCase):
    def test_a_weekly_run_from_this_morning_is_never_lost_in_a_window_of_100_runs(self):
        """The 30 Nov incident: weekly ran at 06:00; at 10:40 the repository's last 100 runs no longer held it."""
        fake = Fake({"weekly": [run("2026-11-30T06:00:41Z")], "daily": [run("2026-11-30T10:20:00Z")]})
        code, started, _ = at("2026-11-30 10:40", fake)
        self.assertNotIn("weekly", started)
        self.assertEqual(code, 0)

    def test_weekly_starts_on_monday_after_six_when_none_ran_today(self):
        fake = Fake({"weekly": [run("2026-11-23T06:01:00Z")]})   # last Monday's run is not today's
        self.assertEqual(at("2026-11-30 06:00", fake)[1][0], "weekly")
        self.assertNotEqual(at("2026-11-30 05:55", Fake())[1][:1], ["weekly"])
        self.assertNotIn("weekly", at("2026-12-01 09:00", Fake())[1])   # Tuesday

    def test_the_cron_run_of_18_20_counts_as_todays_run(self):
        fake = Fake({"weekly": [run("2026-11-30T18:20:12Z")]})
        self.assertNotIn("weekly", at("2026-11-30 18:25", fake)[1])

    def test_a_run_that_is_still_in_progress_or_failed_counts(self):
        for r in (run("2026-11-30T06:00:00Z", "in_progress"), run("2026-11-30T06:00:00Z", conclusion="failure")):
            self.assertNotIn("weekly", at("2026-11-30 06:30", Fake({"weekly": [r]}))[1])

    def test_a_cancelled_run_does_not_count_but_three_do(self):
        gone = run("2026-11-30T06:00:00Z", conclusion="cancelled")
        self.assertEqual(at("2026-11-30 06:30", Fake({"weekly": [gone]}))[1][0], "weekly")
        self.assertNotIn("weekly", at("2026-11-30 06:30", Fake({"weekly": [gone, gone, gone]}))[1])

    def test_unreadable_runs_of_the_workflow_start_nothing_for_it(self):
        fake = Fake(fail_list={"weekly"})
        code, started, lines = at("2026-11-30 06:30", fake)
        self.assertNotIn("weekly", started)
        self.assertTrue(any("weekly.yml: could not read its runs" in l for l in lines))


class FourJobsThatHadOnlyACron(unittest.TestCase):
    def test_each_starts_once_after_its_old_cron_time_and_not_before(self):
        cases = [("benchmark", "2026-11-30", "07:29", "07:30"), ("feeds", "2026-12-02", "08:39", "08:40"),
                 ("sourcewatch", "2026-12-02", "02:16", "02:17")]
        for name, day, before, after in cases:
            # the weekly job already ran today, and daily is not due: nothing else can be the pick
            quiet = {"weekly": [run(day + "T06:00:00Z")], "daily": [run(day + f"T{after}:00Z")], "corrections": [run(day + f"T{after}:00Z")]}
            for other in ("feeds", "sourcewatch", "benchmark"):
                quiet.setdefault(other, [run(day + "T00:00:01Z")])
            quiet.pop(name)
            self.assertNotIn(name, at(f"{day} {before}", Fake(quiet))[1], name)
            self.assertEqual(at(f"{day} {after}", Fake(quiet))[1][0], name, name)
            quiet[name] = [run(day + f"T{after}:30Z")]
            self.assertNotIn(name, at(f"{day} {after}", Fake(quiet))[1], name)

    def test_benchmark_is_a_monday_job(self):
        quiet = {"weekly": [run("2026-12-01T06:00:00Z")], "daily": [run("2026-12-01T09:00:00Z")], "corrections": [run("2026-12-01T09:00:00Z")],
                 "feeds": [run("2026-12-01T08:41:00Z")], "sourcewatch": [run("2026-12-01T02:18:00Z")]}
        self.assertNotIn("benchmark", at("2026-12-01 09:10", Fake(quiet))[1])   # Tuesday

    def test_yesterdays_run_does_not_count_and_a_missed_window_is_made_up(self):
        """A tick that started at 13:00 still runs feeds (cron would have fired at 08:40 and did not)."""
        fake = Fake({"feeds": [run("2026-12-01T08:40:05Z")], "daily": [run("2026-12-02T12:50:00Z")], "corrections": [run("2026-12-02T12:30:00Z")],
                     "sourcewatch": [run("2026-12-02T02:20:00Z")]})
        self.assertEqual(desk_started(at("2026-12-02 13:00", fake)[1]), ["feeds"])

    def test_corrections_retry_hourly(self):
        base = {"daily": [run("2026-12-02T10:50:00Z")], "feeds": [run("2026-12-02T08:41:00Z")], "sourcewatch": [run("2026-12-02T02:20:00Z")]}
        fake = Fake({**base, "corrections": [run("2026-12-02T09:44:00Z")]})   # 56 minutes ago
        self.assertEqual(desk_started(at("2026-12-02 10:40", fake)[1]), ["corrections"])
        fake = Fake({**base, "corrections": [run("2026-12-02T09:50:00Z")]})   # 50 minutes ago
        self.assertNotIn("corrections", at("2026-12-02 10:40", fake)[1])
        # a correction that came in by push (event=push) also counts as the hour's run
        fake = Fake({**base, "corrections": [run("2026-12-02T10:30:00Z")]})
        self.assertNotIn("corrections", at("2026-12-02 10:40", fake)[1])


class OneDeskRunAtATime(unittest.TestCase):
    def test_nothing_is_picked_while_any_desk_workflow_waits(self):
        for waiting in DESK_WAITERS:
            fake = Fake({"weekly": []}, waiting=[waiting])
            code, started, lines = at("2026-11-30 06:30", fake)
            self.assertEqual(desk_started(started), [], waiting)
            self.assertEqual(code, 10, waiting)
            self.assertTrue(any("already queued" in l for l in lines))

    def test_a_pending_manual_withdraw_or_delete_is_not_replaced_by_the_tick(self):
        """The old check named only publish, engage, daily and weekly: a waiting delete was replaced by the next publish."""
        for waiting in ("delete", "withdraw", "crosspost", "story-now", "feeds", "sourcewatch", "benchmark", "corrections"):
            self.assertEqual(desk_started(at("2026-12-02 11:05", Fake(waiting=[waiting]))[1]), [], waiting)

    def test_a_ghost_queued_run_does_not_stop_the_clock(self):
        """7 Dec 2026: a startup_failure left publish, site and fixer queued for 22 h and the desk started nothing for 10 h."""
        fake = Fake(waiting=[("publish", 600), ("site", 600), ("fixer", 600)])
        code, started, lines = at("2026-12-02 11:05", fake)
        self.assertEqual(code, 0)
        self.assertEqual(len(desk_started(started)), 1)
        self.assertEqual(sorted(fake.cancelled), ["1000", "1001", "1002"])
        self.assertTrue(any("ghost run" in l for l in lines))

    def test_a_run_waiting_26_minutes_is_ignored_but_not_yet_cancelled(self):
        fake = Fake(waiting=[("publish", 26)])
        code, started, _ = at("2026-12-02 11:05", fake)
        self.assertEqual(len(desk_started(started)), 1)
        self.assertEqual(fake.cancelled, [])

    def test_a_young_queued_run_still_blocks(self):
        fake = Fake(waiting=[("publish", 24)])
        code, started, _ = at("2026-12-02 11:05", fake)
        self.assertEqual((code, desk_started(started), fake.cancelled), (10, [], []))

    def test_a_run_with_no_date_still_blocks(self):
        fake = Fake(waiting=["publish"])
        orig = fake.__call__
        def nodate(*a):
            out = orig(*a)
            return out.replace('"createdAt"', '"x"') if a[:2] == ("run", "list") and "--workflow" not in a else out
        code, started, _ = at("2026-12-02 11:05", nodate)
        self.assertEqual((code, desk_started(started)), (10, []))

    def test_cancelling_a_completed_ghost_is_not_an_error(self):
        fake = Fake(waiting=[("publish", 600)])
        fake.cancel_error = "Cannot cancel a workflow run that is completed"
        code, started, lines = at("2026-12-02 11:05", fake)
        self.assertEqual(code, 0)
        self.assertEqual(fake.forced, [])
        self.assertTrue(any("already completed" in l for l in lines))
        self.assertEqual(len(desk_started(started)), 1)

    def test_a_ghost_that_refuses_cancel_is_force_cancelled(self):
        fake = Fake(waiting=[("publish", 600)])
        fake.cancel_error = "HTTP 409"
        code, started, _ = at("2026-12-02 11:05", fake)
        self.assertEqual(code, 0)
        self.assertEqual(len(fake.forced), 1)
        self.assertIn("force-cancel", fake.forced[0])

    def test_a_waiting_run_of_another_group_does_not_block(self):
        fake = Fake({k: [run("2026-12-02T10:55:00Z")] for k in ("daily", "corrections", "feeds", "sourcewatch")}, waiting=["newsletter", "site", "ci"])
        self.assertEqual(desk_started(at("2026-12-02 11:05", fake)[1]), ["engage" if utc("2026-12-02 11:05").timestamp() // 300 % 2 else "publish"])

    def test_the_order_is_weekly_benchmark_feeds_sourcewatch_corrections_daily_then_publish_or_engage(self):
        order, fake = [], Fake()
        for _ in range(8):
            _, started, _ = at("2026-11-30 12:00", fake)
            name = desk_started(started)[0]
            order.append(name)
            fake.by_wf.setdefault(name, []).append(run("2026-11-30T12:00:00Z"))
        self.assertEqual(order[:6], ["weekly", "benchmark", "feeds", "sourcewatch", "corrections", "daily"])
        self.assertIn(order[6], ("publish", "engage"))

    def test_publish_and_engage_alternate_every_five_minutes(self):
        quiet = {k: [run("2026-12-02T10:55:00Z")] for k in ("daily", "corrections", "feeds", "sourcewatch")}
        got = [at(f"2026-12-02 11:{m:02d}", Fake(quiet))[1][0] for m in (0, 5, 10, 15)]
        self.assertEqual(got, ["publish", "engage", "publish", "engage"] if utc("2026-12-02 11:00").timestamp() // 300 % 2 == 0
                         else ["engage", "publish", "engage", "publish"])

    def test_an_unreadable_run_list_starts_no_desk_run_and_fails_the_pass(self):
        fake = Fake(fail_all=True)
        code, started, _ = at("2026-12-02 11:05", fake)
        self.assertEqual(code, 1)
        self.assertEqual(desk_started(started), [])

    def test_a_refused_dispatch_fails_the_pass(self):
        code, started, lines = at("2026-12-02 11:05", Fake({k: [run("2026-12-02T10:55:00Z")] for k in ("daily", "corrections", "feeds", "sourcewatch")},
                                                           fail_start={"publish", "engage"}))
        self.assertEqual(code, 1)
        self.assertTrue(any("not started" in l for l in lines))


DESK_WAITERS = T.DESK


class Newsletter(unittest.TestCase):
    def test_once_after_17_30_on_weekdays(self):
        self.assertNotIn("newsletter", at("2026-12-02 17:29", Fake())[1])
        self.assertIn("newsletter", at("2026-12-02 17:30", Fake())[1])
        self.assertNotIn("newsletter", at("2026-12-02 17:35", Fake({"newsletter": [run("2026-12-02T17:30:09Z")]}))[1])
        self.assertNotIn("newsletter", at("2026-12-05 17:35", Fake())[1])   # Saturday
        self.assertNotIn("newsletter", at("2026-12-02 15:00", Fake())[1])

    def test_a_second_read_back_run_between_18_30_and_20_00_only(self):
        sent = {"newsletter": [run("2026-12-02T17:30:09Z")]}
        self.assertIn("newsletter", at("2026-12-02 18:30", Fake(sent))[1])
        self.assertNotIn("newsletter", at("2026-12-02 20:05", Fake(sent))[1])
        both = {"newsletter": [run("2026-12-02T18:31:09Z"), run("2026-12-02T17:30:09Z")]}
        self.assertNotIn("newsletter", at("2026-12-02 19:00", Fake(both))[1])


class SideJobs(unittest.TestCase):
    def test_site_every_second_slot(self):
        got = [("site" in at(f"2026-12-02 11:{m:02d}", Fake())[1]) for m in range(0, 20, 5)]
        self.assertEqual(sum(got), 2)
        self.assertNotEqual(got[0], got[1])

    def test_webcheck_only_in_the_first_slot_after_03_00(self):
        self.assertIn("webcheck", at("2026-12-02 03:00", Fake())[1])
        self.assertIn("webcheck", at("2026-12-02 03:04", Fake())[1])
        for t in ("02:55", "03:05", "03:30", "04:00"):
            self.assertNotIn("webcheck", at(f"2026-12-02 {t}", Fake())[1], t)

    def test_monday_jobs_one_slot_each_once(self):
        for name, minute in (("quality-eval", "07:00"), ("audit", "07:05")):
            self.assertIn(name, at(f"2026-11-30 {minute}", Fake())[1], name)
            self.assertNotIn(name, at(f"2026-11-30 {minute}", Fake({name: [run("2026-11-30T07:00:30Z")]}))[1], name)
            self.assertNotIn(name, at(f"2026-12-01 {minute}", Fake())[1], name)   # Tuesday
            self.assertNotIn(name, at(f"2026-11-30 06:{minute[-2:]}", Fake())[1], name)   # before 07:00

    def test_token_refresh_every_day_in_the_third_slot_after_07_00_once(self):
        for day in ("2026-11-30", "2026-12-01", "2026-12-06"):
            self.assertIn("token-refresh", at(f"{day} 07:10", Fake())[1], day)
            self.assertNotIn("token-refresh", at(f"{day} 07:10", Fake({"token-refresh": [run(f"{day}T07:00:30Z")]}))[1], day)
            self.assertNotIn("token-refresh", at(f"{day} 06:10", Fake())[1], day)
        self.assertIn("token-refresh", at("2026-12-01 13:10", Fake())[1])   # the retry of a day that did not run in the first slot

    def test_fixer_every_two_hours_from_seven(self):
        self.assertNotIn("fixer", at("2026-12-02 06:55", Fake())[1])
        self.assertIn("fixer", at("2026-12-02 07:00", Fake())[1])
        self.assertNotIn("fixer", at("2026-12-02 08:59", Fake({"fixer": [run("2026-12-02T07:05:00Z")]}))[1])
        self.assertIn("fixer", at("2026-12-02 09:10", Fake({"fixer": [run("2026-12-02T07:05:00Z")]}))[1])
        self.assertNotIn("fixer", at("2026-12-02 22:00", Fake())[1])

    def test_unreadable_runs_start_no_side_job_and_do_not_crash(self):
        fake = Fake(fail_list={"newsletter", "fixer", "quality-eval", "audit", "token-refresh"})
        for when in ("2026-11-30 17:30", "2026-11-30 07:00", "2026-11-30 07:05", "2026-11-30 07:10", "2026-11-30 09:00"):
            started = at(when, fake)[1]
            self.assertFalse({"newsletter", "fixer", "quality-eval", "audit", "token-refresh"} & set(started), when)


class AWholeMonday(unittest.TestCase):
    """The scorecard's 6f check on Monday 7 Dec 2026, replayed pass by pass: every once-a-period job exactly once."""

    def replay(self, start, days, conclusion="success", skip=()):
        fake = Fake()
        total, t = Counter(), utc(start)
        while t < utc(start) + timedelta(days=days):
            fake.started = []
            lines = []
            T.Tick(t, call=fake, say=lines.append).step()
            for name, *_ in fake.started:
                total[(t.date().isoformat(), name)] += 1
                fake.by_wf.setdefault(name, []).insert(0, run(T.stamp(t), conclusion=conclusion))
            t += timedelta(minutes=5)
        return total

    def test_one_run_each_of_the_once_a_period_jobs(self):
        total = self.replay("2026-12-07 00:00", 1)
        for name in ("weekly", "benchmark", "feeds", "sourcewatch", "quality-eval", "audit", "token-refresh"):
            self.assertEqual(total[("2026-12-07", name)], 1, name)
        self.assertEqual(total[("2026-12-07", "newsletter")], 2)   # the send, then the read-back from 18:30
        self.assertEqual(total[("2026-12-07", "webcheck")], 1)
        self.assertEqual(total[("2026-12-07", "fixer")], 8)   # 07, 09, ..., 21
        self.assertGreaterEqual(total[("2026-12-07", "corrections")], 22)
        self.assertLessEqual(total[("2026-12-07", "corrections")], 25)

    def test_the_next_days_have_no_weekly_or_benchmark_and_one_feeds_run(self):
        total = self.replay("2026-12-07 00:00", 3)
        for day in ("2026-12-08", "2026-12-09"):
            for name in ("weekly", "benchmark", "quality-eval", "audit"):
                self.assertEqual(total[(day, name)], 0, (day, name))
            self.assertEqual(total[(day, "token-refresh")], 1, day)   # every day, so a failed renewal is tried again tomorrow
            self.assertEqual(total[(day, "feeds")], 1, day)
            self.assertEqual(total[(day, "sourcewatch")], 1, day)

    def test_a_job_whose_every_run_is_cancelled_is_tried_three_times_a_day_not_every_five_minutes(self):
        total = self.replay("2026-12-07 00:00", 1, conclusion="cancelled")
        self.assertEqual(total[("2026-12-07", "weekly")], 3)
        self.assertEqual(total[("2026-12-07", "feeds")], 3)

    def test_the_desk_group_is_never_given_two_starts_in_one_pass(self):
        fake, t = Fake(), utc("2026-12-07 00:00")
        while t < utc("2026-12-08 00:00"):
            fake.started = []
            T.Tick(t, call=fake, say=lambda *_: None).step()
            self.assertLessEqual(len(desk_started([s[0] for s in fake.started])), 1, t)
            for name, *_ in fake.started:
                fake.by_wf.setdefault(name, []).insert(0, run(T.stamp(t)))
            t += timedelta(minutes=5)


class TheScriptItself(unittest.TestCase):
    def test_a_crash_ends_with_70_and_a_traceback(self):
        with mock.patch.object(T.Tick, "step", side_effect=RuntimeError("bad rule")), mock.patch("traceback.print_exc"):
            self.assertEqual(T.main(), 70)

    def test_the_unattended_fixer_cannot_edit_the_file_the_clock_fetches_from_main(self):
        """The tick runs main's copy with a token that may start workflows within five minutes; no model-written patch may reach it."""
        sys.path.insert(0, str(ROOT))
        from aidaily import fixer
        for path in ("scripts/tick_step.py", ".github/workflows/tick.yml", "scripts/ensure-tools.sh"):
            self.assertFalse(fixer.allowed_path(path), path)

    def test_it_uses_only_the_standard_library(self):
        src = (ROOT / "scripts" / "tick_step.py").read_text()
        mods = set(re.findall(r"^(?:import|from) ([a-z_]+)", src, re.M))
        self.assertLessEqual(mods, {"json", "subprocess", "sys", "traceback", "datetime"})


class FetchLoop(unittest.TestCase):
    """The Dispatch step of tick.yml, run for two seconds against a fake gh, with scripts/tick_step.py replaced by stubs."""

    @classmethod
    def block(cls):
        text = (FLOWS / "tick.yml").read_text()
        body = text.split("      - name: Dispatch\n        run: |\n", 1)[1].split("\n      - name: Next", 1)[0]
        body = "\n".join(l[10:] if l.startswith("          ") else l for l in body.split("\n"))
        return body.replace("335*60", "2")

    def setUp(self):
        td = tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        self.dir = Path(td.name)
        for d in ("bin", "tmp", "repo/scripts"):
            (self.dir / d).mkdir(parents=True)
        self.log = self.dir / "passes.log"
        script = lambda p, s: (p.write_text(s), p.chmod(p.stat().st_mode | stat.S_IEXEC))
        # the repository's fetch of the file from main: what FAKE_RAW holds, or a failure
        script(self.dir / "bin" / "gh", '#!/bin/sh\nif [ "$1" = api ]; then [ -f "$FAKE_RAW" ] && cat "$FAKE_RAW" && exit 0; exit 1; fi\nexit 0\n')
        # macOS has no timeout(1): the shim drops the limit and runs the command, so a stub can exit 124 as a hung pass would
        script(self.dir / "bin" / "timeout", '#!/bin/sh\nshift\nexec "$@"\n')
        script(self.dir / "bin" / "sleep", "#!/bin/sh\nexec /bin/sleep 1\n")
        if not shutil.which("sha256sum"):
            script(self.dir / "bin" / "sha256sum", '#!/bin/sh\nexec shasum -a 256\n')
        self.raw = self.dir / "raw.py"

    def stub(self, tag, rc=0):
        return f"import sys\nopen({str(self.log)!r}, 'a').write({tag!r} + '\\n')\nsys.exit({rc})\n"

    def go(self, baseline, fetched=None):
        (self.dir / "repo" / "scripts" / "tick_step.py").write_text(baseline)
        if fetched is not None:
            self.raw.write_text(fetched)
        env = {**os.environ, "PATH": f"{self.dir / 'bin'}:{os.environ['PATH']}", "RUNNER_TEMP": str(self.dir / "tmp"), "GH_REPO": "o/r",
               "GITHUB_ENV": str(self.dir / "env"), "FAKE_RAW": str(self.raw)}
        r = subprocess.run(["bash", "-e", "-c", self.block()], cwd=self.dir / "repo", env=env, capture_output=True, text=True, timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        passes = self.log.read_text().split() if self.log.exists() else []
        envfile = (self.dir / "env").read_text() if (self.dir / "env").exists() else ""
        return r.stdout, passes, envfile

    def test_a_change_on_main_is_used_by_the_next_pass_and_logged(self):
        out, passes, _ = self.go(self.stub("old"), self.stub("new"))
        self.assertEqual(passes[0], "new")
        self.assertIn("(fetched from main)", out)
        self.assertIn("(checkout)", out)

    def test_without_a_reachable_main_the_baseline_keeps_running(self):
        out, passes, _ = self.go(self.stub("old"))
        self.assertEqual(set(passes), {"old"})
        self.assertIn("could not fetch", out)

    def test_a_fetched_file_that_does_not_parse_or_is_empty_is_ignored(self):
        for bad in ("def broken(:\n", ""):
            self.log.unlink(missing_ok=True)
            out, passes, _ = self.go(self.stub("old"), bad)
            self.assertEqual(set(passes), {"old"}, repr(bad))

    def test_a_fetched_file_that_crashes_is_replaced_by_the_last_one_that_worked(self):
        out, passes, _ = self.go(self.stub("old"), self.stub("new", rc=70))
        self.assertEqual(passes[:2], ["new", "old"])
        self.assertIn("running the last version that worked", out)

    def test_a_fetched_file_that_hangs_is_replaced_by_the_last_one_that_worked(self):
        """Review of 2 Dec 2026: a version that parses but never returns would stall the clock for the rest of the 335 minutes."""
        out, passes, _ = self.go(self.stub("old"), self.stub("hang", rc=124))
        self.assertEqual(passes[:2], ["hang", "old"])
        self.assertIn("crashed or hung (code 124)", out)
        self.assertIn("timeout 240 python3", self.block())

    def test_failed_passes_are_counted_in_a_row_and_a_good_one_resets(self):
        out, passes, env = self.go(self.stub("bad", rc=1))
        self.assertRegex(env, r"worst=[12]\b")
        self.assertIn("pass failed with code 1", out)
        out, passes, env = self.go(self.stub("waiting", rc=10))
        self.assertIn("worst=0", env)
        self.assertNotIn("pass failed", out)


class ToolCache(unittest.TestCase):
    def test_the_archives_directory_can_be_tarred_by_the_runner_after_apt_ran_as_root(self):
        """Run ensure-tools.sh with nothing to install: only the step that hands the cached directory to the runner runs."""
        td = tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        d = Path(td.name)
        (d / "bin").mkdir()
        for name, body in (("sudo", '#!/bin/sh\nexec "$@"\n'), ("ffmpeg", "#!/bin/sh\n"), ("claude", "#!/bin/sh\n")):
            (d / "bin" / name).write_text(body)
            (d / "bin" / name).chmod(0o755)
        arch = d / "apt-archives"
        (arch / "partial").mkdir(parents=True)
        (arch / "lock").write_text("")
        (arch / "lock").chmod(0o000)   # what the root-owned lock looked like to the runner user
        (arch / "partial" / "half.deb").write_text("x")
        (arch / "ffmpeg_7.deb").write_text("deb")
        env = {**os.environ, "PATH": f"{d / 'bin'}:{os.environ['PATH']}", "APT_ARCHIVES": str(arch)}
        r = subprocess.run([str(ROOT / "scripts" / "ensure-tools.sh"), "ffmpeg", "claude"], env=env, capture_output=True, text=True, timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertFalse((arch / "lock").exists())
        self.assertFalse((arch / "partial" / "half.deb").exists())   # an unfinished download is not cached
        self.assertTrue((arch / "ffmpeg_7.deb").exists())
        tar = subprocess.run(["tar", "-cf", os.devnull, "-C", str(d), "apt-archives"], capture_output=True, text=True)
        self.assertEqual(tar.returncode, 0, tar.stderr)

    def test_every_apt_call_has_its_own_clock_and_the_total_is_bounded(self):
        src = (ROOT / "scripts" / "ensure-tools.sh").read_text()
        self.assertEqual(re.findall(r'timeout (\d+) "\$\{apt\[@\]\}"', src), ["90", "45", "90"])
        self.assertEqual(re.findall(r"timeout (\d+) npm ci", src), ["180"])  # npm ci from the lock file (codehealth, 2 Dec 2026)


class DeskGroupHold(unittest.TestCase):
    """6d: nothing in the shared `desk` group may hold it for long; a hang fails fast instead."""

    def jobs(self):
        out = {}
        for f in sorted(FLOWS.glob("*.yml")):
            text = f.read_text()
            if re.search(r"(?m)^  group: desk$", text):
                m = re.search(r"(?m)^    timeout-minutes: (\d+)", text)
                out[f.stem] = int(m.group(1))
        return out

    def every_job(self):
        """(workflow, job) -> its timeout-minutes (None when it has none), for EVERY job of every workflow in the desk group: a
        second job added after the first was read by nobody (the cutouts job of publish.yml, 7 Dec 2026, would have been)."""
        out = {}
        for f in sorted(FLOWS.glob("*.yml")):
            text = f.read_text()
            if not re.search(r"(?m)^  group: desk$", text):
                continue
            body = text.split("\njobs:\n", 1)[1]
            for block in re.split(r"(?m)^  (?=[A-Za-z0-9_-]+:\s*$)", body)[1:]:
                name = block.split(":", 1)[0]
                m = re.search(r"(?m)^    timeout-minutes: (\d+)", block)
                out[(f.stem, name)] = int(m.group(1)) if m else None
        return out

    def test_every_job_of_every_desk_group_workflow_has_its_own_timeout_of_at_most_15_minutes(self):
        jobs = self.every_job()
        self.assertGreaterEqual(len(jobs), 12)
        for key, t in jobs.items():
            self.assertIsNotNone(t, f"{key[0]}.yml job {key[1]} has no timeout-minutes")
            self.assertLessEqual(t, 15, key)

    def test_publish_waits_for_no_other_job(self):
        """Cut-outs come from the cutouts workflow; the publish workflow has one job and no `needs` (a macOS queue never holds a post)."""
        text = (FLOWS / "publish.yml").read_text()
        self.assertNotRegex(text, r"(?m)^\s+needs:")
        self.assertNotIn("macos", text)
        self.assertIn("macos-latest", (FLOWS / "cutouts.yml").read_text())
        self.assertNotRegex((FLOWS / "cutouts.yml").read_text(), r"(?m)^  group: desk$")

    def test_every_desk_group_job_has_a_timeout_of_at_most_15_minutes(self):
        jobs = self.jobs()
        self.assertEqual(set(jobs), {"benchmark", "corrections", "crosspost", "daily", "delete", "engage", "feeds", "publish",
                                     "short-crosspost", "sourcewatch", "story-now", "weekly", "withdraw"})
        for name, t in jobs.items():
            self.assertLessEqual(t, 15, name)

    def test_the_jobs_that_ran_for_over_ten_minutes_are_capped_at_ten_or_fifteen(self):
        jobs = self.jobs()
        self.assertEqual((jobs["daily"], jobs["sourcewatch"], jobs["weekly"], jobs["engage"], jobs["publish"]), (15, 10, 10, 10, 15))
        daily = (FLOWS / "daily.yml").read_text()
        self.assertRegex(daily, r"- name: Tools\n        timeout-minutes: 10\n")

    def test_commit_races_are_still_ruled_out_by_one_group_for_every_job_that_writes_queue_or_state(self):
        """daily, publish and engage all commit queue/ and state/ with `-X theirs` (scripts/commit.sh): where two overlap, the later push
        wins its conflicting hunks, which can turn a sent post back into a queued one. They stay in one group, one run at a time."""
        for name in ("daily", "publish", "engage", "weekly", "corrections", "feeds", "benchmark", "sourcewatch"):
            self.assertRegex((FLOWS / f"{name}.yml").read_text(), r"(?m)^  group: desk\n  cancel-in-progress: false$", name)


class SchedulesAreDispatched(unittest.TestCase):
    def test_every_workflow_with_a_cron_is_started_by_the_tick(self):
        src = (ROOT / "scripts" / "tick_step.py").read_text()
        started = set(re.findall(r'"([a-z][a-z-]+)"', src))
        for f in sorted(FLOWS.glob("*.yml")):
            if re.search(r"(?m)^  schedule:", f.read_text()) and f.stem not in ("tick", "watchdog", "liveverify"):
                self.assertIn(f.stem, started, f"{f.name} has a cron and no dispatch in scripts/tick_step.py")

    def test_the_watchdog_is_not_started_by_the_tick(self):
        """It watches the tick, so a trigger only the tick can pull would die with it: its own cron and the end of other workflows."""
        self.assertNotIn('"watchdog"', (ROOT / "scripts" / "tick_step.py").read_text())
        text = (FLOWS / "watchdog.yml").read_text()
        self.assertRegex(text, r"(?m)^  schedule:")
        self.assertRegex(text, r"(?m)^    workflows: \[site, tick-restart, webcheck, ci\]")

    def test_the_four_that_had_only_a_cron_have_none_now_except_the_harmless_hourly_retry(self):
        for name in ("weekly", "feeds", "benchmark", "sourcewatch"):
            self.assertNotRegex((FLOWS / f"{name}.yml").read_text(), r"(?m)^  schedule:", name)

    def test_the_tick_loop_keeps_no_rules_of_its_own(self):
        text = (FLOWS / "tick.yml").read_text()
        for name in ("weekly.yml", "feeds.yml", "gh workflow run publish", "newsletter.yml"):
            self.assertNotIn(name, text)
        self.assertIn("scripts/tick_step.py", text)
        self.assertRegex(text, r"(?m)^      contents: read")   # and nothing more than read besides actions: write
        self.assertNotRegex(text, r"(?m)^      (contents|issues|pull-requests): write")


class EveryWorkflowParses(unittest.TestCase):
    def test_each_file_loads_with_a_yaml_parser(self):
        """1 Dec 2026: an unquoted `run: scripts/commit.sh "desk: feeds"` was invalid YAML; feeds and benchmark failed at 0 s on 137 runs."""
        try:
            import yaml
        except ImportError:
            self.skipTest("PyYAML is not on this machine")
        for f in sorted(FLOWS.glob("*.yml")):
            doc = yaml.safe_load(f.read_text())
            self.assertIn("jobs", doc, f.name)
            self.assertTrue(doc.get("name"), f.name)


class LiveVerifyTicked(unittest.TestCase):
    def test_the_live_check_starts_twice_an_hour_from_the_tick(self):
        """12-13 Dec 2026: its own cron fired about twice a day."""
        hits = [m for m in range(0, 60, 5) if "liveverify" in at(f"2026-12-13 10:{m:02d}", Fake())[1]]
        self.assertEqual(len(hits), 2)


class UploadRecordedAtOnce(unittest.TestCase):
    """14 Dec 2026: a run cut by the job limit after the Short upload and before Commit sent the same Short twice."""

    def test_short_and_trial_reel_commit_right_after_sending(self):
        text = (FLOWS / "publish.yml").read_text()
        self.assertRegex(text, r"aidaily shorts run\n(?:\s+#.*\n)*\s+scripts/commit\.sh ")
        self.assertRegex(text, r"aidaily trial send\n(?:\s+#.*\n)*\s+scripts/commit\.sh ")


if __name__ == "__main__":
    unittest.main()
