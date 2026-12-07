#!/usr/bin/env python3
"""Runs one day's story schedule through the desk's real builders and repeat rules, in slot order, and draws exactly what comes out.
    python3 scripts/story_day_render.py DAY OUT_DIR [QUEUE_SNAPSHOT [MEDIA_DIR]]

The state is a temporary copy: the feed posts of QUEUE_SNAPSHOT (a checkout of queue/ from a later commit, so the day's later posts
exist), and the stories the desk really sent before DAY as history for the rules. The day's own real stories are left out and the
scheduler builds its own, every 20 minutes as the clock passes. Each frame is drawn by the desk's renderer and gated; the file
name carries the time it was queued: HHMM-slot.png. Nothing is written to queue/ or media/ and no platform is called."""
import json
import re
import sys
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from aidaily import desk, gate, storyrepeat  # noqa: E402
from aidaily import render as R  # noqa: E402

EXCLUDE = {"2026-12-03-0205-3", "2026-12-01-2011-1"}  # headlines the check against the latest reporting did not hold (see round4/NOTES.md)


def load(snapshot):
    """(feed posts, the stories the desk really sent) from a queue checkout."""
    feed, stories = [], []
    for f in sorted(Path(snapshot).glob("*/post.json")):
        p = json.loads(f.read_text())
        if p.get("kind") == "story":
            stories.append(p)
        elif p.get("status") in ("published", "web", "queued") and p["id"] >= "2026-11-24" and p["id"] not in EXCLUDE:
            # a post still queued at the snapshot goes out at its publish_after
            feed.append(dict(p, status="published", published=p.get("published") or p.get("publish_after") or p.get("created")))
    return feed, stories


def main(day, out, snapshot=None, media=None):
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    snapshot = Path(snapshot or Path.home() / "agents/worktrees/st-data/queue")
    media = Path(media or Path.home() / "agents/worktrees/st-media")
    feed, real = load(snapshot)
    start = datetime.fromisoformat(f"{day}T00:00:00+00:00")
    # the licensed photos and logos of the posts, from Commons and the desk's logo cache
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import story_formats_round4 as H
    from concurrent.futures import ThreadPoolExecutor
    from aidaily import entities
    with ThreadPoolExecutor(3) as ex:
        list(ex.map(lambda p: H.fetch(p, media), [p for p in feed if p["id"] >= (start - timedelta(days=8)).strftime("%Y-%m-%d")]))
    cos = {}
    for p in feed:
        if p.get("company"):
            cos.setdefault(p["company"], []).append(p)
    for name, v in cos.items():
        if len(v) >= 3:
            try:
                lg = entities.logo(name)
            except Exception:  # noqa: BLE001
                lg = None
            for p in v:
                f = media / p["id"] / f"logo{lg.suffix}" if lg else None
                if f and (media / p["id"]).exists() and not f.exists():
                    f.symlink_to(lg.resolve())
    history = [s for s in real if (s.get("created") or "") < start.isoformat()]
    clock = {"now": start}
    tmp = Path(tempfile.mkdtemp())
    queue = tmp / "queue"
    queue.mkdir()

    def sim_posts():
        now = clock["now"]
        rows = [(p, None) for p in feed if (desk._stamp(p["published"]) or start) <= now]
        rows += [(s, None) for s in history]
        rows += [(json.loads(f.read_text()), f) for f in sorted(queue.glob("*/post.json"))]
        return rows

    shoot = R.shoot
    made = []

    def draw(html, png, w, h):
        pid = Path(png).parent.name
        name = f"{clock['now']:%H%M}-{pid[11:]}.png"
        shoot(html, out / name, w, h)
        Path(png).write_bytes(b"x")
        made.append((name, html))

    real_gate = desk._gate

    def gated(page, png, s, lay, prev, fmt="feed", social=False):
        problems = real_gate(page, out / made[-1][0] if made else png, s, lay, prev, fmt=fmt, social=social)
        made[-1] = (made[-1][0], made[-1][1], problems)  # noqa
        return problems

    patches = [mock.patch.object(desk, "now", lambda: clock["now"]), mock.patch.object(desk, "QUEUE", queue), mock.patch.object(desk, "MEDIA", media),
               mock.patch.object(desk, "posts", sim_posts), mock.patch.object(R, "shoot", draw), mock.patch.object(R, "jpeg", lambda *a, **k: None),
               mock.patch.object(desk, "_gate", gated), mock.patch.object(desk, "paused", lambda: False),
               mock.patch.object(desk, "cooldown_until", lambda: None), mock.patch.object(desk, "_over_story_quota", lambda extra=0: False),
               mock.patch.object(desk, "fb_stories_on", lambda: True), mock.patch.dict(desk.CONFIG, {"story_concepts": True, "story_jitter_minutes": 0})]
    for p in patches:
        p.start()
    try:
        t = start
        while t < start + timedelta(days=1):
            clock["now"] = t
            desk.scheduled_stories()
            for f in queue.glob("*/post.json"):
                d = json.loads(f.read_text())
                if d.get("status") in ("queued", "held"):
                    if d["status"] == "held":
                        for n, *rest in made:
                            if n.endswith(f"-{d['id'][11:]}.png") and not n.startswith("HELD"):
                                (out / n).rename(out / ("HELD-" + n))
                        d["status"] = "held-seen"
                    else:
                        d.update(status="published", published=t.isoformat(), media_id="sim")
                    f.write_text(json.dumps(d))
            t += timedelta(minutes=20)
    finally:
        for p in patches:
            p.stop()
    print(f"\n{day}: the desk's schedule on the posts of the day")
    for f in sorted(queue.glob("*/post.json")):
        d = json.loads(f.read_text())
        print(f"  {d['created'][11:16]}  {d['id'][11:]:16} {d['status']:10} refs {len(d.get('refs') or [])}  {(d.get('held') or [''])[0][:80]}")
    json.dump({f.parent.name: json.loads(f.read_text()) for f in sorted(queue.glob("*/post.json"))}, open(out / "schedule.json", "w"), indent=1)


if __name__ == "__main__":
    main(*sys.argv[1:5])
