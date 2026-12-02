"""The scorecard runner (scripts/scorecard.py): a point counts only when its criterion is measured as met."""
import importlib.util
import sys
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("scorecard", ROOT / "scripts" / "scorecard.py")
scorecard = importlib.util.module_from_spec(spec)
spec.loader.exec_module(scorecard)


class Table(unittest.TestCase):
    def test_the_weights_sum_to_100_and_every_area_is_named(self):
        self.assertEqual(sum(c[2] for c in scorecard.CRITERIA), 100)
        self.assertEqual({c[1] for c in scorecard.CRITERIA}, set(scorecard.AREAS))
        self.assertEqual(len({c[0] for c in scorecard.CRITERIA}), len(scorecard.CRITERIA))


class Measure(unittest.TestCase):
    def run_with(self, checks):
        path = list(sys.path)
        self.addCleanup(lambda: sys.path.__setitem__(slice(None), path))  # measure() puts the repo first on sys.path
        with mock.patch.object(scorecard, "load_checks", return_value=(checks, [])):
            return {r["id"]: r for r in scorecard.measure(only={"1a", "1b", "1c"})[0]}

    def test_no_check_a_failing_check_and_a_false_check_are_all_unmet(self):
        def boom(ctx):
            raise RuntimeError("cannot run")
        rows = self.run_with({"1a": lambda ctx: (True, "measured"), "1b": boom})
        self.assertEqual((rows["1a"]["met"], rows["1a"]["evidence"]), (True, "measured"))
        self.assertEqual((rows["1b"]["met"], rows["1b"]["evidence"]), (False, "check failed: RuntimeError: cannot run"))
        self.assertEqual((rows["1c"]["met"], rows["1c"]["evidence"]), (False, "no check yet"))

    def test_a_check_for_an_unknown_criterion_is_named(self):
        with mock.patch.object(scorecard, "load_checks", return_value=({"99z": lambda ctx: (True, "")}, [])):
            path = list(sys.path)
            self.addCleanup(lambda: sys.path.__setitem__(slice(None), path))
            self.assertIn("check for an unknown criterion: 99z", scorecard.measure(only={"1a"})[1])


if __name__ == "__main__":
    unittest.main()
