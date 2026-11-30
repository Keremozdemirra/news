"""Freeze the golden set (E022) from one `python3 -m aidaily run` output: full feed text stays on this Mac, short
extracts go into the public repo.

    python3 scripts/freeze_golden.py RUN_DIR [--news N] [--sport N] [--full DIR]

RUN_DIR is a run's dated folder (digest.json). Picks the top stories that other newsrooms also reported first, then
single-source news and sport, until the set (existing g*.json and k*.json included) holds 100. Each pick is written
twice: the whole input to --full (default ~/agents/projects/loopbrief-desk-fixtures/golden, never committed), and to
tests/fixtures/golden with every summary cut to its first EXTRACT words, which is what CI replays. The repo must hold no
more of a publisher's text than a very short extract (Kerem, 2026-11-30; EU DSM Art. 15 exempts only those).
"""
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
GOLDEN = ROOT / "tests" / "fixtures" / "golden"
FULL = Path.home() / "agents" / "projects" / "loopbrief-desk-fixtures" / "golden"
EXTRACT = 25
SIZE = 100
NEWS_TOPIC = {"business": "Business", "funding": "Business", "launch": "Tech", "markets": "Markets", "policy": "Politics",
              "statement": "Business", "news": "World"}


def extract(text, n=EXTRACT):
    """The first n words of a text, marked as cut when it was longer."""
    words = (text or "").split()
    return " ".join(words[:n]) + (" […]" if len(words) > n else "")


def trimmed(story):
    out = dict(story, summary=extract(story.get("summary")))
    if story.get("reports"):
        out["reports"] = [dict(r, summary=extract(r.get("summary"))) for r in story["reports"]]
    return out


def slim(s, lane):
    keep = {k: s[k] for k in ("title", "url", "summary", "source", "published", "category", "outlets", "links") if k in s}
    keep["reports"] = [{"outlet": r["outlet"], "title": r["title"], "summary": r.get("summary", "")} for r in s.get("reports") or []]
    if lane == "sport":
        keep["lane"] = "sport"
    return keep


def slug(title):
    return re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-")[:40]


def main():
    run = Path(sys.argv[1])
    full = Path(sys.argv[sys.argv.index("--full") + 1]) if "--full" in sys.argv else FULL
    full.mkdir(parents=True, exist_ok=True)
    digest = json.loads((run / "digest.json").read_text())
    have = len(list(GOLDEN.glob("g*.json"))) + len(list(GOLDEN.glob("k*.json")))
    want_sport = int(sys.argv[sys.argv.index("--sport") + 1]) if "--sport" in sys.argv else 10
    room = SIZE - have
    seen = {json.loads(f.read_text())["story"]["url"] for f in GOLDEN.glob("g*.json")}
    news = [s for s in digest["stories"] if s["url"] not in seen and len((s.get("summary") or "").split()) >= 15]
    multi = [s for s in news if s.get("reports")]
    single = [s for s in news if not s.get("reports")]
    sport = [s for s in digest["sport"] if s["url"] not in seen and len((s.get("summary") or "").split()) >= 15][:want_sport]
    picks = [(s, "news") for s in multi[:room - len(sport)]]
    picks += [(s, "news") for s in single[:room - len(sport) - len(picks)]]
    picks += [(s, "sport") for s in sport]
    n = len(list(GOLDEN.glob("g*.json")))
    for s, lane in picks[:room]:
        n += 1
        gid = f"g{n:03d}"
        story = slim(s, lane)
        topic = "Sport" if lane == "sport" else NEWS_TOPIC.get(s.get("category"), "World")
        rec = {"id": gid, "topic": topic, "frozen": run.name, "from": f"{run.name} digest.json"}
        (full / f"{gid}-{slug(s['title'])}.json").write_text(json.dumps(dict(rec, story=story), indent=1, ensure_ascii=False) + "\n")
        (GOLDEN / f"{gid}-{slug(s['title'])}.json").write_text(json.dumps(
            dict(rec, extract=EXTRACT, story=trimmed(story)), indent=1, ensure_ascii=False) + "\n")
    print(f"{len(picks[:room])} frozen ({sum(1 for s, _ in picks[:room] if s.get('reports'))} with other newsrooms' reports, "
          f"{sum(1 for _, l in picks[:room] if l == 'sport')} sport); full text in {full}")


if __name__ == "__main__":
    main()
