"""The video desk, step 1: what new, usable official videos exist today.

Footage first (owner, 13 Dec 2026: "the footage itself is the news"). footage.match() starts from a text story and searches for a clip,
and finds one for about 2 stories in 30. This module starts from the other end: it lists every video the official sources posted in
the last `hours`, keeps those that pass the checks footage.match applies, and ranks them by news value. It is read-only and wired into
nothing: no post, no queue write, no download. Step 2 will feed the ranked list to shorts.candidates.

Sources and rules are footage's own: Bluesky and Telegram accounts of aidaily/own_channels.json, DVIDS, the EC Audiovisual Service and
NASA, the same licence checks (own_check, dvids_check, ecav_check, nasa_check), the same refusals (PROMO on official footage), at least
720 p, and a length footage.clip_ok accepts. Agency and TV clips, YouTube, Rumble and X are not sources here.
"""
import json
import re
import time
import urllib.parse
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone

from . import footage as F

DVIDS_LATEST = f"{F.DVIDS}/rss/video"  # the site's own feed of its newest videos
NASA_LATEST = f"{F.NASA_API}/search?media_type=video&page_size=100&year_start="
WORKERS = 4  # a handful of polite requests at once; the public AppView and DVIDS are not hammered
DVIDS_PAUSE = 0.5  # seconds between DVIDS page reads

HEAD_TITLES = re.compile(r"\b(?:president|prime minister|chancellor|king|queen|emperor|premier|secretary of (?:state|defen[cs]e|war|the treasury)|"
                         r"foreign minister|defen[cs]e minister|commissioner|secretary-general|governor)\b", re.I)
INSTITUTION = re.compile(r"\b(?:white house|pentagon|nato|european (?:commission|council|parliament|union)|united nations|imf|"
                         r"world bank|ecb|federal reserve|congress|senate|kremlin|downing street|élysée|elysee|bundestag|"
                         r"security council|supreme court|department of (?:defen[cs]e|war|state|justice|energy|treasury)|nasa)\b", re.I)
# training and ceremony footage uses war words without being news ("a company-level live-fire attack", "Carrier Strike Group")
ROUTINE = re.compile(r"live-fire|exercise|drills?|training|ceremony|parade|strike group|strike force|rehearsal|demonstration|"
                     r"change of command|burial|fly ?over|game", re.I)
# words that join any two headlines
WEAK = {"year", "week", "month", "day", "next", "last", "time", "first", "report", "dec", "november", "2026", "2025"}
QUEUE_HOURS = 48  # a queued or published story this young is "a story we already have"


def _ts(s):
    """An ISO timestamp as an aware datetime, or None. Unlike footage._dt it keeps the time of day: the window is 24 hours."""
    try:
        d = datetime.fromisoformat((s or "").strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    return d if d.tzinfo else d.replace(tzinfo=timezone.utc)


# ---- sources: each yields footage-shaped candidates posted at or after `since` -----------------------------------

def _entries():
    return json.loads(F.OWN_FILE.read_text())["entries"]


def _bluesky_one(e, since):
    out = []
    for item in F._json(F.BSKY + urllib.parse.quote(e["bluesky"])).get("feed") or []:
        p = item["post"]
        emb = p.get("embed") or {}
        if item.get("reason") or emb.get("$type") != "app.bsky.embed.video#view" or not emb.get("playlist"):
            continue  # a repost is someone else's video
        rec = p.get("record") or {}
        date = _ts(rec.get("createdAt") or p.get("indexedAt"))
        if not date or date < since:
            continue
        rkey = p["uri"].rsplit("/", 1)[-1]
        out.append({"source": "bluesky", "id": f"{e['bluesky']}/{rkey}", "title": rec.get("text", ""), "desc": "", "date": date,
                    "creator": e["label"], "licence": "the account's own post", "url": emb["playlist"], "own": True,
                    "aliases": e["aliases"], "page": f"https://bsky.app/profile/{e['bluesky']}/post/{rkey}"})
    return out


def bluesky_recent(now, since, log):
    ents = [e for e in _entries() if e.get("bluesky")]

    def one(e):
        try:
            return _bluesky_one(e, since)
        except Exception as ex:  # noqa: BLE001  one account failing is not the scan failing
            log.append(("bluesky", f"{e['bluesky']}: {str(ex)[:60]}"))
            return []
    with ThreadPoolExecutor(WORKERS) as pool:
        for rows in pool.map(one, ents):
            yield from rows


def telegram_recent(now, since, log):
    for e in _entries():
        if not (e.get("telegram") and e.get("confirmed")):
            continue
        try:
            html = F._get_ua(f"https://t.me/s/{e['telegram']}", F.UA).decode("utf-8", "replace")
        except Exception as ex:  # noqa: BLE001
            log.append(("telegram", f"{e['telegram']}: {str(ex)[:60]}"))
            continue
        for block in html.split("tgme_widget_message_wrap")[1:]:
            vid = re.search(r'<video[^>]* src="([^"]+)"', block)
            ref = re.search(r'data-post="([^"]+)"', block)
            when = re.search(r'<time[^>]*datetime="([^"]+)"', block)
            date = _ts(when.group(1)) if when else None
            if not (vid and ref and date) or date < since:
                continue
            text = re.search(r'tgme_widget_message_text[^>]*>(.*?)</div>', block, re.S)
            yield {"source": "telegram", "id": ref.group(1), "title": F._strip(text.group(1)) if text else "", "desc": "", "date": date,
                   "creator": e["label"], "licence": "the account's own post", "url": vid.group(1).replace("&amp;", "&"), "own": True,
                   "aliases": e["aliases"], "page": f"https://t.me/{ref.group(1)}"}


def dvids_recent(now, since, log):
    import xml.etree.ElementTree as ET
    from email.utils import parsedate_to_datetime
    try:
        raw = F._get_ua(DVIDS_LATEST, F.DVIDS_UA)
    except Exception as ex:  # noqa: BLE001
        log.append(("dvids", f"feed failed: {str(ex)[:60]}"))
        return
    for it in ET.fromstring(raw).iter("item"):
        link = it.findtext("link") or ""
        try:
            date = parsedate_to_datetime(it.findtext("pubDate") or "").astimezone(timezone.utc)
        except (TypeError, ValueError):
            continue
        if "/video/" not in link or date < since:
            continue
        yield {"source": "dvids", "id": link.rstrip("/").split("/video/")[1].split("/")[0], "title": it.findtext("title") or "",
               "desc": it.findtext("description") or "", "date": date, "creator": it.findtext("author") or "",
               "licence": "public domain (US Department of Defense)", "page": link}


def ecav_recent(now, since, log):
    try:
        d = F._json(f"{F.ECAV_API}?mediaType=VIDEO")
    except Exception as ex:  # noqa: BLE001
        log.append(("ecav", f"search failed: {str(ex)[:60]}"))
        return
    for it in d.get("items") or []:
        date = _ts(it.get("startDateTime") or it.get("timestamp"))
        if not date or date < since:
            continue
        files = {f["type"]: f["url"] for f in it.get("solrVideoFiles") or []}
        holders = [h.get("content") for h in (it.get("copyright") or {}).get("holders") or [] if h.get("language") == "EN"]
        title, summary = F._strip(F._lang(it.get("titles"))), F._strip(F._lang(it.get("summaries")))
        yield {"source": "ecav", "id": it["reference"], "title": f"{title}: {summary}"[:200], "desc": summary, "date": date,
               "creator": "European Union", "licence": "CC BY 4.0", "url": files.get("H264_1080") or files.get("H264_720") or "",
               "holders": holders, "scopes": (it.get("copyright") or {}).get("scopes") or [], "embargo": (it.get("embargo") or "").strip(),
               "downloadable": bool(it.get("isDownloadable")), "page": F.ECAV_PAGE + it["reference"]}


def nasa_recent(now, since, log):
    """NASA's API has no newest-first order and gives only a day for a date: the year's first 100 hits, kept when the day is in the window."""
    try:
        items = F._json(NASA_LATEST + str(now.year))["collection"]["items"]
    except Exception as ex:  # noqa: BLE001
        log.append(("nasa", f"search failed: {str(ex)[:60]}"))
        return
    for it in items:
        c = F._nasa_item(it["data"][0])
        if c["date"] and c["date"].date() >= since.date():
            yield c


SOURCES = {"bluesky": bluesky_recent, "telegram": telegram_recent, "dvids": dvids_recent, "ecav": ecav_recent, "nasa": nasa_recent}
CHECKS = {"nasa": F.nasa_check, "dvids": F.dvids_check, "ecav": F.ecav_check, "bluesky": F.own_check, "telegram": F.own_check}


# ---- the file check: the same one footage.match and clip_ok apply ---------------------------------------------------

def file_url(c):
    """The video file's address, or '' when the source gives none we may use (a DVIDS page not marked public domain)."""
    if c["source"] == "dvids":
        time.sleep(DVIDS_PAUSE)
        return F.dvids_file(c)
    if c["source"] == "nasa":
        return (F.nasa_files(c) or [("", "")])[0][0]
    return c.get("url") or ""


def file_problems(c):
    """(problems, duration, height): the clip must be 720 p or more and within footage's length limits. A source that cannot be read is a problem."""
    url = file_url(c)
    if not url:
        return ["no usable video file (or the page does not mark it public domain)"], 0.0, 0
    c["file"] = url
    dur, height = F.probe(url)
    out = []
    if not F.MIN_SECONDS + 2 <= dur <= F.MAX_SECONDS:
        out.append(f"duration {dur:.0f} s outside {F.MIN_SECONDS + 2} to {F.MAX_SECONDS} s")
    if height < 720:
        out.append(f"only {height} p")
    return out, dur, height


# ---- rank ----------------------------------------------------------------------------------------------------------

def _listed_people():
    from . import people
    return {people.norm(n): g for g, sides in people.GROUPS.items() for names in sides.values() for n in names}


# "United States" and "White House" are two stems each, and any two of them would pass for a match; a country on its own is a real clue
_PHRASES = F.words(" ".join(g for g in F.GENERIC if " " in g))


def queue_match(c, rows):
    """The story already in the queue this video confirms: the best (hits, post) whose headline shares at least two words with the video's
    text, once the account's own name and the generic place words are struck from both."""
    alias = F.words(" ".join(c.get("aliases") or []))
    skip = WEAK | _PHRASES
    mine = F.words(f"{c['title']} {c['desc']}") - skip
    best = None
    for p in rows:
        if re.search(r"-(?:data|last\d+|brief)$", p.get("id") or ""):
            continue  # a roundup names no single event
        head = (p.get("headlines") or [""])[0]
        shared = (F.words(head) - skip) & mine
        hits = sorted(shared - alias)
        # capitalised names anywhere in the headline, the first word too ("Canada and India agree ...")
        named = F.words(" ".join(re.findall(r"\b[A-Z][A-Za-z0-9\-]+", head) + F.subjects(p)))
        # three shared words (the account's own subject counts as one when a name of the headline is among the others: "Canada", in the
        # Prime Minister's post, beside "India" and "trade"); or two that are both names from the headline. The account's own name alone
        # proves nothing: every Trump post names Trump.
        own = 1 if shared & alias else 0
        if len(hits) >= 3 or (len(hits) + own >= 3 and set(hits) & named) or (len(hits) == 2 and set(hits) <= named):
            if best is None or len(hits) > len(best[0]):
                best = (hits, p)
    return best


def story_rows(now, posts=None):
    """The posts that count as 'a story we already have': not withdrawn or held, and written in the last QUEUE_HOURS."""
    if posts is None:
        from . import desk
        posts = [p for p, _ in desk.posts()]
    cut = now - timedelta(hours=QUEUE_HOURS)
    out = []
    for p in posts:
        when = _ts(p.get("published") or p.get("created"))
        if (p.get("kind") != "story" and p.get("headlines") and p.get("status") not in ("deleted", "held") and when and when >= cut):
            out.append(p)
    return out


def rank(c, rows):
    """Score and reasons. A confirmed queue story ranks first (+6); a head of state or government, or a major institution, +2 to +3;
    shorts.STAKES +2; shorts.CONSEQUENCE +1."""
    from . import shorts
    text = f"{c['title']} {c['desc']}"
    score, why = 0.0, []
    m = queue_match(c, rows)
    if m:
        score += 6
        why.append(f"confirms queue story {m[1].get('id')}: {m[1]['headlines'][0][:70]} ({', '.join(m[0][:4])})")
    from . import people
    t = people.norm(f"{text} {c['creator']}")  # the account of a head of government is that person speaking
    listed = _listed_people()
    named = {n for n in listed if n in t}
    # a head of government or an administration official is named by surname alone in a post ("Trump", "Carney"); capitalised, 5+ letters
    for n, g in listed.items():
        last = n.split()[-1]
        if g in ("heads of government", "US administration") and len(last) >= 5 and re.search(rf"\b{last.title()}\b", f"{text} {c['creator']}"):
            named.add(n)
    named = sorted(named)
    if named:
        top = any(listed[n] in ("heads of government", "US administration") for n in named)
        score += 3 if top else 2
        why.append("names " + ", ".join(named[:3]))
    if re.search(r"\.(?:senate|house)\.gov/", c["page"]):
        score -= 3
        why.append("a member of Congress: such clips are often C-SPAN footage, check the frame before use")
    if HEAD_TITLES.search(text):
        score += 1
        why.append("a head of state or minister by title")
    inst = INSTITUTION.search(f"{text} {c['creator']}")
    if inst:
        score += 2
        why.append(f"institution: {inst.group(0)}")
    st = shorts.STAKES.search(text)
    if st and ROUTINE.search(text):
        why.append(f"routine ({ROUTINE.search(text).group(0)}), stakes word {st.group(0)!r} not counted")
    elif st:
        score += 2
        why.append(f"stakes: {st.group(0)}")
    if shorts.CONSEQUENCE.search(text):
        score += 1
        why.append(f"consequence: {shorts.CONSEQUENCE.search(text).group(0)}")
    return score, why, (m[1].get("id") if m else None)


# ---- the scan --------------------------------------------------------------------------------------------------------

def _key(c):
    return re.sub(r"[^a-z0-9]+", "", c["title"].lower())[:80] or c["id"]


def scan(now, hours=24, log=None, posts=None, sources=None):
    """Every usable official video posted in the last `hours`, best first. Each carries source, account, title, desc, page, file, date,
    licence, seconds, height, score, why, queue (the confirmed queue story's id or None). `log` collects (what, reason) for every
    refusal and every source that failed; a failing source is a note, never an exception. Reads only: nothing is written or posted."""
    log = log if log is not None else []
    since = now - timedelta(hours=hours)
    seen, found = set(), []
    for name in sources or SOURCES:
        try:
            cands = list(SOURCES[name](now, since, log))
        except Exception as e:  # noqa: BLE001
            log.append((name, f"source failed: {str(e)[:80]}"))
            continue
        for c in cands:
            k = _key(c)
            if c["id"] in seen or k in seen:
                continue  # a cross-post of the same text
            seen.add(c["id"])
            seen.add(k)
            label = f"{name}: {c['title'][:60]}"
            if not c["date"] or c["date"] < since or c["date"] > now + timedelta(hours=1):
                log.append((label, "outside the window"))
                continue
            if F.PROMO.search(c["title"]):
                log.append((label, "promo, music, podcast or full replay"))
                continue
            bad = CHECKS[name](c)
            if bad:
                log.append((label, "; ".join(bad)))
                continue
            try:
                bad, dur, height = file_problems(c)
            except Exception as e:  # noqa: BLE001
                log.append((label, f"file unreadable: {str(e)[:60]}"))
                continue
            if bad:
                log.append((label, "; ".join(bad)))
                continue
            c.update(account=c["creator"], seconds=round(dur, 1), height=height)
            found.append(c)
    rows = story_rows(now, posts)
    for c in found:
        c["score"], c["why"], c["queue"] = rank(c, rows)
    found.sort(key=lambda c: (-c["score"], -c["date"].timestamp()))
    return found


def report(found, log, hours=24, top=15):
    """The text of a scan: counts by source, the top `top` with their reasons, and how many confirm a queue story."""
    by = {}
    for c in found:
        by[c["source"]] = by.get(c["source"], 0) + 1
    lines = [f"videodesk scan, last {hours} h: {len(found)} usable video(s)  " + ", ".join(f"{k} {v}" for k, v in sorted(by.items())),
             f"confirm a story already in the queue: {sum(1 for c in found if c['queue'])}"]
    for i, c in enumerate(found[:top], 1):
        lines += [f"{i:2d}. [{c['score']:.0f}] {c['source']} / {c['account']}  {c['date']:%d %b %H:%M}Z  {c['seconds']:.0f}s {c['height']}p",
                  f"    {re.sub(r'\s+', ' ', c['title'])[:140]}", f"    {c['page']}", f"    why: {'; '.join(c['why']) or 'no news-value signal'}"]
    lines.append(f"refused or failed: {len(log)}")
    lines += [f"  {w[:70]}: {r[:110]}" for w, r in log[:40]]
    return "\n".join(lines) + "\n"
