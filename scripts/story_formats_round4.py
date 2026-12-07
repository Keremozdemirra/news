#!/usr/bin/env python3
"""Renders every live story format with the desk's own builders on the real posts of the week to 7 Dec 2026.
    python3 scripts/story_formats_round4.py OUT_DIR [MEDIA_DIR]

Posts come from queue/, each treated as published; their licensed photos are fetched from Commons by the file name the post
records (cached in MEDIA_DIR); logos come from the desk's own logo cache. Nothing is written to queue/ or media/.
A format the real posts cannot feed (no two money figures in a week, no Instagram counts) is built on the same posts with the
missing field filled in memory, or on older real posts (window widened), and its file name ends in -fill. Calls no platform API."""
import io
import json
import re
import subprocess
import sys
import time
import urllib.parse
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from aidaily import desk, entities  # noqa: E402
from aidaily import render as R  # noqa: E402

# posts whose headline the check against the latest reporting did not hold: left out of the samples
EXCLUDE = {"2026-12-03-0205-3": "Bennett: he ruled out a minority government that relies on the Joint List, not one led by Eisenkot; Eisenkot has since said he formed a government",
           "2026-12-01-2011-1": "FAA chief: officials say the root cause of the 13 Nov ground stop is still under investigation"}
# a stand-in photo for the catalog: the desk picked the New York Stock Exchange for "Asian tech stocks rise as investors return to AI shares"
# (a photo the headline does not describe); the catalog shows an Asian exchange instead. Nothing else is swapped: the Bitcoin lead of Most
# saved and Most shared carries a photo whose Commons page asks for "Credit www.quotecatalog.com with an active link", and those two
# frames wait for the video branch's photo_verdict rule.
PHOTO_SWAP = {"2026-12-01-0849-1": ("The Entrance of Tokyo Stock Exchange Main Building 20240329.jpg", "Photo: Suicasmo, CC0, via Wikimedia Commons")}
NOW = datetime(2026, 12, 7, 12, 0, tzinfo=timezone.utc)  # a Monday noon: the morning's posts are in, the evening slots are not
UA = "boardread-desk/1.0 (story preview)"


def _once(url, out):
    try:  # curl: python's own urllib has no certificate store on this Mac
        data = subprocess.run(["curl", "-sSL", "-m", "60", "-A", UA, url], capture_output=True, check=True).stdout
        if data[:2] == b"\xff\xd8":
            out.write_bytes(data)
        else:  # a png or webp is turned into a jpeg the builders can read
            from PIL import Image
            Image.open(io.BytesIO(data)).convert("RGB").save(out, quality=92)
    except Exception:  # noqa: BLE001
        pass


def fetch(post, media):
    d = media / post["id"]
    d.mkdir(parents=True, exist_ok=True)
    out = d / "photo.jpg"
    if out.exists() or not post.get("photo_file"):
        return
    url = "https://commons.wikimedia.org/wiki/Special:FilePath/" + urllib.parse.quote(post["photo_file"]) + "?width=1400"
    for attempt in range(4):
        _once(url, out)
        if out.exists():
            return
        time.sleep(4 * (attempt + 1))
    print("no photo", post["id"])


def main(out, media=None, only=None):
    out, media = Path(out), Path(media or Path.home() / "agents/worktrees/st-media")
    out.mkdir(parents=True, exist_ok=True)
    real_stories = [dict(p) for p, _ in desk.posts() if p.get("kind") == "story" and (p.get("created") or "") < NOW.isoformat()]
    pool = []
    for p, _ in desk.posts():
        if p.get("kind") or p.get("status") not in ("published", "web", "queued") or p["id"] < "2026-12-01" or p["id"] in EXCLUDE:
            continue
        when = min(p.get("published") or p.get("publish_after") or NOW.isoformat(), (NOW - desk.timedelta(minutes=5)).isoformat())
        if p["id"] in PHOTO_SWAP:
            p = dict(p, photo_file=PHOTO_SWAP[p["id"]][0], credit=PHOTO_SWAP[p["id"]][1])
            (media / p["id"] / "photo.jpg").unlink(missing_ok=True)
        pool.append(dict(p, status="published", published=when))
    with ThreadPoolExecutor(3) as ex:
        list(ex.map(lambda p: fetch(p, media), pool))
    cos = {}
    for p in pool:
        if p.get("company"):
            cos.setdefault(p["company"], []).append(p)
    for name, v in cos.items():
        if len(v) >= 3:
            try:
                lg = entities.logo(name)
            except Exception:  # noqa: BLE001
                lg = None
            for p in v:
                if lg:
                    f = media / p["id"] / f"logo{lg.suffix}"
                    if not f.exists():
                        f.symlink_to(lg.resolve())
    seen = []
    state = {"pool": pool}

    def queue_story(pid, html, title, delay=0, **extra):
        name = pid[11:] + ("-fill" if state.get("fill") else "")
        png = out / f"{name}.png"
        R.shoot(html, png, 1080, 1920)
        from aidaily import gate
        try:
            problems = gate.check(html, "story", png)
        except Exception as e:  # noqa: BLE001
            problems = [f"gate error {str(e)[:80]}"]
        seen.append((name, title, problems))
        return png  # no story is added to the pool: each format is drawn on the same data, as if it were the first of the day

    def filled():
        """The same posts with Instagram counts, so Most shared and Most saved can run."""
        return [dict(p, insights={"shares": 40 - i % 30, "saved": 25 - i % 20, **(p.get("insights") or {})}) for i, p in enumerate(state["pool"])]

    patches = [mock.patch.object(desk, "now", return_value=NOW), mock.patch.object(desk, "MEDIA", media),
               mock.patch.object(desk, "posts", lambda: [(p, None) for p in state["pool"]]), mock.patch.object(desk, "_queue_story", queue_story)]
    for p in patches:
        p.start()
    day = NOW.strftime("%Y-%m-%d")
    base = state["pool"]
    for slot, (_, build) in desk.STORY_SLOTS.items():
        if (only and slot not in only.split(",")) or slot == "whois":
            continue
        for fill in (False, True):
            state["fill"] = fill
            state["pool"] = filled() if fill else base
            if build(day, slot, desk._story_label(slot, NOW)):
                break
    state["pool"] = base
    # Who is this? with the desk's real repeat history: the stories it really sent (30 Nov and 3 Dec asked about Jensen Huang) are in
    # the data, and it is drawn at 3 Dec 11:00, the hour the desk built its second Huang question, to show who it would pick instead
    if not only or "whois" in only:
        wnow = datetime(2026, 12, 3, 11, 0, tzinfo=timezone.utc)
        early = [p for p in base if p["published"] <= wnow.isoformat()]
        past = [dict(p) for p in real_stories if (p.get("created") or "") < wnow.isoformat()]
        state["pool"], state["fill"] = early + past, False
        for name in ("whois", "whois-a"):
            (out / f"{name}.png").unlink(missing_ok=True)
        with mock.patch.object(desk, "now", return_value=wnow):
            made = desk.STORY_SLOTS["whois"][1](wnow.strftime("%Y-%m-%d"), "whois", desk._story_label("whois", wnow))
        print("whois at 3 Dec 11:00 with the real history:", "built" if made else "nothing built: no other person to ask about")
        state["pool"] = base
    # Which is bigger? and Fill the number want a money pair or a figure inside 7 days: drawn on older real posts of the desk
    allp = [dict(p, status="published", published=min(p.get("published") or p.get("publish_after") or NOW.isoformat(), (NOW - desk.timedelta(minutes=5)).isoformat()))
            for p, _ in desk.posts() if p.get("kind") is None and p.get("status") in ("published", "web", "queued") and p["id"] >= "2026-11-26" and p["id"] not in EXCLUDE]
    state["pool"], state["fill"] = allp, True
    if only:
        allp = []
    with mock.patch.object(desk, "_published", lambda hours: [p for p in allp if desk.social_allowed(p)]):
        for slot in ("bigger", "fill"):
            desk.STORY_SLOTS[slot][1](day, slot, desk._story_label(slot, NOW))
    # the close needs the day's ECB fix, which is not in the data until the afternoon: drawn as of Friday 4 Dec 22:00
    friday = datetime(2026, 12, 4, 22, 0, tzinfo=timezone.utc)
    state["fill"] = False
    with mock.patch.object(desk, "now", return_value=friday):
        if not only or "markets" in only:
            desk.STORY_SLOTS["markets"][1]("2026-12-04", "markets", desk._story_label("markets", friday))
    for p in patches:
        p.stop()
    for name, title, problems in sorted(seen):
        print(f"{name:20} {title[:34]:34} {'; '.join(problems)[:160] or 'gate clean'}")
    print(f"{len(seen)} images in {out}")


if __name__ == "__main__":
    main(*sys.argv[1:4])
