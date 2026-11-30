"""render.chrome: a finished render is kept when only Chrome's own shutdown ran late; anything else is a failure."""
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from aidaily import render as R


def fake(*outcomes):
    """subprocess.run stand-in: each call takes the next (returncode, stderr, writes_file) and writes the screenshot."""
    calls = []

    def run(cmd, **kw):
        rc, err, writes = outcomes[len(calls)]
        calls.append(cmd)
        shot = next((a.split("=", 1)[1] for a in cmd if a.startswith("--screenshot=")), None)
        if writes and shot:
            Path(shot).write_bytes(b"\x89PNG data")
        return subprocess.CompletedProcess(cmd, rc, "<html></html>" if writes else "", err)
    return run, calls


class Chrome(unittest.TestCase):
    def shot(self, *outcomes, tries=2):
        with tempfile.TemporaryDirectory() as d:
            png = Path(d) / "p.png"
            png.write_bytes(b"stale from an earlier call")
            run, calls = fake(*outcomes)
            with mock.patch.object(R.subprocess, "run", run):
                try:
                    R.chrome([f"--screenshot={png}", "file:///x.html"], out=png, tries=tries)
                    return "ok", len(calls), png.read_bytes()
                except subprocess.CalledProcessError as e:
                    return "raised", len(calls), e.stderr

    def test_a_clean_exit_is_kept(self):
        self.assertEqual(self.shot((0, "", True))[:2], ("ok", 1))

    def test_a_late_teardown_after_the_screenshot_is_kept(self):
        got = self.shot((2, "[ERROR] Teardown watchdog expired; recording dump and terminating.", True))
        self.assertEqual(got, ("ok", 1, b"\x89PNG data"))

    def test_a_crash_is_retried_and_then_raised(self):
        self.assertEqual(self.shot((2, "SIGABRT", False), (0, "", True))[:2], ("ok", 2))
        self.assertEqual(self.shot((2, "SIGABRT", False), (2, "SIGABRT", False))[:2], ("raised", 2))

    def test_a_teardown_message_without_the_file_is_still_a_failure(self):
        # the stale file of an earlier call is removed first, so it cannot pass for this call's work
        got = self.shot((2, "Teardown watchdog expired", False), (2, "Teardown watchdog expired", False))
        self.assertEqual(got[:2], ("raised", 2))

    def test_a_non_zero_exit_with_a_file_but_another_error_is_a_failure(self):
        self.assertEqual(self.shot((2, "GPU process crashed", True), (2, "GPU process crashed", True))[:2], ("raised", 2))

    def test_a_dom_dump_needs_its_text(self):
        run, _ = fake((2, "Teardown watchdog expired", True))
        with mock.patch.object(R.subprocess, "run", run):
            self.assertEqual(R.chrome(["--dump-dom", "file:///x.html"]), "<html></html>")


if __name__ == "__main__":
    unittest.main()
