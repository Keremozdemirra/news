"""Scorecard checks for area J (growth measurement) and the two measurement-shaped ones of D and A: 4d and 1g.

Each fn(ctx) -> (met, evidence). Read-only, from ctx.posts and the files under ctx.root; the network is touched only
when ctx.live is True (1g compares the stored series with the ECB's own file then). A criterion that can only be proven
over time returns (False, what is still missing), never a guess.
"""
import json
import re
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

PLATFORMS = ("instagram", "threads", "facebook", "bluesky", "telegram", "youtube")
SENT = ("sent", "imported")


def _root_on_path(ctx):
    root = str(Path(ctx.root))
    if root not in sys.path:
        sys.path.insert(0, root)


def _json(ctx, *parts):
    path = Path(ctx.root).joinpath(*parts)
    return json.loads(path.read_text()) if path.exists() else {}


def _ts(text):
    try:
        t = datetime.fromisoformat(str(text).replace("Z", "+00:00"))
    except ValueError:
        return None
    return t if t.tzinfo else t.replace(tzinfo=timezone.utc)


def _weekday_before(d):
    d -= timedelta(days=1)
    while d.weekday() > 4:
        d -= timedelta(days=1)
    return d


# ------------------------------------------------------------------ 10a

def check_10a(ctx):
    """Share of Instagram posts older than 48 h with a stored reach number, and no standing refusal."""
    old = [p for p in ctx.posts if p.get("status") == "published" and p.get("media_id") and p.get("kind") != "story"
           and (_ts(p.get("published")) or ctx.now) <= ctx.now - timedelta(hours=48)]
    got = [p for p in old if isinstance(((p.get("metrics") or {}).get("instagram") or {}).get("reach"), (int, float))]
    refused = (_json(ctx, "state", "insights", "checkpoints.json").get("refused") or {}).get("at")
    share = len(got) / len(old) if old else 0.0
    ev = f"{len(got)} of {len(old)} Instagram posts older than 48 h have a reach number ({share:.0%}, needs 90%)"
    if refused:
        ev += f"; insights refused since {refused[:16]}Z (IG_TOKEN needs the insights scope)"
    return bool(old) and share >= 0.9 and not refused, ev


# ------------------------------------------------------------------ 10b

def check_10b(ctx):
    """The newest day of state/metrics.json: six follower counts, none null, Facebook not 0, no error for any of them."""
    days = _json(ctx, "state", "metrics.json").get("days") or {}
    if not days:
        return False, "state/metrics.json has no day"
    day = sorted(days)[-1]
    row = days[day]
    rows, errors = row.get("platforms") or {}, row.get("errors") or {}
    bad = []
    for name in PLATFORMS:
        n = (rows.get(name) or {}).get("followers")
        if not isinstance(n, int) or isinstance(n, bool):
            bad.append(f"{name} followers null")
        elif n == 0 and name == "facebook":
            bad.append("facebook followers 0 (a failed read, not an audience)")
        if name in errors:
            bad.append(f"{name} error: {str((errors[name] or {}).get('first', ''))[:70]}")
    return not bad, f"{day}: " + ("all six followers read, no error key" if not bad else "; ".join(bad))


# ------------------------------------------------------------------ 10c

def _newsletter_sends(ctx):
    """{date: entry} for every day the email is recorded as sent, from the state and its history."""
    got = _json(ctx, "state", "newsletter.json")
    out = {}
    for e in [*(got.get("history") or []), got]:
        if e.get("date") and e.get("status") in SENT:
            out[e["date"]] = e
    return got, out


def unattended(entry):
    """Sent in the 17:25-18:15 UTC window of its own weekday by the cron or by the tick (github-actions[bot]), not by a person."""
    at, trig = _ts(entry.get("at") or ""), entry.get("trigger") or {}
    if not at or not entry.get("date") or at.date().isoformat() != entry["date"] or date.fromisoformat(entry["date"]).weekday() > 4:
        return False
    if not ((17, 25) <= (at.hour, at.minute) <= (18, 15)):
        return False
    return trig.get("event") == "schedule" or str(trig.get("actor", "")).endswith("[bot]")


def streak(days):
    """The longest run of consecutive weekdays (Friday then Monday count as consecutive) in a set of ISO dates."""
    best = cur = 0
    prev = None
    for d in sorted(days):
        x = date.fromisoformat(d)
        cur = cur + 1 if prev is not None and _weekday_before(x) == prev else 1
        best, prev = max(best, cur), x
    return best


def check_10c(ctx):
    got, sends = _newsletter_sends(ctx)
    auto = {d for d, e in sends.items() if unattended(e)}
    run = streak(auto)
    # the count is recorded by the newsletter run (weekdays) and, once the daily table has the key, by metrics.json
    counted = set((got.get("subscribers") or {}))
    counted |= {d for d, r in (_json(ctx, "state", "metrics.json").get("days") or {}).items() if (r.get("newsletter") or {}).get("subscribers") is not None}
    week = [(ctx.now.date() - timedelta(days=i)).isoformat() for i in range(1, 8)]
    missing = [d for d in week if d not in counted]
    legacy = sorted(d for d, e in sends.items() if not e.get("trigger"))
    ev = (f"{run} consecutive weekdays sent unattended (needs 5; {len(sends)} sends recorded"
          + (f", {len(legacy)} without a recorded trigger: {', '.join(legacy[:3])}" if legacy else "") + "); "
          + (f"subscriber count recorded for each of the last 7 days" if not missing else f"subscriber count missing for {len(missing)} of the last 7 days ({', '.join(missing[:3])}...)"))
    return run >= 5 and not missing, ev


# ------------------------------------------------------------------ 10e

def check_10e(ctx):
    _root_on_path(ctx)
    from aidaily import insights
    state = Path(ctx.root) / "state"
    own = {"id": "t", "platforms": {"threads": {"id": "1", "reply": {"id": "2"}}}}
    own_only = insights.clean(own, "threads", {"views": 80, "replies": 1, "likes": 0})
    other = insights.clean(own, "threads", {"views": 80, "replies": 3, "likes": 0})
    fresh = insights.clean(own, "threads", {"views": 80, "replies": 0, "own_replies": 1})
    ok_replies = (own_only["replies"], other["replies"], fresh["replies"]) == (0, 2, 0)
    table_ok = ("insufficient" in insights.lift_text({"n": insights.MIN_N - 1, "lift": 1.2})
                and "insufficient" not in insights.lift_text({"n": insights.MIN_N, "lift": 1.2}))
    stored = (json.loads((state / "weights.json").read_text()) if (state / "weights.json").exists() else {})
    trusted = insights.trusted_weights(state)
    legacy = {c: w for c, w in stored.items() if c not in trusted}
    threads = [p for p in ctx.posts if (((p.get("platforms") or {}).get("threads") or {}).get("reply") or {}).get("id")
               and (p.get("metrics") or {}).get("threads")]
    fixed = sum(1 for p in threads if insights.clean(p, "threads", p["metrics"]["threads"]) != p["metrics"]["threads"])
    ev = (f"own reply removed: {'yes' if ok_replies else 'NO'}; groups under {insights.MIN_N} posts read 'insufficient data': {'yes' if table_ok else 'NO'}; "
          f"our reply is taken out of {fixed} of {len(threads)} stored Threads reads; "
          f"state/weights.json holds {len(stored)} weight(s), {len(legacy)} on fewer than {insights.MIN_N} posts "
          f"({', '.join(sorted(legacy)) or 'none'}), ignored by desk.pick; the weekly run rewrites the file")
    return ok_replies and table_ok, ev


# ------------------------------------------------------------------ 4d

FEED_KINDS = (None, "", "news", "data")
SLOT_MINUTES = 100


def _sends(ctx, name):
    """Send times of one platform from the post records: Instagram feed posts by published, the rest by platforms.<name>.at
    (a send with an id; a withdrawn one still used its slot)."""
    out = []
    for p in ctx.posts:
        if name == "instagram":
            if p.get("status") == "published" and p.get("media_id") and p.get("kind") in FEED_KINDS:
                t = _ts(p.get("published"))
                t and out.append(t)
        else:
            slot = (p.get("platforms") or {}).get(name) or {}
            t = _ts(slot.get("at")) if slot.get("id") else None
            t and out.append(t)
    return sorted(out)


def check_4d(ctx):
    cfg = _json(ctx, "desk.json")
    slots, caps = cfg.get("platform_slots_utc") or {}, cfg.get("platform_daily_max") or {}
    caps = {**caps, **({"instagram": cfg["instagram_feed_daily_max"]} if cfg.get("instagram_feed_daily_max") else {})}
    today = ctx.now.date()
    days = [today - timedelta(days=i) for i in range(1, 8)]
    problems = []
    for name in sorted(set(slots) | set(caps)):
        sends = _sends(ctx, name)
        for d in days:
            start = datetime(d.year, d.month, d.day, tzinfo=timezone.utc)
            n = sum(1 for t in sends if start <= t < start + timedelta(days=1))
            if name in caps and n > caps[name]:
                problems.append(f"{name} {d:%d %b} sent {n} over its {caps[name]}")
            for h in sorted(slots.get(name) or []):
                lo = start + timedelta(hours=h)
                if not any(lo <= t < lo + timedelta(minutes=SLOT_MINUTES) for t in sends):
                    problems.append(f"{name} {d:%d %b} {h:02d}:00 empty")
    total = sum(len(slots.get(n) or []) for n in slots) * len(days)
    ev = f"last 7 UTC days, {total} slots: " + (f"{len(problems)} failures, first {'; '.join(problems[:4])}" if problems else "every slot filled within 100 minutes, no cap exceeded")
    return not problems, ev


# ------------------------------------------------------------------ 1g

CLOSE_ROW = re.compile(r"^(?P<label>[^:\n]+): (?P<val>\$?[\d,.]+%?)(?: \((?P<d>\d{1,2} \w{3})\))?(?:, (?P<arrow>[▲▼]) (?P<ch>[\d.]+))?", re.M)


def _decimals(text):
    return len(text.split(".")[1].rstrip("%")) if "." in text else 0


def check_1g(ctx):
    _root_on_path(ctx)
    from aidaily import datacard, markets
    m = _json(ctx, "state", "markets.json")
    series = m.get("series") or {}
    if not series:
        return False, "state/markets.json has no series"
    bad, tested = [], 0
    at = lambda key, d: next((v for dd, v in series.get(key) or [] if dd == d), None)  # noqa: E731
    # 1. the stored raw sources against the series derived from them, on the raw's own date
    fx = m.get("fx") or {}
    r = fx.get("rates") or {}
    if fx.get("date") and {"USD", "JPY", "GBP", "CNY"} <= set(r):
        for key, want in (("eurusd", r["USD"]), ("usdjpy", r["JPY"] / r["USD"]), ("gbpusd", r["USD"] / r["GBP"]), ("usdcny", r["CNY"] / r["USD"])):
            got = at(key, fx["date"])
            if got is not None:
                tested += 1
                if abs(got - want) > 10 ** -(markets.SERIES[key][2] + 2):
                    bad.append(f"{key} {fx['date']}: series {got:.6f}, ECB rates give {want:.6f}")
    for row in (m.get("ust") or []) + (m.get("curve") or []):
        for key, col in (("ust10", "10YEAR"), ("ust2", "2YEAR")):
            got = at(key, row.get("date"))
            if got is not None and col in row:
                tested += 1
                if abs(got - row[col]) > 0.0051:
                    bad.append(f"{key} {row['date']}: series {got}, Treasury row {row[col]}")
    # 2. every Markets-close post: each printed value and move against the stored series, at the displayed decimals
    labels = {markets.SERIES[k][0]: k for k in markets.SERIES}
    closes = sorted((p for p in ctx.posts if p.get("kind") == "data" and str(p.get("caption", "")).startswith("Markets close")), key=lambda p: p["id"])
    for p in closes:
        year = p["id"][:4]
        for row in CLOSE_ROW.finditer(p["caption"]):
            key = labels.get(row["label"])
            if not key or not row["d"]:
                continue
            d = datetime.strptime(f"{row['d']} {year}", "%d %b %Y").date().isoformat()
            pts = series.get(key) or []
            idx = next((i for i, (dd, _) in enumerate(pts) if dd == d), None)
            if idx is None:
                continue  # the series no longer holds that day (kept ~90 readings): not testable, not failed
            tested += 1
            v, nd = pts[idx][1], markets.SERIES[key][2]
            if markets.fmt(key, v) != row["val"]:
                bad.append(f"{p['id']} {row['label']}: printed {row['val']}, series {markets.fmt(key, v)}")
            if row["ch"] is not None and idx:
                ch = abs(v - pts[idx - 1][1])
                if f"{ch:.{_decimals(row['ch'])}f}" != row["ch"]:
                    bad.append(f"{p['id']} {row['label']}: printed move {row['ch']}, series {ch:.{_decimals(row['ch'])}f}")
    # 3. the number card of each of the last three days, recomputed from the series
    latest = max((pts[-1][0] for pts in series.values() if pts), default=None)
    cards = datacard.cards(m, latest) if latest else {}
    for day, c in sorted(cards.items())[-3:]:
        pts = [p for p in series[c["key"]] if p[0] <= day]
        tested += 1
        if (c["d"], c["v"]) != tuple(pts[-1]):
            bad.append(f"card {day}: shows {c['d']} {c['v']}, series ends {pts[-1]}")
        elif abs(c["ch"] - (pts[-1][1] - pts[-2][1])) > 1e-9 or abs(c["pct"] - 100 * (pts[-1][1] - pts[-2][1]) / pts[-2][1]) > 1e-9:
            bad.append(f"card {day}: move does not match the last two readings")
    live = ""
    if ctx.live:
        try:
            live = _live_ecb(m, markets, bad)
        except Exception as e:  # noqa: BLE001
            live = f"; live ECB comparison failed ({type(e).__name__})"
    ev = f"{tested} stored figures recomputed from the stored sources ({len(closes)} Markets-close posts, {len(cards)} cards)" + \
         (f"; {len(bad)} disagree: {'; '.join(bad[:5])}" if bad else "; all agree at displayed precision") + \
         (live or "; the ECB, Treasury and EIA files themselves were not re-read (run with --live)")
    return tested > 0 and not bad, ev


def _live_ecb(m, markets, bad):
    """The ECB's own 90-day file against the stored euro series, on every date both hold."""
    new = markets.parse_ecb_hist(markets._get(markets.ECB_HIST))
    n = 0
    for key, pts in new.items():
        have = dict((m.get("series") or {}).get(key) or [])
        for d, v in pts:
            if d in have:
                n += 1
                if abs(have[d] - v) > 10 ** -(markets.SERIES[key][2] + 2):
                    bad.append(f"live ECB {key} {d}: stored {have[d]:.6f}, ECB {v:.6f}")
    return f"; live ECB file compared on {n} readings"


CHECKS = {"10a": check_10a, "10b": check_10b, "10c": check_10c, "10e": check_10e, "4d": check_4d, "1g": check_1g}
