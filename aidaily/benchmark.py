"""Peer benchmark (E120) and Bluesky feed appearance (E084), from public endpoints only.

Read-only: no login, no token, no secret. Bluesky comes from the public AppView (getProfile, getAuthorFeed, getFeed), Threads and
Telegram from the public profile pages. A number a page does not show is "unknown", never a guess. state/benchmark.json keeps the
last snapshots so the next run can compute growth; state/feeds.json keeps one line a day for the 14-day feed log. Both are rendered
into the Monday file reports/week-<date>.md (status.weekly adds them; the jobs also refresh the section when the file exists).
"""
import json
import re
import statistics
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone

from . import desk

APPVIEW = "https://public.api.bsky.app/xrpc"
UA = "Boardread-benchmark/1 (+https://boardread.news; read-only public pages)"
OWN_HANDLE = "boardread.news"
KEEP = 12  # snapshots kept for growth rates
FEED_DAYS = 60  # daily feed lines kept; the decision needs 14

# Accounts named in the 2026-11-30 competitor research (boardread/competitors-all-2026-11-30.md). Handles as on their public pages.
BLUESKY_PEERS = ["carlquintanilla.bsky.social", "josephpolitano.bsky.social", "roryjohnston.bsky.social",
                 "decisiondeskhq.bsky.social", "tker.co", "calculatedrisk.bsky.social", "mikezaccardi.bsky.social",
                 "yardeniresearch.bsky.social", "reuters.com", "platypuseconomics.bsky.social"]
THREADS_PEERS = ["reuters", "financialtimes", "wsj", "bloombergbusiness", "cnbc", "yahoofinance", "axios", "semafor",
                 "theinformation", "morningbrew", "thedailyupside", "benzinga"]
TELEGRAM_PEERS = ["OnlyFinance_Pro", "finance1", "business1", "Fin_Watch", "thefinancejournal", "growwdigest"]
THREADS_OWN, TELEGRAM_OWN = "boardread", "boardread"

# Business feeds, by their public page. at-uris are resolved from the page (handle or DID, then the record key).
FEEDS = {
    "EconSky": "https://bsky.app/profile/paulgp.com/feed/aaabqfmu2zuck",
    "Stock Market": "https://bsky.app/profile/did:plc:u7et7kmw7evmiefdmlf2gztd/feed/aaai6g5vh2irq",
    "Trading": "https://bsky.app/profile/did:plc:vo7tbj7e6pzsvjf2ghihkjun/feed/aaafqx3dmqud2",
    "Financial News": "https://bsky.app/profile/did:plc:5mh2hq3t3oqkxqbpgh34gcph/feed/aaaka7pwfbjt2",
    "Trade Policy": "https://bsky.app/profile/did:plc:xqzu2eazvxb5fohoc4nap33y/feed/aaab5ctu4u4fc",
    "aendra News": "https://bsky.app/profile/aendra.com/feed/verified-news",
    "Trending Finance": "https://bsky.app/profile/did:plc:t26pw5zbvjkx5z5eo3axomoc/feed/trending-finance",
    "Finance": "https://bsky.app/profile/did:plc:fpomndzixozxww4ecxnilo35/feed/aaajwst4kvtni",
    "Business News": "https://bsky.app/profile/did:plc:fl67s5eg6pugdspdhnhqexww/feed/business-news",
    "Stocks": "https://bsky.app/profile/did:plc:t26pw5zbvjkx5z5eo3axomoc/feed/stock-market",
}
FEED_PAGE = re.compile(r"/profile/([^/\s]+)/feed/([^/?#\s]+)")


def http(url, params=None):
    """GET, bytes. The one place that touches the network, so tests pass their own."""
    full = url + ("?" + urllib.parse.urlencode(params, doseq=True) if params else "")
    req = urllib.request.Request(full, headers={"User-Agent": UA, "Accept-Language": "en"})
    with urllib.request.urlopen(req, timeout=25) as r:
        return r.read(2_000_000)


def _json(get, endpoint, params):
    return json.loads(get(f"{APPVIEW}/{endpoint}", params))


def _when(s):
    try:
        d = datetime.fromisoformat(str(s).replace("Z", "+00:00"))
        return d if d.tzinfo else d.replace(tzinfo=timezone.utc)
    except ValueError:
        return None


# ------------------------------------------------------------------ Bluesky accounts

def own_posts(get, actor, want=100, pages=4):
    """The account's own latest posts (reposts and the account's replies left out), newest first, at most `want`."""
    out, cursor = [], None
    for _ in range(pages):
        params = {"actor": actor, "limit": 100, "filter": "posts_no_replies"}
        if cursor:
            params["cursor"] = cursor
        page = _json(get, "app.bsky.feed.getAuthorFeed", params)
        out += [i["post"] for i in page.get("feed", []) if not i.get("reason") and "post" in i]
        cursor = page.get("cursor")
        if len(out) >= want or not cursor or not page.get("feed"):
            break
    return out[:want]


def post_stats(posts):
    """Posts a day over the span the sample covers (floor one hour, so a burst is not read as 24 a day), and the medians."""
    if not posts:
        return {"posts": 0, "per_day": None, "median_likes": None, "median_reposts": None, "median_replies": None}
    times = sorted(t for t in (_when((p.get("record") or {}).get("createdAt") or p.get("indexedAt")) for p in posts) if t)
    span = max((times[-1] - times[0]).total_seconds(), 3600) / 86400 if len(times) > 1 else None
    med = lambda k: statistics.median(p.get(k) or 0 for p in posts)  # noqa: E731
    return {"posts": len(posts), "per_day": round(len(posts) / span, 2) if span else None,
            "median_likes": med("likeCount"), "median_reposts": med("repostCount"), "median_replies": med("replyCount")}


def bluesky_account(get, actor):
    """One account's row, or {"handle": actor, "error": why}: a peer that no longer resolves is named, not dropped."""
    try:
        prof = _json(get, "app.bsky.actor.getProfile", {"actor": actor})
        row = {"handle": prof.get("handle", actor), "followers": prof.get("followersCount"), "total_posts": prof.get("postsCount")}
        row.update(post_stats(own_posts(get, prof.get("did") or actor)))
        return row
    except (urllib.error.URLError, OSError, ValueError, KeyError) as e:
        return {"handle": actor, "error": str(e)[:100]}


# ------------------------------------------------------------------ Threads and Telegram public pages

def parse_count(text):
    """'86 723', '1.2M', '4,700', '36.9K' as an int, else None."""
    m = re.fullmatch(r"\s*([\d][\d.,\s  ]*)\s*([KkMm]?)\s*", text or "")
    if not m:
        return None
    num, unit = m.group(1).strip(), m.group(2).upper()
    if unit:
        try:
            return round(float(num.replace(",", "")) * (1000 if unit == "K" else 1_000_000))
        except ValueError:
            return None
    digits = re.sub(r"[^\d]", "", num)
    return int(digits) if digits else None


THREADS_FOLLOWERS = re.compile(r"([\d][\d.,]*\s?[KMkm]?)\s+Followers", re.I)
TELEGRAM_SUBS = re.compile(r'tgme_page_extra">\s*([\d][\d\s.,  ]*[KMkm]?)\s+(?:subscribers|members)', re.I)


def threads_followers(get, handle):
    """Followers from the public profile page's own description; "unknown" when the page does not show one."""
    try:
        m = THREADS_FOLLOWERS.search(get(f"https://www.threads.com/@{handle}").decode("utf-8", "replace"))
    except (urllib.error.URLError, OSError):
        return "unknown"
    n = parse_count(m.group(1)) if m else None
    return n if n is not None else "unknown"


def telegram_subscribers(get, channel):
    try:
        m = TELEGRAM_SUBS.search(get(f"https://t.me/{channel}").decode("utf-8", "replace"))
    except (urllib.error.URLError, OSError):
        return "unknown"
    n = parse_count(m.group(1)) if m else None
    return n if n is not None else "unknown"


# ------------------------------------------------------------------ the weekly snapshot

def snapshot(get=http, today=None):
    day = (today or desk.now()).strftime("%Y-%m-%d")
    bsky = [bluesky_account(get, a) for a in [OWN_HANDLE] + BLUESKY_PEERS]
    threads = {h: threads_followers(get, h) for h in [THREADS_OWN] + THREADS_PEERS}
    telegram = {c: telegram_subscribers(get, c) for c in [TELEGRAM_OWN] + TELEGRAM_PEERS}
    return {"date": day, "bluesky": bsky, "threads": threads, "telegram": telegram}


def run_benchmark(get=http, today=None, path=None):
    path = path or desk.STATE / "benchmark.json"
    snap = snapshot(get, today)
    old = desk._load(path, {})
    if not any("error" not in a for a in snap["bluesky"]):  # offline or blocked: keep the last good file
        print("benchmark: no Bluesky account could be read; nothing recorded")
        return snap
    hist = [s for s in old.get("snapshots", []) if s.get("date") != snap["date"]] + [snap]
    desk._save(path, {"latest": snap, "snapshots": hist[-KEEP:]})
    ok = [a for a in snap["bluesky"] if "error" not in a]
    print(f"benchmark: {len(ok)} of {len(snap['bluesky'])} Bluesky accounts read, "
          f"{sum(isinstance(v, int) for v in snap['threads'].values())} of {len(snap['threads'])} Threads, "
          f"{sum(isinstance(v, int) for v in snap['telegram'].values())} of {len(snap['telegram'])} Telegram")
    return snap


# ------------------------------------------------------------------ feeds

def resolve_feed(get, page_url, cache):
    """The at-uri of a feed from its public page URL: handle or DID, then the record key."""
    m = FEED_PAGE.search(page_url)
    if not m:
        raise ValueError(f"not a feed page: {page_url}")
    who, rkey = m.groups()
    did = who if who.startswith("did:") else cache.get(who)
    if not did:
        did = _json(get, "com.atproto.identity.resolveHandle", {"handle": who})["did"]
        cache[who] = did
    return f"at://{did}/app.bsky.feed.generator/{rkey}"


def check_feeds(get=http, today=None, path=None, own=OWN_HANDLE):
    """One line a day: which feeds were read, which showed a Boardread post in their latest 100, and which failed."""
    path = path or desk.STATE / "feeds.json"
    day = (today or desk.now()).strftime("%Y-%m-%d")
    old = desk._load(path, {})
    cache, rows = dict(old.get("handles", {})), {}
    try:
        own_did = _json(get, "app.bsky.actor.getProfile", {"actor": own}).get("did")
    except (urllib.error.URLError, OSError, ValueError):
        own_did = None
    for name, page in FEEDS.items():
        row = {"page": page}
        try:
            uri = row["uri"] = resolve_feed(get, page, cache)
            info = _json(get, "app.bsky.feed.getFeedGenerator", {"feed": uri}).get("view", {})
            row["likes"] = info.get("likeCount")
            items = _json(get, "app.bsky.feed.getFeed", {"feed": uri, "limit": 100}).get("feed", [])
            hits = [i["post"]["uri"] for i in items if (i["post"].get("author") or {}).get("did") == own_did
                    or (i["post"].get("author") or {}).get("handle") == own]
            row.update({"read": len(items), "boardread_posts": hits})
        except (urllib.error.URLError, OSError, ValueError, KeyError) as e:
            row["error"] = str(e)[:100]
        rows[name] = row
    line = {"date": day, "feeds_read": sum("error" not in r for r in rows.values()),
            "feeds_with_boardread": sorted(n for n, r in rows.items() if r.get("boardread_posts"))}
    if not line["feeds_read"]:
        print("feeds: no feed could be read; nothing recorded")
        return line
    log = [d for d in old.get("log", []) if d.get("date") != day] + [line]
    desk._save(path, {"latest": {"date": day, "feeds": rows}, "handles": cache, "log": log[-FEED_DAYS:]})
    print(f"feeds: {line['feeds_read']} of {len(FEEDS)} read, Boardread in {len(line['feeds_with_boardread'])}")
    return line


# ------------------------------------------------------------------ the Monday file

def _n(v, d=0):
    if v is None:
        return "unknown"
    if isinstance(v, str):
        return v
    return f"{v:,.{d}f}" if d else f"{v:,.0f}" if float(v).is_integer() else f"{v:,.1f}"


def _growth(now, before):
    if isinstance(now, int) and isinstance(before, int):
        return f"{now - before:+d}"
    return "first read" if before is None else "unknown"


def benchmark_section(state=None):
    """Markdown for the Monday file, or "" before the first snapshot."""
    state = state if state is not None else desk._load(desk.STATE / "benchmark.json", {})
    snap = state.get("latest")
    if not snap:
        return ""
    prev = (state.get("snapshots") or [])[-2:-1]
    prev = prev[0] if prev else {}
    pb = {a["handle"]: a for a in prev.get("bluesky", [])}
    lines = ["## Peer benchmark", "", f"Public pages only, read {snap['date']}"
             + (f"; growth against {prev['date']}." if prev else "; first snapshot, no growth yet."), "",
             "| Bluesky | followers | change | posts a day | median likes | median reposts | median replies |", "|---|---|---|---|---|---|---|"]
    for a in snap["bluesky"]:
        if "error" in a:
            lines.append(f"| {a['handle']} | unknown ({a['error'][:40]}) | | | | | |")
            continue
        old = (pb.get(a["handle"]) or {}).get("followers")
        lines.append(f"| {'**' + a['handle'] + '**' if a['handle'] == OWN_HANDLE else a['handle']} | {_n(a['followers'])} | "
                     f"{_growth(a['followers'], old)} | {_n(a['per_day'], 1)} | {_n(a['median_likes'])} | "
                     f"{_n(a['median_reposts'])} | {_n(a['median_replies'])} |")
    for title, key, own in (("Threads", "threads", THREADS_OWN), ("Telegram", "telegram", TELEGRAM_OWN)):
        lines += ["", f"| {title} | followers | change |", "|---|---|---|"]
        for h, v in snap[key].items():
            lines.append(f"| {'**' + h + '**' if h == own else h} | {_n(v)} | {_growth(v, (prev.get(key) or {}).get(h))} |")
    return "\n".join(lines)


def feeds_section(state=None):
    state = state if state is not None else desk._load(desk.STATE / "feeds.json", {})
    latest, log = state.get("latest"), state.get("log") or []
    if not latest:
        return ""
    week = log[-7:]
    seen = sorted({n for d in week for n in d.get("feeds_with_boardread", [])})
    lines = ["## Bluesky feed appearance", "",
             f"Days logged: {len(log)} of 14 for the hashtag decision (E084). Last 7 days: Boardread seen in "
             f"{', '.join(seen) if seen else 'none of the feeds'}.", "", "| Feed | likes | read | Boardread posts | note |", "|---|---|---|---|---|"]
    for name, r in latest["feeds"].items():
        lines.append(f"| {name} | {_n(r.get('likes'))} | {_n(r.get('read'))} | {len(r.get('boardread_posts') or [])} | "
                     f"{r.get('error', '')[:50]} |")
    return "\n".join(lines)


def report_sections():
    """What status.weekly appends to the Monday file."""
    return "\n\n".join(s for s in (benchmark_section(), feeds_section()) if s)


def refresh_report(path):
    """Replace, or add, the two sections in an existing Monday file; a missing file is left to status.weekly."""
    if not path.exists():
        return False
    text = re.sub(r"\n*## (?:Peer benchmark|Bluesky feed appearance)\n.*?(?=\n## |\Z)", "", path.read_text(), flags=re.S).rstrip()
    extra = report_sections()
    path.write_text(text + ("\n\n" + extra if extra else "") + "\n")
    return True
