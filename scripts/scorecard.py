"""The 100-point scorecard: every criterion of the 2 Dec 2026 audit, measured now.

    python3 scripts/scorecard.py [--live] [--json FILE] [--only 1a,2c]

The owner reset progress to 0 on 2 Dec 2026: a point counts only when its criterion is measured as met, never because
work on it was done. Each criterion is binary. Its measurement lives in scripts/scorecard_checks/<area>.py:

    CHECKS = {"<criterion id>": fn}        fn(ctx) -> (met: bool, evidence: str)

ctx.posts: every post record (desk.posts()); ctx.root: the repo; ctx.now: aware UTC time; ctx.live: True only with
--live, when a check may read the live site and public pages. A check is read-only and never prints a secret. A
criterion with no check, or whose check raises, is not met. The table below is the audit's; the weights sum to 100.
"""
import argparse
import importlib.util
import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parent.parent
AREAS = {"A": "Factual accuracy of published copy", "B": "Photos, faces and licensing", "C": "Instagram cards and captions",
         "D": "Platform copy and link health", "E": "Gates and recovery", "F": "Pipeline reliability and CI", "G": "Site UX",
         "H": "Site tech and SEO", "I": "Security and legal", "J": "Growth measurement", "K": "Code health",
         "L": "Multi-account foundation"}
# (id, area, points, criterion)
CRITERIA = [
    ("1a", "A", 3, "Headline, dek and body keep the source's strength of cause and certainty"),
    ("1b", "A", 3, "A story whose lead fact is a death, arrest or resignation names that event in headline or dek"),
    ("1c", "A", 3, "No post reaches any platform with an empty body or dek; the site's content check runs before every send"),
    ("1d", "A", 2, "Every 'From the filing' and 'Earlier on BoardRead' line is fresh, relevant and arithmetically true"),
    ("1e", "A", 1, "Every credited source shares an entity or number with the headline"),
    ("1f", "A", 1, "No lowercase sentence start or template fragment in any body or dek"),
    ("1g", "A", 1, "Number cards and Markets-close figures agree with primary data to displayed precision"),
    ("2a", "B", 3, "No live image or story frame carries a ShareAlike, NC, ND or agency photo"),
    ("2b", "B", 3, "Stored credit equals a fresh Commons lookup of the file actually drawn, on every live post"),
    ("2c", "B", 3, "Every face belongs to a person the cover names; no namesake with that surname in the text"),
    ("2d", "B", 2, "The leader and namesake regression set returns no portrait where none is due"),
    ("2e", "B", 1, "The logo badge on cover and slide 2 is the post's own company"),
    ("2f", "B", 2, "Every photo shares a whole-word entity with the story, or the card is typographic"),
    ("3a", "C", 2, "No ink within 72 px of the side or bottom edges on any slide or reel cover"),
    ("3b", "C", 2, "Every caption passes the caption lint"),
    ("3c", "C", 2, "A wrong feed post can be removed within 10 minutes; removal is confirmed logged out"),
    ("3d", "C", 1, "Each Markets-close row is dated within one business day of its heading or carries its true date"),
    ("3e", "C", 1, "No headline or kicker overlaps a face; kicker contrast at least 4.5:1"),
    ("4a", "D", 2, "Every URL a platform post points to returns 200 with og:title and og:image"),
    ("4b", "D", 2, "Every correction reaches every platform the original reached"),
    ("4c", "D", 1, "Alt text describes the uploaded image, in English, never a file name"),
    ("4d", "D", 1, "Each platform stays within its daily maximum and fills every slot within 100 minutes"),
    ("4e", "D", 1, "Every Threads post has its Sources reply or a recorded retry"),
    ("4f", "D", 1, "No company or person more than twice on one platform in 24 hours outside a breaking override"),
    ("5a", "E", 3, "No held post scoring 8.5 or more and older than 24 hours passes the current audit"),
    ("5b", "E", 1, "Every hold reason names the check that failed; no card is drawn for a blocked post"),
    ("5c", "E", 2, "A story scoring 9 or more, or carried by 3+ newsrooms, is on the site within 2 runs"),
    ("5d", "E", 2, "The death of a named public figure with 3+ newsrooms is published within one run, event stated"),
    ("5e", "E", 1, "No two Instagram feed posts in 24 hours share a distinctive entity"),
    ("5f", "E", 1, "Instagram's applied score floor is the configured one"),
    ("6a", "F", 3, "CI on main is green on the head commit and for 10 consecutive pushes"),
    ("6b", "F", 2, "Every scheduled job is dispatched by the tick or by a push; none relies on cron"),
    ("6c", "F", 2, "Every Instagram feed slot is filled within 15 minutes of its hour, 7 days running"),
    ("6d", "F", 1, "No desk job holds the desk group more than 10 minutes; tools install under 60 seconds"),
    ("6e", "F", 1, "No publish-path step fails silently"),
    ("6f", "F", 1, "Once-per-period jobs run exactly once; a tick change takes effect within 10 minutes"),
    ("7a", "G", 2, "At most one email signup form on every page"),
    ("7b", "G", 1, "Every related-news item shares a named entity or event with its article"),
    ("7c", "G", 1, "No empty block over 40 px and no story twice in view"),
    ("7d", "G", 1, "No internal-process copy and no entity-list leaks on public pages"),
    ("7e", "G", 1, "No horizontal overflow, CLS under 0.05, AA contrast, visible focus"),
    ("8a", "H", 2, "At least 25% of the last 48 hours of articles are indexable, with a counter on the status page"),
    ("8b", "H", 1, "The newest news-sitemap item is within 6 hours of the newest published story"),
    ("8c", "H", 1, "Sitemap lastmod is truthful"),
    ("8d", "H", 1, "All internal links, assets, og images and XML files return 200 and parse"),
    ("9a", "I", 2, "A publisher whose TDM status cannot be read is treated as reserved"),
    ("9b", "I", 2, "Unattended code changes cannot touch secret-holding modules, legal text or growth flags; main requires CI"),
    ("9c", "I", 1, "Every newsletter email names the operator and links Impressum and Privacy"),
    ("9d", "I", 1, "The privacy page names the transfer safeguard for each non-EEA recipient"),
    ("9e", "I", 1, "Every public Standards sentence and the per-post AI line are enforced by a test"),
    ("9f", "I", 1, "No secret in history; scanning on; every workflow starts with no permissions"),
    ("9g", "I", 1, "The log scrubber covers every secret any workflow declares"),
    ("10a", "J", 1, "Instagram returns reach for at least 90% of posts older than 48 hours"),
    ("10b", "J", 1, "All six follower counts read non-null with no error"),
    ("10c", "J", 1, "The daily email sends unattended at 17:30 UTC on 5 consecutive weekdays"),
    ("10d", "J", 1, "Site traffic is measurable by a documented method the owner chose"),
    ("10e", "J", 1, "Engagement tables exclude the desk's own replies and say when data is insufficient"),
    ("11a", "K", 1, "A local run of the CI shard topology predicts CI"),
    ("11b", "K", 1, "No test class after a __main__ guard; no permanent skip"),
    ("11c", "K", 1, "Every third-party install is integrity-checked"),
    ("12a", "L", 2, "No engine file outside the brand directory and tests names the brand"),
    ("12b", "L", 2, "A full build with a synthetic second brand contains nothing of the first"),
    ("12c", "L", 1, "The live brand's rendered output is byte-identical across each foundation step"),
    ("12d", "L", 1, "One command scaffolds a brand that starts paused and passes brand_check"),
    ("12e", "L", 1, "Publishing aborts when the platform account is not the configured brand's"),
    ("12f", "L", 1, "A brand cannot go live without a current legal review date"),
]
assert sum(c[2] for c in CRITERIA) == 100 and len({c[0] for c in CRITERIA}) == len(CRITERIA)


def load_checks():
    """{criterion id: fn} from every module in scripts/scorecard_checks; a module that fails to import is named, not fatal."""
    checks, broken = {}, []
    for path in sorted((ROOT / "scripts" / "scorecard_checks").glob("*.py")):
        if path.name.startswith("_"):
            continue
        try:
            spec = importlib.util.spec_from_file_location(f"scorecard_checks.{path.stem}", path)
            mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(mod)
            for cid, fn in getattr(mod, "CHECKS", {}).items():
                if cid in checks:
                    broken.append(f"{path.name}: {cid} is measured twice")
                checks[cid] = fn
        except Exception as e:  # noqa: BLE001  one broken module leaves its criteria unmet and is named
            broken.append(f"{path.name}: {type(e).__name__}: {str(e)[:120]}")
    return checks, broken


def measure(live=False, only=None):
    sys.path.insert(0, str(ROOT))
    from aidaily import desk
    ctx = SimpleNamespace(posts=[p for p, _ in desk.posts()], root=ROOT, live=live, now=datetime.now(timezone.utc))
    checks, broken = load_checks()
    rows = []
    for cid, area, pts, title in CRITERIA:
        if only and cid not in only:
            continue
        fn = checks.get(cid)
        if fn is None:
            met, evidence = False, "no check yet"
        else:
            try:
                met, evidence = fn(ctx)
            except Exception as e:  # noqa: BLE001  a check that cannot run proves nothing
                met, evidence = False, f"check failed: {type(e).__name__}: {str(e)[:160]}"
        rows.append({"id": cid, "area": area, "points": pts, "criterion": title, "met": bool(met), "evidence": str(evidence)[:400]})
    unknown = sorted(set(checks) - {c[0] for c in CRITERIA})
    return rows, broken + [f"check for an unknown criterion: {c}" for c in unknown]


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--live", action="store_true", help="checks may read the live site and public pages")
    ap.add_argument("--json", help="write the rows to this file")
    ap.add_argument("--only", help="comma-separated criterion ids")
    args = ap.parse_args(argv)
    rows, notes = measure(args.live, set(args.only.split(",")) if args.only else None)
    for area, name in AREAS.items():
        mine = [r for r in rows if r["area"] == area]
        if not mine:
            continue
        print(f"\n{area}. {name}: {sum(r['points'] for r in mine if r['met'])} / {sum(r['points'] for r in mine)}")
        for r in mine:
            print(f"  [{'x' if r['met'] else ' '}] {r['id']:>3} ({r['points']})  {r['criterion']}\n           {r['evidence']}")
    total = sum(r["points"] for r in rows if r["met"])
    print(f"\nSCORE: {total} / {sum(r['points'] for r in rows)}" + ("" if args.live else "   (offline run: live-only criteria count as not met)"))
    for n in notes:
        print(f"note: {n}")
    if args.json:
        Path(args.json).write_text(json.dumps({"at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "live": args.live,
                                               "score": total, "rows": rows, "notes": notes}, indent=1) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
