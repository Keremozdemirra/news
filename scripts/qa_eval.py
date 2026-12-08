#!/usr/bin/env python3
"""Run the QA gate's judge on the eval set in tests/fixtures/qa/ (the live model: needs the claude CLI and its token) and print
how many bad posts it fails and how many good ones it passes, the cost and the time.

    python3 scripts/qa_eval.py [--runs N] [--out results.json] [--only ID ...]

Not part of the unit suite (that one pins the judge's plumbing with a fake model: tests/test_qa.py). Run it when the style guide,
the prompt or the model changes, and keep the numbers beside the change."""
import argparse
import json
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import os  # noqa: E402

from aidaily import copy, qa  # noqa: E402

# The desk's CLI environment is scrubbed to the CI token variables; on this Mac the CLI signs in through the keychain, which that
# environment hides. Local eval runs only: the gate itself, in CI, uses copy.cli_env() as the writer does.
if not (os.environ.get("CLAUDE_CODE_OAUTH_TOKEN") or os.environ.get("ANTHROPIC_API_KEY")):
    copy.cli_env = lambda environ=None: dict(os.environ)

FIX = ROOT / "tests" / "fixtures" / "qa"


def post_of(c):
    meta = {"title": c["photo_title"], "file": c["photo_file"]} if c.get("photo_title") else {}
    return {"id": c["id"], "kind": "story" if c["kind"] == "story" else "short" if c["kind"] == "short" else None,
            "headlines": [c["headline"]], "headline": c["headline"], "dek": c.get("dek", ""), "caption": c.get("caption", ""),
            "body": c.get("body", ""), "sources": c.get("sources", []), "photo_file": c.get("photo_file", ""), "photo_meta": meta,
            "credit": c.get("credit", ""), "company": c.get("company", ""), "person": c.get("person", ""),
            "created": "2026-12-09T00:00:00+00:00", "status": "queued", "cards": [f for f in c["frames"]]}


def one(c, run):
    frames = [(Path(f).stem, FIX / f) for f in c["frames"]]
    st = {"days": {}, "cache": {}}
    v = qa.judge(post_of(c), platforms=c["platforms"], st=st, categories=c.get("categories", []), frames=frames)
    day = next(iter(st["days"].values()), {})
    return {"id": c["id"], "run": run, "expect": c["expect"], "got": v["verdict"], "source": v.get("source", ""), "codes": [r["code"] for r in v["reasons"]],
            "reasons": [qa.r_text(r) for r in v["reasons"]], "cost_usd": v.get("cost_usd", 0), "seconds": v.get("seconds", 0), "error": v.get("error", "")}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--runs", type=int, default=1)
    ap.add_argument("--out")
    ap.add_argument("--only", nargs="*")
    ap.add_argument("--workers", type=int, default=4)
    a = ap.parse_args()
    cases = [c for c in json.loads((FIX / "cases.json").read_text()) if not a.only or c["id"] in a.only]
    jobs = [(c, r) for r in range(a.runs) for c in cases]
    with ThreadPoolExecutor(a.workers) as ex:
        rows = list(ex.map(lambda j: one(*j), jobs))
    bad = [r for r in rows if r["expect"] == "fail"]
    good = [r for r in rows if r["expect"] == "pass"]
    caught = [r for r in bad if r["got"] == "fail"]
    kept = [r for r in good if r["got"] == "pass"]
    errs = [r for r in rows if r["got"] == "error"]
    for r in sorted(rows, key=lambda r: (r["expect"], r["id"])):
        mark = "ok  " if (r["expect"] == "fail") == (r["got"] == "fail") and r["got"] != "error" else "MISS"
        print(f"{mark} {r['expect']:4} -> {r['got']:5} [{r['source'] or '-':13}] {r['id']:34} {','.join(r['codes'])} {r['error']}")
        for t in r["reasons"][:2]:
            print(f"        {t[:150]}")
    model = [r for r in rows if r["source"] == "model"]
    print(f"\nbad failed: {len(caught)}/{len(bad)}   good passed: {len(kept)}/{len(good)}   errors: {len(errs)}   "
          f"caught without a model call: {sum(r['source'] == 'deterministic' for r in rows)}")
    if model:
        print(f"model calls: {len(model)}  cost ${sum(r['cost_usd'] for r in model):.3f} (${sum(r['cost_usd'] for r in model) / len(model):.3f} each)  "
              f"time {sum(r['seconds'] for r in model) / len(model):.1f} s each")
    if a.out:
        Path(a.out).write_text(json.dumps(rows, indent=1))
    return 0 if len(caught) == len(bad) and len(kept) == len(good) else 1


if __name__ == "__main__":
    sys.exit(main())
