"""The section I scorecard measurements run offline, read-only, and agree with the code they measure."""
import importlib.util
import shutil
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("i_security", ROOT / "scripts" / "scorecard_checks" / "i_security.py")
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)


# fixed copy of the reservation state: the real state/tdm.json is rewritten nightly
TDM = {"wsj.com": {"reserved": False, "how": "", "readable": False, "checked": "2026-12-01T00:00:00+00:00"},
       "sec.gov": {"reserved": False, "how": "", "readable": False, "checked": "2026-12-01T00:00:00+00:00"},
       "example.org": {"reserved": False, "how": "", "readable": True, "checked": "2026-12-01T00:00:00+00:00"}}


def ctx(posts=(), tdm_state=None):
    return SimpleNamespace(posts=list(posts), root=ROOT, live=False, now=datetime(2026, 12, 2, tzinfo=timezone.utc),
                           tdm_state=tdm_state)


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
        met, ev = mod.CHECKS["9a"](ctx([post], TDM))
        self.assertFalse(met)
        self.assertIn("2026-12-04-0800-1", ev)
        met, ev = mod.CHECKS["9a"](ctx([old], TDM))
        self.assertTrue(met, ev)
        self.assertIn("1 earlier", ev)
        held = dict(post, status="held")
        self.assertTrue(mod.CHECKS["9a"](ctx([held], TDM))[0])

    def test_the_tdm_check_does_not_depend_on_the_live_state_file(self):
        post = {"id": "p", "status": "published", "created": "2026-12-04T08:00:00+00:00",
                "source_urls": ["https://www.wsj.com/articles/a"]}
        opened = dict(TDM, **{"wsj.com": dict(TDM["wsj.com"], readable=True)})
        self.assertTrue(mod.CHECKS["9a"](ctx([post], opened))[0])

    def test_the_fixer_check_builds_the_flag_flip_from_its_own_fixture(self):
        # a desk.json whose adsense flag is already on has no '"adsense": false' to flip; the verdict must not depend on it
        root = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, root, True)
        (root / "desk.json").write_text('{"growth": {"adsense": true}}\n')
        c = ctx()
        c.root = root
        self.assertIn("refuses 11 of 11", mod.CHECKS["9b"](c)[1])


if __name__ == "__main__":
    unittest.main()
