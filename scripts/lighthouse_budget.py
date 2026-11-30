#!/usr/bin/env python3
"""Lighthouse budget (E058) on a built site: the front page and the newest article that is meant to be indexed.

  python3 scripts/lighthouse_budget.py [DIR]

Serves DIR (default _site) on 127.0.0.1, runs the pinned Lighthouse CLI through npx against the installed Chrome
(CHROME_PATH, or google-chrome on PATH) with its default mobile settings, and exits 1 with one line per page and number
over budget. A noindex article is passed over: Lighthouse scores the robots tag it carries on purpose as an SEO failure.
Measured on 2026-11-30 against a local build: every category 1.0, LCP about 1.5 s, CLS 0.001, TBT 0, 260-280 KB per page.
The budget leaves room above those numbers for a slower runner, so only a real regression fails.
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import webcheck  # noqa: E402  the same local server the browser checks use

LIGHTHOUSE = "lighthouse@13.6.0"
SCORES = {"performance": 0.90, "accessibility": 0.95, "best-practices": 0.95, "seo": 0.95}
METRICS = {"largest-contentful-paint": (2500, "ms"), "cumulative-layout-shift": (0.1, ""),
           "total-blocking-time": (200, "ms"), "total-byte-weight": (600_000, "bytes")}


def indexable_article(site):
    """The newest /s/<id>/ page without a noindex robots tag, or None."""
    d = Path(site) / "s"
    for page in sorted(d.glob("*/index.html"), reverse=True) if d.is_dir() else []:
        if 'name="robots" content="noindex"' not in page.read_text(errors="replace"):
            return f"/s/{page.parent.name}/"
    return None


def verdict(path, report):
    """Lines for every category score and metric over budget in one Lighthouse JSON report."""
    out = []
    for cat, floor in SCORES.items():
        score = (report.get("categories", {}).get(cat) or {}).get("score")
        if score is None or score < floor:
            out.append(f"{path}: {cat} {score} under {floor}")
    for audit, (cap, unit) in METRICS.items():
        value = (report.get("audits", {}).get(audit) or {}).get("numericValue")
        if value is None or value > cap:
            out.append(f"{path}: {audit} {value if value is None else round(value, 3)} over {cap} {unit}".rstrip())
    return out


def chrome():
    return os.environ.get("CHROME_PATH") or shutil.which("google-chrome") or shutil.which("chromium")


def run(site):
    srv, base = webcheck.serve(site)
    found, tmp = [], Path(tempfile.mkdtemp())
    try:
        for path in [p for p in ("/", indexable_article(site)) if p]:
            out = tmp / "report.json"
            subprocess.run(["npx", "-y", LIGHTHOUSE, base + path, "--quiet", "--output=json", f"--output-path={out}",
                            "--chrome-flags=--headless=new --no-sandbox"], check=False, timeout=240,
                           env={**os.environ, "CHROME_PATH": chrome() or ""})
            if not out.exists():
                found.append(f"{path}: Lighthouse wrote no report")
                continue
            report = json.loads(out.read_text())
            lines = verdict(path, report)
            print(f"{path}: " + ", ".join(f"{k} {v['score']}" for k, v in report["categories"].items() if k in SCORES))
            found += lines
            out.unlink()
    finally:
        srv.shutdown()
    return found


def main(argv=None):
    site = (argv or sys.argv[1:] or ["_site"])[0]
    if not (Path(site) / "index.html").exists():
        print(f"{site} is not a built site (no index.html)")
        return 2
    if not chrome():
        print("no Chrome found: set CHROME_PATH")
        return 2
    found = run(site)
    for f in found:
        print("FAIL", f)
    print(f"lighthouse budget: {'within budget' if not found else str(len(found)) + ' over'}")
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main())
