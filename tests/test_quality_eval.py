"""The pinned model and the golden set: an explicit model ID on every call and in every record, the frozen inputs, the
eval's report and baseline, and the alarm when the pass rate falls. The writer's model is never called here."""
import json
import re
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

from aidaily import copy, desk, quality

T = datetime(2026, 11, 30, 12, 0, tzinfo=timezone.utc)
ROOT = Path(__file__).resolve().parent.parent


class Run:
    """What subprocess.run returns for the CLI's --output-format json."""
    def __init__(self, result, served=("claude-sonnet-5-5",)):
        self.returncode, self.stderr = 0, ""
        self.stdout = json.dumps({"result": result, "modelUsage": {m: {} for m in served}})


class Pin(unittest.TestCase):
    def test_the_model_is_an_explicit_id_not_an_alias(self):
        self.assertRegex(copy.MODEL, r"^claude-[a-z]+-\d+(?:-\d+)*(?:-\d{8})?$")
        self.assertNotIn(copy.MODEL, ("sonnet", "opus", "haiku", "best", "default"))

    def test_the_cli_version_here_is_the_one_every_workflow_installs(self):
        seen = set()
        for f in (ROOT / ".github" / "workflows").glob("*.yml"):
            seen |= set(re.findall(r"@anthropic-ai/claude-code@([\w.\-]+)", f.read_text()))
        # the install is tools/claude-cli (npm ci, integrity from the lock); no workflow may install it any other way
        self.assertEqual(seen, set())
        pkg = json.loads((ROOT / "tools" / "claude-cli" / "package.json").read_text())
        self.assertEqual(pkg["dependencies"], {"@anthropic-ai/claude-code": copy.CLI_VERSION})
        lock = json.loads((ROOT / "tools" / "claude-cli" / "package-lock.json").read_text())["packages"]
        self.assertEqual(lock["node_modules/@anthropic-ai/claude-code"]["version"], copy.CLI_VERSION)

    def test_the_cli_is_started_in_one_place_and_always_with_a_model(self):
        calls = []
        for f in list((ROOT / "aidaily").glob("*.py")) + list((ROOT / "scripts").glob("*.py")):
            calls += [f.name for _ in re.finditer(r'\["claude"', f.read_text())]
        # copy.py for text; qa.py for the QA gate's picture judge (stream-json on stdin), which names the same pinned model
        self.assertEqual(calls, ["copy.py", "qa.py"])
        for name in ("copy.py", "qa.py"):
            self.assertIn('"--model", model', (ROOT / "aidaily" / name).read_text())

    def test_every_call_names_the_pinned_model_and_logs_what_served_it(self):
        seen = []
        with mock.patch("builtins.print") as pr:
            out = copy.ask_text("hi", lambda cmd, **kw: (seen.append(cmd), Run("ok"))[1])
        self.assertEqual(out, "ok")
        self.assertEqual(seen[0][seen[0].index("--model") + 1], copy.MODEL)
        line = pr.call_args[0][0]
        self.assertIn(f"model={copy.MODEL} served=claude-sonnet-5-5 cli={copy.CLI_VERSION}", line)
        self.assertNotIn("MISMATCH", line)

    def test_a_different_model_than_asked_for_is_flagged_in_the_log(self):
        with mock.patch("builtins.print") as pr:
            copy.ask_text("hi", lambda cmd, **kw: Run("ok", served=("claude-haiku-5",)))
        self.assertIn("MISMATCH", pr.call_args[0][0])

    def test_a_comparison_run_can_name_another_model(self):
        seen = []
        copy.ask_text("hi", lambda cmd, **kw: (seen.append(cmd), Run("ok", served=("claude-opus-5-5",)))[1], model="claude-opus-5-5")
        self.assertEqual(seen[0][seen[0].index("--model") + 1], "claude-opus-5-5")

    def test_the_rows_carry_the_model_that_wrote_them_into_the_story_and_no_further(self):
        rows = [{"id": 0, "headline": "UK net migration falls to its lowest since 1997", "dek": "", "linkedin_post": "x"}]
        got = copy.ask_claude("p", lambda cmd, **kw: Run(json.dumps(rows)))
        self.assertEqual(got[0]["_model"], "claude-sonnet-5-5")
        story = {"title": "UK net migration falls", "summary": "Net migration fell.", "source": "Guardian"}
        copy.apply([story], got)
        self.assertEqual(story["copy_model"], "claude-sonnet-5-5")

    def test_a_story_without_a_row_has_an_empty_model_not_a_missing_key(self):
        story = {"title": "UK net migration falls", "summary": "Net migration fell.", "source": "Guardian"}
        copy.apply([story], [])
        self.assertEqual(story["copy_model"], "")


class Golden(unittest.TestCase):
    def test_a_hundred_items_of_mixed_topics_as_short_extracts(self):
        rows = quality.load_golden()
        real = [r for r in rows if r[0].startswith("g")]  # k*.json are the known failures (test_regression_set)
        self.assertGreaterEqual(len(rows), 100)  # 97 frozen inputs and the known failures, which only grow
        self.assertEqual(len({gid for gid, _, _ in rows}), len(rows))
        self.assertGreaterEqual(len({topic for _, topic, _ in real}), 6)
        self.assertGreaterEqual(sum(1 for _, _, s in real if s.get("reports")), 30)  # other newsrooms' reports, as the daily run sends
        self.assertGreaterEqual(sum(1 for _, _, s in real if s.get("lane") == "sport"), 10)
        for gid, _, story in real:
            self.assertTrue(story["title"] and story["source"] and story["url"].startswith("https://"), gid)
        files = list((ROOT / "tests" / "fixtures" / "golden").glob("g*.json"))
        self.assertEqual({k for f in files for k in json.loads(f.read_text())["story"]} - {
            "title", "url", "summary", "source", "published", "category", "outlets", "links", "reports", "lane"}, set())

class Tmp(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        for p in (mock.patch.object(desk, "STATE", root / "state"), mock.patch.object(desk, "now", lambda: T)):
            p.start()
            self.addCleanup(p.stop)
        self.addCleanup(self.tmp.cleanup)
        self.path = root / "state" / "quality-eval.json"
        self.golden = [(f"g{i:02d}", "Business", {"title": f"Story number {i} about a deal", "summary": "A deal was agreed. " * 12,
                                                  "source": "Outlet", "url": f"https://example.com/{i}"}) for i in range(1, 9)]

    def fake_apply(self, passing, report="Shares rose after the group raised its outlook on Tuesday. It also named a new chief."):
        """copy.apply stand-in: the first `passing` stories pass, the rest are rejected for a reason the gate gives."""
        seen = []

        def apply(stories, rows):
            out = []
            for s in stories:
                seen.append(s["title"])
                if len(seen) <= passing:
                    s.update(copy_status="ok", headline="The group raises its outlook", dek="A dek.", linkedin_post=report + "\n\nSource: Outlet", copy_model="m")
                else:
                    s.update(copy_status="fallback", copy_model="m")
                    out.append((s["title"], ["dek: numbers not in source ['9']"]))
            return out
        return apply

    def run_eval(self, passing, model=None, **kw):
        with mock.patch.object(copy, "apply", self.fake_apply(passing)):
            return quality.run(model, ask=lambda prompt, model=None: [], path=self.path, golden=self.golden, **kw)


class Eval(Tmp):
    def test_the_report_has_the_pass_rate_the_holds_and_the_lengths(self):
        r = self.run_eval(6)
        self.assertEqual((r["total"], r["passed"], r["pass_rate"]), (8, 6, 0.75))
        self.assertEqual(r["holds"]["fact_mismatch"], 2)
        self.assertEqual(r["report_words"], [len("Shares rose after the group raised its outlook on Tuesday. It also named a new chief.".split())] * 6)
        self.assertEqual((r["model"], r["cli"], r["served"]), (copy.MODEL, copy.CLI_VERSION, ["m"]))
        bad = [s for s in r["stories"] if not s["passed"]]
        self.assertEqual(len(bad), 2)
        self.assertIn("fact_mismatch", bad[0]["reasons"])

    def test_a_story_whose_report_is_too_thin_does_not_pass(self):
        with mock.patch.object(copy, "apply", self.fake_apply(8, report="Short.")):
            r = quality.evaluate(self.golden, ask=lambda prompt, model=None: [])
        self.assertEqual(r["passed"], 0)
        self.assertEqual(r["holds"]["thin"], 8)

    def test_a_failed_call_is_a_result_not_a_crash(self):
        def broken(prompt, model=None):
            raise RuntimeError("claude exited 1")
        r = quality.evaluate(self.golden, ask=broken)
        self.assertEqual((r["passed"], r["total"]), (0, 8))
        self.assertIn("call failed", r["stories"][0]["status"])

    def test_a_run_that_could_not_call_the_model_is_never_the_baseline_and_never_an_alarm(self):
        def broken(prompt, model=None):
            raise RuntimeError("claude exited 1")
        r = quality.run(ask=broken, path=self.path, golden=self.golden)
        self.assertTrue(r["errored"])
        self.assertIsNone(json.loads(self.path.read_text())["baseline"])
        self.run_eval(7)
        quality.run(ask=broken, path=self.path, golden=self.golden)
        self.assertEqual(quality.problems(T, self.path), [])

    def test_the_batches_are_the_size_the_daily_run_sends(self):
        sizes = []
        with mock.patch.object(copy, "apply", self.fake_apply(8)):
            quality.evaluate(self.golden, ask=lambda prompt, model=None: (model != copy.CHECK_MODEL and sizes.append(
                len(re.findall(r"(?m)^id: \d+$", prompt)))) or [])
        self.assertEqual(sizes, [4, 4])  # the writer's calls; the second pass (E021) adds one per batch

    def test_the_first_run_of_the_pinned_model_is_the_baseline_and_later_runs_leave_it(self):
        self.run_eval(6)
        self.run_eval(8)
        store = json.loads(self.path.read_text())
        self.assertEqual(store["baseline"]["passed"], 6)
        self.assertEqual(len(store["runs"]), 2)

    def test_set_baseline_replaces_it(self):
        self.run_eval(6)
        self.run_eval(8, set_baseline=True)
        self.assertEqual(json.loads(self.path.read_text())["baseline"]["passed"], 8)

    def test_a_comparison_model_is_recorded_and_never_becomes_the_baseline(self):
        self.run_eval(6)
        r = self.run_eval(2, model="claude-opus-5-5", set_baseline=True)
        store = json.loads(self.path.read_text())
        self.assertTrue(r["comparison"])
        self.assertEqual((store["baseline"]["passed"], store["runs"][-1]["model"]), (6, "claude-opus-5-5"))

    def test_only_the_last_twenty_runs_are_kept(self):
        for _ in range(23):
            self.run_eval(6)
        self.assertEqual(len(json.loads(self.path.read_text())["runs"]), quality.KEEP_RUNS)


class Alarm(Tmp):
    def problems(self):
        return quality.problems(T, self.path)

    def test_no_baseline_no_alarm(self):
        self.assertEqual(self.problems(), [])

    def test_a_pass_rate_below_the_baseline_is_an_alarm_with_both_numbers(self):
        self.run_eval(7)
        self.run_eval(5)
        got = self.problems()
        self.assertEqual(len(got), 1)
        self.assertIn("5/8 (62%)", got[0])
        self.assertIn("baseline 7/8 (88%", got[0])

    def test_a_pass_rate_at_or_above_the_baseline_is_quiet(self):
        self.run_eval(7)
        self.run_eval(7)
        self.assertEqual(self.problems(), [])
        self.run_eval(8)
        self.assertEqual(self.problems(), [])

    def test_the_alarm_clears_when_a_later_run_recovers(self):
        self.run_eval(7)
        self.run_eval(4)
        self.assertTrue(self.problems())
        self.run_eval(7)
        self.assertEqual(self.problems(), [])

    def test_a_comparison_run_never_raises_it(self):
        self.run_eval(7)
        self.run_eval(1, model="claude-haiku-5")
        self.assertEqual(self.problems(), [])

    def test_a_baseline_for_another_model_is_named_so_the_switch_is_finished(self):
        self.run_eval(7)
        store = json.loads(self.path.read_text())
        store["baseline"]["model"] = "claude-sonnet-5-0"
        self.path.write_text(json.dumps(store))
        self.assertIn("baseline is for claude-sonnet-5-0", self.problems()[0])

    def test_a_weekly_run_that_stopped_is_named(self):
        self.run_eval(7)
        with mock.patch.object(desk, "now", lambda: T + timedelta(days=quality.STALE_DAYS + 1)):
            got = quality.problems(T + timedelta(days=quality.STALE_DAYS + 1), self.path)
        self.assertIn("has not run since 2026-11-30", got[0])

    def test_it_reaches_the_one_quality_drift_problem(self):
        from aidaily import drift
        self.run_eval(7)
        self.run_eval(5)
        got = drift.problems(T, [])
        self.assertEqual([k for k, _ in got], ["quality-drift"])
        self.assertIn("golden-set pass rate 5/8", got[0][1])


if __name__ == "__main__":
    unittest.main()
