"""E021: the second, independent pass over finished copy. Its own prompt and model; one "no" holds the story; a failed
call holds nothing and marks the story unchecked; every rejection is logged."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from aidaily import copy, desk


def story(**kw):
    s = {"title": "Clariant agrees to buy Ashland for $4.7 billion", "source": "Reuters", "url": "https://x/1",
         "summary": "Clariant agreed to buy Ashland for $4.7 billion in cash, the companies said on Monday.",
         "reports": [{"outlet": "Bloomberg", "title": "Clariant buys Ashland", "summary": "The deal values Ashland at $4.7 billion."}],
         "headline": "Clariant agrees to buy Ashland for $4.7 billion", "dek": "The all-cash deal values Ashland at $4.7 billion.",
         "linkedin_post": "Clariant agreed the deal on Monday. The companies expect it to close next year.\n\nSource: Reuters",
         "copy_status": "ok"}
    s.update(kw)
    return s


def checker(answers):
    seen = {}

    def ask(prompt, model=None):
        seen["prompt"], seen["model"] = prompt, model
        return answers
    return ask, seen


class SecondPass(unittest.TestCase):
    def test_its_own_prompt_and_model_and_only_sources_and_copy(self):
        ask, seen = checker([{"id": 0, "H": "yes", "S1": "yes", "S2": "yes"}])
        s = story()
        self.assertEqual(copy.second_pass([s], ask), ([], []))
        self.assertEqual(seen["model"], copy.CHECK_MODEL)
        self.assertNotEqual(copy.CHECK_MODEL, copy.MODEL)
        self.assertIn("You did not write it", seen["prompt"])
        self.assertNotIn("Fields:", seen["prompt"])  # nothing of the writer's prompt
        self.assertIn("S2: The companies expect it to close next year.", seen["prompt"])
        self.assertIn("- Bloomberg: Clariant buys Ashland.", seen["prompt"])
        self.assertEqual((s["copy_status"], s["second_pass"]), ("ok", "yes"))

    def test_one_no_holds_the_story_and_is_logged(self):
        ask, _ = checker([{"id": 0, "H": "yes", "S1": "yes", "S2": "no", "why": {"S2": "no closing date in sources"}}])
        s = story()
        rejected, log = copy.second_pass([s], ask)
        self.assertEqual(s["copy_status"], "fallback")
        self.assertEqual(s["second_pass"], "no")
        self.assertEqual(rejected, [(s["title"], ["second pass: S2 not supported (no closing date in sources)"])])
        self.assertEqual(log, [{"url": "https://x/1", "headline": "Clariant agrees to buy Ashland for $4.7 billion", "claim": "S2",
                                "text": "The companies expect it to close next year.", "why": "no closing date in sources"}])

    def test_a_headline_the_copy_does_not_carry_is_a_no(self):
        ask, _ = checker([{"id": 0, "H": "No", "S1": "yes", "S2": "yes", "why": {"H": "price not in dek or report"}}])
        rejected, _ = copy.second_pass([story()], ask)
        self.assertIn("second pass: H not supported (price not in dek or report)", rejected[0][1])

    def test_a_failed_call_holds_nothing_and_marks_unchecked(self):
        def boom(prompt, model=None):
            raise RuntimeError("claude exited 1")
        s = story()
        rejected, log = copy.second_pass([s], boom)
        self.assertEqual((rejected, s["copy_status"], s["second_pass"]), ([], "ok", "unchecked"))
        self.assertEqual(log[0]["verdict"], "error")

    def test_a_story_the_checker_skipped_is_unchecked_not_held(self):
        ask, _ = checker([{"id": 1, "H": "no"}])
        s = story()
        self.assertEqual(copy.second_pass([s], ask)[0], [])
        self.assertEqual(s["second_pass"], "unchecked")

    def test_only_copy_that_passed_is_checked(self):
        ask, seen = checker([])
        self.assertEqual(copy.second_pass([story(copy_status="fallback")], ask), ([], []))
        self.assertEqual(seen, {})  # no call at all

    def test_the_run_logs_counts_and_rejections(self):
        from aidaily import __main__ as M
        with tempfile.TemporaryDirectory() as d, mock.patch.object(desk, "STATE", Path(d)), \
                mock.patch.object(copy, "second_pass", lambda chosen: ([("T", ["second pass: S1 not supported (x)"])],
                                                                        [{"url": "u", "headline": "h", "claim": "S1", "text": "t", "why": "x"}])):
            got = M.second_pass([story(), story(copy_status="fallback")])
            store = json.loads((Path(d) / "second-pass.json").read_text())
        self.assertEqual(got, [("T", ["second pass: S1 not supported (x)"])])
        self.assertEqual((store["runs"][-1]["checked"], store["runs"][-1]["held"]), (1, 1))
        self.assertEqual(store["rejections"][-1]["claim"], "S1")

    def test_switched_on_in_desk_json(self):
        self.assertTrue(copy.switch("second_pass"))


if __name__ == "__main__":
    unittest.main()
