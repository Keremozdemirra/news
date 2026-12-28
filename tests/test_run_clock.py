"""28 Dec 2026, 17:50 and 18:11 UTC: the Short step ran into the job's 15-minute limit and took Trial Reel, Games, Health and Commit
with it, and no log survived. The video steps now end on their own, and no build starts that cannot finish."""
import os
import re
import subprocess
import tempfile
import textwrap
import time
import unittest
from pathlib import Path
from unittest import mock

from aidaily import desk, shorts


def steps():
    text = (desk.HERE / ".github" / "workflows" / "publish.yml").read_text()
    return {part.split("\n", 1)[0].strip(): part for part in re.split(r"\n      - name: ", text)[1:]}


class Workflow(unittest.TestCase):
    def test_the_video_steps_have_their_own_limits_and_never_stop_the_run(self):
        got = steps()
        for name in ("YouTube Short", "Trial Reel"):
            self.assertIn("timeout-minutes:", got[name])
            self.assertIn("continue-on-error: true", got[name])
        self.assertIn("DESK_JOB_END", got["Clock"])
        self.assertIn("if: always()", got["Commit"])                   # what a stopped step saved to state/ is committed


def run_step(name, left, built=True):
    """The step's own shell script, run with stand-ins for every command it calls. Returns (exit code, output, calls)."""
    script = textwrap.dedent(steps()[name].split("        run: |\n", 1)[1].split("\n      #", 1)[0])
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        (root / "bin").mkdir()
        (root / "scripts").mkdir()
        (root / "media").mkdir()
        log = 'echo "$(basename "$0") $*" >> calls\n'
        fake = {"bin/python3": log + ("" if built else 'case "$*" in *"trial build"*) exit 1;; esac\n'), "bin/git": log,
                "bin/timeout": 'echo "timeout $3" >> calls\nshift 3\nexec "$@"\n'}
        fake.update({f"scripts/{n}": log for n in ("ensure-tools.sh", "media.sh", "commit.sh")})
        fake["scripts/resource_watch.sh"] = ""   # beside the step, not one of its commands; ends at once, as a dead watch would
        for path, body in fake.items():
            (root / path).write_text("#!/bin/bash\n" + body)
            (root / path).chmod(0o755)
        env = {"PATH": f"{root / 'bin'}:/usr/bin:/bin", "DESK_JOB_END": str(int(time.time()) + left)}
        got = subprocess.run(["bash", "-eo", "pipefail", "-c", script], cwd=root, env=env, capture_output=True, text=True)
        calls = (root / "calls").read_text().splitlines() if (root / "calls").exists() else []
        return got.returncode, got.stdout + got.stderr, calls


class Steps(unittest.TestCase):
    def test_a_short_that_was_due_and_built_nothing_leaves_the_reel_its_time(self):
        code, out, calls = run_step("YouTube Short", 600)
        self.assertEqual(code, 0, out)
        self.assertIn("python3 -m aidaily shorts run", calls)
        code, out, calls = run_step("Trial Reel", 550)     # 18:38 UTC, 28 Dec: the Short step ended after 50 s, the Reel went on to build
        self.assertEqual(code, 0, out)
        self.assertIn("python3 -m aidaily trial build", calls)
        limit = calls[calls.index("python3 -m aidaily trial build") - 1]
        self.assertTrue(limit.startswith("timeout ") and 500 < int(limit.split()[1]) <= 550, limit)

    def test_every_command_of_both_steps_ends_with_the_job(self):
        for name in ("YouTube Short", "Trial Reel"):
            _, _, calls = run_step(name, 300)
            for i, call in enumerate(calls):
                if call.startswith(("python3 ", "ensure-tools.sh")):
                    self.assertTrue(calls[i - 1].startswith("timeout "), (name, call))

    def test_with_under_a_minute_left_the_step_says_so_and_starts_nothing(self):
        for name in ("YouTube Short", "Trial Reel"):
            code, out, calls = run_step(name, 40)
            self.assertEqual((code, calls), (0, []))
            self.assertIn("step skipped", out)


class Clock(unittest.TestCase):
    def test_time_left(self):
        with mock.patch.dict(os.environ, {"DESK_JOB_END": str(time.time() + 100)}):
            self.assertTrue(90 < shorts.time_left() <= 100)
        with mock.patch.dict(os.environ, clear=True):
            self.assertEqual(shorts.time_left(), float("inf"))


if __name__ == "__main__":
    unittest.main()
