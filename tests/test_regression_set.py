"""E022: the regression set. Known failures that once went out (tests/fixtures/golden/k*.json) must be caught by the gate
whatever the writer returns, the set is run again whenever the writer's prompt or model changes, and a known failure that
comes back in a run is named in the Desk health check."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from aidaily import copy, desk, quality

ROOT = Path(__file__).resolve().parent.parent
GOLDEN = ROOT / "tests" / "fixtures" / "golden"
T = desk.now()


def known():
    return [json.loads(f.read_text()) for f in sorted(GOLDEN.glob("k*.json"))]


def row(topic, headline, dek, linkedin_post):
    return {"id": 0, "relevant": True, "fits_category": True, "topic": topic, "company": "", "backer": "", "person": "",
            "person_role": "", "orgs": [], "figure": "", "image_query": "", "venue": "", "company_domain": "",
            "headline": headline, "dek": dek, "x_post": headline, "linkedin_post": linkedin_post}


class KnownFailures(unittest.TestCase):
    def setUp(self):
        # the bad rows were the writer's own headlines over the source's: the exact-copy rule has its own tests
        p = mock.patch.object(copy, "HEADLINE_EXACT", False)
        p.start()
        self.addCleanup(p.stop)

    def test_the_named_failures_are_in_the_set(self):
        got = {k["id"]: k for k in known()}
        # Zelenskyy, Japan Senate, RBA report, a newsroom "announcing" a central bank's statement; Microsoft 2010 is below
        # k05: a hole a cut left ("as ."); k06: two stories in one headline; k07: a report that opens with the dek;
        # k08: a turnout reading taken while polls were open, written as the result; k09: two newsrooms' figures, one picked
        # k10: an acquisition from one newsroom (E023)
        # k11: an allegation stated as fact (E024)
        # k12: a label for a party that no source uses (E024)
        self.assertEqual(sorted(got)[:12], ["k01", "k02", "k03", "k04", "k05", "k06", "k07", "k08", "k09", "k10", "k11", "k12"])
        for k in got.values():
            self.assertTrue(k["expect"]["absent"] and k["bad_row"]["headline"] and k["from"], k["id"])
            self.assertTrue(k["story"]["url"].startswith("https://example.com/"), k["id"])  # written for the set, no feed text
            self.assertIs(k["written"], True, k["id"])

    def test_the_copy_that_went_out_is_caught_today(self):
        for k in known():
            story = dict(k["story"], _expect=k["expect"])
            b = k["bad_row"]
            copy.apply([story], [row(b["topic"], b["headline"], b["dek"], b["linkedin_post"])])
            passed, why = quality.judge(story)
            self.assertTrue(passed, f"{k['id']} would go out again: {why} / {story.get('headline')!r} / {story.get('linkedin_post')!r}")

    def test_a_known_failure_in_the_writers_copy_is_named(self):
        report = ("Lawmakers voted down the censure motion by a narrow margin on Friday. Opposition parties said they would keep "
                  "pursuing the education minister over the funding scandal.\n\nSource: X")
        story = {"copy_status": "ok", "headline": "Japan's Senate rejects a motion", "dek": "The chamber voted the motion down.",
                 "linkedin_post": report, "_expect": {"absent": {"any": [r"\bSenate\b"]}}}
        self.assertEqual(quality.judge(story), (False, ["known failure back: headline matches '\\\\bSenate\\\\b'"]))
        self.assertEqual(quality.judge(dict(story, headline="Japan's upper house rejects a motion")), (True, []))
        self.assertEqual(quality.judge(dict(story, copy_status="fallback")), (True, []))  # held is caught
        self.assertFalse(quality.judge(dict(story, copy_status="call failed (timeout)"))[0])  # no answer is no pass

    def test_a_mismatch_counts_only_under_the_headline_it_once_sat_under(self):
        expect = {"when": {"headline": "Zelenskyy"}, "absent": {"body": ["Latvia"]}}
        report = ("Nato fighter jets flew over Latvia overnight after a drone entered its airspace. The drone crossed near the "
                  "Russian border and left within minutes, the defence ministry said.\n\nSource: X")
        base = {"copy_status": "ok", "dek": "Latvia's army said the drone crossed near the Russian border.", "_expect": expect,
                "linkedin_post": report}
        self.assertFalse(quality.judge(dict(base, headline="Zelenskyy compares Trump to a WW2 leader"))[0])
        self.assertTrue(quality.judge(dict(base, headline="Nato jets scrambled after a drone enters Latvian airspace"))[0])

    def test_microsoft_2010_is_held_by_the_enrich_period_window(self):
        # the fourth named failure is not the writer's: the SEC adapter took a 2010 quarter. Its regression lives with
        # the adapter; this keeps it from being deleted without the set noticing.
        src = (ROOT / "tests" / "test_enrich_period.py").read_text()
        self.assertIn("def test_a_tag_that_stopped_in_2010_is_skipped_for_the_next_tag", src)
        self.assertIn("def test_a_company_with_only_stale_data_yields_no_sec_fact", src)


class PromptHash(unittest.TestCase):
    def test_the_hash_moves_with_the_prompt_and_the_model_and_nothing_else(self):
        h = quality.prompt_hash()
        self.assertRegex(h, r"^[0-9a-f]{12}$")
        self.assertEqual(h, quality.prompt_hash())
        self.assertNotEqual(h, quality.prompt_hash("claude-other-1"))
        with mock.patch.object(copy, "PROMPT", copy.PROMPT + "\nOne more rule."):
            self.assertNotEqual(h, quality.prompt_hash())

    def test_a_run_records_the_hash_and_the_known_failures_that_came_back(self):
        golden = [("g01", "Business", {"title": "A deal", "summary": "A deal was agreed. " * 10, "source": "X", "url": "https://e/1"}),
                  ("k01", "World", {"title": "Japan vote", "summary": "s", "source": "X", "url": "https://e/2",
                                    "_expect": {"absent": {"headline": [r"\bSenate\b"]}}})]

        def apply(stories, rows):
            for s in stories:
                s.update(copy_status="ok", headline="Japan's Senate votes" if s["title"] == "Japan vote" else s["title"],
                         dek="A dek.", linkedin_post="Shares rose after the deal on Tuesday. It also named a chief.\n\nSource: X")
            return []
        with tempfile.TemporaryDirectory() as d, mock.patch.object(desk, "now", lambda: T), mock.patch.object(copy, "apply", apply):
            path = Path(d) / "q.json"
            report = quality.run(ask=lambda prompt, model=None: [], path=path, golden=golden)
            self.assertEqual(report["prompt_hash"], quality.prompt_hash())
            self.assertEqual(report["known_failures_back"], ["k01"])
            self.assertTrue(quality.measured(path))
            msgs = quality.problems(T, path)
            self.assertIn(f"known failures came back in the golden set on {report['at'][:10]}: k01", msgs)
            with mock.patch.object(copy, "PROMPT", copy.PROMPT + "\nOne more rule."):
                self.assertFalse(quality.measured(path))
                self.assertIn("the writer prompt or model changed since the last golden-set run: run quality-eval",
                              quality.problems(T, path))

    def test_full_needs_the_local_inputs_and_says_where_they_come_from(self):
        import subprocess
        import sys
        with tempfile.TemporaryDirectory() as d:
            r = subprocess.run([sys.executable, "-m", "aidaily", "quality-eval", "--full", d], cwd=ROOT, capture_output=True, text=True)
        self.assertEqual(r.returncode, 1)
        self.assertIn("scripts/freeze_golden.py writes them", r.stdout)

    def test_a_push_that_touches_the_writer_runs_the_set_when_the_hash_changed(self):
        wf = (ROOT / ".github" / "workflows" / "quality-eval.yml").read_text()
        self.assertIn('paths: ["aidaily/copy.py"]', wf)
        self.assertIn("args+=(--if-changed)", wf)


if __name__ == "__main__":
    unittest.main()
