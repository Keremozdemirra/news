"""Run one CI shard of the test suite: every Nth test, so the slow render tests spread over the shards.

    python3 scripts/ci_tests.py SHARD COUNT

Fails when a test skips because a tool is missing (ffmpeg, Chrome, Pillow, Playwright, node): CI installs them all,
so such a skip means the install broke and the tests it guards would otherwise pass without running.
"""
import re
import sys
import unittest
from pathlib import Path

MISSING_TOOL = re.compile(r"not installed|needs (ffmpeg|chrome)|no chrome|no browser|ffmpeg draws", re.I)


def flatten(suite):
    for t in suite:
        if isinstance(t, unittest.TestSuite):
            yield from flatten(t)
        else:
            yield t


def main(shard, count):
    root = Path(__file__).resolve().parent.parent
    sys.path.insert(0, str(root))
    tests = list(flatten(unittest.defaultTestLoader.discover(str(root / "tests"), top_level_dir=str(root / "tests"))))
    mine = unittest.TestSuite(t for i, t in enumerate(tests) if i % count == shard)
    result = unittest.TextTestRunner(verbosity=1).run(mine)
    for test, why in result.skipped:
        print(f"skipped: {test.id()}: {why}")
    broken = [(t, why) for t, why in result.skipped if MISSING_TOOL.search(why)]
    for test, why in broken:
        print(f"::error::{test.id()} skipped for a missing tool: {why}")
    return 0 if result.wasSuccessful() and not broken else 1


if __name__ == "__main__":
    sys.exit(main(int(sys.argv[1]), int(sys.argv[2])))
