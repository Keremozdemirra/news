"""Run one CI shard of the test suite. Shards are cut by measured time, so they end at about the same moment.

    python3 scripts/ci_tests.py SHARD COUNT [--local]
    python3 scripts/ci_tests.py SHARD COUNT --list                   the ids of that shard's tests, nothing run
    python3 scripts/ci_tests.py --times LOG > tests/shard_times.json   new timings from a CI log (gh run view ID --log)

A test class is kept whole (its setUpClass runs once) and tests keep discovery order inside a shard. Every class goes,
slowest first, to the shard with the least time so far, by the seconds in tests/shard_times.json. A class the file
does not know counts as the file's average per test: it still runs, in one shard, and the balance is a little off
until the file is refreshed.

Fails when a test skips because a tool is missing (ffmpeg, Chrome, Pillow, Playwright, node): CI installs them all,
so such a skip means the install broke and the tests it guards would otherwise pass without running. --local (check.sh,
a developer's machine without every tool) lets those skips pass.

Fails when a test leaves desk.CONFIG changed: every test of a shard shares one process, so a leaked setting makes later
tests pass or fail for the wrong reason (2 Dec 2026: a fixture left the Instagram slots empty and main was red for
eight pushes while the per-module run on a laptop stayed green). scripts/find_leak.py names the test.

Fails when the shard leaves any other trace in the process or the repository (the same shared-process reasoning):
a file written under the repo that git reports (state/threads-reply-line.json appeared after every suite run once
growth.threads_reply_line was on), a changed working directory, a changed os.environ, or an aidaily module global
(a path, a number, a string, a function) that a test replaced and did not put back. Files git ignores are not counted.
"""
import hashlib
import json
import os
import re
import subprocess
import sys
import time
import types
import unittest
from pathlib import Path

MISSING_TOOL = re.compile(r"not installed|needs (ffmpeg|chrome)|no chrome|no browser|ffmpeg draws", re.I)


TIMES = Path(__file__).resolve().parent.parent / "tests" / "shard_times.json"
DEFAULT_SECONDS = 0.2  # one test's time when there are no timings at all


def unit(test):
    """What moves between shards as one piece: a test class, or the one entry of a module that would not import."""
    cls = type(test)
    return test.id() if cls.__module__ == "unittest.loader" else f"{cls.__module__}.{cls.__qualname__}"


def load_times(path=TIMES):
    """{unit: [seconds, tests]}, or {} without the file."""
    try:
        return json.loads(Path(path).read_text())
    except (OSError, ValueError):
        return {}


def shards(tests, count, times):
    """The tests cut into `count` lists by time. Every test lands in exactly one of them."""
    units = {}
    for t in tests:
        units.setdefault(unit(t), []).append(t)
    known = sum(n for _, n in times.values())
    each = sum(sec for sec, _ in times.values()) / known if known else DEFAULT_SECONDS

    def seconds(name):
        sec, n = times.get(name, (0.0, 0))
        return sec * len(units[name]) / n if n else each * len(units[name])

    load, home = [0.0] * count, {}
    for name in sorted(units, key=lambda u: (-seconds(u), u)):
        i = min(range(count), key=lambda k: (load[k], k))
        home[name], load[i] = i, load[i] + seconds(name)
    return [[t for t in tests if home[unit(t)] == i] for i in range(count)]


def discovered(root):
    sys.path.insert(0, str(root))
    return list(flatten(unittest.defaultTestLoader.discover(str(root / "tests"), top_level_dir=str(root / "tests"))))


class Timed(unittest.TextTestResult):
    """Seconds per unit. The clock runs from one test's end to the next, so class and module fixtures count too."""

    def startTestRun(self):
        super().startTestRun()
        self.times, self.mark = {}, time.monotonic()

    def stopTest(self, test):
        super().stopTest(test)
        now = time.monotonic()
        sec, n = self.times.get(unit(test), (0.0, 0))
        self.times[unit(test)], self.mark = (round(sec + now - self.mark, 3), n + 1), now


def times_from_log(text):
    """The timings file from the "shard-times:" lines of one run's log."""
    out = {}
    for line in text.splitlines():
        _, found, body = line.partition("shard-times: ")
        if found and body.startswith("{"):
            out.update(json.loads(body))
    return "{\n" + ",\n".join(f" {json.dumps(k)}: [{round(v[0], 2)}, {v[1]}]" for k, v in sorted(out.items())) + "\n}\n"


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


def tree_state(root):
    """{path: (git status, sha1 of the content)} for every file git reports as changed or untracked, ignored files
    left out; None when git cannot say (no git, not a checkout). Compared before and after the run, so a developer's own
    uncommitted edits are no leak but a further change to them is."""
    try:
        r = subprocess.run(["git", "status", "--porcelain", "-z", "--untracked-files=all"], cwd=root, capture_output=True, timeout=120)
    except (OSError, subprocess.SubprocessError):
        return None
    if r.returncode:
        return None
    out, parts = {}, r.stdout.decode("utf-8", "surrogateescape").split("\0")
    i = 0
    while i < len(parts):
        entry = parts[i]
        i += 1
        if len(entry) < 4:
            continue
        status, name = entry[:2], entry[3:]
        if status[0] in "RC":  # a rename or copy carries its source as the next field
            i += 1
        f = Path(root) / name
        out[name] = (status, hashlib.sha1(f.read_bytes()).hexdigest() if f.is_file() else "")
    return out


def stray_files(before, after):
    """The paths whose git state or content differs between two tree_state results (none when either is unknown)."""
    if before is None or after is None:
        return []
    return sorted(k for k in set(before) | set(after) if before.get(k) != after.get(k))


# What a test can leave replaced in an aidaily module: a path, a scalar, a function. Containers (CONFIG, caches) are not
# compared here: desk.CONFIG has its own check, and a cache that fills up is not a leak.
GLOBAL_KINDS = (str, int, float, bool, type(None), Path, types.FunctionType, types.BuiltinFunctionType, types.MethodType)


def globals_state():
    """{"module.name": value or id} for the replaceable globals of every aidaily module loaded so far."""
    out = {}
    for mod, ns in list(sys.modules.items()):
        if mod != "aidaily" and not mod.startswith("aidaily."):
            continue
        for k, v in list(vars(ns).items()):
            if not k.startswith("__") and isinstance(v, GLOBAL_KINDS):
                out[f"{mod}.{k}"] = id(v) if isinstance(v, (types.FunctionType, types.BuiltinFunctionType, types.MethodType)) else v
    return out


# Globals the code under test sets itself, so a changed value is its design and no test's leak: site.build points OUT at the
# folder it is writing and the next build points it again.
SET_BY_CODE = {"aidaily.site.OUT"}


def global_leaks(before, after):
    """The globals that existed before the run and are different (or gone) after it. A name first bound during the run
    is a lazy import or a cache, and so is one that was None and filled in (entities._NEVER, outlets._MAP): not replaced values."""
    return sorted(k for k in before if k not in SET_BY_CODE and before[k] is not None and before[k] != after.get(k, object()))


def env_leaks(before, after):
    return sorted(k for k in set(before) | set(after) if before.get(k) != after.get(k))


def main(shard, count, local=False):
    root = Path(__file__).resolve().parent.parent
    mine = unittest.TestSuite(shards(discovered(root), count, load_times())[shard])
    # taken after discovery: importing a test module may set a default on purpose (DESK_SITE_OFFLINE), and that is no test's leak
    tree0, cwd0, env0, globals0 = tree_state(root), os.getcwd(), dict(os.environ), globals_state()
    result = unittest.TextTestRunner(verbosity=1, resultclass=Timed).run(mine)
    print(f"shard-times: {json.dumps(result.times)}", flush=True)
    for test, why in result.skipped:
        print(f"skipped: {test.id()}: {why}")
    broken = [] if local else [(t, why) for t, why in result.skipped if MISSING_TOOL.search(why)]
    for test, why in broken:
        print(f"::error::{test.id()} skipped for a missing tool: {why}")
    leaked = config_leak(root)
    if leaked:
        print(f"::error::a test left desk.CONFIG changed ({', '.join(leaked)}): run scripts/find_leak.py {shard} {count}")
    problems = []
    if stray := stray_files(tree0, tree_state(root)):
        problems.append(f"a test wrote into the repository ({', '.join(stray[:8])}): run it alone and look at git status")
    if os.getcwd() != cwd0:
        problems.append(f"a test left the working directory at {os.getcwd()}, not {cwd0}")
    if changed := env_leaks(env0, dict(os.environ)):
        problems.append(f"a test left os.environ changed ({', '.join(changed[:8])})")
    if replaced := global_leaks(globals0, globals_state()):
        problems.append(f"a test left aidaily globals replaced ({', '.join(replaced[:8])}): a mock.patch that was never stopped")
    for line in problems:
        print(f"::error::{line}")
    return 0 if result.wasSuccessful() and not broken and not leaked and not problems else 1


if __name__ == "__main__":
    if sys.argv[1] == "--times":
        sys.stdout.write(times_from_log(Path(sys.argv[2]).read_text()))
        sys.exit(0)
    if "--list" in sys.argv[3:]:
        for t in shards(discovered(TIMES.parent.parent), int(sys.argv[2]), load_times())[int(sys.argv[1])]:
            print(t.id())
        sys.exit(0)
    sys.exit(main(int(sys.argv[1]), int(sys.argv[2]), local="--local" in sys.argv[3:]))
