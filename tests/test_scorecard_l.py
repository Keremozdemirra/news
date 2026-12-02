"""Scorecard area L checks (scripts/scorecard_checks/l_foundation.py): what each returns on this tree, and on small
synthetic trees where the criterion is met, so a check that can never say "met" is caught."""
import importlib.util
import subprocess
import tempfile
import textwrap
import unittest
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("l_foundation_under_test", ROOT / "scripts" / "scorecard_checks" / "l_foundation.py")
L = importlib.util.module_from_spec(spec)
spec.loader.exec_module(L)
NAME = "Board" + "Read"  # this file is a test: the engine rule does not apply to it, but a check on a fixture needs the word


def ctx(root):
    return SimpleNamespace(posts=[], root=Path(root), live=False, now=datetime(2026, 12, 2, 12, tzinfo=timezone.utc))


def write(root, rel, text):
    p = Path(root) / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(textwrap.dedent(text))


class Interface(unittest.TestCase):
    def test_every_criterion_of_the_package_has_a_check_returning_a_pair(self):
        self.assertEqual(sorted(L.CHECKS), ["12a", "12b", "12c", "12d", "12e", "12f"])
        for cid, fn in L.CHECKS.items():
            met, evidence = fn(ctx(ROOT))
            self.assertIsInstance(met, bool, cid)
            self.assertIsInstance(evidence, str, cid)
            self.assertTrue(evidence, cid)


class ThisTree(unittest.TestCase):
    """The state of origin/main on 2 Dec 2026: none of the foundation steps beyond the baseline exists yet. These fail on
    purpose the day a step lands; update them in the commit that lands it."""

    def test_12a_counts_the_engine_files_that_name_the_brand(self):
        met, ev = L.CHECKS["12a"](ctx(ROOT))
        self.assertFalse(met)
        out = subprocess.run(["git", "grep", "-i", "-c", NAME.lower(), "--", "aidaily", "scripts", "games", "assets-site", ".github"],
                             cwd=ROOT, capture_output=True, text=True).stdout.splitlines()
        files, lines = len(out), sum(int(x.rsplit(":", 1)[1]) for x in out)
        self.assertIn(f"{files} of ", ev)
        self.assertIn(f"{lines} lines", ev)

    def test_12a_does_not_count_its_own_file_or_the_baseline_script(self):
        _met, ev = L.CHECKS["12a"](ctx(ROOT))
        self.assertNotIn("scorecard_checks", ev)
        self.assertNotIn("render_baseline", ev)

    def test_12b_names_what_is_missing(self):
        met, ev = L.CHECKS["12b"](ctx(ROOT))
        self.assertFalse(met)
        self.assertIn("DESK_HOME", ev)
        self.assertIn("brand-acme", ev)

    def test_12c_has_a_baseline_but_no_workflow_runs_it(self):
        met, ev = L.CHECKS["12c"](ctx(ROOT))
        self.assertFalse(met)
        self.assertRegex(ev, r"\d+ card sets, \d+ site files")
        self.assertIn("no workflow runs it", ev)

    def test_12d_12e_12f_are_not_met_yet(self):
        met, ev = L.CHECKS["12d"](ctx(ROOT))
        self.assertFalse(met)
        self.assertIn("scripts/new_brand.py", ev)
        met, ev = L.CHECKS["12e"](ctx(ROOT))
        self.assertFalse(met)
        self.assertIn("no publish path compares", ev)
        met, ev = L.CHECKS["12f"](ctx(ROOT))
        self.assertFalse(met)
        self.assertIn("scripts/brand_check.py does not exist", ev)


class SyntheticTrees(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)

    def test_12a_met_on_a_clean_tree_and_not_on_one_file(self):
        write(self.root, "aidaily/a.py", "X = 1\n")
        write(self.root, "games/g/index.html", "<title>ok</title>\n")
        self.assertTrue(L.CHECKS["12a"](ctx(self.root))[0])
        write(self.root, "aidaily/b.py", f'NAME = "{NAME}"\n')
        met, ev = L.CHECKS["12a"](ctx(self.root))
        self.assertFalse(met)
        self.assertIn("1 of 3 engine files", ev)
        self.assertIn("aidaily/b.py (1)", ev)

    def test_12a_ignores_the_brand_directory_and_tests(self):
        write(self.root, "aidaily/a.py", "X = 1\n")
        write(self.root, "brand/PROFILE.md", NAME + "\n")
        write(self.root, "tests/test_a.py", NAME + "\n")
        self.assertTrue(L.CHECKS["12a"](ctx(self.root))[0])

    def _leak_tree(self, stub_text):
        write(self.root, "aidaily/__init__.py", "")
        write(self.root, "aidaily/site.py", f"""
            import os, pathlib
            HOME = os.environ.get("DESK_HOME", "")
            def build(out):
                out = pathlib.Path(out); out.mkdir(parents=True)
                (out / "index.html").write_text({stub_text!r})
                (out / "logo.png").write_bytes(b"\\x89PNG\\xff\\xfe")
        """)
        (self.root / "tests" / "fixtures" / "brand-acme").mkdir(parents=True)
        write(self.root, "tests/test_leak.py", "# builds tests/fixtures/brand-acme\n")

    def test_12b_met_when_the_second_brand_build_is_clean(self):
        self._leak_tree("<h1>Acme Daily</h1>")
        met, ev = L.CHECKS["12b"](ctx(self.root))
        self.assertTrue(met, ev)

    def test_12b_names_the_file_and_the_word_that_leaked(self):
        for leak in (NAME, "Kerem", "Ricarda-Huch-Strasse"):
            with self.subTest(leak=leak):
                d = tempfile.TemporaryDirectory()
                self.addCleanup(d.cleanup)
                self.root = Path(d.name)
                self._leak_tree(f"<p>Written by {leak}</p>")
                met, ev = L.CHECKS["12b"](ctx(self.root))
                self.assertFalse(met)
                self.assertIn("index.html", ev)

    def test_12b_a_build_that_crashes_is_not_met(self):
        self._leak_tree("x")
        write(self.root, "aidaily/site.py", 'import os\nHOME = os.environ.get("DESK_HOME")\ndef build(out):\n    raise RuntimeError("no brand.json")\n')
        met, ev = L.CHECKS["12b"](ctx(self.root))
        self.assertFalse(met)
        self.assertIn("failed", ev)

    def _scaffold_tree(self, platforms, paused=True, check_exit=0):
        write(self.root, "scripts/new_brand.py", f"""
            import json, pathlib, sys
            dest = pathlib.Path(sys.argv[sys.argv.index("--dest") + 1]); dest.mkdir(parents=True)
            (dest / "desk.json").write_text(json.dumps({{"platforms": {platforms!r}}}))
            {"(dest / 'PAUSED').write_text('1')" if paused else "pass"}
        """)
        write(self.root, "scripts/brand_check.py", f"import sys\nsys.exit({check_exit})\n")

    def test_12d_met_for_a_paused_brand_with_every_platform_off(self):
        self._scaffold_tree({"threads": False, "bluesky": False})
        met, ev = L.CHECKS["12d"](ctx(self.root))
        self.assertTrue(met, ev)

    def test_12d_not_met_when_a_platform_is_on_or_it_is_not_paused_or_the_check_fails(self):
        self._scaffold_tree({"threads": True, "bluesky": False})
        self.assertIn("platforms on at birth: threads", L.CHECKS["12d"](ctx(self.root))[1])
        self._scaffold_tree({"threads": False}, paused=False)
        self.assertIn("not paused at birth", L.CHECKS["12d"](ctx(self.root))[1])
        self._scaffold_tree({"threads": False}, check_exit=1)
        self.assertIn("brand_check.py exit 1", L.CHECKS["12d"](ctx(self.root))[1])

    def test_12e_met_with_a_guard_and_a_test_with_a_wrong_id(self):
        write(self.root, "aidaily/platforms.py", "class AccountMismatch(Exception):\n    pass\n")
        met, ev = L.CHECKS["12e"](ctx(self.root))
        self.assertFalse(met)
        self.assertIn("no unit test publishes with a wrong id", ev)
        write(self.root, "tests/test_ids.py", "from aidaily.platforms import AccountMismatch\n# wrong account\n")
        self.assertFalse(L.CHECKS["12e"](ctx(self.root))[0])  # an import and a comment are not a test
        write(self.root, "tests/test_ids.py", "def test_publish_with_wrong_account_id_aborts(): pass\n")
        self.assertTrue(L.CHECKS["12e"](ctx(self.root))[0])

    def test_12e_ignores_a_comment_that_only_mentions_the_guard(self):
        write(self.root, "aidaily/platforms.py", "# TODO: abort on account mismatch\n")
        write(self.root, "tests/test_ids.py", "def test_wrong_account(): pass\n")
        self.assertFalse(L.CHECKS["12e"](ctx(self.root))[0])

    def test_12f_met_with_the_check_a_template_version_and_a_test(self):
        write(self.root, "scripts/brand_check.py", 'REVIEWED = brand["legal"]["reviewed_on"]\n')
        self.assertFalse(L.CHECKS["12f"](ctx(self.root))[0])
        write(self.root, "aidaily/legal.py", "LEGAL_TEMPLATE_VERSION = '2026-12-02'\n")
        write(self.root, "tests/test_legal.py", "def test_expired(): reviewed_on = '2026-01-01'\n")
        met, ev = L.CHECKS["12f"](ctx(self.root))
        self.assertTrue(met, ev)


if __name__ == "__main__":
    unittest.main()
