"""The watch beside the video steps (scripts/resource_watch.sh): it prints what the runner has left, and below the floor it ends the
largest build process, never one of the runner's own."""
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def watch(free_kb):
    with tempfile.TemporaryDirectory() as tmp:
        ps = Path(tmp) / "ps"
        ps.write_text("#!/bin/sh\nprintf '11 9000000 Runner.Worker\\n33 500000 python3\\n22 4000000 ffmpeg\\n'\n")
        ps.chmod(0o755)
        mem = Path(tmp) / "meminfo"
        mem.write_text(f"MemTotal: 16000000 kB\nMemAvailable: {free_kb} kB\n")
        env = dict(os.environ, PATH=f"{tmp}{os.pathsep}{os.environ['PATH']}", WATCH_MEMINFO=str(mem), WATCH_ONCE="1",
                   WATCH_DISK_FLOOR_MB="0", WATCH_KILL="echo ENDED")
        return subprocess.run(["bash", str(ROOT / "scripts" / "resource_watch.sh")], env=env, capture_output=True, text=True,
                              check=True, timeout=30).stdout


class Watch(unittest.TestCase):
    def test_with_memory_to_spare_it_only_reports(self):
        out = watch(8_000_000)
        self.assertIn("memory free 7812 MB", out)
        self.assertIn("22 4000000 ffmpeg", out)
        self.assertNotIn("ENDED", out)

    def test_below_the_floor_the_largest_build_process_ends_and_the_runner_is_left_alone(self):
        out = watch(500_000)
        self.assertIn("::warning::runner low on memory", out)
        self.assertEqual([line for line in out.splitlines() if line.startswith("ENDED")], ["ENDED 22"])

    def test_both_video_steps_start_it(self):
        text = (ROOT / ".github" / "workflows" / "publish.yml").read_text()
        self.assertEqual(text.count("scripts/resource_watch.sh &"), 2)


if __name__ == "__main__":
    unittest.main()
