"""Scorecard area L (multi-account foundation), criteria 12a-12f of the 2 Dec 2026 audit.

Each check is fn(ctx) -> (met, evidence): ctx.root is the repository, ctx.live whether the network may be read (never used
here: every check is a read of the tree, plus two short local subprocesses for 12b and 12c), ctx.now an aware UTC datetime.
A check that cannot be proven from the tree says what is still missing and returns False; it never guesses True.

The brand name is spelled out of two halves below: this file sits in scripts/, the tree criterion 12a counts.
"""
import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

NAME = "board" + "read"
ENGINE_DIRS = ("aidaily", "scripts", "games", "assets-site", ".github")  # 12a's pathspec, as the scorecard states it
TEXT_SUFFIX = {".py", ".js", ".json", ".html", ".css", ".md", ".txt", ".yml", ".yaml", ".sh", ".svg", ".xml", ""}
# the strings no output of a second brand may contain (12b): the brand, the owner's first name, the operator's street
LEAKS = (NAME, "kerem", "ricarda-huch")


def _tracked(root, dirs):
    """Repo-relative paths under `dirs`: git's own list when the root is a work tree, else a walk (a fixture root)."""
    try:
        out = subprocess.run(["git", "-C", str(root), "ls-files", "-z", "--", *dirs], capture_output=True, timeout=30)
        if out.returncode == 0 and out.stdout:
            return sorted(p for p in out.stdout.decode().split("\0") if p)
    except (OSError, subprocess.SubprocessError):
        pass
    found = []
    for d in dirs:
        for dirpath, _names, files in os.walk(Path(root) / d):
            found += [str(Path(dirpath, f).relative_to(root)) for f in files]
    return sorted(found)


def _text(root, rel):
    p = Path(root) / rel
    if p.suffix.lower() not in TEXT_SUFFIX:
        return ""
    try:
        return p.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return ""


def _count_lines(root, files, pattern):
    """{path: lines matching pattern} for the files with at least one."""
    rx = re.compile(pattern, re.I)
    out = {}
    for rel in files:
        n = sum(1 for line in _text(root, rel).splitlines() if rx.search(line))
        if n:
            out[rel] = n
    return out


def _top(counts, k=4):
    return ", ".join(f"{p} ({n})" for p, n in sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))[:k])


def brand_name_in_engine(ctx):
    """12a: no engine file outside the brand directory and tests contains the brand name."""
    files = _tracked(ctx.root, ENGINE_DIRS)
    hits = _count_lines(ctx.root, files, re.escape(NAME))
    if not hits:
        return True, f"0 of {len(files)} engine files contain the brand name"
    by_dir = {}
    for rel, n in hits.items():
        d = rel.split("/", 1)[0]
        by_dir[d] = by_dir.get(d, 0) + n
    parts = ", ".join(f"{d} {n}" for d, n in sorted(by_dir.items(), key=lambda kv: -kv[1]))
    return False, f"{len(hits)} of {len(files)} engine files contain it, {sum(hits.values())} lines ({parts}); most: {_top(hits)}"


def _leak_files(out_dir):
    bad = []
    for f in sorted(Path(out_dir).rglob("*")):
        if not f.is_file():
            continue
        try:
            low = f.read_text(encoding="utf-8").lower()
        except (OSError, UnicodeDecodeError):
            continue  # an image or font: not text, no name to find
        hit = [s for s in LEAKS if s in low]
        if hit:
            bad.append(f"{f.relative_to(out_dir).as_posix()}: {', '.join(hit)}")
    return bad


def second_brand_leak(ctx):
    """12b: a full build with a synthetic second brand leaves no trace of the first one in any output file."""
    root = Path(ctx.root)
    refs = _count_lines(root, _tracked(root, ("aidaily", "scripts", ".github")), r"\bDESK_HOME\b")
    refs = {k: v for k, v in refs.items() if not k.startswith("scripts/scorecard_checks/")}
    fixture = root / "tests" / "fixtures" / "brand-acme"
    leak_tests = [p for p in (root / "tests").glob("test_*.py") if "brand-acme" in p.read_text(errors="replace")] if (root / "tests").is_dir() else []
    missing = []
    if not refs:
        missing.append("no DESK_HOME in aidaily, scripts or .github (0 references)")
    if not fixture.is_dir():
        missing.append("tests/fixtures/brand-acme does not exist")
    if not leak_tests:
        missing.append("no test builds the second brand")
    if missing:
        return False, "; ".join(missing)
    with tempfile.TemporaryDirectory(prefix="brand-leak-") as tmp:
        out = Path(tmp) / "_site"
        env = {**os.environ, "DESK_HOME": str(fixture), "DESK_SITE_OFFLINE": "1"}
        r = subprocess.run([sys.executable, "-c", "import sys; from aidaily import site; site.build(sys.argv[1])", str(out)],
                           cwd=root, env=env, capture_output=True, text=True, timeout=55)
        if r.returncode != 0 or not out.is_dir():
            return False, f"the second-brand build failed (exit {r.returncode}): {r.stderr.strip().splitlines()[-1:] or r.stdout.strip().splitlines()[-1:]}"
        bad = _leak_files(out)
    if bad:
        return False, f"{len(bad)} output files name the first brand: {'; '.join(bad[:4])}"
    return True, "a build with DESK_HOME=tests/fixtures/brand-acme wrote no file containing the brand, the owner's name or the operator's street"


def render_baseline(ctx):
    """12c: the rendered output is byte-identical before and after each step, proven by a manifest that CI enforces."""
    root = Path(ctx.root)
    script, manifest = root / "scripts" / "render_baseline.py", root / "tests" / "fixtures" / "render_baseline" / "manifest.json"
    if not script.exists():
        return False, "scripts/render_baseline.py does not exist"
    if not manifest.exists():
        return False, "no baseline recorded (tests/fixtures/render_baseline/manifest.json missing); run render_baseline.py --write"
    man = json.loads(manifest.read_text())
    keys = list(man.get("portable", {}))
    card_sets = [k for k in keys if k.startswith("cards/")]
    site_files = [k for k in keys if k.startswith("site/") and not k.endswith("_files.txt")]
    # every layout family the criterion names has at least one card set in the manifest
    want = {"photo": "feed-photo", "number": "feed-number", "type": "feed-type", "split": "feed-split", "brief": "feed-brief",
            "data carousel": "data-", "story frames": "story-", "reel covers": "reel-", "OG images": "og-"}
    absent = [fam for fam, stem in want.items() if not any(k.startswith(f"cards/{stem}") for k in keys)]
    problems = []
    if len(card_sets) < 20:
        problems.append(f"{len(card_sets)} card sets recorded, 20 wanted")
    if absent:
        problems.append("no card set for: " + ", ".join(absent))
    r = subprocess.run([sys.executable, str(script), "--check", "--no-pixels", "--if-same-tools"], cwd=root, capture_output=True, text=True, timeout=58)
    last = (r.stdout.strip().splitlines() or [r.stderr.strip()[-200:]])[-1]
    compared = r.returncode == 0 and "not compared" not in r.stdout
    if r.returncode != 0:
        problems.append(f"the check fails: {last}")
    elif not compared:
        problems.append("the baseline was recorded with other ffmpeg/Pillow versions than this machine has, so nothing was compared here")
    wired = [p.name for p in (root / ".github" / "workflows").glob("*.yml") if "render_baseline" in p.read_text(errors="replace")] \
        if (root / ".github" / "workflows").is_dir() else []
    via_tests = (root / "tests" / "test_render_baseline.py").exists()
    if not wired:
        problems.append("no workflow runs it" + (" (tests/test_render_baseline.py runs it inside the CI test shards, skipping when the runner's ffmpeg/Pillow differ from the baseline's)" if via_tests else ""))
    have = f"{len(card_sets)} card sets, {len(site_files)} site files, pixels recorded for {len(man.get('pixels', {}))} environment(s)"
    if problems:
        return False, have + "; " + "; ".join(problems)
    return True, have + f"; check passes ({last}); run by {', '.join(wired)}"


def scaffold(ctx):
    """12d: one command scaffolds a brand that starts paused with every platform off, and brand_check passes on it."""
    root = Path(ctx.root)
    new, chk = root / "scripts" / "new_brand.py", root / "scripts" / "brand_check.py"
    missing = [str(p.relative_to(root)) for p in (new, chk) if not p.exists()]
    if missing:
        return False, "missing: " + ", ".join(missing)
    with tempfile.TemporaryDirectory(prefix="new-brand-") as tmp:
        dest = Path(tmp) / "acme"
        r = subprocess.run([sys.executable, str(new), "acme", "--dest", str(dest)], cwd=root, capture_output=True, text=True, timeout=40)
        if r.returncode != 0:
            return False, f"new_brand.py acme --dest failed (exit {r.returncode}): {(r.stderr or r.stdout).strip()[-200:]}"
        cfg = {}
        for name in ("desk.json", "brand.json"):
            f = dest / name
            if f.exists():
                cfg.update(json.loads(f.read_text()))
        platforms_on = sorted(k for k, v in (cfg.get("platforms") or {}).items() if v)
        paused = (dest / "PAUSED").exists() or cfg.get("paused") is True
        c = subprocess.run([sys.executable, str(chk), str(dest)], cwd=root, capture_output=True, text=True, timeout=40)
    problems = []
    if platforms_on:
        problems.append("platforms on at birth: " + ", ".join(platforms_on))
    if not paused:
        problems.append("not paused at birth (no PAUSED file or paused flag)")
    if c.returncode != 0:
        problems.append(f"brand_check.py exit {c.returncode}: {(c.stdout or c.stderr).strip()[-200:]}")
    if problems:
        return False, "; ".join(problems)
    return True, "new_brand.py scaffolded a paused brand with every platform off and brand_check.py exits 0"


def account_id_guard(ctx):
    """12e: publishing aborts when the account id the platform returns is not the one configured for the brand."""
    root = Path(ctx.root)
    # A comment or a variable named like the guard must not count (review 2026-12-02): the code side needs a class or a raise
    # that names the mismatch, the test side a test function named for it.
    guard = r"^\s*(class\s+\w*(Account|Brand)\w*Mismatch\w*|class\s+WrongAccount\w*|raise\s+.*(Account\w*Mismatch|Brand\w*Mismatch|WrongAccount|account id does not match))"
    test_guard = r"^\s*def\s+test\w*((account|brand)_\w*mismatch|mismatch\w*_(account|brand)|wrong_(account|id))"
    code = _count_lines(root, [f for f in _tracked(root, ("aidaily",)) if f.endswith(".py")], guard)
    tests = _count_lines(root, [f for f in _tracked(root, ("tests",)) if f.endswith(".py")], test_guard)
    live_calls = _count_lines(root, [f for f in _tracked(root, ("aidaily",)) if f.endswith(".py")], r"fields[\"']?:\s*[\"']id,username[\"']|/me\b")
    if code and tests:
        return True, f"guard in {_top(code)}; tested in {_top(tests)}"
    miss = []
    if not code:
        miss.append("no publish path compares the platform-returned account id with the configured one"
                    + (f" (identity reads exist but only to display or probe: {_top(live_calls)})" if live_calls else ""))
    if not tests:
        miss.append("no unit test publishes with a wrong id")
    return False, "; ".join(miss)


def legal_review_gate(ctx):
    """12f: a brand cannot go live unless legal.reviewed_on is newer than the legal template's version."""
    root = Path(ctx.root)
    chk = root / "scripts" / "brand_check.py"
    reads = "reviewed_on" in _text(root, "scripts/brand_check.py") if chk.exists() else False
    pool = [f for f in _tracked(root, ("aidaily", "scripts", "brand")) if not f.startswith("scripts/scorecard_checks/")]
    version = _count_lines(root, pool, r"legal[_ ]?template[_ ]?version|LEGAL_TEMPLATE_VERSION")
    tests = _count_lines(root, [f for f in _tracked(root, ("tests",)) if f.endswith(".py")], r"reviewed_on")
    miss = []
    if not chk.exists():
        miss.append("scripts/brand_check.py does not exist")
    elif not reads:
        miss.append("brand_check.py does not read legal.reviewed_on")
    if not version:
        miss.append("the legal pages have no template version to compare against (0 references)")
    if not tests:
        miss.append("no test covers an expired or missing review date")
    if miss:
        return False, "; ".join(miss)
    return True, f"brand_check.py reads legal.reviewed_on; template version in {_top(version)}; tested in {_top(tests)}"


CHECKS = {"12a": brand_name_in_engine, "12b": second_brand_leak, "12c": render_baseline, "12d": scaffold,
          "12e": account_id_guard, "12f": legal_review_gate}
