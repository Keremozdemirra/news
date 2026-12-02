"""The section I scorecard measurements run offline, read-only, and agree with the code they measure."""
import importlib.util
import unittest
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("i_security", ROOT / "scripts" / "scorecard_checks" / "i_security.py")
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)


def ctx(posts=()):
    return SimpleNamespace(posts=list(posts), root=ROOT, live=False, now=datetime(2026, 12, 2, tzinfo=timezone.utc))


class Checks(unittest.TestCase):
    def test_every_owned_criterion_has_a_check_returning_a_pair(self):
        self.assertEqual(set(mod.CHECKS), {"9a", "9b", "9f", "9g"})

    def test_the_scrubber_check_is_met_over_the_parsed_workflow_secrets(self):
        met, ev = mod.CHECKS["9g"](ctx())
        self.assertTrue(met, ev)

    def test_the_fixer_check_proves_the_code_part_and_asks_for_the_ruleset(self):
        met, ev = mod.CHECKS["9b"](ctx())
        self.assertFalse(met)
        self.assertIn("refuses 11 of 11", ev)
        self.assertIn("ruleset", ev)

    def test_the_tdm_check_counts_a_live_article_from_a_presumed_reserved_publisher(self):
        post = {"id": "2026-12-04-0800-1", "status": "published", "created": "2026-12-04T08:00:00+00:00",
                "source_urls": ["https://www.wsj.com/articles/a"]}
        old = dict(post, id="2026-12-02-0825-1", created="2026-12-02T08:25:00+00:00")
        met, ev = mod.CHECKS["9a"](ctx([post]))
        self.assertFalse(met)
        self.assertIn("2026-12-04-0800-1", ev)
        met, ev = mod.CHECKS["9a"](ctx([old]))
        self.assertTrue(met, ev)
        self.assertIn("1 earlier", ev)
        held = dict(post, status="held")
        self.assertTrue(mod.CHECKS["9a"](ctx([held]))[0])


if __name__ == "__main__":
    unittest.main()
