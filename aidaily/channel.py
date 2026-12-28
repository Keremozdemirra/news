"""What is already on the YouTube channel, hand uploads included. The desk kept only its own record (state/shorts.json): it could
not see a Short uploaded by hand, and every upload asked YouTube to notify the subscribers (28 Dec 2026). Read from the public
Atom feed of the channel's Shorts playlist: one GET, no key, no permission."""
import re
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta

from . import desk

FEED_URL = "https://www.youtube.com/feeds/videos.xml"
NS = {"atom": "http://www.w3.org/2005/Atom", "yt": "http://www.youtube.com/xml/schemas/2015",
      "media": "http://search.yahoo.com/mrss/"}
SAME_STORY_HOURS = 48
SPACING_MINUTES, PER_HOUR = 15, 2
NOTIFY_PER_DAY = 3
LEDGERS = ("shorts.json", "long-uploads.json")  # the desk's uploads and the manual lane's
# words that say nothing about which story a title tells
COMMON = {"about", "after", "against", "amid", "answer", "before", "claim", "could", "from", "have", "into", "more", "next", "over",
          "says", "short", "shorts", "than", "that", "their", "they", "this", "trump", "what", "whats", "which", "will", "with",
          "would", "year", "years", "america", "american", "must", "evidence", "told"}
# what happens next in a story: a headline with one of these, when the uploaded Short has none like it, is a new development
TURNS = re.compile(r"\b(?:arrest\w*|admit\w*|appeal\w*|apologi\w*|approv\w*|block\w*|ceasefire|confirm\w*|deni\w*|deny|dies|died|"
                   r"kill\w*|launch\w*|order\w*|reject\w*|resign\w*|respond\w*|rul(?:es|ed|ing)|sanction\w*|seiz\w*|sign\w*|"
                   r"strikes?|struck|suspend\w*|vetoe?\w*|vot\w*|warn\w*|withdr\w*)\b", re.I)


def norm(title):
    return re.sub(r"[^a-z0-9]+", " ", re.sub(r"#\w+", " ", title or "").casefold()).strip()


def _stems(title):
    return {w[:5] for w in norm(title).split() if len(w) > 3 and w not in COMMON}


def _when(s):
    try:
        return datetime.fromisoformat(s)
    except (TypeError, ValueError):
        return None


def parse(xml):
    """[{title, description, at}] of the feed's entries."""
    rows = []
    for e in ET.fromstring(xml).findall("atom:entry", NS):
        at = _when(e.findtext("atom:published", "", NS))
        if at:
            rows.append({"title": e.findtext("atom:title", "", NS), "at": at,
                         "description": e.findtext("media:group/media:description", "", NS) or ""})
    return rows


def feed(http):
    """The channel's newest Shorts, or None with a loud line when the feed cannot be read: news does not stop for it."""
    cid = next((a.get("channel_id", "") for a in desk.CONFIG.get("accounts", []) if a["name"] == "YouTube"), "")
    try:
        code, _, raw = http("GET", f"{FEED_URL}?playlist_id=UUSH{cid[2:]}")
        if code != 200:
            raise ValueError(f"HTTP {code}")
        return parse(raw)
    except Exception as e:  # noqa: BLE001
        print(f"::warning::the channel's upload feed could not be read ({type(e).__name__}: {str(e)[:100]}): "
              "hand uploads are not counted this run")
        return None


def recorded():
    """[{title, at, notify}] of every upload the desk and the manual lane wrote down. A record without `notify` predates the
    rule and asked for notifications, as the API does by default."""
    rows = []
    for name in LEDGERS:
        got = desk._load(desk.STATE / name, {})
        for v in (got.get("attempted") or {}).values():
            at = _when(v.get("at"))
            if at:
                rows.append({"title": v.get("title") or v.get("headline") or "", "at": at, "notify": v.get("notify", True)})
    return rows


def uploads(feed_rows):
    """The record plus the feed's entries it does not hold (hand uploads; Studio notifies by default)."""
    rows = recorded()
    known = {norm(r["title"]) for r in rows}
    return rows + [{**r, "notify": True} for r in feed_rows or [] if norm(r["title"]) not in known]


def too_soon(rows):
    """Why no upload may go now, or None."""
    now = desk.now()
    ages = sorted(now - r["at"] for r in rows if r["at"] <= now)
    if ages and ages[0] < timedelta(minutes=SPACING_MINUTES):
        return f"the last upload was {int(ages[0].total_seconds() // 60)} minutes ago"
    if sum(a < timedelta(hours=1) for a in ages) >= PER_HOUR:
        return f"{PER_HOUR} uploads in the last hour"
    return None


def covered(headline, rows):
    """The upload of the last 48 hours that already tells this story, unless the headline brings a new development."""
    mine = _stems(headline)
    since = desk.now() - timedelta(hours=SAME_STORY_HOURS)
    turns = {m.lower()[:5] for m in TURNS.findall(headline)}
    for r in rows:
        theirs = _stems(r["title"])
        both = mine & theirs
        if r["at"] < since or len(both) < 2 or len(both) / max(1, min(len(mine), len(theirs))) < 0.4:
            continue
        told = f"{r['title']} {r.get('description', '')}".lower()
        figures = set(re.findall(r"\d[\d.,]*", headline)) - set(re.findall(r"\d[\d.,]*", told))
        if figures or any(not re.search(rf"\b{re.escape(t)}", told) for t in turns):
            continue
        return r
    return None


def may_notify(rows):
    return sum(r["notify"] for r in rows if r["at"] > desk.now() - timedelta(hours=24)) < NOTIFY_PER_DAY
