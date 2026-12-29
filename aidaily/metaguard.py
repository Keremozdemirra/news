"""Meta app-level block: stop calling, and see how close the desk runs to Meta's limits. Standard library only.

3 to 8 Dec 2026 Meta answered every call of the app (Instagram, Facebook, Threads, even debug_token) with
{"message": "API access blocked.", "code": 200, "error_subcode": 5258005}. Meta documents neither the subcode nor how it
lifts. The desk kept calling: 147 failed Instagram account reads, 214 failed Facebook calls on 3 Dec alone. Retrying a blocked
app is the worst answer, so on that error every Meta call stops for BLOCK_HOURS (state/meta-block.json) and the health check
says so (liveness.meta_blocked).

Also here, because they come from the same answers:
 - the X-App-Usage and X-Business-Use-Case-Usage response headers, and Instagram's content_publishing_limit, written to
   state/meta-usage.json (at most every USAGE_EVERY_MINUTES, sooner when a figure jumps), so there is data on how near the
   limits the desk runs. Header format: developers.facebook.com/docs/graph-api/overview/rate-limiting (read 2026-12-08).
 - the Instagram API publish cap: desk.json ig_api_daily_cap (30) until the account has gone ig_api_clean_days (14) days
   without a block, then story_quota_stop. The 30 is a judgment, not a Meta number (RISKS-1208, 8 Dec 2026).
"""
import json
import re
from datetime import datetime, timedelta, timezone
from urllib.parse import urlparse

BLOCK_HOURS = 6
USAGE_EVERY_MINUTES = 30
POLL_EVERY_MINUTES = 55
BLOCK_FILE = "meta-block.json"
USAGE_FILE = "meta-usage.json"
HISTORY = 48
META_SUFFIXES = ("facebook.com", "instagram.com", "threads.net", "threads.com")


class MetaBlocked(RuntimeError):
    """A Meta call was not sent because the app is blocked; nothing went to Meta."""


def is_block(text):
    """Subcode 5258005, or code 200 with "API access blocked"."""
    t = str(text)
    return "5258005" in t or bool(re.search(r"API access blocked", t, re.I) and re.search(r'"code"\s*:\s*200\b|\bcode 200\b', t))


def is_meta(url):
    host = (urlparse(str(url)).hostname or "").lower()
    return host.startswith("graph") and host.endswith(META_SUFFIXES)


def _desk():
    from . import desk
    return desk


def _read(name):
    d = _desk()
    return d._load(d.STATE / name, {})


def _write(name, data):
    d = _desk()
    d._save(d.STATE / name, data)


def _stamp(text):
    try:
        t = datetime.fromisoformat(text)
        return t if t.tzinfo else t.replace(tzinfo=timezone.utc)
    except (TypeError, ValueError):
        return None


def blocked_until():
    """When the pause ends, or None."""
    until = _stamp(_read(BLOCK_FILE).get("until"))
    return until if until and until > _desk().now() else None


def guard(url):
    """Raise MetaBlocked instead of calling a Meta host while the pause lasts. Hosts that are not Meta's pass."""
    until = blocked_until() if is_meta(url) else None
    if until:
        # no code or subcode in this text: the next noted error must not read its own message as a new block
        raise MetaBlocked(f"Meta calls are paused until {until:%Y-%m-%d %H:%M} UTC (the app was blocked); nothing was sent")


def note(error):
    """Start the pause when `error` is Meta's app block. True when it is. A pause already running is not extended."""
    if not is_block(error):
        return False
    d = _desk()
    t = d.now()
    got = _read(BLOCK_FILE)
    if not blocked_until():
        until = t + timedelta(hours=BLOCK_HOURS)
        _write(BLOCK_FILE, {"until": until.isoformat(timespec="seconds"), "set": t.isoformat(timespec="seconds"),
                            "last_block": t.isoformat(timespec="seconds"), "subcode": 5258005,
                            "error": re.sub(r"(?i)(access_token|token)=[^&\s\"']+", r"\1=<redacted>", str(error))[:300],
                            "blocks": int(got.get("blocks", 0)) + 1})
        print(f"Meta blocked the app (API access blocked): every Meta call paused until {until:%Y-%m-%d %H:%M} UTC")
    return True


def last_block():
    return _stamp(_read(BLOCK_FILE).get("last_block"))


# ------------------------------------------------------------------ the Instagram API publish cap

def clean_days(t=None):
    """Whole days since the last block; None when none is recorded (then the cap stays at its low value)."""
    t = t or _desk().now()
    lb = last_block()
    return None if lb is None else max(0, (t - lb).days)


def ig_total_stop(t=None):
    """The Instagram API publishes (feed, stories, Reels) allowed in 24 hours: ig_api_daily_cap until the account has had
    ig_api_clean_days days without a block, then story_quota_stop."""
    c = _desk().CONFIG
    cap, top = c.get("ig_api_daily_cap", 30), c.get("story_quota_stop", 90)
    clean = clean_days(t)
    return top if clean is not None and clean >= c.get("ig_api_clean_days", 14) else min(cap, top)


def ig_total_24h():
    """Instagram API publishes of the last 24 hours: feed and carousel posts and Reels in the queue, stories, the daily recap Reel and the trial-Reel lane's Reels."""
    d = _desk()
    n = d.published_last_24h() + d.stories_last_24h()
    from . import reel
    sent = _stamp(reel._state().get("published"))
    n += 1 if sent and d.now() - sent < timedelta(hours=24) else 0
    # the trial-Reel lane's Reels (trial or normal): published through the same API, so they count against the same cap
    lane = d._load(d.STATE / "trial-reels.json", {}).get("reels", [])
    cut = d.now() - timedelta(hours=24)
    n += sum(1 for s in d.short_crosspost_stamps("instagram") if s > cut)  # hand-made Shorts, sent or claimed
    return n + sum(1 for r in lane if r.get("media_id") and _stamp(r.get("published")) and _stamp(r["published"]) > cut)


def ig_over_cap(extra=0, story=False):
    """At the cap. A story stops short of it by ig_api_feed_reserve (6, the feed's daily maximum) while the low cap holds, so stories cannot use up the
    places the feed posts need (feed posts keep the room, as they did under story_quota_stop)."""
    stop = ig_total_stop()
    if story and stop < _desk().CONFIG.get("story_quota_stop", 90):
        stop = max(1, stop - _desk().CONFIG.get("ig_api_feed_reserve", 6))
    return ig_total_24h() + extra >= stop


# ------------------------------------------------------------------ usage

def _pcts(obj):
    """Every number in a usage answer that is a percent of a limit (call_count, total_cputime, total_time)."""
    if isinstance(obj, dict):
        return [v for k, v in obj.items() if k in ("call_count", "total_cputime", "total_time") and isinstance(v, (int, float))] \
            + [p for v in obj.values() if isinstance(v, (dict, list)) for p in _pcts(v)]
    if isinstance(obj, list):
        return [p for v in obj for p in _pcts(v)]
    return []


def parse_usage(headers):
    """{"app": ..., "buc": ...} from the two usage headers (a missing or unreadable one is left out)."""
    out = {}
    for header, key in (("X-App-Usage", "app"), ("X-Business-Use-Case-Usage", "buc")):
        raw = headers.get(header) if headers is not None else None
        if raw:
            try:
                out[key] = json.loads(raw)
            except (TypeError, ValueError):
                pass
    return out


def record_usage(url, headers):
    """Keep the newest usage figures. Written to state at most every USAGE_EVERY_MINUTES, earlier when the highest figure
    rose by 10 points or passed 80, because state/ is committed and a write per call would be a commit per call."""
    if not is_meta(url):
        return
    got = parse_usage(headers)
    if not got:
        return
    t = _desk().now()
    cur = _read(USAGE_FILE)
    top = max(_pcts(got) or [0])
    last = _stamp(cur.get("updated"))
    if last and t - last < timedelta(minutes=USAGE_EVERY_MINUTES) and top < 80 and top - cur.get("max_pct", 0) < 10:
        return
    hist = (cur.get("history") or [])[-(HISTORY - 1):] + [[t.isoformat(timespec="minutes"), top]]
    _write(USAGE_FILE, {**cur, **got, "updated": t.isoformat(timespec="seconds"), "max_pct": top, "history": hist})


def record_publishing_limit(row):
    """Instagram's content_publishing_limit row ({"quota_usage", "config": {"quota_total", ...}}), kept beside the headers."""
    t = _desk().now()
    cur = _read(USAGE_FILE)
    _write(USAGE_FILE, {**cur, "ig_publishing_limit": {"at": t.isoformat(timespec="seconds"), **(row or {})}})


def poll_publishing_limit(client=None):
    """About once an hour: read content_publishing_limit and log it. Nothing while the pause runs; never raises."""
    try:
        d = _desk()
        if blocked_until():
            return None
        at = _stamp((_read(USAGE_FILE).get("ig_publishing_limit") or {}).get("at"))
        if at and d.now() - at < timedelta(minutes=POLL_EVERY_MINUTES):
            return None
        if client is None:
            if not d.configured():
                return None
            from .instagram import Client
            client = Client()
        row = client.quota()
        record_publishing_limit(row)
        return row
    except Exception as e:  # noqa: BLE001  a measurement never stops a publish run
        if not note(e):
            record_publishing_limit({"error": str(e)[:160]})  # stamped, so a failing read is not retried every run
        print(f"meta usage: content_publishing_limit not read: {str(e)[:160]}")
        return None
