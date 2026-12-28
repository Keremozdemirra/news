"""Name the tests that leave desk.CONFIG changed, in the order one CI shard runs them.

    python3 scripts/find_leak.py SHARD COUNT

Runs the shard's tests one by one in this process and prints each test after which desk.CONFIG differs from what it
was before that test. A module-level fixture shows as a change at the module's first test and a change back at the next
module's first test; a leak is a change that never comes back (the last line prints what is still changed at the end).
"""
import io
import sys
import unittest
from pathlib import Path


def main(shard, count):
    root = Path(__file__).resolve().parent.parent
    sys.path.insert(0, str(root / "scripts"))
    from ci_tests import config_leak, discovered, load_times, shards
    tests = discovered(root)
    prev = config_leak(root)
    for t in shards(tests, count, load_times())[shard]:
        out, keep = io.StringIO(), (sys.stdout, sys.stderr)
        sys.stdout = sys.stderr = out
        try:
            t.run(unittest.TestResult())
        finally:
            sys.stdout, sys.stderr = keep
        now = config_leak(root)
        if now != prev:
            print(f"{t.id()}: {', '.join(sorted(set(now) ^ set(prev))) or 'values changed again'}")
            prev = now
    print("still changed at the end:", ", ".join(prev) or "nothing")
    return 1 if prev else 0


if __name__ == "__main__":
    sys.exit(main(int(sys.argv[1]), int(sys.argv[2])))
