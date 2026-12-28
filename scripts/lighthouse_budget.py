#!/usr/bin/env python3
"""Lighthouse budget (E058) on a built site: the front page and the newest article that is meant to be indexed.

  python3 scripts/lighthouse_budget.py [DIR]

Serves DIR (default _site) on 127.0.0.1 with gzip on text, as GitHub Pages does, runs the pinned Lighthouse CLI through npx against the installed Chrome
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


def newest_article(site):
    """The newest /s/<id>/ page, indexed or not: when no article is indexable, its speed is still measured."""
    d = Path(site) / "s"
    pages = sorted(d.glob("*/index.html"), reverse=True) if d.is_dir() else []
    return f"/s/{pages[0].parent.name}/" if pages else None


def verdict(path, report, skip=()):
    """Lines for every category score and metric over budget in one Lighthouse JSON report; `skip`: categories not judged."""
    out = []
    for cat, floor in SCORES.items():
        if cat in skip:
            continue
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


TEXT = (".html", ".css", ".js", ".json", ".svg", ".xml", ".txt", ".webmanifest")


def serve_like_pages(site):
    """The built site on 127.0.0.1, with gzip on text files as GitHub Pages sends them (checked 2026-11-30: the front page
    is 43.6 KB on disk and 9 KB on the wire), so the byte budget counts what a reader downloads. Fonts and images go as
    they are, as on Pages."""
    import functools
    import gzip
    import http.server
    import threading

    class Gz(http.server.SimpleHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def send_head(self):
            path = self.translate_path(self.path)
            if os.path.isdir(path):
                path = os.path.join(path, "index.html")
            if not path.endswith(TEXT) or "gzip" not in self.headers.get("Accept-Encoding", "") or not os.path.isfile(path):
                return super().send_head()
            with open(path, "rb") as f:
                data = gzip.compress(f.read())
            self.send_response(200)
            self.send_header("Content-Type", self.guess_type(path))
            self.send_header("Content-Encoding", "gzip")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            import io
            return io.BytesIO(data)

    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(Gz, directory=str(site)))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, f"http://127.0.0.1:{srv.server_address[1]}"


def run(site):
    srv, base = serve_like_pages(site)
    found, tmp = [], Path(tempfile.mkdtemp())
    try:
        art = indexable_article(site)
        pages = [("/", ())] + ([(art, ())] if art else [(newest_article(site), ("seo",))] if newest_article(site) else [])
        for path, skip in pages:
            out = tmp / "report.json"
            subprocess.run(["npx", "-y", LIGHTHOUSE, base + path, "--quiet", "--output=json", f"--output-path={out}",
                            "--chrome-flags=--headless=new --no-sandbox --use-mock-keychain --mute-audio"], check=False, timeout=240,
                           env={**os.environ, "CHROME_PATH": chrome() or ""})
            if not out.exists():
                found.append(f"{path}: Lighthouse wrote no report")
                continue
            report = json.loads(out.read_text())
            lines = verdict(path, report, skip)  # a noindex page fails SEO on purpose: only its speed is judged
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
