#!/usr/bin/env python3
"""How many queued posts get a real picture, and why the others do not.

Reads queue/*/post.json of the last N days (feed posts only, not story formats), rebuilds each post's story from the
record, runs the desk's own picker (templates.pick_photo, then feedlayouts.photo_fit as the cover's layout choice does)
and counts the posts that get a picture and those that do not, by the stage that stopped them. Two numbers are shown
side by side: what the record says happened on the day (`photos` listed, or `photo_dropped`) and what the picker does
now. The picker's answer is the one the reasons come from.

    python3 scripts/photo_coverage.py --days 7 --out coverage-before.md [--no-fallbacks]

Wikimedia answers are kept on disk (--cache), so a second run (before, then after) asks the same questions of the same
data and the table differs only where the code does. Nothing is written to the queue.
"""
import argparse
import collections
import hashlib
import json
import os
import sys
from concurrent.futures import ProcessPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

DEFAULT_CACHE = Path.home() / "agents" / "cache" / "photo-coverage"


def feed_posts(days, root=ROOT):
    """Post records of the last `days` days, oldest first: feed posts only (a story format has its own picture)."""
    cutoff = (datetime.now(timezone.utc) - timedelta(days=days)).date().isoformat()
    out = []
    for f in sorted((root / "queue").glob("*/post.json")):
        if f.parent.name[:10] < cutoff:
            continue
        try:
            p = json.loads(f.read_text())
        except (OSError, ValueError):
            continue
        if not p.get("kind") and (p.get("headlines") or p.get("headline")):
            out.append(p)
    return out


def used_before(post, root=ROOT, days=45):
    """Commons files on posts made in the `days` before this one: what the desk's repeat rule would have excluded."""
    made = post.get("created") or ""
    lo = (datetime.fromisoformat(made) - timedelta(days=days)).isoformat() if made else ""
    used = set()
    for f in (root / "queue").glob("*/post.json"):
        try:
            q = json.loads(f.read_text())
        except (OSError, ValueError):
            continue
        if q.get("id") != post.get("id") and q.get("photo_file") and lo <= (q.get("created") or "") < made:
            used.add(q["photo_file"])
    return used


def story_of(post):
    head = (post.get("headlines") or [post.get("headline", "")])[0]
    return {"headline": head, "title": head, "cover": post.get("cover", ""), "dek": post.get("dek", ""),
            "summary": post.get("dek", ""), "body": post.get("body", ""), "person": post.get("person", ""),
            "person_role": post.get("person_role", ""), "company": post.get("company", ""),
            "image_query": post.get("image_query", ""), "orgs": list(post.get("orgs") or []),
            "venue": post.get("venue", ""), "topic": post.get("topic", ""), "figure": post.get("figure", ""),
            "category": (post.get("categories") or [""])[0],
            "sources": list(post.get("sources") or []), "links": list(post.get("links") or post.get("urls") or [])}


def disk_cached_get(real_get, cache):
    """entities._get with JSON answers kept on disk, so the two runs of a measurement see the same Wikimedia."""
    cache.mkdir(parents=True, exist_ok=True)

    def get(url, raw=False):
        if raw:
            return real_get(url, raw=True)
        f = cache / (hashlib.sha1(url.encode()).hexdigest() + ".json")  # noqa: S324 (a file name, not security)
        if f.exists():
            return json.loads(f.read_text())
        body = real_get(url)
        tmp = f.with_suffix(f".{os.getpid()}.tmp")
        tmp.write_text(json.dumps(body))
        tmp.replace(f)
        return body
    return get


def measure(args):
    """One post through the picker; returns a dict of what happened. Runs in a worker process."""
    post, used, fallbacks, cache = args
    from aidaily import entities, feedlayouts, photofit, relevance, scenes
    from aidaily import templates as T
    if cache:
        entities._get = disk_cached_get(entities._get, Path(cache) / "http")
    if hasattr(T, "FALLBACKS"):
        T.FALLBACKS = fallbacks
    story = story_of(post)
    sport = post.get("topic") == "Sport"
    head_ = story["headline"].lower()  # templates.assets passes the lowercased headline
    co = story["company"]
    log = {"tried": [], "rejected": []}
    phase = ["subjects"]  # "scene" while the vetted scene list is tried: its rejections are not a subject's
    entities.TRACE = trace = []
    T.USED, T.LAST, T.BATCH = set(used), {}, set()

    real_fresh, real_problem, real_depicts, real_of = (entities.fresh_photo, relevance.problem, photofit.depicts,
                                                       entities.photo_is_of)
    real_scene = scenes.photo

    def scene(*a, **kw):
        phase[0] = "scene"
        try:
            return real_scene(*a, **kw)
        finally:
            phase[0] = "subjects"

    def fresh(subjects, used_, **kw):
        n0 = len(trace)
        res = real_fresh(subjects, used_, **kw)
        for s in subjects:
            log["tried"].append({"subject": s[0], "kind": ("person" if s[1] else "place" if len(s) > 3 else "company"),
                                 "found": res[2] or "", "skips": [t[2] for t in trace[n0:]]})
        return res

    def problem(file_, *a, **kw):
        why = real_problem(file_, *a, **kw)
        if why:
            log["rejected"].append({"file": file_, "why": "relevance: " + str(why), "phase": phase[0]})
        return why

    def depicts(f, *a, **kw):
        ok = real_depicts(f, *a, **kw)
        if not ok:
            log["rejected"].append({"file": f, "why": "the headline or dek names nothing the file shows", "phase": phase[0]})
        return ok

    def photo_is_of(f, person):
        of = real_of(f, person)
        if of is False:
            log["rejected"].append({"file": f, "why": f"face is not of {person}", "phase": phase[0]})
        return of

    entities.fresh_photo, relevance.problem, photofit.depicts, entities.photo_is_of = fresh, problem, depicts, photo_is_of
    scenes.photo = scene
    try:
        ph, credit, file_, kind, alt = T.pick_photo(story, head_, co, True, sport)
    except Exception as e:  # noqa: BLE001  a lookup that fails is a post without a picture, said so
        ph, credit, file_, kind, alt = None, "", "", "", ""
        log["error"] = f"{type(e).__name__}: {e}"[:200]
    finally:
        scenes.photo = real_scene
        entities.fresh_photo, relevance.problem, photofit.depicts, entities.photo_is_of = (real_fresh, real_problem,
                                                                                           real_depicts, real_of)
    fit = "none"
    if file_:
        fit = feedlayouts.photo_fit({**story, "_assets": {"photo": ph.as_uri() if ph else "", "file": file_, "kind": kind}})
    log.update({"id": post["id"], "file": file_, "kind": kind, "credit": credit, "fit": fit, "via": story.get("_via", ""),
                "subjects": {k: bool(story[k]) for k in ("person", "company", "venue", "image_query")} | {"orgs": bool(story["orgs"])},
                "recorded": bool(post.get("photos")), "recorded_kind": post.get("photo_kind", ""),
                "dropped": (post.get("photo_dropped") or {}).get("why", [""])[0]})
    return log


def reason_of(r):
    """The stage that left a post without a picture, from the picker's own trace. One label per post."""
    if r["file"] and r["fit"] == "high":
        return ""
    if r["file"]:
        return "scene photo found, not of the story (photo_fit low)"
    if r.get("error"):
        return "lookup error"
    tried = r["tried"]
    if not any(r["subjects"].values()):
        return "no entity: the record names no person, company, place or organisation"
    found = [x for x in r["rejected"] if x.get("phase") != "scene"]
    if found:
        why = collections.Counter(x["why"].split(":")[0] if x["why"].startswith("relevance") else x["why"].split(" is not of")[0]
                                  for x in found)
        w = why.most_common(1)[0][0]
        return {"relevance": "found, refused: wrong country or sport (relevance)",
                "the headline or dek names nothing the file shows": "found, refused: file shows nothing the headline names",
                "face": "found, refused: face is not the named person"}.get(w, "found, refused: " + w)
    skips = collections.Counter(s for t in tried for s in t["skips"])
    if skips:
        return "every Commons candidate refused: " + skips.most_common(1)[0][0]
    if not tried:
        return "no subject reached the Commons lookup"
    return "no Commons candidates for: " + "/".join(sorted({t["kind"] for t in tried}))


def table(rows, head):
    out = [f"| {' | '.join(head)} |", "|" + "---|" * len(head)]
    out += [f"| {' | '.join(str(c) for c in r)} |" for r in rows]
    return "\n".join(out)


def report(results, days, fallbacks):
    n = len(results)
    got = [r for r in results if r["file"] and r["fit"] == "high"]
    rec = [r for r in results if r["recorded"]]
    lines = [f"# Photo coverage, last {days} days", "",
             f"Generated {datetime.now(timezone.utc):%Y-%m-%d %H:%M} UTC. Fallbacks: {'on' if fallbacks else 'off'}. "
             f"Feed posts: {n} (story formats excluded).", "",
             f"- Recorded on the day: {len(rec)} of {n} posts list a photo on their cover ({100 * len(rec) // max(n, 1)}%).",
             f"- Picker now: {len(got)} of {n} get a picture ({100 * len(got) // max(n, 1)}%), "
             f"{n - len(got)} do not.", ""]
    by_day = collections.defaultdict(lambda: [0, 0, 0])
    for r in results:
        d = r["id"][:10]
        by_day[d][0] += 1
        by_day[d][1] += r["recorded"]
        by_day[d][2] += bool(r["file"] and r["fit"] == "high")
    lines += ["## By day", "", table([(d, v[0], f"{v[1]} ({100 * v[1] // v[0]}%)", f"{v[2]} ({100 * v[2] // v[0]}%)")
                                    for d, v in sorted(by_day.items())],
                                   ["day", "posts", "recorded with picture", "picker now with picture"]), ""]
    kinds = collections.Counter((r["kind"] or "-") + (f" (fallback: {r['via']})" if r.get("via") else "") for r in got)
    lines += ["## Where the pictures come from (picker now)", "",
              table(sorted(kinds.items(), key=lambda x: -x[1]), ["source of the picture", "posts"]), ""]
    why = collections.Counter(reason_of(r) for r in results if not (r["file"] and r["fit"] == "high"))
    lines += ["## Why a post has no picture (picker now)", "",
              table([(w, c, f"{100 * c // max(n - len(got), 1)}%") for w, c in why.most_common()],
                    ["stage that stopped it", "posts", "share of the pictureless"]), ""]
    per = collections.Counter()
    for r in results:
        if r["file"] and r["fit"] == "high":
            continue
        groups = collections.defaultdict(list)
        for t in r["tried"]:
            if t["subject"]:
                groups[t["kind"], t["subject"]].append(t)
        for (kind, _subject), ts in groups.items():
            skips = collections.Counter(x for t in ts for x in t["skips"])
            if any(t["found"] for t in ts):
                out = "a candidate passed the lookup, then failed the relevance or name checks"
            elif skips:
                out = "every candidate refused, mostly: " + skips.most_common(1)[0][0]
            else:
                out = "no Commons candidate at all"
            per[kind, out] += 1
    lines += ["## Per subject of a pictureless post: how its Commons lookup ended", "",
              table([(k, o, c) for (k, o), c in sorted(per.items(), key=lambda x: (x[0][0], -x[1]))],
                    ["subject", "outcome", "subjects"]), ""]
    have = collections.Counter()
    for r in results:
        if not (r["file"] and r["fit"] == "high"):
            have[tuple(k for k, v in r["subjects"].items() if v)] += 1
    lines += ["## Entities the pictureless posts carry", "",
              table([(", ".join(k) or "none", c) for k, c in have.most_common(12)], ["fields the record fills", "posts"]), ""]
    sk = collections.Counter(s for r in results if not (r["file"] and r["fit"] == "high") for t in r["tried"] for s in t["skips"])
    lines += ["## Commons candidates passed over, by reason (all pictureless posts, one count per file)", "",
              table(sk.most_common(15), ["reason", "files"]), ""]
    dropped = collections.Counter(r["dropped"][:80] for r in results if r["dropped"])
    if dropped:
        lines += ["## Recorded: a picture was chosen on the day and dropped afterwards", "",
                  table(dropped.most_common(10), ["reason as recorded", "posts"]), ""]
    return "\n".join(lines) + "\n"


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--days", type=int, default=7)
    ap.add_argument("--out", type=Path, default=None, help="markdown table to write (default: print)")
    ap.add_argument("--json", type=Path, default=None, help="per-post results, for comparing two runs")
    ap.add_argument("--cache", type=Path, default=DEFAULT_CACHE, help="where Wikimedia answers are kept")
    ap.add_argument("--no-fallbacks", action="store_true", help="the picker as it was before the fallbacks (templates.FALLBACKS)")
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--limit", type=int, default=0)
    a = ap.parse_args()
    posts = feed_posts(a.days)
    if a.limit:
        posts = posts[-a.limit:]
    jobs = [(p, used_before(p), not a.no_fallbacks, str(a.cache)) for p in posts]
    results = []
    with ProcessPoolExecutor(a.workers) as ex:
        for i, r in enumerate(ex.map(measure, jobs), 1):
            results.append(r)
            print(f"{i}/{len(jobs)} {r['id']} {r['file'] or '-'}", file=sys.stderr, flush=True)
    text = report(results, a.days, not a.no_fallbacks)
    if a.json:
        a.json.parent.mkdir(parents=True, exist_ok=True)
        a.json.write_text(json.dumps(results, indent=1))
    if a.out:
        a.out.parent.mkdir(parents=True, exist_ok=True)
        a.out.write_text(text)
    print(text if not a.out else f"wrote {a.out}")


if __name__ == "__main__":
    main()
