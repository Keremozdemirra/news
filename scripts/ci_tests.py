"""Run one CI shard of the test suite: every Nth test, so the slow render tests spread over the shards.

    python3 scripts/ci_tests.py SHARD COUNT [--local]

Fails when a test skips because a tool is missing (ffmpeg, Chrome, Pillow, Playwright, node): CI installs them all,
so such a skip means the install broke and the tests it guards would otherwise pass without running. --local (check.sh,
a developer's machine without every tool) lets those skips pass.

Fails when a test leaves desk.CONFIG changed: every test of a shard shares one process, so a leaked setting makes later
tests pass or fail for the wrong reason (2 Dec 2026: a fixture left the Instagram slots empty and main was red for
eight pushes while the per-module run on a laptop stayed green). scripts/find_leak.py names the test.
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


def config_leak(root):
    """The desk.json keys whose value in desk.CONFIG is no longer the file's."""
    import json
    from aidaily import desk
    real = json.loads((root / "desk.json").read_text())
    return sorted(k for k in set(real) | set(desk.CONFIG) if real.get(k) != desk.CONFIG.get(k))


def main(shard, count, local=False):
    root = Path(__file__).resolve().parent.parent
    sys.path.insert(0, str(root))
    tests = list(flatten(unittest.defaultTestLoader.discover(str(root / "tests"), top_level_dir=str(root / "tests"))))
    mine = unittest.TestSuite(t for i, t in enumerate(tests) if i % count == shard)
    result = unittest.TextTestRunner(verbosity=1).run(mine)
    for test, why in result.skipped:
        print(f"skipped: {test.id()}: {why}")
    broken = [] if local else [(t, why) for t, why in result.skipped if MISSING_TOOL.search(why)]
    for test, why in broken:
        print(f"::error::{test.id()} skipped for a missing tool: {why}")
    leaked = config_leak(root)
    if leaked:
        print(f"::error::a test left desk.CONFIG changed ({', '.join(leaked)}): run scripts/find_leak.py {shard} {count}")
    return 0 if result.wasSuccessful() and not broken and not leaked else 1


if __name__ == "__main__":
    sys.exit(main(int(sys.argv[1]), int(sys.argv[2]), local="--local" in sys.argv[3:]))
