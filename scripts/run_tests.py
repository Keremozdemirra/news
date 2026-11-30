"""The whole suite in parallel processes, standard library only: exactly the tests `unittest discover -s tests` finds.

    python3 scripts/run_tests.py [-j N] [--slowest K]

The tests are listed with unittest's own loader, then run in units: a module; one class of a module that took longer
than SPLIT seconds last time; one test of such a class that did too (times in tests/.durations.json, ignored by git).
Units start longest first, so the slow render tests do not end up last. A unit that fails is run once more on its own
after the rest, since Chrome and git slow down under a full machine: the rerun decides, and the summary names every
unit that needed one. Exit status 1 when a unit fails twice or cannot be imported, or when fewer tests ran than
discovery listed: a test the runner lost is a failure too.
"""
import json
import os
import re
import subprocess
import sys
import time
import unittest
import threading
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TESTS = ROOT / "tests"
TIMES = TESTS / ".durations.json"
SPLIT = 20.0          # seconds: a module slower than this runs one process per class
# a module that starts Chrome or ffmpeg: at most a quarter of the workers run one at a time, since a loaded machine
# makes Chrome miss its own teardown deadline and exit non-zero after writing the screenshot
HEAVY = re.compile(r"CHROME|\bshoot\(|ffmpeg|sync_playwright")
RAN = re.compile(r"^Ran (\d+) tests? in", re.M)
SKIPPED = re.compile(r"skipped=(\d+)")


def flatten(suite):
    for t in suite:
        if isinstance(t, unittest.TestSuite):
            yield from flatten(t)
        else:
            yield t


def listed():
    """{module: {class: [test method names]}} per test file, loaded as discovery loads it: a TestCase class a module
    imports from another runs in both, and an unimportable module is one entry of its own."""
    sys.path[:0] = [str(TESTS), str(ROOT)]
    loader, out = unittest.TestLoader(), {}
    for f in sorted(TESTS.glob("test_*.py")):
        for t in flatten(loader.loadTestsFromName(f.stem)):
            cls = "*" if type(t).__module__ == "unittest.loader" else type(t).__qualname__
            out.setdefault(f.stem, {}).setdefault(cls, []).append(t._testMethodName)
    return out


def units(tests, known):
    """[(unit name, test count, expected seconds)], longest first."""
    out = []
    for mod, classes in tests.items():
        took = known.get(mod)
        if took is None or took <= SPLIT or "*" in classes or (len(classes) == 1 and len(next(iter(classes.values()))) == 1):
            out.append((mod, sum(map(len, classes.values())), took if took is not None else 1.0))
            continue
        for c, methods in classes.items():
            name = f"{mod}.{c}"
            ctook = known.get(name, took / len(classes))
            if ctook > SPLIT and len(methods) > 1:
                out += [(f"{name}.{m}", 1, known.get(f"{name}.{m}", ctook / len(methods))) for m in methods]
            else:
                out.append((name, len(methods), ctook))
    return sorted(out, key=lambda u: -u[2])


def heavy_modules():
    return {f.stem for f in TESTS.glob("test_*.py") if HEAVY.search(f.read_text())}


def run_one(name, gate=None):
    if gate is not None:
        with gate:
            return run_one(name)
    t0 = time.monotonic()
    # as discovery sees it: from the root (aidaily importable), tests/ first on sys.path, the module's bare name
    env = {**os.environ, "PYTHONPATH": os.pathsep.join(filter(None, [str(TESTS), os.environ.get("PYTHONPATH")]))}
    r = subprocess.run([sys.executable, "-m", "unittest", name], cwd=ROOT, env=env, capture_output=True, text=True)
    out = r.stdout + r.stderr
    ran = RAN.findall(out)
    return {"unit": name, "ok": r.returncode == 0, "ran": int(ran[-1]) if ran else 0,
            "skipped": sum(int(n) for n in SKIPPED.findall(out.rsplit("\nRan ", 1)[-1])) if ran else 0,
            "seconds": time.monotonic() - t0, "output": out}


def main(argv):
    jobs = int(argv[argv.index("-j") + 1]) if "-j" in argv else (os.cpu_count() or 2)
    slowest = int(argv[argv.index("--slowest") + 1]) if "--slowest" in argv else 0
    try:
        known = json.loads(TIMES.read_text())
    except (OSError, ValueError):
        known = {}
    t0 = time.monotonic()
    tests = listed()
    todo = units(tests, known)
    results, heavy = [], heavy_modules()
    gate = threading.Semaphore(max(1, jobs // 4))
    with ThreadPoolExecutor(jobs) as pool:
        for fut in as_completed([pool.submit(run_one, u[0], gate if u[0].split(".")[0] in heavy else None) for u in todo]):
            results.append(fut.result())
    rerun = [r for r in results if not r["ok"]]
    for i, r in enumerate(results):
        if not r["ok"]:
            again = run_one(r["unit"])
            again["rerun"] = True
            results[i] = again
    for r in results:
        if not r["ok"]:
            print(f"\n===== {r['unit']} FAILED (twice) =====\n{r['output'][-6000:]}", flush=True)
    wall = time.monotonic() - t0
    times = dict(known)
    for r in results:
        times[r["unit"]] = round(r["seconds"], 1)
    for prefix in {r["unit"].rsplit(".", 1)[0] for r in results if "." in r["unit"]}:
        # a split module's or class's time is its parts' sum, so the next run splits it the same way
        times[prefix] = round(sum(r["seconds"] for r in results if r["unit"].startswith(prefix + ".")), 1)
        if prefix.count("."):
            mod = prefix.split(".")[0]
            times[mod] = round(sum(r["seconds"] for r in results if r["unit"].startswith(mod + ".")), 1)
    TIMES.write_text(json.dumps(times, indent=1, sort_keys=True) + "\n")
    expected = sum(len(m) for classes in tests.values() for m in classes.values())
    ran, skipped = sum(r["ran"] for r in results), sum(r["skipped"] for r in results)
    bad = sorted(r["unit"] for r in results if not r["ok"])
    if slowest:
        for r in sorted(results, key=lambda r: -r["seconds"])[:slowest]:
            print(f"{r['seconds']:7.1f}s  {r['unit']}")
    print(f"Ran {ran} of {expected} listed tests in {len(results)} processes, {jobs} at a time, in {wall:.1f}s")
    if rerun:
        print("rerun on its own: " + ", ".join(f"{r['unit']} ({'passed' if next(x for x in results if x['unit'] == r['unit'])['ok'] else 'failed again'})" for r in rerun))
    if ran < expected and not bad:
        bad = [f"{expected - ran} listed test(s) did not run"]
    print(f"FAILED: {', '.join(bad)}" if bad else f"OK (skipped={skipped})")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
