"""Scorecard checks for area K (code health): 11a, 11b, 11c.

Each check is fn(ctx) -> (met, evidence); ctx has posts, root, live (network reads only when True) and now. Read-only,
deterministic and offline unless live. tests/test_code_health.py runs the same helpers on the real cases.
"""
import ast
import json
import re
import urllib.request
from pathlib import Path


def main_guard_violations(source):
    """Names of the classes and functions defined after the module's `if __name__ == "__main__"` block: unittest.main()
    has already run and exited by then, so running the file directly never reaches them (tests/test_liveness.py, 2 Dec 2026:
    FeedSlots, the alarm tests for the empty 07:00 slot)."""
    body = ast.parse(source).body
    guards = [i for i, n in enumerate(body) if isinstance(n, ast.If) and ast.unparse(n.test).replace("'", '"') in
              ('__name__ == "__main__"', '"__main__" == __name__')]
    if not guards:
        return []
    return [n.name for n in body[guards[0] + 1:] if isinstance(n, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef))]


def _is_skip(node):
    """True for @unittest.skip("..."), @skip("..."), @pytest.mark.skip and @unittest.skip bare: the unconditional
    forms. skipIf and skipUnless depend on something that can change (a tool on the runner) and are fine."""
    if isinstance(node, ast.Call):
        node = node.func
    return (isinstance(node, ast.Attribute) and node.attr == "skip") or (isinstance(node, ast.Name) and node.id == "skip")


def permanent_skips(source):
    """"Class.test" for every test that can never run: an unconditional skip decorator, or a body that starts by calling
    self.skipTest(...) with nothing before it (tests/test_desk.py: the complete-the-headline test sat skipped for good)."""
    out = []

    def visit(node, owner):
        for n in ast.iter_child_nodes(node):
            if isinstance(n, ast.ClassDef):
                if any(_is_skip(d) for d in n.decorator_list):
                    out.append(n.name)
                visit(n, n.name)
            elif isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)):
                first = n.body[0] if n.body else None
                if first is not None and isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant):
                    first = n.body[1] if len(n.body) > 1 else None  # a docstring
                first_call = isinstance(first, ast.Expr) and isinstance(first.value, ast.Call) and \
                    isinstance(first.value.func, ast.Attribute) and first.value.func.attr == "skipTest"
                if any(_is_skip(d) for d in n.decorator_list) or first_call:
                    out.append(f"{owner}.{n.name}" if owner else n.name)

    visit(ast.parse(source), "")
    return out


def _test_files(root):
    return sorted((Path(root) / "tests").glob("test_*.py"))


def check_11b(ctx):
    bad = []
    for f in _test_files(ctx.root):
        src = f.read_text()
        bad += [f"{f.name}: {n} defined after __main__" for n in main_guard_violations(src)]
        bad += [f"{f.name}: {n} is skipped for good" for n in permanent_skips(src)]
    if bad:
        return False, "; ".join(bad[:6]) + (f" (+{len(bad) - 6} more)" if len(bad) > 6 else "")
    return True, f"{len(_test_files(ctx.root))} test files: no class after a __main__ guard, no unconditional skip"


PIP = re.compile(r"\bpip3?\s+install\b[^\n]*")
NPM = re.compile(r"\bnpm\s+(?:install|i|add)\b[^\n]*")


def install_problems(name, text):
    """Third-party installs in one workflow or script that nothing checks: pip without --require-hashes (or without a
    requirements file that has the hashes), a pip line that carries on after failing, npm install (any form but npm ci)."""
    out = []
    for n, line in enumerate(text.splitlines(), 1):
        code = line.split("#", 1)[0] if not re.search(r"""["'].*#.*["']""", line) else line
        if PIP.search(code):
            if "--require-hashes" not in code:
                out.append(f"{name}:{n} pip install without --require-hashes")
            if re.search(r"\|\|\s*(echo|true|:)", code):
                out.append(f"{name}:{n} pip install fails open")
        if NPM.search(code):
            out.append(f"{name}:{n} npm install (not npm ci from a lock)")
        if re.search(r"\b(curl|wget)\b[^\n|]*\|\s*(sudo\s+)?(ba)?sh\b", code):
            out.append(f"{name}:{n} pipes a download into a shell")
    return out


def check_11c(ctx):
    root = Path(ctx.root)
    problems = []
    files = sorted((root / ".github" / "workflows").glob("*.yml")) + sorted((root / "scripts").glob("*.sh"))
    for f in files:
        problems += install_problems(f.relative_to(root).as_posix(), f.read_text())
    for req in sorted(root.glob("requirements*.txt")):
        text = req.read_text()
        pins = re.findall(r"(?m)^[A-Za-z0-9_.-]+==", text)
        if len(pins) and text.count("--hash=sha256:") < len(pins):
            problems.append(f"{req.name}: a pin without a hash")
    locks = sorted((root / "tools").glob("*/package-lock.json"))
    uses_ci = any(re.search(r"\bnpm\s+ci\b", f.read_text()) for f in files)
    if uses_ci and not locks:
        problems.append("npm ci used but no tools/*/package-lock.json")
    for lock in locks:
        for path, meta in json.loads(lock.read_text()).get("packages", {}).items():
            if path and not str(meta.get("integrity", "")).startswith("sha512-"):
                problems.append(f"{lock.relative_to(root).as_posix()}: {path} has no sha512 integrity")
    if problems:
        return False, "; ".join(problems[:6]) + (f" (+{len(problems) - 6} more)" if len(problems) > 6 else "")
    return True, f"{len(files)} workflows and scripts: every pip install by hash and failing closed, npm only through ci from {len(locks)} lock(s) with integrity"


def check_11a(ctx):
    """The local pre-push run (check.sh) uses the CI topology: the same entry point, the same shard count, the same shards.
    Whether the two *agree* is only provable over time, so without live history this stays unmet."""
    root = Path(ctx.root)
    sh = (root / "check.sh").read_text()
    ci = (root / ".github" / "workflows" / "ci.yml").read_text()
    local_count = re.search(r'ci_tests\.py\s+"\$i"\s+(\d+)', sh)
    local_shards = re.search(r"for i in ([0-9 ]+); do python3 scripts/ci_tests\.py", sh)
    ci_shards = re.search(r"shard:\s*\[([0-9, ]+)\]", ci)
    ci_count = re.search(r"coverage\.py run \$\{\{ matrix\.shard \}\} (\d+)", ci)
    gaps = []
    if not (local_count and local_shards and ci_shards and ci_count):
        gaps.append("could not read the shard setup from check.sh or ci.yml")
    else:
        if local_count.group(1) != ci_count.group(1):
            gaps.append(f"check.sh runs {local_count.group(1)} shards, CI {ci_count.group(1)}")
        if sorted(local_shards.group(1).split()) != sorted(x.strip() for x in ci_shards.group(1).split(",")):
            gaps.append("check.sh and CI run different shard numbers")
    ci_py = (root / "scripts" / "ci_tests.py").read_text()
    for need in ("def tree_state", "def config_leak", "def global_leaks", "def env_leaks"):
        if need not in ci_py:
            gaps.append(f"scripts/ci_tests.py lacks {need}")
    if gaps:
        return False, "; ".join(gaps)
    topo = f"check.sh and ci.yml run the same {ci_count.group(1)} shards of scripts/ci_tests.py with the same leak guards"
    if not ctx.live:
        return False, topo + "; whether they give the same result needs the CI run history (live), not read here"
    try:
        req = urllib.request.Request("https://api.github.com/repos/Keremozdemirra/news/actions/workflows/ci.yml/runs?branch=main&per_page=10&status=completed",
                                     headers={"Accept": "application/vnd.github+json", "User-Agent": "boardread scorecard"})
        with urllib.request.urlopen(req, timeout=20) as r:
            runs = json.loads(r.read())["workflow_runs"]
    except Exception as e:
        return False, topo + f"; CI history not readable ({type(e).__name__})"
    bad = [x["run_number"] for x in runs if x["conclusion"] != "success"]
    if len(runs) < 10 or bad:
        return False, topo + f"; last {len(runs)} completed ci runs on main, red: {bad or 'fewer than 10'}"
    return True, topo + "; the last 10 completed ci runs on main are green"


CHECKS = {"11a": check_11a, "11b": check_11b, "11c": check_11c}
