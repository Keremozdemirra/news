"""Code health (scorecard 11a-11c, 2 Dec 2026): no test class defined after a __main__ guard, no test skipped for good, every
third-party install checked by hash, and the end-of-shard guards of scripts/ci_tests.py. The checks live in
scripts/scorecard_checks/k_code_health.py; here they run on the real files and on the real cases they were written for."""
import json
import os
import re
import subprocess
import sys
import tempfile
import types
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
for sub in ("scripts", "scripts/scorecard_checks"):
    if str(ROOT / sub) not in sys.path:
        sys.path.insert(0, str(ROOT / sub))

import ci_tests  # noqa: E402
import k_code_health as K  # noqa: E402


def ctx(root=ROOT, live=False):
    return types.SimpleNamespace(posts=[], root=Path(root), live=live, now=datetime(2026, 12, 2, tzinfo=timezone.utc))


# tests/test_liveness.py at f3be6e79: the alarm tests for the empty 07:00 slot sat below unittest.main()
LIVENESS = '''
class Base(unittest.TestCase):
    pass


if __name__ == "__main__":
    unittest.main()

class FeedSlots(Base):
    def test_an_empty_feed_slot_is_named_after_its_grace(self):
        pass
'''
# tests/test_desk.py:1455 before this change
SKIPPED = '''
class Formats(Tmp):
    @unittest.skip("complete-the-headline is out of the rotation: its decoys can also fit the headline")
    def test_complete_the_headline_never_blanks_a_name_or_a_number(self):
        pass

    @unittest.skipIf(True, "needs ffmpeg")
    def test_conditional(self):
        pass

    def test_skips_itself_first(self):
        """docstring"""
        self.skipTest("later")

    def test_skips_when_a_tool_is_missing(self):
        if not shutil.which("ffmpeg"):
            self.skipTest("needs ffmpeg")
'''


class TestFiles(unittest.TestCase):
    def test_no_test_class_after_a_main_guard_and_no_test_skipped_for_good(self):
        met, why = K.check_11b(ctx())
        self.assertTrue(met, why)

    def test_the_liveness_case_is_caught(self):
        self.assertEqual(K.main_guard_violations(LIVENESS), ["FeedSlots"])
        moved = LIVENESS.replace('\n\nif __name__ == "__main__":\n    unittest.main()\n', "") + '\n\nif __name__ == "__main__":\n    unittest.main()\n'
        self.assertEqual(K.main_guard_violations(moved), [])
        self.assertEqual(K.main_guard_violations("class A:\n    pass\n"), [])  # no guard at all is fine

    def test_the_guard_may_be_written_either_way_round(self):
        self.assertEqual(K.main_guard_violations("if '__main__' == __name__:\n    pass\ndef late():\n    pass\n"), ["late"])

    def test_every_skip_that_can_never_run_is_caught_and_a_conditional_one_is_not(self):
        self.assertEqual(K.permanent_skips(SKIPPED), ["Formats.test_complete_the_headline_never_blanks_a_name_or_a_number",
                                                      "Formats.test_skips_itself_first"])
        self.assertEqual(K.permanent_skips("@unittest.skip('x')\nclass A(unittest.TestCase):\n    pass\n"), ["A"])
        self.assertEqual(K.permanent_skips("class A:\n    @skip\n    def test_a(self):\n        pass\n"), ["A.test_a"])


class Installs(unittest.TestCase):
    def test_the_workflows_install_nothing_unchecked(self):
        met, why = K.check_11c(ctx())
        self.assertTrue(met, why)

    def test_the_cases_the_audit_found_are_caught(self):
        self.assertEqual(len(K.install_problems("engage.yml", "        run: npm install -g --silent @anthropic-ai/claude-code@2.1.319\n")), 1)
        site = '          python3 -m pip install --quiet -r requirements-build.txt || echo "::warning::Pillow did not install"\n'
        self.assertEqual(len(K.install_problems("site.yml", site)), 2)  # no hashes, and it fails open
        good = "          python3 -m pip install -q --user --break-system-packages --require-hashes -r requirements-build.txt\n"
        self.assertEqual(K.install_problems("site.yml", good), [])
        self.assertEqual(K.install_problems("x.yml", "      # pip install -r nothing, npm install nothing\n"), [])
        self.assertEqual(K.install_problems("x.sh", "curl -fsSL https://example.com/i.sh | sh\n"), ["x.sh:1 pipes a download into a shell"])

    def test_the_cli_is_installed_from_its_lock_by_ci_only(self):
        sh = (ROOT / "scripts" / "ensure-tools.sh").read_text()
        self.assertRegex(sh, r"npm ci [^\n]*--prefix")
        self.assertNotIn("npm install", "\n".join(l for l in sh.splitlines() if not l.lstrip().startswith("#")))
        for wf in ("engage", "quality-eval"):
            self.assertIn("scripts/ensure-tools.sh claude", (ROOT / ".github" / "workflows" / f"{wf}.yml").read_text())

    def test_a_cli_installed_in_a_step_is_on_the_path_of_that_same_step(self):
        # 2 Dec 2026 review: GITHUB_PATH reaches later steps only; publish.yml (Shorts) and voiced-brief.yml use the CLI after
        # `ensure-tools.sh ... claude` in one run block, so each must export the CLI directory itself.
        def problems(text):
            out = []
            for step in re.split(r"\n(?=\s+- name:)", text):
                lines = step.splitlines()
                for i, l in enumerate(lines):
                    if re.search(r"ensure-tools\.sh [^\n#]*\bclaude\b", l) and not l.lstrip().startswith("#"):
                        rest = "\n".join(lines[i + 1:])
                        if re.search(r"aidaily (shorts run|voiced-brief)|^\s*claude\b", rest, re.M) and "tools/claude-cli/node_modules/.bin" not in rest:
                            out.append(l.strip())
            return out
        self.assertEqual(problems("      - name: x\n        run: |\n          scripts/ensure-tools.sh ffmpeg claude\n          python3 -m aidaily voiced-brief preview\n"),
                         ["scripts/ensure-tools.sh ffmpeg claude"])
        self.assertEqual(problems("      - name: x\n        run: scripts/ensure-tools.sh claude\n      - name: y\n        run: python3 -m aidaily voiced-brief preview\n"), [])
        for wf in sorted((ROOT / ".github" / "workflows").glob("*.yml")):
            self.assertEqual(problems(wf.read_text()), [], wf.name)
        self.assertIn('ln -sf "$bin/claude" /usr/local/bin/claude', (ROOT / "scripts" / "ensure-tools.sh").read_text())

    def test_a_pin_without_a_hash_or_a_lock_entry_without_integrity_fails(self):
        with tempfile.TemporaryDirectory() as tmp:
            r = Path(tmp)
            (r / ".github" / "workflows").mkdir(parents=True)
            (r / "scripts").mkdir()
            (r / "requirements-x.txt").write_text("Pillow==13.0.0 \\\n    --hash=sha256:aa\nfoo==1.0\n")
            met, why = K.check_11c(ctx(r))
            self.assertFalse(met)
            self.assertIn("requirements-x.txt: a pin without a hash", why)
            (r / "requirements-x.txt").write_text("Pillow==13.0.0 \\\n    --hash=sha256:aa\n")
            (r / "tools" / "cli").mkdir(parents=True)
            (r / "tools" / "cli" / "package-lock.json").write_text('{"packages": {"": {}, "node_modules/a": {"version": "1.0.0"}}}')
            met, why = K.check_11c(ctx(r))
            self.assertFalse(met)
            self.assertIn("node_modules/a has no sha512 integrity", why)


class Topology(unittest.TestCase):
    def test_the_local_run_is_the_ci_topology(self):
        met, why = K.check_11a(ctx())
        self.assertIn("same 4 shards", why)
        self.assertNotIn("check.sh runs", why)  # no gap in the setup; the verdict itself needs the run history

    def history(self, conclusions):
        import io
        import json
        body = json.dumps({"workflow_runs": [{"run_number": 100 + i, "conclusion": c} for i, c in enumerate(conclusions)]}).encode()
        return mock.patch.object(K.urllib.request, "urlopen", lambda req, timeout=None: io.BytesIO(body))

    def test_live_it_takes_ten_green_runs_in_a_row(self):
        with self.history(["success"] * 10):
            self.assertTrue(K.check_11a(ctx(live=True))[0])
        with self.history(["success"] * 9 + ["failure"]):
            met, why = K.check_11a(ctx(live=True))
            self.assertFalse(met)
            self.assertIn("109", why)
        with self.history(["success"] * 4):
            self.assertFalse(K.check_11a(ctx(live=True))[0])  # not ten runs yet
        with mock.patch.object(K.urllib.request, "urlopen", side_effect=OSError("offline")):
            self.assertIn("not readable", K.check_11a(ctx(live=True))[1])

    def test_a_different_shard_count_is_a_gap(self):
        with tempfile.TemporaryDirectory() as tmp:
            r = Path(tmp)
            (r / ".github" / "workflows").mkdir(parents=True)
            (r / "scripts").mkdir()
            for rel in ("scripts/ci_tests.py", ".github/workflows/ci.yml"):
                (r / rel).write_text((ROOT / rel).read_text())
            (r / "check.sh").write_text((ROOT / "check.sh").read_text().replace('"$i" 4 --local', '"$i" 3 --local'))
            met, why = K.check_11a(ctx(r))
            self.assertFalse(met)
            self.assertIn("check.sh runs 3 shards, CI 4", why)


class ShardGuards(unittest.TestCase):
    """What scripts/ci_tests.py says about a shard that leaves traces (2 Dec 2026: state/threads-reply-line.json)."""

    def repo(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        r = Path(tmp.name)
        env = {**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.com", "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.com"}
        for cmd in (["init", "-q"], ["config", "commit.gpgsign", "false"]):
            subprocess.run(["git", *cmd], cwd=r, check=True, env=env)
        (r / "state").mkdir()
        (r / "state" / "markets.json").write_text("{}")
        (r / ".gitignore").write_text("media/\n")
        subprocess.run(["git", "add", "-A"], cwd=r, check=True)
        subprocess.run(["git", "commit", "-qm", "x"], cwd=r, check=True, env=env)
        return r

    def test_a_new_file_and_a_changed_tracked_file_are_stray_and_an_ignored_one_is_not(self):
        r = self.repo()
        before = ci_tests.tree_state(r)
        self.assertEqual(before, {})
        (r / "state" / "threads-reply-line.json").write_text('{"day": "2026-12-02"}')
        (r / "state" / "markets.json").write_text('{"a": 1}')
        (r / "media").mkdir()
        (r / "media" / "short.mp4").write_text("x")
        self.assertEqual(ci_tests.stray_files(before, ci_tests.tree_state(r)), ["state/markets.json", "state/threads-reply-line.json"])

    def test_a_developers_own_uncommitted_edit_is_no_leak_but_a_further_change_to_it_is(self):
        r = self.repo()
        (r / "state" / "markets.json").write_text('{"mine": 1}')
        before = ci_tests.tree_state(r)
        self.assertEqual(ci_tests.stray_files(before, ci_tests.tree_state(r)), [])
        (r / "state" / "markets.json").write_text('{"mine": 2}')
        self.assertEqual(ci_tests.stray_files(before, ci_tests.tree_state(r)), ["state/markets.json"])

    def test_a_deleted_tracked_file_and_a_rename_are_seen(self):
        r = self.repo()
        before = ci_tests.tree_state(r)
        subprocess.run(["git", "mv", "state/markets.json", "state/moved.json"], cwd=r, check=True)
        got = ci_tests.stray_files(before, ci_tests.tree_state(r))
        self.assertIn("state/moved.json", got)
        (r / "state" / "moved.json").unlink()
        self.assertIn("state/moved.json", ci_tests.stray_files(before, ci_tests.tree_state(r)))

    def test_no_git_means_no_verdict(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertIsNone(ci_tests.tree_state(tmp))
        self.assertEqual(ci_tests.stray_files(None, {"a": ("??", "")}), [])
        self.assertEqual(ci_tests.stray_files({"a": ("??", "")}, None), [])

    def test_a_replaced_global_is_named_and_a_new_one_is_not(self):
        from aidaily import desk
        before = ci_tests.globals_state()
        self.assertIn("aidaily.desk.STATE", before)
        with mock.patch.object(desk, "STATE", Path("/elsewhere")):
            self.assertEqual(ci_tests.global_leaks(before, ci_tests.globals_state()), ["aidaily.desk.STATE"])
        self.assertEqual(ci_tests.global_leaks(before, ci_tests.globals_state()), [])
        with mock.patch.object(desk, "now", lambda: None):
            self.assertEqual(ci_tests.global_leaks(before, ci_tests.globals_state()), ["aidaily.desk.now"])
        self.assertEqual(ci_tests.global_leaks({}, {"aidaily.x.new": 1}), [])
        # a cache that was None and filled in (entities._NEVER, outlets._MAP) and the folder site.build points at are not leaks
        self.assertEqual(ci_tests.global_leaks({"aidaily.entities._NEVER": None, "aidaily.site.OUT": Path("/a")},
                                               {"aidaily.site.OUT": Path("/b")}), [])

    def test_a_changed_environment_is_named_whether_set_or_removed(self):
        self.assertEqual(ci_tests.env_leaks({"A": "1", "B": "2"}, {"A": "1", "B": "3", "C": "x"}), ["B", "C"])
        self.assertEqual(ci_tests.env_leaks({"A": "1"}, {}), ["A"])


class Shards(unittest.TestCase):
    """The cut by time must lose no test and run none twice, whatever the timings file knows."""

    def suite(self):
        made = []
        for name, n in (("Slow", 3), ("Middle", 2), ("New", 4), ("Quick", 1)):
            methods = {f"test_{i}": lambda self: None for i in range(n)}
            cls = type(name, (unittest.TestCase,), methods)
            made += [cls(m) for m in methods]
        return made

    def test_every_test_lands_in_exactly_one_shard_in_discovery_order(self):
        tests = self.suite()
        times = {ci_tests.unit(t): [9.0, 3] for t in tests[:3]} | {"gone.Class": [50.0, 5]}
        for known in (times, {}):
            cut = ci_tests.shards(tests, 3, known)
            self.assertEqual(sorted(map(id, (t for part in cut for t in part))), sorted(map(id, tests)))
            for part in cut:
                self.assertEqual(part, [t for t in tests if t in part])

    def test_a_class_stays_whole_and_the_slowest_is_alone(self):
        tests = self.suite()
        times = {ci_tests.unit(tests[0]): [100.0, 3]}
        cut = ci_tests.shards(tests, 2, times | {ci_tests.unit(t): [1.0, 1] for t in tests[3:]})
        self.assertIn([ci_tests.unit(t) for t in tests[:3]], [[ci_tests.unit(t) for t in part] for part in cut])

    def test_the_timings_file_is_read_back_from_a_log(self):
        log = 'x\ttests\t2026 shard-times: {"a.B": [1.234, 2]}\nshard-times: {"c.D": [3, 1]}\n'
        self.assertEqual(json.loads(ci_tests.times_from_log(log)), {"a.B": [1.23, 2], "c.D": [3, 1]})


if __name__ == "__main__":
    unittest.main()
