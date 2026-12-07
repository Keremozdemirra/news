#!/usr/bin/env python3
"""Replays 1 to 7 Dec 2026 through the story scheduler, every 20 minutes, on the week's real feed posts, once with the repeat rules
(aidaily/storyrepeat.py) off and once on, and counts which slots filled each day. The stories it builds are its own (a temporary
queue, marked sent as each tick passes); nothing is drawn, written to queue/ or sent.
    python3 scripts/story_week_replay.py [MEDIA_DIR]
STORY_POST_CAP=99 switches the daily per-post cap off (the cap is 2 stories per post per 24 hours).
The photos must be in MEDIA_DIR (scripts/story_formats_round4.py fetches them)."""
import json
import os
import sys
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from aidaily import desk, entities, storyrepeat  # noqa: E402
from aidaily import render as R  # noqa: E402

START, END = datetime(2026, 12, 1, 0, 0, tzinfo=timezone.utc), datetime(2026, 12, 8, 0, 0, tzinfo=timezone.utc)
EXCLUDE = {"2026-12-03-0205-3", "2026-12-01-2011-1"}


def feed_posts():
    """The feed posts of the week from the latest queue checkout (so 7 Dec is complete to the evening), as story_day_render loads them."""
    import story_day_render as D
    snap = Path.home() / "agents/worktrees/st-data/queue"
    return [p for p in D.load(snap)[0] if p["id"] >= "2026-11-24"]


def link_logos(feed, media):
    cos = {}
    for p in feed:
        if p.get("company"):
            cos.setdefault(p["company"], []).append(p)
    for name, v in cos.items():
        if len(v) < 3:
            continue
        try:
            lg = entities.logo(name, fetch=False)
        except Exception:  # noqa: BLE001
            lg = None
        for p in v:
            if lg and (media / p["id"]).exists() and not (media / p["id"] / f"logo{lg.suffix}").exists():
                (media / p["id"] / f"logo{lg.suffix}").symlink_to(lg.resolve())


TALLY = {}


def tallied(fn, name):
    """fn wrapped to count the reasons it gives, by rule, day and kind."""
    import re

    def wrap(*a, **k):
        why = fn(*a, **k)
        if why:
            rule = re.sub(r"^\S+: ", "", why)
            rule = re.sub(r"\(.*?\)", "", rule)
            rule = re.sub(r"\d{4}-\d\d-\d\d-\S+|\d+ rows", "N", rule).strip()
            key = (desk.now().strftime("%m-%d"), name, a[1] if name == "repeat_of" else "list", rule)
            TALLY[key] = TALLY.get(key, 0) + 1
        return why
    return wrap


def replay(enabled, feed, media):
    storyrepeat.ENABLED = enabled
    tmp = Path(tempfile.mkdtemp())
    queue = tmp / "queue"
    queue.mkdir()
    clock = {"now": START}

    def sim_posts():
        now = clock["now"]
        rows = [(p, None) for p in feed if (desk._stamp(p["published"]) or START) <= now]
        rows += [(json.loads(f.read_text()), f) for f in sorted(queue.glob("*/post.json"))]
        return rows

    def fake_shoot(html, png, w, h):
        Path(png).write_bytes(b"x")

    patches = [mock.patch.object(desk, "now", lambda: clock["now"]), mock.patch.object(desk, "QUEUE", queue), mock.patch.object(desk, "MEDIA", media),
               mock.patch.object(desk, "posts", sim_posts), mock.patch.object(R, "shoot", fake_shoot), mock.patch.object(R, "jpeg", lambda *a, **k: None),
               mock.patch.object(desk, "_gate", lambda *a, **k: []), mock.patch.object(desk, "paused", lambda: False),
               mock.patch.object(desk, "cooldown_until", lambda: None), mock.patch.object(desk, "_over_story_quota", lambda extra=0: False),
               mock.patch.object(desk, "fb_stories_on", lambda: True), mock.patch.dict(desk.CONFIG, {"story_concepts": True, "story_jitter_minutes": 0, **({"story_post_cap": int(os.environ["STORY_POST_CAP"])} if os.environ.get("STORY_POST_CAP") else {})}),
               mock.patch.object(storyrepeat, "repeat_of", tallied(storyrepeat.repeat_of, "repeat_of")),
               mock.patch.object(storyrepeat, "list_repeat", tallied(storyrepeat.list_repeat, "list_repeat"))]
    for p in patches:
        p.start()
    try:
        t = START
        while t < END:
            clock["now"] = t
            desk.scheduled_stories()
            for f in queue.glob("*/post.json"):
                d = json.loads(f.read_text())
                if d.get("status") == "queued":
                    d.update(status="published", published=t.isoformat(), media_id="sim")
                    f.write_text(json.dumps(d))
            t += timedelta(minutes=20)
        out = {}
        for f in sorted(queue.glob("*/post.json")):
            d = json.loads(f.read_text())
            sid = d["id"]
            if d.get("status") != "published" or sid.endswith(("-a", "-b")):
                continue
            out.setdefault(sid[:10], []).append(sid[11:])
        return out
    finally:
        for p in patches:
            p.stop()
        storyrepeat.ENABLED = True


def main(media=None):
    media = Path(media or Path.home() / "agents/worktrees/st-media")
    feed = feed_posts()
    link_logos(feed, media)
    res = {}
    for name, flag in (("before", False), ("after", True)):
        TALLY.clear() if name == "before" else None
        res[name] = replay(flag, feed, media)
    days = sorted(res["before"])
    print(f"{'day':11} {'before':>6} {'after':>6}   slots lost / gained")
    tb = ta = 0
    for d in days:
        b, a = res["before"].get(d, []), res["after"].get(d, [])
        tb, ta = tb + len(b), ta + len(a)
        print(f"{d:11} {len(b):>6} {len(a):>6}   lost {sorted(set(b) - set(a))}  gained {sorted(set(a) - set(b))}")
    print(f"{'total':11} {tb:>6} {ta:>6}")
    print("\nwhy stories were refused (after): day, check, kind, rule, count")
    for k, v in sorted(TALLY.items()):
        print("  ", *k, v)
    json.dump(res, open(Path.home() / "agents/worktrees/st-out/week-replay.json", "w"), indent=1)


if __name__ == "__main__":
    main(*sys.argv[1:2])
