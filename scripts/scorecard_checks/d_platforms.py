"""Scorecard criteria 3c, 4b, 4c, 4e (WP5: takedown, corrections reach, alt text, Threads Sources reply).

Each check is fn(ctx) -> (met, evidence); ctx has posts, root, live, now. Read-only, offline unless ctx.live."""
import json
import re
import sys


def _desk(ctx):
    root = str(ctx.root)
    if root not in sys.path:
        sys.path.insert(0, root)
    from aidaily import corrections_push, desk, instagram, photometa, platforms, withdraw
    return desk, platforms, corrections_push, instagram, photometa, withdraw


def _ids(rows, n=6):
    rows = list(rows)
    return ", ".join(rows[:n]) + (f" (+{len(rows) - n} more)" if len(rows) > n else "")


def check_3c(ctx):
    desk, platforms, cp, instagram, photometa, withdraw = _desk(ctx)
    problems = []
    # 1. the API path for feed media is closed in code
    try:
        instagram.Client.__new__(instagram.Client).delete("1", story=False)
        problems.append("Client.delete sends DELETE for feed media")
    except instagram.IGError:
        pass
    main = (ctx.root / "aidaily" / "__main__.py").read_text()
    if "instagram_takedown" not in main:
        problems.append("the delete command does not use withdraw.instagram_takedown")
    if not re.search(r"^## Taking a post down", (ctx.root / "README.md").read_text(), re.M):
        problems.append("README has no takedown runbook section")
    # 2. no takedown left waiting for the owner for more than 10 minutes
    waiting = [p["id"] for p in ctx.posts if (p.get("takedown") or {}).get("state") == "manual"
               and (desk._stamp(p["takedown"].get("requested", "")) or ctx.now) < ctx.now - __import__("datetime").timedelta(minutes=10)]
    if waiting:
        problems.append(f"takedown still waiting for the owner: {_ids(waiting)}")
    # 3. proof: a takedown that ended with the permalink logged out at 404/410
    proven = [p["id"] for p in ctx.posts if (p.get("takedown") or {}).get("verdict") == "gone"]
    if not proven:
        problems.append("no takedown drill on record with a logged-out 404/410 (takedown.verdict gone): run the runbook on a test post")
    return (not problems), "; ".join(problems) or f"code path closed, runbook present, proven on {_ids(proven)}"


def check_4b(ctx):
    desk, platforms, cp, *_ = _desk(ctx)
    problems = []
    if set(platforms.NAMES) - set(cp.CHANNELS):
        problems.append(f"no correction channel for {sorted(set(platforms.NAMES) - set(cp.CHANNELS))}")
    rows = desk._load(ctx.root / "corrections.json", [])
    by = {p.get("id"): p for p in ctx.posts}
    short = []
    for c in rows:
        p = by.get(c.get("id")) if isinstance(c, dict) else None
        if not p or c.get("withdrawn"):
            continue
        plat = p.get("platforms") or {}
        done = (p.get("corrections") or {}).get(cp.key(c)) or {}
        want = [k for k in plat if k in platforms.NAMES and (plat[k] or {}).get("id") and not (plat[k] or {}).get("removed")]
        if p.get("media_id") and p.get("status") == "published" and p.get("kind") != "story":
            want.append("instagram")
        miss = [k for k in want if not ((done.get(k) or {}).get("at") or (done.get(k) or {}).get("skipped"))]
        if miss:
            short.append(f"{p['id']} missing {'/'.join(miss)}")
    if short:
        problems.append("corrections that did not reach every platform: " + "; ".join(short[:6]) + (f" (+{len(short) - 6})" if len(short) > 6 else ""))
    return (not problems), "; ".join(problems) or "every correction reached every platform of its post"


def check_4c(ctx):
    desk, platforms, cp, instagram, photometa, withdraw = _desk(ctx)
    bad = []
    for p in ctx.posts:
        if not p.get("headlines") or p.get("status") not in ("published", "web"):
            continue
        slot = (p.get("platforms") or {}).get("bluesky") or {}
        if slot.get("format") != "image" or not slot.get("id"):
            continue
        if slot.get("alt") is not None:
            alt = slot["alt"]
            head = p["headlines"][0]
            seen = alt[len(head) + 2:] if alt.startswith(head + ". ") else ""
            wrong = "Archive photo:" in alt or re.search(r"[^\x00-ɏ‘-”€]", alt) or (seen and not platforms.image_shows_photo(p))
        else:
            # sent before the alt was recorded: what the old rule would have said, against what the image showed
            seen = photometa.photo_description(p)
            wrong = bool(seen) and (not platforms.image_shows_photo(p) or seen != photometa.platform_description(p))
        if wrong:
            bad.append(p["id"])
    # what the rule gives today for every post, whatever platform it went to
    leaks = [p["id"] for p in ctx.posts if p.get("headlines") and (lambda a: "Archive photo:" in a or re.search(r"[^\x00-ɏ‘-”€]", a))(platforms._image_alt(p))]
    problems = []
    if bad:
        problems.append(f"Bluesky image posts sent with an alt that does not describe the uploaded image: {_ids(bad)} (alt cannot be edited)")
    if leaks:
        problems.append(f"the rule still gives a filename or non-English alt for {_ids(leaks)}")
    return (not problems), "; ".join(problems) or "every recorded or computed alt describes the uploaded image, English, no filename"


def check_4e(ctx):
    desk, platforms, *_ = _desk(ctx)
    owed, in_progress = [], []
    for p in ctx.posts:
        slot = (p.get("platforms") or {}).get("threads") or {}
        if not platforms.threads_reply_open(p):
            continue
        tries = slot.get("reply_tries", 0)
        # a retry is recorded once the completer has tried and may try again; before that nothing says one will come
        if tries and tries < platforms.REPLY_MAX_TRIES and not slot.get("reply_gave_up"):
            in_progress.append(p["id"])
        else:
            owed.append(p["id"])
    if owed:
        return False, f"Threads posts with no Sources reply and no recorded retry in progress: {_ids(owed)}"
    return True, "every Threads post has its Sources reply" + (f"; retry in progress for {_ids(in_progress)}" if in_progress else "")


CHECKS = {"3c": check_3c, "4b": check_4b, "4c": check_4c, "4e": check_4e}
