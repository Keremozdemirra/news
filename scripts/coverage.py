"""Line coverage of aidaily/ with the standard library (sys.monitoring, Python 3.12+): no package to install.

    python3 scripts/coverage.py run SHARD COUNT OUT.json      one CI shard of the tests, recording the lines they run
    python3 scripts/coverage.py report OUT.json... [--floor N] [--table]

Each line is recorded once and then switched off, so the suite runs at nearly its own speed. Code the tests start in a
subprocess (`python3 -m aidaily ...`) is not seen. `report` merges the shards and fails below the floor (percent).
"""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PKG = ROOT / "aidaily"


def executable(path):
    """Line numbers that hold code, from the compiled module and every function and class in it."""
    lines, todo = set(), [compile(path.read_text(), str(path), "exec")]
    while todo:
        code = todo.pop()
        lines |= {ln for _, _, ln in code.co_lines() if ln}
        todo += [c for c in code.co_consts if hasattr(c, "co_lines")]
    return lines


def run(shard, count, out):
    mon, tool = sys.monitoring, sys.monitoring.COVERAGE_ID
    hits, prefix = {}, str(PKG) + "/"

    def line(code, ln):
        if code.co_filename.startswith(prefix):
            hits.setdefault(code.co_filename, set()).add(ln)
        return mon.DISABLE

    mon.use_tool_id(tool, "aidaily-coverage")
    mon.register_callback(tool, mon.events.LINE, line)
    mon.set_events(tool, mon.events.LINE)
    sys.path.insert(0, str(ROOT / "scripts"))
    import ci_tests
    try:
        code = ci_tests.main(shard, count)
    finally:
        mon.set_events(tool, 0)
        mon.free_tool_id(tool)
        Path(out).write_text(json.dumps({str(Path(f).relative_to(ROOT)): sorted(v) for f, v in hits.items()}))
    return code


def report(files, floor=None, table=False):
    hit = {}
    for f in files:
        for name, lines in json.loads(Path(f).read_text()).items():
            hit.setdefault(name, set()).update(lines)
    rows, run_n, all_n = [], 0, 0
    for path in sorted(PKG.glob("*.py")):
        name = str(path.relative_to(ROOT))
        ex = executable(path)
        got = len(ex & hit.get(name, set()))
        run_n, all_n = run_n + got, all_n + len(ex)
        rows.append((name, got, len(ex)))
    total = 100 * run_n / all_n
    if table:
        print("| module | lines | covered |\n|---|---:|---:|")
        for name, got, n in sorted(rows, key=lambda r: r[1] / max(r[2], 1)):
            print(f"| `{name}` | {n} | {100 * got / max(n, 1):.0f}% |")
        print(f"| **all** | {all_n} | {total:.1f}% |")
    else:
        print(f"coverage: {run_n}/{all_n} lines of aidaily/ ({total:.1f}%)")
    if floor is not None and total < floor:
        print(f"::error::coverage {total:.1f}% is below the floor of {floor}%")
        return 1
    return 0


if __name__ == "__main__":
    a = sys.argv[1:]
    if a[0] == "run":
        sys.exit(run(int(a[1]), int(a[2]), a[3]))
    floor = float(a[a.index("--floor") + 1]) if "--floor" in a else None
    files = [x for i, x in enumerate(a[1:], 1) if not x.startswith("--") and a[i - 1] != "--floor"]
    sys.exit(report(files, floor, "--table" in a))
