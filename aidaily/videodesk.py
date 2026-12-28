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
import os
import re
import shutil
import subprocess
import tempfile
import time
import urllib.parse
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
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
WEAK = {"president", "minister", "prime", "secretary", "leader", "year", "week", "month", "day", "next", "last", "time", "first", "report", "dec", "november", "2026", "2025"}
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
    return F.own_video_entries()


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
                    "aliases": e["aliases"], "page": f"https://bsky.app/profile/{e['bluesky']}/post/{rkey}", "langs": rec.get("langs") or []})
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


ECAV_PAGES = 6
EU_ALIASES = ["EU", "European Union", "European Commission", "Brussels"]
ECAV_MAX_SECONDS = 4500  # Lagarde's press conference runs 50 minutes; a statement or a doorstep is a whole recording: the passage is chosen inside it (clipshort)


def ecav_recent(now, since, log):
    items = []
    for offset in range(0, ECAV_PAGES * 20, 20):  # the library answers 20 at a time: one midday briefing filled the whole list (21 Dec 2026)
        try:
            d = F._json(f"{F.ECAV_API}?mediaType=VIDEO&offset={offset}")
        except Exception as ex:  # noqa: BLE001
            log.append(("ecav", f"search failed: {str(ex)[:60]}"))
            break
        page = d.get("items") or []
        items += page
        last = _ts(page[-1].get("startDateTime") or page[-1].get("timestamp")) if page else None
        if len(page) < 20 or (last and last < since):
            break
    for it in items:
        date = _ts(it.get("startDateTime") or it.get("timestamp"))
        if not date or date < since:
            continue
        files = {f["type"]: f["url"] for f in it.get("solrVideoFiles") or []}
        holders = [h.get("content") for h in (it.get("copyright") or {}).get("holders") or [] if h.get("language") == "EN"]
        title, summary = F._strip(F._lang(it.get("titles"))), F._strip(F._lang(it.get("summaries")))
        yield {"source": "ecav", "id": it["reference"], "title": f"{title}: {summary}"[:200], "desc": summary, "date": date,
               "creator": F.ecav_terms(holders)[1], "licence": F.ecav_terms(holders)[0], "max_seconds": ECAV_MAX_SECONDS,
               "aliases": EU_ALIASES if holders == ["European Union"] else [], "url": files.get("H264_1080") or files.get("H264_720") or "",
               "holders": holders, "scopes": (it.get("copyright") or {}).get("scopes") or [], "embargo": (it.get("embargo") or "").strip(),
               "downloadable": bool(it.get("isDownloadable")), "page": F.ECAV_PAGE + it["reference"]}


# The White House's own recordings (a federal work, public domain), from Wikimedia Commons, where volunteers file them with their licence, most
# within hours of the event. Nothing is fetched from YouTube. Commons keeps some twice: one of each. The vertical ones are cut promotional clips
# with music, and a title that names no speech is a ceremony or a performer whose rights are their own (Andrea Bocelli's song at the G20)
WHITE_HOUSE = 'filetype:video insource:"youtube.com/@WhiteHouse"'
WH_TALK = re.compile(r"announcement|remarks|press (?:conference|briefing)|gaggle|address|speech|(?:bilateral|cabinet|working) (?:meeting|visit)|plenary|"
                     r"signs|signing|roundtable|interview|statement|testif", re.I)


def whitehouse_recent(now, since, log):
    q = urllib.parse.urlencode({"action": "query", "format": "json", "generator": "search", "gsrnamespace": 6, "gsrlimit": 50, "gsrsearch": WHITE_HOUSE,
                                "gsrsort": "create_timestamp_desc", "prop": "imageinfo", "iiprop": "url|size|timestamp|mediatype|extmetadata",
                                "iiextmetadatafilter": F.COMMONS_META})
    try:
        pages = (F._json(f"{F.COMMONS_API}?{q}").get("query") or {}).get("pages") or {}
    except Exception as ex:  # noqa: BLE001
        log.append(("whitehouse", f"search failed: {str(ex)[:60]}"))
        return
    seen = set()
    for p in sorted(pages.values(), key=lambda p: p.get("pageid", 0)):
        ii = (p.get("imageinfo") or [{}])[0]
        m = {k: F._strip(v.get("value", "")) for k, v in (ii.get("extmetadata") or {}).items()}
        filed, day = _ts(ii.get("timestamp")), re.match(r"\d{4}-\d{2}-\d{2}", m.get("DateTimeOriginal", ""))
        if ii.get("mediatype") != "VIDEO" or not filed or not day or m.get("Artist") != "The White House":
            continue
        # the page gives the event's day, the file its hour: an old recording filed today keeps its own day
        date = min(filed, datetime.fromisoformat(day.group(0) + "T23:59:00+00:00"))
        title = p["title"].removeprefix("File:").rsplit(".", 1)[0]
        same = (day.group(0), round(ii.get("duration") or 0))
        if date < since or same in seen or not WH_TALK.search(title) or (ii.get("height") or 0) > (ii.get("width") or 0):
            continue
        seen.add(same)
        yield {"source": "whitehouse", "id": str(p["pageid"]), "title": title, "desc": "", "date": date, "creator": "The White House",
               "credit": m.get("Credit", ""), "licence": "public domain" if m.get("LicenseShortName") == "Public domain" else m.get("LicenseShortName", ""),
               "restrictions": m.get("Restrictions", ""), "url": (ii.get("url") or "").split("?")[0], "known": (float(ii.get("duration") or 0), int(ii.get("height") or 0)), "aliases": ["White House", "Trump", "Donald Trump"],
               "max_seconds": WH_MAX_SECONDS, "page": "https://commons.wikimedia.org/wiki/" + urllib.parse.quote(p["title"].replace(" ", "_"))}


WH_MAX_SECONDS = 4 * 3600  # a plenary runs three hours; the passage is chosen inside it


def whitehouse_check(c):
    out = [] if c["licence"] == "public domain" else [f"licence {c['licence']!r} is not public domain"]
    if c["restrictions"]:
        out.append(f"Commons marks a restriction: {c['restrictions']}")
    return out if c["url"] else out + ["no video file"]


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


def kremlin_recent(now, since, log):
    try:
        items = F.kremlin_list(pages=2)
    except Exception as ex:  # noqa: BLE001
        log.append(("kremlin", f"list failed: {str(ex)[:60]}"))
        return
    for v in items:
        if v["date"] < since:
            continue
        yield {"source": "kremlin", "id": v["id"], "title": v["title"], "desc": "", "date": min(v["date"], now), "creator": "kremlin.ru",
               "licence": "CC BY 4.0", "page": v["page"], "max_seconds": F.KREMLIN_MAX_SECONDS}


SOURCES = {"bluesky": bluesky_recent, "telegram": telegram_recent, "dvids": dvids_recent, "ecav": ecav_recent, "whitehouse": whitehouse_recent, "kremlin": kremlin_recent, "nasa": nasa_recent}
CHECKS = {"nasa": F.nasa_check, "dvids": F.dvids_check, "ecav": F.ecav_check, "whitehouse": whitehouse_check, "kremlin": F.kremlin_check, "bluesky": F.own_check, "telegram": F.own_check}


# ---- the file check: the same one footage.match and clip_ok apply ---------------------------------------------------

def file_url(c):
    """The video file's address, or '' when the source gives none we may use (a DVIDS page not marked public domain)."""
    if c["source"] == "dvids":
        time.sleep(DVIDS_PAUSE)
        return F.dvids_file(c)
    if c["source"] == "kremlin":
        return F.kremlin_file(c)
    if c["source"] == "nasa":
        return (F.nasa_files(c) or [("", "")])[0][0]
    return c.get("url") or ""


def file_problems(c):
    """(problems, duration, height): the clip must be 720 p or more and within footage's length limits. A source that cannot be read is a problem."""
    url = file_url(c)
    if not url:
        return ["no usable video file (or the page does not mark it public domain)"], 0.0, 0
    c["file"] = url
    dur, height = c.get("known") or F.probe(url)
    out = []
    top = c.get("max_seconds", F.MAX_SECONDS)
    if not F.MIN_SECONDS + 2 <= dur <= top:
        out.append(f"duration {dur:.0f} s outside {F.MIN_SECONDS + 2} to {top} s")
    if height < 720:
        out.append(f"only {height} p")
    return out, dur, height


# ---- rank ----------------------------------------------------------------------------------------------------------

def _listed_people():
    from . import people
    return {people.norm(n): g for g, sides in people.GROUPS.items() for names in sides.values() for n in names}


# "United States" and "White House" are two stems each, and any two of them would pass for a match; a country on its own is a real clue
_PHRASES = F.words(" ".join(g for g in F.GENERIC if " " in g))


OWN_POSTS = ("bluesky", "telegram")
# a name with small words inside it, which footage.subjects() splits: "Von der Leyen", "Mohammed bin Salman"
_PARTICLED = re.compile(r"\b[A-Z][\w\-]+(?: (?:von|van|der|den|de|del|della|da|di|do|dos|bin|ibn|al|el|la|le))+ [A-Z][\w\-]+")


def told_from(c, urls):
    """Was the story written from this recording (onrecord.py)? Then its link is the recording's page: (True, the second its passage starts at)."""
    for u in urls or []:
        page, _, at = str(u).partition("#t=")
        if page.rstrip("/") == str(c.get("page") or "-").rstrip("/"):
            return True, int(at) if at.isdigit() else 0
    return False, 0


_NO_NAME = {"western", "eastern", "northern", "southern", "west", "east", "north", "south", "american", "european"}


def shows_subject(c, p):
    """The clip's own title or description names a person, organisation or place of the story; a story about a person needs that person.
    Common words prove nothing: "build", "nation" and "ties" put a Georgia National Guard visit to Argentina under a story on India's
    trade (22 Dec 2026). An account's own post shows the account: under a story about a person it must be that person's account, since
    Mark Carney's tribute opened the Short on Paul Martin's death (14 Dec 2026)."""
    text = f"{c['title']} {c['desc']}"
    said = lambda n: bool(re.search(rf"(?<!\w){re.escape(n)}(?!\w)", text, 0 if len(n) <= 4 else re.I))  # noqa: E731
    who = (p.get("person") or "").strip()
    if who:
        if c["source"] in OWN_POSTS:
            return F.names_account({"headlines": [who]}, c.get("aliases") or [])
        return said(who) or said(who.split()[-1])
    from . import entities as E
    first = p["headlines"][0].split()[0].strip(",:'’")   # F.subjects leaves a single first word out; a country there is the story's place
    return any(said(n) for n in F.subjects(p) + [first] * bool(E.PLACES.fullmatch(first.lower())) if n.lower() not in _NO_NAME)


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
        if told_from(c, p.get("urls"))[0]:
            return ["the story's own recording"] * 3, p
        if c["source"] in OWN_POSTS and not F.names_account(p, c.get("aliases") or []):
            continue  # an account's post is its own subject's news only: PlayStation's trophy post played under UK retail sales (18 Dec 2026)
        shared = (F.words(head) - skip) & mine
        for name in F.subjects(p) + _PARTICLED.findall(head):  # one name is one hit: "Von der Leyen" alone put a Zelenskyy welcome under a Belgrade story (17 Dec 2026)
            parts = sorted(F.words(name) & shared)
            shared -= set(parts[1:])
        hits = sorted(shared - alias)
        # capitalised names anywhere in the headline, the first word too ("Canada and India agree ...")
        named = F.words(" ".join(re.findall(r"\b[A-Z][A-Za-z0-9\-]+", head) + F.subjects(p)))
        # three shared words (the account's own subject counts as one when a name of the headline is among the others: "Canada", in the
        # Prime Minister's post, beside "India" and "trade"); or two that are both names from the headline. The account's own name alone
        # proves nothing: every Trump post names Trump.
        # the Commission's library is the EU's own account: a story that names the EU has its subject there ("EU sends five officials to help
        # Serbia probe factory blasts", 21 Dec 2026, beside the briefing on Serbia and the blast). The clip's own words are read before it plays
        own = 1 if shared & alias or (c["source"] == "ecav" and alias and F.names_account(p, c["aliases"])) else 0
        if len(hits) >= 3 or (len(hits) + own >= 3 and set(hits) & named) or (len(hits) == 2 and set(hits) <= named):
            if (best is None or len(hits) > len(best[0])) and shows_subject(c, p):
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


# ---- gate 2: news value ------------------------------------------------------------------------------------------------
# Most of a scan's picks were governors' promos, ceremonies and bands. A video counts as news only when
#   (a) it confirms a story in the queue, or
#   (b) its text has a shorts.STAKES or shorts.CONSEQUENCE hit (not on training or ceremony words) AND names a head of state or
#       government (listed person, or a title such as president, prime minister) or a major institution,
# and in case (b) no promo word is in it. A queue match stands even with a promo word: the queue story is the evidence.
PROMO_WORDS = re.compile(
    r"\b(?:announc\w+ (?:a |the |our |new )?(?:program|programme|initiative|grants?|campaign|partnership|plan)|proud to|honou?red to|excited to|"
    r"thrilled|celebrat\w+|happy (?:holidays?|new year|thanksgiving)|merry|holidays?|christmas|hanukkah|diwali|ceremon\w+|ribbon|"
    r"band|choir|concert|tour|visit(?:ed|ing)? (?:to )?(?:a |the )?(?:school|class|library|museum|farm)|"
    r"school|students?|anniversary|tributes?|thank(?:ful| you)|congratulat\w+|honou?rs?|awards?|parade|festival|"
    r"sign up|apply (?:now|today)|register|toy drive|food drive|small business saturday)\b", re.I)


def _entity(c):
    """(label, kind) of the head of state or government, or the institution, the video names; None when none."""
    from . import people
    text = f"{c['title']} {c['desc']}"
    t = people.norm(f"{text} {c['creator']}")
    for n, g in _listed_people().items():
        last = n.split()[-1]
        if g in ("heads of government", "US administration") and (n in t or (len(last) >= 5 and re.search(rf"\b{last.title()}\b", f"{text} {c['creator']}"))):
            return n, "person"
    m = HEAD_TITLES.search(text)
    if m and m.group(0).lower() != "governor":
        return m.group(0), "title"
    m = INSTITUTION.search(f"{text} {c['creator']}")
    return (m.group(0), "institution") if m else None


def news_value(c, rows):
    """(passes, reason): the floor a video must clear before it may feed a Short. See the comment above for the rule."""
    from . import shorts
    m = queue_match(c, rows)
    # two shared words are enough for a ranking hint but not for the floor ("brazil", "world" tied a cotton clip to the Women's World Cup):
    # the floor wants three, or two with the account's own subject in the headline ("Carney": india, trade)
    if m and (len(m[0]) >= 3 or F.words(" ".join(c.get("aliases") or [])) & F.words(m[1]["headlines"][0])):
        return True, f"confirms queue story {m[1].get('id')}"
    text = f"{c['title']} {c['desc']}"
    promo = PROMO_WORDS.search(text)
    if promo:
        return False, f"promo word {promo.group(0)!r} and no queue story"
    hit = shorts.STAKES.search(text) or shorts.CONSEQUENCE.search(text)
    if not hit or (ROUTINE.search(text) and not shorts.CONSEQUENCE.search(text)):
        return False, "no stakes or consequence word and no queue story"
    who = _entity(c)
    if not who:
        return False, f"{hit.group(0)!r} but no head of state or government or major institution named"
    return True, f"{hit.group(0)!r} with {who[0]}"


# ---- gate 1: a broadcaster's marks on the picture -----------------------------------------------------------------------
# TV footage is a red line, and any official account can re-post it: Sen. Warren's clip of 13 Dec 2026 carried C-SPAN's LIVE bug and
# chyron. The account's licence covers what the account shot, not what a network shot.
# Two looks, both on stills of the segment itself: tesseract reads the corners and the lower third (deterministic, no cost), and where
# PHOTO_EYE is on, the model that judges photos (photoeye's switch, qa.ask_vision, the same pinned model and scrubbed CLI) is asked
# about logos, bugs, chyrons and tickers that text reading cannot see. A look that cannot run is a refusal for the accounts of
# Bluesky and Telegram; governments' own libraries (DVIDS, NASA, the EC) are not TV re-posts and skip it.
SELF_PRODUCED = ("dvids", "nasa", "ecav", "whitehouse")  # the White House's cut is looked at all the same, on the runner's own copy (clipshort.build)
OVERLAY_STILLS = 5
BROADCASTERS = re.compile(
    r"c-?\s?span|fox\s?(?:news|business)|nbc\s?news|abc\s?news|cbs\s?news|newshour|sky\s?news|al[\s-]?jazeera|france\s?24|euronews|"
    r"dw\s?news|rt\s?(?:news|international)|tagesschau|cbc\s?news|global\s?news|newsmax|bloomberg\s?(?:tv|television)|cnbc|reuters\s?tv|"
    r"times\s?now|news\s?18|msnow", re.I)
# a short logo read from a picture is noise in any other case: only the capitals a logo is set in count
BROADCASTER_CAPS = re.compile(r"\b(?:CNN|BBC|PBS|MSNBC|CBC|ITV|ZDF|NHK|CGTN|NDTV|WION)\b")
CHYRON = re.compile(r"(?i:breaking\s?news|developing\s?story|news\s?alert|special\s?report)|\bJUST IN\b|\bLIVE (?:FROM|COVERAGE|UPDATES)\b|\bWATCH LIVE\b")
# the bug is set in capitals, alone or at the start of a line of the strap ("LIVE" beside a show name); a lower-case "live" is speech
LIVE_BUG = re.compile(r"^\W{0,3}(?:LIVE|EN VIVO|EN DIRECT|CANLI)\b")
SHOWS = re.compile(r"chris\s?hayes|rachel\s?maddow|morning\s?joe|anderson\s?cooper|situation\s?room|meet\s?the\s?press|face\s?the\s?nation|"
                   r"hannity|ingraham|tucker\s?carlson|lawrence\s?o.?donnell|amanpour|newsnight|kaitlan\s?collins|jake\s?tapper|"
                   r"fareed\s?zakaria|state\s?of\s?the\s?union|kasie\s?hunt|jen\s?psaki|the\s?daily\s?show", re.I)

OVERLAY_PROMPT = """These are {n} still frames from one short video that a government office or an official posted. Decide whether the video is
broadcast television footage, or a re-post of it, rather than the office's own recording.

Say tv: true when any frame clearly shows a broadcaster's on-screen marks:
- a LIVE bug or a "BREAKING NEWS" banner
- a channel logo or network watermark in a corner (C-SPAN, CNN, Fox, MSNBC, NBC, ABC, CBS, PBS, BBC, Sky, Al Jazeera, DW, France 24, a national broadcaster)
- a lower-third chyron with a news graphic, or a news ticker along the bottom
- a news-studio frame, a split-screen with an anchor, or a "reporting from" strip
Say tv: false for a government's own logo or watermark, its own captions and name strap, a plain podium or press-room camera without
network graphics, subtitles, and a social account's handle or an "official" strip.

Reply with JSON only: {{"tv": true or false, "why": "<the mark you saw and where, under 15 words>"}}"""


def _stills(url, start, seconds, out_dir, n=OVERLAY_STILLS):
    """Up to n JPEG stills spread over the segment, 1280 px wide (a corner logo must stay readable)."""
    out = []
    for i in range(n):
        at = start + seconds * (i + 0.5) / n
        f = Path(out_dir) / f"s{i}.jpg"
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-ss", f"{at:.2f}", "-i", str(url), "-frames:v", "1", "-vf", "scale=1280:-2",
                        "-q:v", "3", str(f)], capture_output=True, timeout=120)
        if f.exists() and f.stat().st_size:
            out.append(f)
    return out


def _ocr(path, region, runner=subprocess.run):
    """The words tesseract reads in a part of the still (fractions x0, y0, x1, y1), cut and doubled in size by ffmpeg; '' when it cannot read."""
    x0, y0, x1, y1 = region
    crop = Path(path).with_suffix(f".{x0:.2f}-{y0:.2f}.png")
    r = runner(["ffmpeg", "-y", "-loglevel", "error", "-i", str(path), "-vf",
                f"crop=iw*{x1 - x0}:ih*{y1 - y0}:iw*{x0}:ih*{y0},scale=iw*2:-1,format=gray", str(crop)], capture_output=True, timeout=60)
    if r.returncode != 0 or not crop.exists():
        return ""
    r = runner(["tesseract", str(crop), "-", "--psm", "11"], capture_output=True, text=True, timeout=60)
    return r.stdout or ""


# where a broadcaster puts things: the four corners (bug, logo), the lower third and the strip beneath it (chyron, ticker), the top band
OCR_CORNERS = ((0, 0, 0.3, 0.2), (0.7, 0, 1, 0.2), (0, 0.8, 0.3, 1), (0.7, 0.8, 1, 1))
OCR_BANDS = ((0, 0.62, 1, 1), (0, 0, 1, 0.2))


def overlay_by_text(stills, ocr=_ocr):
    """(hit, reason) from reading the stills. A network's name or a news banner in any still; a capitalised 'LIVE' in a corner or the lower third of two stills."""
    live = 0
    for f in stills:
        corners = [ocr(f, r) for r in OCR_CORNERS]
        bands = [ocr(f, r) for r in OCR_BANDS]
        text = " ".join(corners + bands)
        m = BROADCASTERS.search(text) or BROADCASTER_CAPS.search(text) or CHYRON.search(text) or SHOWS.search(text)
        if m:
            return True, f"text on screen: {re.sub(r'\s+', ' ', m.group(0)).strip()!r}"
        if any(LIVE_BUG.match(line.strip()) for blk in corners + bands for line in blk.splitlines() if line.strip()):
            live += 1
    return (True, "a LIVE bug in 2 or more stills") if live >= 2 else (False, "")


def overlay_by_eye(stills, runner=subprocess.run):
    """(hit, reason) from the picture model; raises when there is no readable answer."""
    from . import copy, qa
    text, _ = qa.ask_vision(OVERLAY_PROMPT.format(n=len(stills)), [qa.small(f, 800) for f in stills], runner, copy.MODEL)
    m = re.search(r"\{.*\}", text, re.S)
    j = json.loads(m.group(0)) if m else {}
    if not isinstance(j.get("tv"), bool):
        raise ValueError("no answer in the reply")
    return j["tv"], str(j.get("why") or "")[:160]


def eye_enabled():
    from . import photoeye
    return photoeye.enabled()


def broadcast_overlay(url, start=0.0, seconds=30.0, source="bluesky", runner=subprocess.run, ocr=_ocr):
    """(True, reason) when the segment shows a broadcaster's marks, or when it cannot be checked and the source is an account that
    could be re-posting TV (Bluesky, Telegram, anything but a government's own library). (False, reason) when it is clean.
    Never raises."""
    if source in SELF_PRODUCED:
        return False, "a government's own library: not checked"
    try:
        with tempfile.TemporaryDirectory() as tmp:
            stills = _stills(url, start, seconds, tmp)
            if len(stills) < 3:
                return True, f"could not check: {len(stills)} of {OVERLAY_STILLS} stills readable"
            ran = []
            if shutil.which("tesseract"):
                hit, why = overlay_by_text(stills, ocr)
                if hit:
                    return True, why
                ran.append("text")
            if eye_enabled():
                try:
                    hit, why = overlay_by_eye(stills, runner)
                except Exception as e:  # noqa: BLE001  the eye is on and could not look: the clip does not go
                    return True, f"could not check: the picture model failed ({type(e).__name__}: {str(e)[:80]})"
                if hit:
                    return True, f"picture model: {why}"
                ran.append("eye")
            if not ran:
                return True, "could not check: no tesseract and the picture model is off"
            return False, "clean (" + " + ".join(ran) + f", {len(stills)} stills)"
    except Exception as e:  # noqa: BLE001
        return True, f"could not check: {type(e).__name__}: {str(e)[:80]}"


# ---- the scan --------------------------------------------------------------------------------------------------------

def _key(c):
    return re.sub(r"[^a-z0-9]+", "", c["title"].lower())[:80] or c["id"]


def scan(now, hours=24, log=None, posts=None, sources=None, news=True, overlay=True):
    """Every usable official video posted in the last `hours`, best first. Each carries source, account, title, desc, page, file, date,
    licence, seconds, height, score, why, queue (the confirmed queue story's id or None). `log` collects (what, reason) for every
    refusal and every source that failed; a failing source is a note, never an exception. Reads only: nothing is written or posted.
    The news floor (`news`) reads words only and runs before a file is opened; the broadcaster-overlay check (`overlay`) runs last."""
    log = log if log is not None else []
    since = now - timedelta(hours=hours)
    rows = story_rows(now, posts)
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
            c["account"] = c["creator"]
            if news:  # the words cost nothing; opening the files of 87 clips took two minutes and seven passed (23 Dec 2026)
                ok, why = news_value(c, rows)
                if not ok:
                    log.append((label, "below the news floor: " + why))
                    continue
            try:
                bad, dur, height = file_problems(c)
            except Exception as e:  # noqa: BLE001
                log.append((label, f"file unreadable: {str(e)[:60]}"))
                continue
            if bad:
                log.append((label, "; ".join(bad)))
                continue
            c.update(seconds=round(dur, 1), height=height)
            if overlay:
                hit, why = broadcast_overlay(c["file"], 0.0, min(dur, 30.0), name)
                if hit:
                    log.append((label, "broadcaster overlay: " + why))
                    continue
                c["overlay"] = why
            found.append(c)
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


# ---- step 2b: a desk clip becomes a Short ------------------------------------------------------------------------------
# Route A: a gated clip that confirms a story we published is that story's own footage. shorts.candidates() ranks the story first
# (event_clip) and autoshort.story_clip plays this exact clip, with no second search. Route B: a gated clip no story of ours confirms is
# never turned into a story from its post text; it is written to footage_orphans.json for the desk to consider. Network work happens
# only when SHORTS_FOOTAGE_FIRST=1 (the live Short step); everywhere else load_picks() is empty.
WINDOW_HOURS = 24  # how far back load_picks looks for a clip
SEGMENT_SECONDS = 24  # autoshort.CLIP_SECONDS: the overlay check runs on the exact seconds the Short plays
SKIP_HEAD = 3.0  # an account's video opens on a slate, a logo or a fade often enough that its first seconds are never the news
MIN_SEGMENT = 10.0
SCAN_SPAN = 150.0  # seconds of a long clip searched for a moving window; a meeting's opening minutes decide it
ENGLISH = set("the of and to in a is for on that with as by at from this will has have are was be an it its after over new says said "
              "who his her their agree agrees signs meets talks trade president minister prime".split())
_PICKS, _LOADED = {}, [False]
CACHE_MINUTES = 30  # a job runs about 15 minutes: one scan serves its Short and its Reel
MISS_DAYS = 7   # a story is too old for a video long before this


def _english(c):
    """True when the video's own post is in English: the account's language tag when it has one, else the share of common English words."""
    langs = [str(x).lower() for x in c.get("langs") or []]
    if langs:
        return any(x.startswith("en") for x in langs)
    w = re.findall(r"[a-z\u00c0-\u024f]+", f"{c['title']} {c['desc']}".lower())
    return bool(w) and sum(1 for x in w if x in ENGLISH) / len(w) >= 0.2


def collapse_twins(found):
    """One video of a bilingual pair: the same account, the same length (to the second) on the same day. The English post stays; of two
    in the same language the better-ranked (found is best first) stays."""
    best = {}
    for c in found:
        k = (c["creator"], round(c.get("seconds") or 0), c["date"].date())
        cur = best.get(k)
        if cur is None or (_english(c) and not _english(cur)):
            best[k] = c
    keep = {id(c) for c in best.values()}
    return [c for c in found if id(c) in keep]


def _motion(url, start, span, runner=subprocess.run):
    """([(t, scene score)], [(black from, black to)]) over [start, start + span], sampled at 2 fps and 160 px wide. t counts in clip seconds."""
    with tempfile.TemporaryDirectory() as tmp:
        meta = Path(tmp) / "m.txt"
        r = runner(["ffmpeg", "-hide_banner", "-ss", f"{start:.2f}", "-t", f"{span:.2f}", "-i", str(url), "-an", "-vf",
                    f"fps=2,scale=160:-2,blackdetect=d=0.4:pix_th=0.1,select='gte(scene,0)',metadata=print:key=lavfi.scene_score:file={meta}",
                    "-f", "null", "-"], capture_output=True, text=True, timeout=400)
        text = meta.read_text() if meta.exists() else ""
    scores = [(start + float(t), float(v)) for t, v in re.findall(r"pts_time:([\d.]+)\s+lavfi\.scene_score=([\d.]+)", text)]
    black = [(start + float(a), start + float(b)) for a, b in re.findall(r"black_start:([\d.]+) black_end:([\d.]+)", r.stderr or "")]
    return scores, black


def choose_segment(url, dur, source, runner=subprocess.run, pick_start=None, motion=_motion):
    """(start, length) of the seconds a Short plays from a clip. NASA clips open on a slate: footage.pick_start. Any other clip skips its first
    SKIP_HEAD seconds; a clip longer than one segment gets the window of SEGMENT_SECONDS with the most motion (mean scene score) and no
    black. A clip that cannot be scanned starts where the skip leaves it."""
    start = (pick_start or F.pick_start)(url) if source == "nasa" else (SKIP_HEAD if dur - SKIP_HEAD >= MIN_SEGMENT else 0.0)
    if dur - start <= SEGMENT_SECONDS + 2:
        return float(int(start)), min(float(SEGMENT_SECONDS), dur - int(start) - 0.5)
    try:
        scores, black = motion(url, start, min(dur - start, SCAN_SPAN), runner)
    except Exception:  # noqa: BLE001
        scores, black = [], []
    best, top = float(int(start)), None
    t = start
    while scores and t + SEGMENT_SECONDS <= start + min(dur - start, SCAN_SPAN) + 0.01:
        inside = [v for u, v in scores if t <= u < t + SEGMENT_SECONDS]
        dark = sum(max(0.0, min(b, t + SEGMENT_SECONDS) - max(a, t)) for a, b in black)
        key = (dark <= 0.4, -dark if dark > 0.4 else 0.0, sum(inside) / len(inside) if inside else 0.0)
        if top is None or key > top:
            best, top = float(int(t)), key
        t += 1.0
    return best, float(SEGMENT_SECONDS)


def clip_id(c):
    return f"{c['source']}-{re.sub(r'[^a-z0-9]+', '-', c['id'].lower()).strip('-')[:60]}"


def _misses():
    """{"story id clip id": when} of the clips that were heard and are not the story. A recording's title can name six topics and match a story
    its sound never reaches: on 22 Dec 2026 one was heard again for the Reel and for the Short, over two minutes each, and both runs hit the job's limit."""
    from . import desk
    return desk._load(desk.STATE / "clip-misses.json", {})


def miss(post_id, clip):
    """Remember that this clip is not this story, so that no later run downloads and hears it again. Never raises."""
    from . import desk
    now = datetime.now(timezone.utc)
    try:
        rows = {k: v for k, v in _misses().items() if now - datetime.fromisoformat(v) <= timedelta(days=MISS_DAYS)}
        rows[f"{post_id} {clip}"] = now.isoformat(timespec="seconds")
        (desk.STATE / "clip-misses.json").write_text(json.dumps(rows, indent=1, sort_keys=True) + "\n")
    except (OSError, ValueError, TypeError) as e:
        print(f"videodesk: {clip} not remembered as a miss: {e}")


def to_clip(c, post, start, length):
    """The desk video in broll's clip shape, so broll.fetch and broll.credit take it as they take a discovered clip."""
    who = re.sub(r"\s+", " ", c["creator"]).strip() if c["source"] != "nasa" else (c["creator"] if c["creator"].startswith("NASA") else "NASA")
    return {"id": clip_id(c), "source": c["source"], "url": c["file"],
            "file": c["id"], "licence": c["licence"], "author": who, "page": c["page"], "date": c["date"].date().isoformat(),
            "start": start, "seconds": int(start + length), "full": c.get("seconds"), "people": c["source"] in F.OFFICIAL, "match": ".", "dynamic": True,
            "for": [post["headlines"][0]], "age": "event", "audio": False, "alt": c["title"], "desk": True,
            # broll.record keeps it in the clip library, where every clip carries the day it was checked (test_broll.Library)
            "checked": datetime.now(timezone.utc).date().isoformat()}


def _orphans_path():
    from . import desk
    return desk.STATE / "footage_orphans.json"


def log_orphans(rows, now):
    """Footage without a story: gated clips that no story of ours confirms, kept (newest 200) for the desk to consider."""
    if not rows:
        return
    path = _orphans_path()
    try:
        old = json.loads(path.read_text()).get("clips", [])
    except (OSError, ValueError):
        old = []
    have = {o["id"] for o in old}
    new = [{"id": c["id"], "source": c["source"], "account": c.get("account") or c["creator"], "title": re.sub(r"\s+", " ", c["title"])[:200],
            "page": c["page"], "date": c["date"].isoformat(), "seconds": c.get("seconds"), "score": c.get("score"), "seen": now.isoformat(timespec="seconds")}
           for c in rows if c["id"] not in have]
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"clips": (old + new)[-200:]}, indent=1) + "\n")


def load_picks(now=None, posts=None, scan_fn=None, segment_fn=None, overlay_fn=None):
    """{story id: clip}: for each published story a gated desk clip confirms, the clip to play, cut and checked for a broadcaster's marks on
    the exact segment. Runs once per process, only with SHORTS_FOOTAGE_FIRST=1; never raises."""
    if os.environ.get("SHORTS_FOOTAGE_FIRST") != "1" or _LOADED[0]:
        return _PICKS
    _LOADED[0] = True
    now = now or datetime.now(timezone.utc)
    cache = os.environ.get("VIDEODESK_CACHE", "") if scan_fn is None and posts is None else ""
    if cache:
        # one scan per job: `shorts due`, `shorts run` and the Reel step each loaded the desk on their own, about four minutes each, and the
        # publish job has 15 (14 Dec 2026). A later process of the same job reads the first one's picks while they are CACHE_MINUTES fresh
        try:
            rec = json.loads(Path(cache).read_text())
            if now - datetime.fromisoformat(rec["at"]) <= timedelta(minutes=CACHE_MINUTES):
                misses = _misses()
                _PICKS.update({k: v for k, v in rec["picks"].items() if f"{k} {v['id']}" not in misses})
                print(f"videodesk: {len(_PICKS)} clip(s) confirm a published story (this job's scan of {rec['at'][11:16]}Z): "
                      + (", ".join(f"{k} {v['id']}" for k, v in _PICKS.items()) or "none"))
                return _PICKS
        except (OSError, ValueError, KeyError, TypeError):
            pass
    log = []
    try:
        if posts is None:
            from . import desk
            posts = [p for p, _ in desk.posts()]
        posts = [p for p in posts if p.get("status") in ("published", "web")]  # the facts come from a story published on our site
        found = (scan_fn or scan)(now, WINDOW_HOURS, log, posts=posts)
        by_id = {p["id"]: p for p in posts}
        orphans, misses = [], _misses()
        for c in collapse_twins(found):
            sid, post = c.get("queue"), by_id.get(c.get("queue"))
            if not post:
                orphans.append(c)
                continue
            if sid in _PICKS or f"{sid} {clip_id(c)}" in misses:
                continue
            start, length = (segment_fn or choose_segment)(c["file"], c["seconds"], c["source"])
            tv, why = (overlay_fn or broadcast_overlay)(c["file"], start, length, c["source"])
            if tv:
                print(f"videodesk: {c['id']} for {sid} dropped, broadcaster overlay on the segment: {why}")
                continue
            _PICKS[sid] = to_clip(c, post, start, length)
            print(f"videodesk: {sid} has its own clip {_PICKS[sid]['id']} from {start:.0f} s ({c['source']}, {c['date']:%d %b %H:%M}Z)")
        log_orphans(orphans, now)
        print(f"videodesk: {len(found)} gated clip(s), {len(_PICKS)} confirm a published story, {len(orphans)} footage without a story")
        if cache:
            try:
                Path(cache).write_text(json.dumps({"at": now.isoformat(timespec="seconds"), "picks": _PICKS}))
            except OSError as e:
                print(f"videodesk: picks not cached: {e}")
    except Exception as e:  # noqa: BLE001  the desk failing costs the clip, never the Short
        print(f"videodesk: picks failed: {str(e)[:160]}")
    return _PICKS


_QUIET = [0]


class quiet:
    """Inside `with quiet():` pick() answers None and loads nothing: a question that needs no footage (is a Short due at all) costs no scan."""
    def __enter__(self):
        _QUIET[0] += 1

    def __exit__(self, *exc):
        _QUIET[0] -= 1


def is_quiet():
    return bool(_QUIET[0])


def pick(post):
    """The desk clip that confirms this story (broll shape), or None. Empty outside the live Short step."""
    if _QUIET[0]:
        return None
    return load_picks().get(post.get("id"))
