"""Card templates: the slides, the story frames and the data cards, in the one look the owner approved on 7 Dec 2026.

One system for every image the desk draws: a black field, white type, greys. Colour comes from the photos, the footage and
the company logos; green and red only mark a market move, beside an arrow. Everything is Libre Franklin: headlines and
figures at weight 800, running text at 500. "boardread." is a plain wordmark, never a box; no serif, no paper, no plate.
The feed covers are in cards.py; this module holds the tokens they share, the story's assets (its photo and logos) and
every page that is not a cover.
"""
import functools
import html
import os
import re
import subprocess
import time
import urllib.parse
from datetime import datetime, timedelta, timezone

from . import cutout, entities, focus, homeland, photoeye, photofit, photometa, relevance, scenes

FONTS = "https://fonts.googleapis.com/css2?family=Libre+Franklin:wght@400;500;600;700;800&display=swap"
BRAND = {"name": "boardread.", "handle": "@boardread"}
# The tokens. A black field, white type, one grey for secondary text (10:1 on the field) and one hairline. No accent:
# colour is the photo's, the footage's and the logo's (owner, 2 Dec 2026). Before 8 Dec 2026 the field was paper and the
# type ink ("post design v3"); the names BLACK and WHITE now say what they are, a colour, not a role: TEXT is the type.
WHITE, BLACK = "#FFFFFF", "#000000"
TEXT, FIELD = WHITE, BLACK   # the type, and the ground of every card without a full photo
GREY, LINE = "#B4B4B4", "#3A3A3A"   # secondary text, and a hairline, on the field
SOFT_ON_INK, LINE_ON_INK = "#BDBDBD", "#3A3A3A"  # the same two for the places that name them so (a solemn card, a video end frame)
SANS = "'Libre Franklin',Arial,sans-serif"     # every word: headlines and figures at 800, running text at 500
# Stamped on every post when its images are drawn. Bump it when the covers or slides change look: restyle.run draws the
# images of a queued, unsent post again when its stamp is older (no stamp: render 1, the white system; 2: the dark covers
# with the amber accent, 1 Dec 2026; 3: the same covers with the accent made neutral, 2 Dec 2026; 4: post design v3; 5: full-bleed photo under a black fade, 7 Dec 2026;
# 6: every image in that system, no paper cover, no tab box, no serif, 8 Dec 2026 - a queued render 5 card can still be paper;
# 7: no photo credit and no source line on an image, 10 Dec 2026).
RENDER_VERSION = 7
# The oldest render whose own card may still be sent when a redraw is not possible. It was 6 for the first hours of render 7, and a digital
# euro card went to Telegram and Threads with the credit line on it after the owner had asked for none (10 Dec 2026). The site's posts are
# drawn again before they are offered to a platform (restyle.site_post_due), so nothing is held back for it.
SENDABLE_RENDER = 7
TRACK = "-0.03em"  # the wordmark's tracking, as the site sets it
HEAD_TRACK = "-0.025em"  # headlines, in Franklin 800
LABEL = {"funding": "Funding", "launch": "Launch", "research": "Research", "policy": "Policy",
         "statement": "Statement", "markets": "Markets", "business": "Business", "news": "News"}
FIGURE = re.compile(r"(?:(?<![A-Za-z])(?:[A-Z]{1,2})?[$€£]\s?\d[\d,.]*\s?(?:[BMK]\b|billion|million|trillion|bn)?|\b\d[\d,.]*\s?(?:%|percent))", re.I)


# the nature of a sum of money: a short line that drops it makes TikTok the payer ("TikTok's $300 million funded D.C. projects" for a
# settlement the government took from TikTok)
MONEY_NATURE = re.compile(r"\b(settlements?|fines?|fined|penalt(?:y|ies)|bail-?outs?|loans?|grants?|bribes?|donations?|payments?|"
                          r"tariffs?|taxes|levy|damages|compensation|subsid(?:y|ies)|bonus(?:es)?|ransom|seized|forfeit\w*)\b", re.I)


def cover_drops_meaning(headline, cover, person=""):
    """True when the short cover line drops what the headline is about: the story's person (named in the headline) or the nature
    of the money in it. 2026-12-07-0821-3: "NYT says TikTok's $300 million settlement funded Trump's D.C. projects" became
    "NYT says TikTok's $300 million funded D.C. projects", which says TikTok paid for them."""
    if not headline or not cover or headline.strip() == cover.strip():
        return False
    low = cover.lower()
    if person and entities.surname_named(person, headline) and not entities.surname_named(person, cover):
        return True
    return any(m.group(0).lower() not in low for m in MONEY_NATURE.finditer(headline))


def cover_title(story):
    """What the cover sets: the writer's 6-to-9 word cover headline when it passed its checks and keeps what the headline is about
    (cover_drops_meaning), else the full headline. Everywhere else (site, slide 2, alt text, Bluesky) the full headline stays."""
    full = story.get("headline") or story.get("title") or ""
    cover = story.get("cover") or ""
    if cover and cover_drops_meaning(full, cover, story.get("person", "")):
        return full
    return cover or full


def e(s):
    return html.escape(s or "", quote=True)


def typo(s):
    """Typographer's quotes and apostrophes for text set large on a card: 'fake' reads as a typo at 88 px."""
    s = s or ""
    s = re.sub(r"(?<=\w)'(?=\w)", "\u2019", s)               # it's, Nvidia's
    s = re.sub(r"(^|[\s(\[{\u2014-])'", "\\1\u2018", s)     # opening single
    s = s.replace("'", "\u2019")                               # closing single, and plural possessive
    s = re.sub(r'(^|[\s(\[{\u2014-])"', "\\1\u201c", s)     # opening double
    s = s.replace('"', "\u201d")
    # a word joiner after the hyphen of a compound keeps its halves on one line: "10-" over "man", "ex-" over
    # "police" and a "1-" over "0" scoreline were set that way on published cards (craft review 2026-11-30)
    return re.sub(r"(?<=[A-Za-z0-9])-(?=[A-Za-z0-9])", "-\u2060", s)


def t(s):
    """Escaped, with typographer's quotes: every headline and report line on a card or slide goes through this."""
    return e(typo(s))


def key_figure(text):
    m = FIGURE.search(text or "")
    if not m:
        return ""
    f = m.group(0).strip()
    f = re.sub(r"\s?billion", "B", f, flags=re.I)
    f = re.sub(r"\s?million", "M", f, flags=re.I)
    return re.sub(r"\s?percent", "%", f, flags=re.I)


def short_figure(fig):
    """"C$8.5 billion" -> "C$8.5B", "40 percent" -> "40%": the unit words shortened, every other character kept
    (key_figure would read "$8.5 billion" out of it and drop the C)."""
    f = re.sub(r"\s?billion\b", "B", fig or "", flags=re.I)
    f = re.sub(r"\s?million\b", "M", f, flags=re.I)
    f = re.sub(r"\s?trillion\b", "T", f, flags=re.I)
    return re.sub(r"\s?percent\b", "%", f, flags=re.I).strip()


def day(story):
    try:
        return datetime.fromisoformat(story["published"]).strftime("%-d %b %Y")
    except (KeyError, TypeError, ValueError):
        return ""


def in_headline(name, headline):
    """The name, or its first word when that is distinctive ("Norse" for Norse Atlantic Airways), is in the headline."""
    n = name.lower().strip()
    first = n.split()[0] if n.split() else ""
    return n in headline or (len(first) > 3 and re.search(rf"\b{re.escape(first)}\b", headline) is not None)


# Commons files already on recent posts; the desk fills it before a render so no photo repeats for weeks
USED = set()
LAST = {}  # file -> when a post last used it, for the scene photos' least-recently-used rotation
BATCH = set()  # scene files this run's cards carry: none twice in one batch


# an agency named by its short name has no Wikidata company entity, but its headquarters is a place a story can show full bleed when the
# person it is about has no usable photo ("CIA's Ratcliffe" with no photo of him: the Langley headquarters, never a type-only card)
AGENCY_VENUE = {"cia": "Central Intelligence Agency", "fbi": "Federal Bureau of Investigation", "nsa": "National Security Agency",
                "dhs": "United States Department of Homeland Security", "doj": "United States Department of Justice"}


FALLBACK_SECONDS = 12   # the fallback lookups of one post stop starting new subjects after this long (a slow Wikimedia never stalls a run)
_FB_UNTIL = [0.0]
FALLBACKS = True   # the lookups of fallback_chances; scripts/photo_coverage.py turns them off to measure what they add


def _in_text(name, low):
    """The organisation's name stands in the headline or dek (`low` is that text, folded and padded)."""
    n = entities._flat(name)
    return len(n) > 3 and f" {n} " in low


GENERIC_PLACE = re.compile(r"\b(skyline|city|downtown|aerial|view|street|streets|building|buildings|office|offices)\b", re.I)


def specific_query(query, text):
    """True when the writer's picture query names one thing the story names too: a capitalised or numbered word ("Xpeng
    P7", "Gaia spacecraft", "Fort Hood entrance") that is no country alone and no plain noun, found in the headline or dek.
    "data center" or "semiconductor wafer" names nothing and stays with the vetted scenes; so does money."""
    if not query or entities.CURRENCY.search(query):
        return False
    low = " " + entities._flat(text) + " "
    for tok in re.findall(r"[A-Za-z0-9][\w'.&-]*", query):
        flat = entities._flat(tok)
        if (tok[0].isupper() or any(c.isdigit() for c in tok)) and flat and flat not in photofit.GENERIC \
                and flat not in photofit.TOO_WIDE and f" {flat} " in low:
            return True
    return False


# words an institution's name is made of, none of which says which institution: "Ministry of Education" is any country's
GENERIC_ORG = frozenset("""ministry department office agency commission committee council court bank board authority bureau
administration of the for and national federal state public central general international republic united kingdom people's
services service regulator regulatory government governmental education finance health trade defence defense justice interior
foreign affairs treasury senate house parliament assembly congress supreme high appeals appeal district""".split())


def distinctive(name):
    """True when a word of the organisation's name says which one it is: "Office for Students", "Federal Court of Australia",
    "Reserve Bank of Australia" do; "Ministry of Education" does not (a search for it found Palau's)."""
    return any(w not in GENERIC_ORG for w in entities._flat(name).split())


def fallback_chances(story, head_, co, sport=False):
    """[(tag, subject, None)] the picker tries after a story's own person, company, venue and picture query found nothing,
    when FALLBACKS is on: each one is a way to a Commons file that Commons or Wikidata itself ties to a subject the story
    names (entities.FALLBACK_MODES). Never for sport (its grounds have their own lookup) and never for a name the headline
    and dek do not hold. A company's premises only for the story's own company or one the headline names; an institution
    searched by name only when the name is two words or more and says which institution it is (a lone brand name finds
    a ride-hailing photo from Bogota)."""
    if not FALLBACKS or sport:
        return []
    title = story.get("headline") or story.get("title") or ""
    text = title + ". " + (story.get("dek") or story.get("summary") or "")
    low = " " + entities._flat(text) + " "
    lowh = " " + entities._flat(title) + " "
    iq = (story.get("image_query") or "").strip()
    out, seen = [], set()

    def add(tag, name, mode):
        key = (mode, entities._flat(name))
        if name and key not in seen:
            seen.add(key)
            out.append((tag, (name, False, None, mode), None))

    if specific_query(iq, text) and len(iq.split()) >= 2:
        add("place", iq, "query")
    from .leaders import GENERIC_BODY
    for name in [co] + list(story.get("orgs") or []):
        if name and not GENERIC_BODY.fullmatch(name.strip()) and (_in_text(name, lowh) or (name == co and _in_text(name, low))):
            add("company", name, "hq")
    # "Indonesia Stock Exchange building" asks for the premises of "Indonesia Stock Exchange": the name itself is searched
    bare = re.sub(r"\s+(building|buildings|headquarters|hq|entrance|exterior|facade|offices?|skyline)$", "", iq, flags=re.I)
    for name in [story.get("venue") or "", iq, bare] + list(story.get("orgs") or []):
        # an organisation only the dek names is a bystander ("tighter White House restrictions" in a Pentagon story)
        if (name and ("query", entities._flat(name)) not in seen
                and len(name.split()) >= 2 and _in_text(name, low if name not in (story.get("orgs") or []) else lowh) and distinctive(name)
                and not GENERIC_PLACE.fullmatch(name.strip()) and not GENERIC_BODY.fullmatch(name.strip())
                and name.lower() != (co or "").lower()):
            add("place", name, "search")
    # "Jakarta skyline" or "Kyiv": a query that is a place and nothing else (a product or an object is not looked up as a city)
    city = GENERIC_PLACE.sub(" ", iq).strip()
    if city and len(city.split()) <= 2 and city[0].isupper() and _in_text(city, low) and (city != iq or len(iq.split()) == 1):
        add("place", city, "city")
    return out


OBJECT_LOOKS = 3  # pictures looked at for one story before it goes without


def object_photo(story, title, allow):
    """(path, credit, file) of a picture of the thing the writer asked for ("smart glasses", "aircraft engine", "data center"), or
    (None, "", ""). The last resort, after every named subject and the vetted scenes: half the stories of 9 and 10 Dec 2026 had no
    picture although their own query named something Commons shows well. No name ties such a file to the story, so it runs only when
    the model looked at it and said yes (photoeye.approves); where nobody can look, there is no picture. The reviewed pool by beat was
    tried here too: of 35 of its photos shown to the model on ten stories it took none."""
    iq = (story.get("image_query") or "").strip()
    if not iq or not photoeye.enabled() or entities.CURRENCY.search(iq):
        return None, "", ""
    home, seen = homeland.story_home(story), set()
    text = title + " " + (story.get("dek") or story.get("summary") or "")
    look = dict(story, headline=title)
    for _ in range(OBJECT_LOOKS):
        ph, credit, file_ = entities.fresh_photo([(iq, False, None, "object")], USED | seen, allow=allow + " " + text)
        if not file_:
            break
        seen.add(file_)
        cats = relevance.categories(file_)
        if relevance.problem(file_, text, "scene", story.get("topic", ""), cats=cats, headline=title) or focus.prominent_heads(ph) > 0 \
                or homeland.wrong_country(file_, cats, entities._commons_info(file_), home):
            continue
        if photoeye.approves(ph, file_, look, cats):
            return ph, credit, file_
    return None, "", ""


def pick_photo(story, head_, co, fetch=True, sport=False):
    """(path, credit, Commons file, kind, alt) of the photo a story carries; kind is person, company or scene.

    Every story gets a picture: the named person, else the company's own photos (its aircraft, its headquarters),
    else a hand-vetted scene that fits the article (scenes.fits). Searching Commons for the other proper names in a
    headline was dropped on 2026-11-27: it gave a Ford car museum for Ontario's premier Doug Ford, an Ebola
    symptoms diagram, Trump at a UFC fight and a satellite view of Russia."""
    allow = head_ + " " + (co or "")
    title = story.get("headline") or story.get("title") or ""
    ph, credit, file_, kind, alt = None, "", "", "", ""
    # a club name finds a city, a street or a bridge ("Sunderland"); sport looks for the named ground instead
    # the person's role picks the right one of several people with the name (entities.person_entity); the company's
    # own photo only when the headline names the company, like its logo: a Stellantis plant in France once ran over
    # a headline about Ontario's premier
    own_co = co if co and in_headline(co, head_) else ""
    # then the named institution or ground (a central bank, a court, a parliament, a stadium; a club's home ground),
    # resolved by its Wikidata class: Bank of Japan's head office, not Antwerp's cranes
    venue = story.get("venue", "") or (co if sport else "") or AGENCY_VENUE.get((co or "").strip().lower(), "")
    # a sport story's person is checked too: "Thomas Frank" found an American author for a Palace manager's first win
    role = story.get("person_role", "") or ("football soccer basketball tennis cricket golf racing driver boxer athlete "
                                             "player manager coach sportsperson" if sport else "")
    # what a photo may show: the names in the headline and dek, and the story's own company, venue and organisations
    named = title + ". " + (story.get("dek") or story.get("summary") or "")
    known = [co or "", story.get("venue") or ""] + list(story.get("orgs") or [])
    from . import leaders
    # every other entity the story names, then the company's leader: "no photo" is never a reason to hold (owner, 2026-12-01)
    # a face goes on the card only for a person the cover headline names: the reader sees the face and the headline, not
    # the report (2026-12-01-1359-1: Kristen Michal's face under "Estonia closes its Friendship Bridge")
    face = story.get("person", "")
    if face and not entities.surname_named(face, cover_title(story)):
        face = ""
    chances = [(tag, subject, None) for tag, subject in [("person", (face, True, role)),
                                                          ("company", (story.get("image_query", "") if sport else own_co, False)),
                                                          ("place", (venue, False, None, "venue"))]]
    # the picture the writer asked for names a place often enough ("Berlaymont building", "Parliament House Port
    # Moresby"): resolved on Wikidata like the venue, by exact name, so "golf course" finds nothing
    iq = (story.get("image_query") or "").strip()
    if iq and not sport and iq.lower() != (venue or "").lower():
        chances.append(("place", (iq, False, None, "venue-exact"), None))
    if not sport:
        try:
            chances += leaders.more_subjects(story, head_, co)
        except Exception:  # noqa: BLE001  a lookup of the extra subjects never costs the card its own
            pass
    story.pop("_leader", None)
    chances += fallback_chances(story, head_, co, sport)
    home = homeland.story_home(story)
    entities.HOME["groups"] = frozenset(home)
    _FB_UNTIL[0] = time.monotonic() + FALLBACK_SECONDS
    # first a photo no recent post carries; when no subject has one, the named subject's photo that last ran more than
    # two days ago (the desk's own repeat gate is 48 h, desk.REPEAT_HOURS) before any generic scene: Chuck Schumer has
    # four official portraits on Commons, all on posts of the last 45 days, and his story ran with no photo at all
    for fresh_only in (True, False):
        if not fresh_only and (file_ or not fetch or not (reusable := _reusable())):
            break
        ph, credit, file_, kind, alt = _look(story, chances, USED if fresh_only else USED - reusable, allow, sport, title,
                                             named, known, role, fetch)
        if file_:
            break
    if not file_ and fetch:
        ph, credit, file_, alt = scenes.photo(named, story.get("topic", ""), USED, LAST, fetch=fetch, sport=sport,
                                              title=title, batch=BATCH, known=known)
        from . import photopool
        # the pool also holds companies' head offices, offered only when the headline names the company: the subject, not a stand-in
        hq = any(i["file"] == file_ and i["kind"] == "hq" for i in photopool.load()["photos"]) if file_ else False
        kind = "company" if hq else "scene" if file_ else ""
        if file_ and photoeye.refuses(ph, file_, dict(story, headline=title)):
            ph, credit, file_, kind, alt = None, "", "", "", ""   # no stand-in is better than one that shows something else
    if not file_ and fetch and not sport:
        ph, credit, file_ = object_photo(story, title, allow)
        kind = "object" if file_ else ""
    if file_:
        USED.add(file_)
        BATCH.add(file_)
        LAST[file_] = _now().isoformat(timespec="seconds")
    return ph, credit, file_, kind, alt


REPEAT_AFTER_HOURS = 50  # a named subject's photo may come back once this long has passed; the audit's gate is 48 (desk.REPEAT_HOURS)
NOW = None  # a replay sets the day it replays


def _now():
    return NOW or datetime.now(timezone.utc)


def _reusable():
    """Files on recent posts whose last use is more than REPEAT_AFTER_HOURS ago, and not in this batch."""
    cut = (_now() - timedelta(hours=REPEAT_AFTER_HOURS)).isoformat(timespec="seconds")
    return {f for f in USED if LAST.get(f) and LAST[f] < cut and f not in BATCH}


def prefer_parent(ph, credit, file_, person):
    """(path, credit, file) with a crop swapped for its uncropped parent when a cut-out of it can be had and the parent is allowed
    (licence, derivative and face/name checks as for any photo): a crop that removes the crown leaves the cut-out's top flat
    ("(2025) (3x4).jpg" under Trump, 7 Dec 2026). The crop stays when the parent is not allowed."""
    if not file_ or not entities.is_crop(file_) or not cutout.available(ph):
        return ph, credit, file_
    # only a crop that cut into the head: a portrait-ratio crop ("3x4", "close cropped") that removes the crown, or one whose cut-out meets
    # the top of the frame or a side above the shoulders; a plain "(cropped)" photo (a player's helmet, a speaker) keeps its framing
    cut = cutout.make(ph)
    if not (re.search(r"\d+x\d+|close\s+cropped", file_, re.I) or (cut and cutout.touches_edge(cut))):
        return ph, credit, file_
    for parent in entities.parent_files(file_, {}):
        got, pcredit = entities.stored_photo(parent)
        if got and (not person or entities.photo_is_of(parent, person) is not False):
            return got, pcredit, parent
    return ph, credit, file_


_COMPANY_HOME = {}


def _company_home(name, home):
    """The country groups of the company the story means by `name` (entities.company_for_story), or an empty set."""
    key = (name, frozenset(home))
    if key not in _COMPANY_HOME:
        try:
            _COMPANY_HOME[key] = frozenset(entities.company_for_story(name, home)[2])
        except Exception:  # noqa: BLE001
            _COMPANY_HOME[key] = frozenset()
    return _COMPANY_HOME[key]


# words of a place's name that a headline need not repeat
_PLAIN = frozenset("the of and in at de la building downtown skyline console".split())


def about(subject, story, sport=False):
    """True when the story is about what this subject's picture would show. The story's venue is where it happens and needs
    no naming; a searched phrase must be named in the headline or the dek, word for word ("data center" names no place), and
    a company must be one Wikidata knows as a company: "Friend" drew a shop in a town of that name, "Bavaria" a bell tower."""
    name, person = subject[0], subject[1]
    mode = subject[3] if len(subject) > 3 else ""
    # one word and no role is no one in particular: "Bondi gunmen" drew Pam Bondi
    if person and len(name.split()) < 2 and not (len(subject) > 2 and subject[2]):
        return False
    if person or mode in ("venue", "hq", "object", "brand"):
        return True
    if mode or (sport and name == story.get("image_query")):
        text = " ".join(str(story.get(k) or "") for k in ("headline", "cover", "dek", "summary"))
        text = " ".join(story.get("headlines") or []) + " " + text
        words = [w for w in re.findall(r"\w{3,}", name) if w.lower() not in _PLAIN]
        named = [w for w in words if re.search(rf"(?i)\b{re.escape(w)}", text)]
        return bool(named) and len(named) == len(words) and any(w[0].isupper() for w in words)
    if len(name.split()) > 1:   # "Al Jazeera" is nobody's ordinary word; "Friend" and "Bavaria" can be
        return True
    try:
        entities.company_for_story_id(name, homeland.story_home(story))
    except LookupError:  # no company of that name
        return False
    except Exception:  # noqa: BLE001  no answer is no evidence either way; the file checks still stand
        return True
    return True


def _look(story, chances, used, allow, sport, title, named, known, role, fetch):
    """(path, credit, file, kind, alt) of the first subject in `chances` with a photo not in `used` that passes the
    relevance and fit checks, else (None, "", "", "", "")."""
    from . import leaders
    home = homeland.story_home(story)
    ph, credit, file_, kind, alt = None, "", "", "", ""
    for tag, subject, leader in chances:
        if subject[0] and not about(subject, story, sport):
            continue
        fallback = len(subject) > 3 and subject[3] in entities.FALLBACK_MODES
        if fallback and time.monotonic() > _FB_UNTIL[0]:
            continue   # out of time for the extra lookups: the scene list and the type card are next
        rejected = set()
        for _ in range(4):
            ph, credit, file_ = entities.fresh_photo([subject], used | rejected, fetch=fetch, allow=allow, teams=sport)
            if not file_:
                break
            # the photo must be of the story's country, sport and subject (relevance.py); else the next one, then the
            # next list, then the pool, then none
            why = relevance.problem(file_, title + " " + story.get("summary", ""), tag, story.get("topic", ""),
                                    cats=relevance.categories(file_), headline=title,
                                    owners=[story.get("company"), *(story.get("orgs") or [])]) if relevance.enabled() else ""
            # a company's or venue's photo must show it by name: the headline or dek names what the Commons title
            # shows (photofit; audit 2026-12-01: an Orlando stadium for the Browns, a Melbourne skyline for the RBA)
            # a place resolved on Wikidata (the venue) comes from that place's own images: its title naming the place is enough
            named_place = len(subject) > 3 and ((subject[3] in ("venue", "query", "search") and entities.phrase_in(subject[0], file_))
                                                or file_ in entities.PROVEN)
            if not why and tag != "person" and not named_place and not photofit.depicts(file_, named, known):
                why = "photo shows nothing the headline or dek names"
            # a premises or place picture must be of the company's country and the story's: Commons' categories and GPS point say
            # where it was taken ("Woolworths Johannesburg" under an Australian Woolworths story, "Trump Tower (Manhattan)"
            # under a Hanoi story). The company's country is the one the story's home picks among entities of its name.
            if not why and tag != "person" and file_ not in entities.OWN:
                try:
                    want = set(home)
                    if tag == "company" and subject[0]:
                        want = set(_company_home(subject[0], home)) or want
                    elif story.get("company"):   # a place picture of a company's story may be of its country as well
                        want |= set(_company_home(story["company"], home))
                    why = homeland.wrong_country(file_, relevance.categories(file_), entities._commons_info(file_), want)
                except Exception:  # noqa: BLE001  no answer from Commons or Wikidata is no evidence either way
                    why = ""
            # a face is the person the words name: a person-kind photo must show the post's own person (the file's title or
            # its Commons "depicts"); a file that says nothing passes only for the subject searched by that name
            if not why and tag == "person" and story.get("person"):
                of = entities.photo_is_of(file_, story["person"])
                if of is False or (of is None and entities.surname_named(story["person"], subject[0]) is False):
                    why = f"photo is not of {story['person']}"
            # a place or premises picture with a prominent unnamed head is a picture of that person (the autoshort lane's rule)
            if not why and tag != "person" and ph and focus.prominent_heads(ph) > 0:
                why = "an unnamed face is prominent in the picture"
            # a named person's frame holds no other face (the Shorts' rule, newsshort.shift_clear): the next candidate instead
            if not why and tag == "person" and ph and focus.other_faces(ph) > 0:
                why = "another face is in the frame"
            # a portrait of an earlier office carries that office's seal and flag: only with the subject cut out on a dark field (cards)
            if not why and file_ in entities.FORMER_OFFICE:
                iso = cutout.make(ph)
                if not iso or cutout.touches_edge(iso):   # no cut-out, or one that meets the frame: the earlier office's seal would show
                    why = "a former-office portrait needs a clean cut-out of its subject"
            # last, because it costs a model call: somebody looks at the picture (photoeye)
            if not why:
                why = photoeye.refuses(ph, file_, dict(story, headline=title), cats=relevance.categories(file_) if photoeye.enabled() else "")
            if not why:
                break
            rejected.add(file_)
            ph, credit, file_ = None, "", ""
        if file_:
            kind = tag
            story["_via"] = subject[3] if len(subject) > 3 and subject[3] in entities.FALLBACK_MODES else ""
            if tag == "person":
                ph, credit, file_ = prefer_parent(ph, credit, file_, story.get("person", ""))
            if leader:
                story["_leader"] = {"name": leader[0], "company": leader[1]}
                alt = leaders.alt_text(*leader)
            return ph, credit, file_, kind, alt
    return None, "", "", "", ""


def logo_hash(uri):
    """What a logo file is, not what it is called: "Samsung" and "Samsung Electronics" are cached under two names and
    hold the same image (1 Dec 2026, two identical chips). The uri itself when the file cannot be read."""
    import hashlib
    from urllib.parse import unquote, urlparse
    try:
        with open(unquote(urlparse(uri).path), "rb") as f:
            return hashlib.sha1(f.read()).hexdigest()  # noqa: S324 (identity of a file, not security)
    except (OSError, ValueError):
        return uri


def assets(story, fetch=True):
    """Logos and a photo for a story, resolved once and kept on the story."""
    if "_assets" not in story:
        co = story.get("company", "")
        # a club or event is a subject for a photo; its badge is a trademark, so sport shows no logo
        sport = story.get("lane") == "sport" or story.get("topic") == "Sport"
        head_ = (story.get("headline") or story.get("title") or "").lower()
        # a lawsuit, a death, fraud or layoffs: the company is named in type and its mark stays off (E028)
        crit = bool(photometa.critical(head_)) and photometa.on("logo_gate")
        nologo = sport or crit
        home = frozenset(homeland.story_home(story))   # the story's countries pick the company among namesakes
        lg = None if nologo else entities.logo(co, story.get("company_domain", ""), fetch=fetch, home=home)
        bk = entities.logo(story.get("backer", ""), fetch=fetch, home=home) if story.get("backer") and not nologo else None
        lg = lg if lg and entities.logo_meta(co, home) else None
        bk = bk if bk and entities.logo_meta(story.get("backer", ""), home) else None
        # a logo says "this story is about us": only an organisation the headline names gets one. BCG was quoted
        # in an FCC/SpaceX story and its logo on the card read as if BCG were the news.
        names = []
        for n in ([] if nologo else [co, story.get("backer", "")] + list(story.get("orgs") or [])):
            if n and n.lower() not in {x.lower() for x in names} and in_headline(n, head_):
                names.append(n)
        logos, logo_names, logo_meta = [], [], []
        # the main company without a logo of its own: another organisation's logo alone would read as its story
        if co and co in names and not lg:
            names = []
        for n in names[:3]:
            f = lg if n == co else entities.logo(n, fetch=fetch, home=home)
            meta = entities.logo_meta(n, home) if f else None
            # "Samsung" and "Samsung Electronics" share one wordmark: one chip per logo file (1 Dec 2026, two Samsung chips)
            if f and logo_hash(f.as_uri()) in {logo_hash(x) for x in logos}:
                continue
            if f and meta:  # a logo with no stored source is not drawn
                logos.append(f.as_uri())
                logo_names.append(n)
                logo_meta.append(meta)
        # a post keeps the photo it carries: asking the picker again gave a different one on each run. A person-kind photo
        # still has to show the post's person (entities.photo_is_of): 2026-12-07-1005-2 carried Putin's portrait
        ph, credit, file_, kind, alt = None, "", "", "", ""
        pin, pin_kind = story.get("photo_file") or "", story.get("photo_kind") or ""
        # a story whose cover headline names its person wants that face: a stored photo of something else (TikTok's headquarters
        # under a headline about Trump's projects) gives way to the picker
        wants_face = bool(story.get("person")) and entities.surname_named(story["person"], cover_title(story))
        if pin and fetch and not (wants_face and pin_kind != "person"):
            of = entities.photo_is_of(pin, story.get("person", "")) if pin_kind == "person" and story.get("person") else True
            got, pin_credit = entities.stored_photo(pin) if of is not False else (None, "")
            if got:
                if pin_kind == "person":
                    got, pin_credit, pin = prefer_parent(got, pin_credit, pin, story.get("person", ""))
                ph, credit, file_, kind, alt = got, pin_credit, pin, pin_kind or "scene", story.get("photo_alt", "")
                USED.add(file_)
        if not file_:
            ph, credit, file_, kind, alt = pick_photo(story, head_, co, fetch, sport)
        # a ticker names a listed company, so it follows the logo rule: the story's own company, named in the headline
        tk = entities.proven(co, entities.ticker(co, fetch=fetch, home=home)) if co and co in names else None
        story["_assets"] = {"logo": lg.as_uri() if lg else "", "backer": bk.as_uri() if bk else "", "ticker": tk,
                            "logos": logos, "logo_names": logo_names, "logo_meta": logo_meta,
                            "photo": ph.as_uri() if ph else "",
                            "credit": credit, "file": file_, "kind": kind, "alt": alt}
    return story["_assets"]


def _own_logo(story):
    """(logo uri, name) for the story's company, only when the headline names it: on 2026-11-27 Stellantis's logo
    headed a slide about Ontario's premier because the company was named further down the report."""
    a = assets(story)
    co = story.get("company", "")
    if co and co in (a.get("logo_names") or []):
        return a["logo"], co
    if co and not a.get("logo") and in_headline(co, (story.get("headline") or story.get("title") or "").lower()):
        return "", co  # no logo file: the name is set in type, and only because the headline names it too
    return "", ""


def layout(story):
    a = assets(story)
    if a["photo"]:
        return "photo"
    if story.get("figure") or _headline_figure(story):
        return "figure"
    return "headline"


def _headline_figure(story):
    """The headline's own figure, unless the copy step left the figure out on purpose (a word, or a number with a
    qualifier such as "more than £400m" that a giant "£400m" would drop)."""
    from . import copy
    title = story.get("headline") or story.get("title") or ""
    fig = key_figure(title)
    return fig if fig and copy.figure_ok(fig, title) and copy.figure_ok(fig, story.get("dek", "")) else ""


def head():
    return (f'<!doctype html><html lang="en"><head><meta charset="utf-8"><link href="{FONTS}" rel="stylesheet">'
            "<style>body{margin:0}*{box-sizing:border-box}h1,h2{text-wrap:balance}"
            # a word wider than its column (a German compound, a 13-digit figure) breaks rather than running off the
            # frame; text the browser sizes to fit (data-fill, data-fit) is left alone, since its fit steps down first
            "body{overflow-wrap:break-word}[data-fill],[data-fit]{overflow-wrap:normal}"
            f".num{{font-variant-numeric:tabular-nums lining-nums}}.kick{{font-weight:700}}.hd{{font-family:{SANS};letter-spacing:{HEAD_TRACK}}}"
            # the wordmark: plain white type on the field or the photo, no box (the tab was dropped on 8 Dec 2026)
            f".mark{{display:inline-block;color:{TEXT};font:800 28px/1 {SANS};letter-spacing:{TRACK};white-space:nowrap}}"
            ".mark.tall{font-size:34px}"
            # owner, 10 Dec 2026: no photo credit and no source line on a post's picture or video; the caption carries them
            # (desk.with_photo_line). The line stays in the markup, where the gate checks that the photo has one. A story has no
            # caption, so its frame keeps it.
            "[data-credit]{display:none}.story [data-credit]{display:block}</style></head><body>")


TOPICS = {"AI", "Tech", "Business", "Markets", "Economy", "Politics", "World", "Culture", "Sport"}


def _meta(story):
    topic = story.get("topic") if story.get("topic") in TOPICS else LABEL.get(story.get("category"), "News")
    parts = [topic, day(story)]
    return " · ".join(p for p in parts if p)


def domain():
    from . import desk  # desk imports render, which imports this module: resolved at call time
    return desk.brand_domain()


def breaking(story):
    """True for a story at the desk's breaking bar: its cover and its Reel say so."""
    from . import desk
    return (story.get("score") or 0) >= desk.CONFIG.get("breaking_score", 99)


def _breaking(story, dark=False):
    """The Breaking label of a story that scores at the desk's breaking bar, as plain type beside the wordmark (it was a
    second tab until 8 Dec 2026; the feed cover now leads its grey label with the word instead)."""
    if not breaking(story):
        return ""
    return (f'<span data-breaking style="margin-left:18px;color:{TEXT};font:700 26px/1 {SANS};letter-spacing:-0.01em;white-space:nowrap">Breaking</span>')


_POS = {}  # what the focal point depends on, the file's time and length included -> (focal point, pixel size)


def _pos(uri, w, h, about=None):
    """CSS object-position for the photo at `uri` in a w x h box, centred on its focal point (the face of a portrait), so the crop
    does not cut the forehead or the chin. `about`: a dict with person / photo_file of the story, or None for a portrait."""
    from urllib.parse import unquote, urlparse
    from . import focus
    path = unquote(urlparse(uri).path) if uri.startswith("file:") else ""
    about = about if about is not None else {"person": "portrait"}
    seen = os.stat(path) if path else None  # a new photo may be written to the same path inside one run
    key = (path, seen and (seen.st_mtime_ns, seen.st_size), focus.about_a_face(about), str(about.get("focus")))
    if key not in _POS:
        at = focus.for_post(about, path)[0] if path else focus.PRIOR_SCENE
        _POS[key] = (at, focus.jpeg_size(path) or (w, h))
    at, size = _POS[key]
    return focus.object_position(at, size, w / h)


def _aspect(uri):
    """Width over height of a local SVG from its viewBox or width/height; 4 (a wordmark) when unreadable."""
    try:
        from urllib.parse import unquote, urlparse
        head_ = open(unquote(urlparse(uri).path), encoding="utf-8", errors="replace").read(4000)
        vb = re.search(r'viewBox="\s*[-\d.]+[\s,]+[-\d.]+[\s,]+([\d.]+)[\s,]+([\d.]+)', head_)
        if vb:
            return float(vb.group(1)) / float(vb.group(2))
        w, h = re.search(r'\swidth="([\d.]+)', head_), re.search(r'\sheight="([\d.]+)', head_)
        return float(w.group(1)) / float(h.group(1)) if w and h else 4.0
    except (OSError, ValueError, ZeroDivisionError):
        return 4.0


# Logos are placed on the field with no box around them (owner, 2 Dec 2026: the white chips and oval badges of the earlier
# systems read as buttons). They are sized optically, to about the same inked area: a square symbol takes the box's full
# height, a long wordmark less. Kerem, 2026-11-27: a wordmark sat 44 px tall beside a symbol 76 px tall.
LOGO_AREA = 2.6  # a logo covers about this many squares of its box's height


@functools.lru_cache(maxsize=256)
def logo_on_field(uri):
    """False for a logo file that brings its own pale ground (a JPEG, or a PNG that is opaque and near white in at least
    three of its four corners): set on the grey field it shows as a white box round the mark, which is the boxed chip the system dropped.
    A logo is never recoloured or cut out here, so such a file is left off the card. Vector logos and files with a clear
    or coloured ground pass. A file that cannot be read passes: the gate's own logo check still sees the render."""
    path = urllib.parse.unquote(urllib.parse.urlparse(uri).path) if (uri or "").startswith("file:") else ""
    if not path or path.lower().endswith(".svg"):
        return True
    try:
        raw = subprocess.run(["ffmpeg", "-loglevel", "error", "-i", path, "-vf", "scale=8:8:flags=neighbor,format=rgba",
                              "-frames:v", "1", "-f", "rawvideo", "-"], capture_output=True, timeout=30).stdout
    except (OSError, subprocess.SubprocessError):
        return True
    if len(raw) != 8 * 8 * 4:
        return True
    corners = [raw[i * 4:i * 4 + 4] for i in (0, 7, 56, 63)]
    return sum(c[3] > 250 and min(c[:3]) > 235 for c in corners) < 3   # three of four: a mark may touch one corner


NAMED_PLAIN = {"none", "black", "white", "currentcolor", "inherit", "transparent", "url"}


@functools.lru_cache(maxsize=256)
def logo_look(uri):
    """"light" for a pale mark (it does not show on paper), "plain" for dark letters or a dark mark with no colour of its
    own, "colour" for the rest. A raster logo is sampled; a vector logo is read for the colours it names (none named:
    black). A file that cannot be read counts as "colour": the gate's own logo check still sees the render."""
    path = urllib.parse.unquote(urllib.parse.urlparse(uri).path) if (uri or "").startswith("file:") else ""
    if not path:
        return "colour"
    if path.lower().endswith(".svg"):
        try:
            with open(path, encoding="utf-8", errors="replace") as f:
                text = f.read()
        except OSError:
            return "colour"
        names = {n.lower() for n in re.findall(r"""(?:fill|stroke|stop-color)\s*[:=]\s*["']?([A-Za-z]+)""", text)}
        if re.search(r"<(?:linearGradient|radialGradient|image)\b", text) or names - NAMED_PLAIN:
            return "colour"
        cols = [tuple(int(("".join(c * 2 for c in h) if len(h) == 3 else h)[i:i + 2], 16) for i in (0, 2, 4))
                for h in re.findall(r"#([0-9a-fA-F]{6}|[0-9a-fA-F]{3})\b", text)]
        cols += [tuple(int(v) for v in m) for m in re.findall(r"rgb\(\s*(\d+)\s*,\s*(\d+)\s*,\s*(\d+)\s*\)", text)]
        cols += [(255, 255, 255)] if "white" in names else []
        cols = cols or [(0, 0, 0)]
        chroma = any(max(c) - min(c) > 48 for c in cols)
    else:
        try:
            raw = subprocess.run(["ffmpeg", "-loglevel", "error", "-i", path, "-vf", "scale=24:24:flags=neighbor,format=rgba",
                                  "-frames:v", "1", "-f", "rawvideo", "-"], capture_output=True, timeout=30).stdout
        except (OSError, subprocess.SubprocessError):
            return "colour"
        cols = [tuple(raw[i:i + 3]) for i in range(0, len(raw) - 3, 4) if raw[i + 3] > 128] if len(raw) == 24 * 24 * 4 else []
        if not cols:
            return "colour"
        chroma = sum(max(c) - min(c) > 48 for c in cols) >= 0.05 * len(cols)
    if chroma:
        return "colour"
    pale = sum(0.299 * c[0] + 0.587 * c[1] + 0.114 * c[2] > 200 for c in cols)
    return "light" if pale >= 0.9 * len(cols) else "plain"


def logo_size(aspect, box):
    """(width, height) of a logo of this width/height ratio in a box `box` px tall."""
    aspect = max(aspect, 0.2)
    h = min(box, round((LOGO_AREA * box * box / aspect) ** 0.5))
    w = round(h * aspect)
    if w > box * 5:  # a very long wordmark is capped by width
        w, h = box * 5, round(box * 5 / aspect)
    return w, h


def _raster_aspect(uri):
    from urllib.parse import unquote, urlparse
    from . import focus
    path = unquote(urlparse(uri).path) if uri.startswith("file:") else ""
    try:
        with open(path, "rb") as f:
            head_ = f.read(32)
        if head_[:8] == b"\x89PNG\r\n\x1a\n":
            w, h = int.from_bytes(head_[16:20], "big"), int.from_bytes(head_[20:24], "big")
            return w / h if h else 1.0
    except OSError:
        return 1.0
    size = focus.jpeg_size(path)
    return size[0] / size[1] if size else 1.0


def credit_line(story, edited=True):
    """The photo credit as every card sets it: the archive label first (no photo the desk finds is of this event) and
    "Edited" after a CC BY licence (CC BY 4.0 3(a)(1)(B): a crop with text over it is a modification, still or moving)."""
    credit = entities.clean_credit(assets(story)["credit"])
    if credit.startswith("Photo:"):
        credit = f'{entities.archive_label(assets(story).get("kind", ""), story.get("topic", ""))} {credit}'
    return entities.edited(credit) if edited else credit


def _size(text, big, mid, small):
    n = len(text)
    return big if n < 55 else mid if n < 85 else small


REEL_SAFE_RIGHT, REEL_SAFE_BOTTOM = 180, 420  # px on 1080x1920; tests/test_safe_area.py measures every text layer against them


def card(story, brand=BRAND, motion=False, height=1350, place="bottom"):
    """The story's cover (cards.cover, post design v3): the lockup over its picture.

    motion: the lockup alone on a transparent ground, for cardvideo.py to lay over the moving picture; its parts carry
    class names so the video can bring them in one by one. height 1920 is the same cover as a 9:16 Reel, the lockup kept
    inside the band the Reels player leaves free."""
    from . import cards
    from . import feedlayouts as FL
    return cards.cover(story, "number" if FL._figure(story) else "photo", height, motion)


def card_logos(story, a, shown=""):
    """(logo uri, name) pairs the photo card carries: the story's own company, never another organisation's mark.
    Audit 2026-12-01: an Amazon photo dropped Amazon's own chip as already shown and left Microsoft's alone on Amazon's
    story, which reads as Microsoft's news; 2026-11-30-0843-2 ("Amazon announces ... to rival Microsoft") drew Microsoft's
    badge on the cover and Amazon's on slide 2. A badge is the company's or none: a rival, a backer or an organisation
    the headline also names is named in type only. No company, no badge."""
    pairs = list(zip(a.get("logos", []), a.get("logo_names", []) or [""] * len(a.get("logos", []))))
    subject = (story.get("company") or "").lower().strip()
    if not pairs or not subject:
        return []
    pairs = [x for x in pairs if (x[1] or "").lower().strip() == subject]
    if not pairs:
        return []  # the subject has no logo of its own: a bystander's alone would read as the subject
    if shown and pairs[0][1] and entities.phrase_in(pairs[0][1], shown):
        return []  # the photo shows the subject's own sign; a chip of the others would mislead
    out, seen = [], set()
    for uri, name in pairs:
        h = logo_hash(uri)  # one chip per image, whatever the companies it stands for are called
        if h not in seen:
            seen.add(h)
            out.append((uri, name))
    return out


def hook_shown(story):
    """False: a v3 cover carries the headline and nothing under it, so the detail slide always prints the report from its
    first sentence. (The white type cards of November set the dek on the card and skipped it on slide two.)"""
    return False


def dek_adds(story):
    """The dek adds to the headline: two content words the headline lacks, at most 150 characters, and a report behind it."""
    from . import copy, desk
    title = story.get("headline") or story.get("title") or ""
    dek = (story.get("dek") or "").strip()
    return (bool(dek) and len(dek) <= 150 and bool(desk.body(story))
            and len(copy._stems(dek) - copy._stems(title, short=True)) >= 2)


def detail(story, body, outlets, brand=BRAND, so_what="", label="What it means", end=True, fill=False, source="", info="",
           figure_line=""):
    """Second slide of a single-story post, on the black field: the checked report in white Franklin (who reported it is in the caption).
    A labelled note sits under the report when there is one: what BoardRead added (contribution.py: "From the filing",
    "BoardRead check", "Earlier on BoardRead"), or the checked "what it means" line.
    end: the carousel's last slide, which carries the follow and site line; otherwise the site alone. The report
    text shrinks in the browser if it would push the foot off the slide (a long report did, 2026-11-28, and the
    gate held the post). fill: the report grows until the slide is full, for a report so short that even its largest
    stepped size leaves an empty band (gate.DEAD): a two-sentence report left two fifths of the slide white (craft
    review 2026-11-30)."""
    title = story.get("headline") or story["title"]
    lines = [p for p in (body or story.get("dek", "")).split("\n") if p.strip()]
    if info or figure_line:  # one short line per sentence, four at most
        from . import copy
        lines = [x for p in lines for x in copy.sentences(p) if x.strip()][:4]
    paras = "".join(f'<p style="margin:0 0 0.45em">{t(p)}</p>' for p in lines)
    n = sum(len(x) for x in lines) if info or figure_line else len(body or "")
    # a short report set at body size left a third of the slide empty (post QA 2026-11-27): it steps up instead
    size = 68 if n < 220 else 60 if n < 300 else 52 if n < 380 else 44 if n < 520 else 38
    if fill:
        size = 120
    # slide 2 adds to the cover instead of repeating it (content audit 2026-12-01): no second headline; a small "What was
    # reported" label, the date and place, the key figure with its source, then the report in short lines
    figure = ""
    fig = (short_figure(story["figure"]) if story.get("figure") else _headline_figure(story)) if figure_line else ""
    if figure_line and fig:
        size = max(size - 10, 34)
        # with a labelled note under it the figure is set smaller: the two blocks do not shrink, and with both at full size
        # the foot ran past the desk's 72 px margin (the heaviest slide, 8 Dec 2026)
        figure = (f'<div style="margin-top:28px;padding-top:28px;border-top:1px solid {LINE};display:flex;align-items:baseline;gap:32px">'
                  f'<div class="num hd" style="font-size:{min(96 if so_what else 160, int(400 / (0.62 * max(len(fig), 1))))}px;font-weight:800;line-height:0.9;'
                  f'letter-spacing:-0.02em;flex:none">{e(fig)}</div><div><div style="font-size:30px;line-height:1.3;font-weight:500">{t(figure_line)}</div>'
                  f'</div></div>')
    new_path = bool(info or figure_line)
    # the cover sets the short cover headline: the full one stands here once, so a slide Instagram shows on its own still
    # names the story. With no cover headline the cover already set it, and a second copy only repeats it
    full = story.get("headline") or story.get("title") or ""
    headline_h2 = ""
    if not new_path or (story.get("cover") and story["cover"] != full):
        headline_h2 = (f'<h2 class="hd" style="margin:{52 if not new_path else 40}px 0 0;font-size:{56 if not new_path else 46}px;font-weight:800;'
                       f'line-height:1.1;letter-spacing:{HEAD_TRACK}">{t(title)}</h2>')
    label_div = (f'<div data-text style="margin-top:{40 if headline_h2 else 48}px;font-size:24px;font-weight:700">What was reported</div>'
                 if new_path else "")
    where = (f'<div style="margin-top:8px;font-size:24px;font-weight:500;color:{GREY}">{e(info)}</div>' if info else "")
    meaning = ""
    if so_what:
        size = max(size - 6, 34)  # the extra block needs the room
        # the note never outgrows the report it stands under: a filled slide (size 120) once set it at 110 px
        meaning = (f'<div style="margin-top:8px;padding-top:32px;padding-bottom:24px;border-top:1px solid {LINE}">'
                   f'<div style="font-size:24px;font-weight:700;color:{GREY}">{e(label)}</div>'
                   f'<div class="hd" style="margin-top:14px;font-size:{min(max(size - 4, 34), 48)}px;font-weight:800;line-height:1.24;letter-spacing:{HEAD_TRACK}">{t(so_what)}</div>'
                   + '</div>')
    # a filled slide shares the room its lines cannot take between the paragraphs (the fit stops at a whole line, which
    # left a fifth of the slide empty under a two-sentence report); the block cannot shrink below its text, so the fit
    # still sees a size that is too large
    spread = "flex:1;display:flex;flex-direction:column;justify-content:space-evenly;" if fill else ""
    inner = (f'{headline_h2}{label_div}{where}'
             f'<div data-fill data-max="{size}" data-floor="24" style="{spread}margin-top:{28 if new_path else 40}px;font-size:{size}px;font-weight:500;'
             f'line-height:1.26;letter-spacing:-0.006em">{paras}</div>{figure}{meaning}{"" if fill else "<div style=flex:1></div>"}')
    return _page(topic_label(story), day(story), inner, brand, end, _detail_logo(story))


HAIR_STRONG = "#6A6A6A"   # the rule that closes a block of type on the field (a hairline, LINE, is for table rows)


def rule(side=72, top=0):
    """The rule: one grey line across the field, between its margins, closing a block of type. `side` is kept for the
    callers that named their column's padding."""
    return f'<div data-bleed style="margin:{top}px 0 0;height:2px;background:{HAIR_STRONG};flex:none"></div>'


def _wordmark_row(brand):
    """The foot of a slide that is not the last: the site, right. The wordmark is at the top of every slide."""
    return (f'<div style="margin-top:26px;display:flex;justify-content:flex-end;align-items:baseline;font-size:24px">'
            f'<span style="color:{GREY}">{e(domain())}</span></div>')


def _end_cta(brand):
    """The foot of a carousel's last slide: what to do next, in plain words set as text. Follow for the next one, and where
    the whole article and its sources are. (It was a white button until 2 Dec 2026: a button in an image cannot be pressed.)"""
    return (f'<div style="margin-top:26px;display:flex;justify-content:space-between;align-items:baseline;gap:24px">'
            f'<div style="font-size:34px;font-weight:800;letter-spacing:-0.02em">Follow {e(brand["handle"])}</div>'
            f'<div style="text-align:right;font-size:26px;line-height:1.25"><span style="font-weight:700">Full story</span>'
            f'<br><span style="color:{GREY}">{e(domain())}</span></div></div>')


# Instagram draws its slide counter ("2/2") in the top right of a carousel slide: nothing of ours goes in a square
# this big there. The detail slide's logo sat in that corner, squeezed into a square tile (OpenAI post, 2026-11-27).
IG_COUNTER = 120


def topic_label(story):
    return story.get("topic") if story.get("topic") in TOPICS else LABEL.get(story.get("category"), "News")


def _detail_logo(story):
    """The story's own logo on the detail slide: placed on the field at the end of the head row, clear of the counter,
    at its optical size and with no box around it. Nothing when the logo is not certainly the company's."""
    uri = _own_logo(story)[0]
    if not uri or not logo_on_field(uri):
        return ""
    from . import cards
    uri, css = cards.logo_on_black(uri)
    w, h = logo_size(_aspect(uri) if uri.endswith(".svg") else _raster_aspect(uri), 44)
    return f'<img data-logo src="{uri}" style="display:block;width:{w}px;height:{h}px{css}">'


def dk_head(label, meta="", chip=""):
    """The top of a slide: the wordmark in plain white type, as on every cover, then the section and the date in grey on
    one line. Nothing sits in the top-right 120 px square (Instagram's slide counter)."""
    return (f'<div style="display:flex;align-items:center;gap:22px;min-height:68px">'
            f'<span class="mark" data-text style="font-size:52px">{e(BRAND["name"])}</span>'
            f'<span data-text class="kick" style="font-size:26px;letter-spacing:-0.005em;color:{TEXT}">{e(label)}</span>'
            + (f'<span data-text class="num" style="font-size:26px;font-weight:500;color:{GREY}">{e(meta)}</span>' if meta else "")
            + (f'<span style="margin-left:auto;margin-right:{IG_COUNTER - 72 + 8}px;display:flex">{chip}</span>' if chip else "")
            + '</div>')


def _page(label, meta, inner, brand=BRAND, end=False, chip=""):
    """A 1080x1350 slide on the black field: the head row, the content column (which may grow a headline to fill, feedlayouts.FIT)
    and the foot: the site, or on the last slide the follow and site line."""
    from . import feedlayouts as FL
    foot = _end_cta(brand) if end else _wordmark_row(brand)
    return head().replace("<body>", f'<body style="background:{FIELD}">') + f"""
<div data-col style="width:1080px;height:1350px;padding:64px 72px 72px;background:{FIELD};color:{TEXT};font-family:{SANS};display:flex;flex-direction:column;overflow:hidden">
{dk_head(label, meta, chip)}
{inner}
{foot}
</div>{FL.FIT}</body></html>"""


def _slide(story, kicker, inner, brand=BRAND, end=False):
    """A slide of the extended carousel: its label, the story's date, the content."""
    return _page(kicker, day(story), inner, brand, end)


def _fill(text, size_max, lines=4):
    """A Newsreader headline grown in the browser to the largest size that fits its column in at most `lines` lines."""
    return (f'<h1 data-text data-fill data-max="{size_max}" data-lines="{lines}" class="hd" style="margin:0;font-weight:800;'
            f'font-size:{size_max}px;line-height:1.06;letter-spacing:{HEAD_TRACK}">{t(text)}</h1>')


def number_line(story):
    """The sentence that states the post's figure, as written ("€550M" is "€550 million" in the dek), from a sentence
    the cover does not already show: the cover always carries the headline, and the dek when it sets it (hook_shown).
    The dek first, then the report's sentences in order; the detail slide then leaves that sentence out
    (desk.detail_text). "" when no such sentence states the figure: then there is no number slide (the headline
    twice in one carousel read badly, 2026-11-28-0736-1)."""
    from . import copy, desk
    fig = short_figure(story["figure"]) if story.get("figure") else _headline_figure(story)
    raw = story.get("figure") or fig
    # a bare year or a score set huge says nothing on its own ("2029" for a contract, "2-1" for a match)
    if not fig or re.fullmatch(r"(?:19|20)\d\d|\d+\s?[-–]\s?\d+", raw.strip()):
        return ""
    report_ = desk.body(story) if story.get("linkedin_post") else (story.get("body") or "")
    dek = "" if hook_shown(story) else (story.get("dek") or "").strip()
    for x in [dek] + copy.sentences(report_):
        if x and (desk._in_text(raw, x) or desk._in_text(fig, x) or key_figure(x) == fig) and copy.figure_ok(raw, x):
            return x
    return ""


def number_slide(story, brand=BRAND):
    """The number and its context: the figure set as wide as the slide takes it, the headline or dek sentence that
    states it grown to fill the space below (no empty band, gate.py), and who reported it. None when the post has no
    figure its own text states (a figure the reader cannot find is not set large)."""
    from . import desk
    line = number_line(story)
    if not line:
        return None
    fig = short_figure(story["figure"]) if story.get("figure") else _headline_figure(story)
    size = min(380, int(936 / (0.6 * max(len(fig), 1))))  # Newsreader 600 figures run about 0.55 em a glyph
    inner = (f'<div class="num hd" data-figure style="margin-top:56px;font-size:{size}px;font-weight:800;line-height:0.9;letter-spacing:-0.03em;white-space:nowrap">{e(fig)}</div>'
             f'<div style="flex:1;min-height:36px"></div>'
             f'{rule()}<div style="padding-top:34px">{_fill(line, 112, lines=4)}</div>'
             f'<div style="flex:1;min-height:36px"></div>')
    return _slide(story, "The number", inner, brand)


# Instagram stories, 1080x1920, in post design v3: paper, ink type, Newsreader for every heading; a photo runs edge to edge
# across the top with a hard lower edge, in its own colours. Instagram draws its profile row and progress bar over the top
# ~250 px and the reply bar over the bottom ~250 px, so everything a reader must see sits between them. The tab with the
# wordmark opens every frame, as on the covers, with the format's name beside it and the date at the right.
# The Graph API publishes no sticker on a story (link, poll, quiz: "not supported", IG User Media reference,
# updated 2026-09-28), so every call to action is set in the image: a quiz points to the next story, the rest to
# the article behind the link in the profile.
STORY_BG = FIELD
INK, DIM, MUTE, RULE = TEXT, "#D6D6D6", GREY, LINE
SAFE_TOP, SAFE_BOTTOM, SIDE = 250, 250, 72
PHOTO_TOP = SAFE_TOP + 64 + 18   # where a frame's photo begins: under the wordmark row
CTA_ARTICLE, CTA_ARTICLES, CTA_ANSWER = "Full article: link in bio", "Full articles: link in bio", "Answer in the next story"


def _story_pos(uri, w, h, portrait=True):
    """CSS object-position that keeps the photo's focal point (the face of a portrait) in a w x h frame."""
    try:
        pos = _pos(uri, w, h, None if portrait else {"scene": True})
        # these frames are wide and short: centring a head that fills the photo cut the chin, so a portrait keeps its height
        return f"{pos.split()[0]} 28%" if portrait else pos
    except Exception:  # noqa: BLE001  an unreadable file: a portrait is held at its upper third, a scene at its centre
        return "50% 28%" if portrait else "50% 45%"


def _kicker(kicker, label, on_photo=False, dk=False):
    """The top row of a frame: the wordmark in plain white type, the format's name beside it, the date at the right."""
    big = "font-size:34px;line-height:64px;"
    date = (f'<span class="num" style="{big}color:{TEXT};font-weight:600">{e(label)}</span>' if label else "")
    return (f'<div data-text style="position:absolute;left:{SIDE}px;right:{SIDE}px;top:{SAFE_TOP}px;display:flex;justify-content:space-between;'
            f'align-items:center"><span style="display:flex;align-items:baseline;gap:22px"><span class="mark tall">{e(BRAND["name"])}</span>'
            f'<span style="{big}color:{GREY};letter-spacing:-0.01em;font-weight:700">{e(kicker)}</span></span>{date}</div>')


def _foot_row(cta, dk=False):
    """The bottom of every story: the line, and under it what to do next, in plain words."""
    return (f'<div style="margin-top:48px">{rule(SIDE)}<div style="padding-top:26px;font-size:36px;font-weight:700;'
            f'letter-spacing:-0.01em">{e(cta)}</div></div>')


def _frame(body, kicker, label, cta, photo="", portrait=False, depth=1060, align="flex-end", fit=False, dk=False):
    """The 9:16 canvas. A photo runs edge to edge from the top of the frame, `depth` px deep, with a hard lower edge, so the
    type below never sits on it; it is cropped on its focal point. body is the bottom-anchored column; it grows upward
    from the foot row."""
    bg = ""
    if photo:
        # the photo starts under the wordmark row: laid over the photo, the row's labels sat on the subject's eyes and temple
        # (round 2 of the design panel, 2 Dec 2026). The band above it is the field, which Instagram's own row covers.
        pos = _story_pos(photo, 1080, depth - PHOTO_TOP, portrait)
        bg = (f'<img data-bleed data-photo data-kind="{"person" if portrait else "scene"}" src="{photo}" style="position:absolute;left:0;top:{PHOTO_TOP}px;'
              f'width:1080px;height:{depth - PHOTO_TOP}px;object-fit:cover;object-position:{pos}">')
    top = (depth + 44 if photo else SAFE_TOP + 108)
    if not fit:
        # a column set at fixed sizes grows upward from the foot row; with a long name and three long headlines it ran
        # past the top into Instagram's band (a company file without a logo, the week in numbers). It is scaled down
        # as one block until it fits, so every size keeps its ratio to the others.
        body = (f'<div data-shrink style="flex:1;min-height:0;display:flex;flex-direction:column;justify-content:{align}">'
                f'{body}{CENTRE_PAD if align == "center" else ""}</div>')
    return head() + f"""
<div style="position:relative;width:1080px;height:1920px;background:{STORY_BG};color:{INK};font-family:{SANS};overflow:hidden">
{bg}{_kicker(kicker, label, False, dk)}
<div {"data-col " if fit else ""}style="position:absolute;left:{SIDE}px;right:{SIDE}px;top:{top}px;bottom:{SAFE_BOTTOM}px;display:flex;flex-direction:column;justify-content:{"flex-start" if fit else align}">
{body}{CENTRE_PAD if align == "center" and fit else ""}{_foot_row(cta, dk)}</div></div>{_fit_script() if fit else SHRINK}</body></html>"""


CENTRE_PAD = "<div style='flex:1'></div>"
# A photo credit inside the block is set back up as the block shrinks, so it never lands under the 22 px the licence line
# needs on a phone (a list frame with a long word shrank its 28 px credit to 18; found 2 Dec 2026).
SHRINK = """<script>(document.fonts?document.fonts.ready:Promise.resolve()).then(()=>{document.querySelectorAll('[data-shrink]').forEach(b=>{
const kids=[...b.children].filter(k=>k.getBoundingClientRect().height>0);if(!kids.length)return;
const need=()=>kids[kids.length-1].getBoundingClientRect().bottom-kids[0].getBoundingClientRect().top;
const cr=[...b.querySelectorAll('[data-credit]')].map(c=>[c,parseFloat(getComputedStyle(c).fontSize)]);
let z=1;while(z>0.5&&need()>b.getBoundingClientRect().height+1){z-=0.02;b.style.zoom=z;
cr.forEach(([c,px])=>{c.style.fontSize=Math.max(px,22.5/z)+'px'})}})})</script>"""


def _fit_script():
    from . import feedlayouts as FL
    return FL.FIT


def _h(text_html, size, color=INK, top=0, weight=600, lh=1.04, track=-0.014):
    """A heading of a story frame, in Newsreader. The sizes the frames pass were set for a heavy sans; the serif runs
    narrower, so the same numbers fit with room."""
    return (f'<div class="hd" style="margin-top:{top}px;font-size:{size}px;font-weight:{weight};line-height:{max(lh, 1.0)};letter-spacing:{track}em;'
            f'color:{color};text-wrap:balance">{text_html}</div>')


def _scale(text, steps):
    """The largest size whose length bound the text fits: steps is ((max_chars, px), ...), the last px is the floor."""
    for n, px in steps:
        if len(text) <= n:
            return px
    return steps[-1][1]


def _credit(text, size=28):
    """A photo credit is part of the licence, so it is always set, in the same place in the bottom block."""
    # a story frame crops the photo too (audit 2026-12-01: whois, last12 and number frames left "Edited" out)
    text = entities.edited(entities.clean_credit(text))
    return f'<div data-credit style="margin-top:28px;font-size:{size}px;line-height:1.3;color:{MUTE}">{e(text)}</div>' if text else ""


def _story_head(text, size=150, top=0):
    """The big line a typographic story opens with. Markup is passed, so a <br> can place the break"""
    return _h(text, size, top=top, lh=1.0, track=-0.02)


def _story_foot(text):
    return _foot_row(text)


def story_frame(card_uri, kicker="New post"):
    """The post's card on the story canvas: there is something new on the feed."""
    body = (f'<div style="flex:1;display:flex;align-items:center;justify-content:center">'
            f'<img src="{card_uri}" style="width:880px;height:1100px;object-fit:cover"></div>')
    return _frame(body, kicker, "", "Comment SOURCE for the links")


# Headlines and names on a story frame go through t() as on the cards: the frames set "Senegal's" with a straight
# apostrophe at 100 px (edge-case renders 2026-12-01).
# Story grids use minmax(0,1fr), not 1fr: a 1fr column grows to its longest word, and "Bundesverfassungsgericht" pushed
# the list off the right edge of the frame instead of breaking.
def _rows(items, size, gap, num_size=None, fit=False):
    """Numbered rows: big numeral, headline beside it. No rules: the numerals and the space carry the rhythm.
    fit: sized in em inside one block the browser grows until the frame is full (feedlayouts.FIT), so a list of
    short headlines and a list of long ones both fill the frame without running into Instagram's top band."""
    num_size = num_size or size
    if fit:
        k = lambda px: f"{px / size:.3f}em"  # noqa: E731
        rows = "".join(f'<div style="display:grid;grid-template-columns:{k(int(num_size * 1.25))} minmax(0,1fr);gap:{k(12)};margin-top:{k(gap) if i > 1 else 0};align-items:baseline">'
                       f'<span style="font-size:{k(num_size)};font-weight:800;color:{MUTE};letter-spacing:-0.03em">{i}</span>'
                       f'<span class="hd" style="font-size:1em;font-weight:800;line-height:1.1;letter-spacing:{HEAD_TRACK};text-wrap:pretty">{t(h)}</span></div>'
                       for i, h in items)
        return f'<div data-fill data-max="{int(size * 1.6)}" style="font-size:{size}px">{rows}</div>'
    return "".join(f'<div style="display:grid;grid-template-columns:{int(num_size * 1.25)}px minmax(0,1fr);gap:12px;margin-top:{gap if i > 1 else 0}px;align-items:baseline">'
                   f'<span style="font-size:{num_size}px;font-weight:800;color:{MUTE};letter-spacing:-0.03em">{i}</span>'
                   f'<span class="hd" style="font-size:{size}px;font-weight:800;line-height:1.1;letter-spacing:{HEAD_TRACK};text-wrap:pretty">{t(h)}</span></div>'
                   for i, h in items)


def story_list(title, headlines, label, foot=CTA_ARTICLES, lead_photo="", lead_credit="", kicker="Briefing"):
    """A numbered list: the last 12 hours, the day's top five, a topic board, the most shared and saved.
    With a photo for the first headline the list becomes a front page: the lead on the photo, the rest under it.
    Without one, the title is set large and the rows fill the frame from the bottom up."""
    n = len(headlines)
    if lead_photo and n >= 3:
        lead, rest = headlines[0], list(enumerate(headlines[1:], 2))
        size = 38 if n >= 5 else 42
        body = (_h(title, 64, color=DIM, lh=1.02)
                + f'<div style="margin-top:28px;display:grid;grid-template-columns:78px minmax(0,1fr);gap:12px;align-items:baseline">'
                f'<span style="font-size:70px;font-weight:800;letter-spacing:-0.03em">1</span>'
                + _h(t(lead), _scale(lead, ((50, 76), (75, 68), (999, 60)))) + '</div>'
                + _credit(lead_credit)
                + f'<div style="margin-top:52px">{_rows(rest, size, 30, 46)}</div>')
        return _frame(body, kicker, label, foot, lead_photo, depth=900)
    size, gap = ((70, 56) if n <= 3 else (58, 44) if n == 4 else (48, 34))
    body = (f'{_story_head(title, 150 if n <= 3 else 130 if n == 4 else 112)}'
            f'<div style="flex:1;min-height:60px"></div>{_rows(list(enumerate(headlines, 1)), size, gap, 72, fit=True)}')
    return _frame(body, kicker, label, foot, fit=True)


def story_number(figure, headline, label, unit="", qualifier="", photo="", credit=""):
    """One figure from a published post and the headline it belongs to. A quantity carries its unit; a qualifier the
    headline puts before it ("Up to") stays, so the figure is never stated more firmly than it was."""
    size = 440 if len(figure) <= 3 else 360 if len(figure) <= 4 else 290 if len(figure) <= 6 else 220
    pre = _h(e(qualifier), 72, color=DIM, lh=1) if qualifier else ""
    unit_html = _h(e(unit), 110, top=8, lh=1) if unit else ""
    # without a photo the frame is all type: the figure and the headline grow into the space the photo held
    head = _scale(headline, ((50, 64), (75, 58), (999, 52))) if photo else _scale(headline, ((50, 112), (75, 100), (999, 88)))
    # Franklin 800 figures run near 0.75 em: at 0.62 "$300M" ran off the frame and the gate held it (2026-11-28); the
    # photo frame had no cap at all, and "$1,234,567,890" ran off it at 220 px (there it is capped by the longest run
    # without a space, since "2.5 billion won" wraps)
    if photo:
        # lower-case letters run narrower than figures, about 0.6 em ("billion" fits at 220 px)
        run = max((sum(0.6 if c.islower() else 0.75 for c in w) for w in figure.split()), default=0.75)
        size = min(size, int(936 / run))
    if not photo:
        size = min(int(size * 1.3), int(936 / (0.75 * max(len(figure), 1))))
        if size < 300:  # a long figure set smaller leaves room: the headline takes it
            head = _scale(headline, ((50, 132), (75, 118), (999, 104)))
    body = (pre + _h(e(figure), size, top=8 if qualifier else 0, lh=0.84, track=-0.055) + unit_html
            # 8 px kept free at the right: a word broken at the column's edge left the dots of its last "ü" 5 px past
            # the margin line (gate.edge_ink on a German compound, 2 Dec 2026)
            + f'<div style="padding-right:8px">{_h(t(headline), head, top=56 if photo else 72, lh=1.06)}</div>' + _credit(credit))
    return _frame(body if photo else f'<div style="flex:1"></div>{body}', "The number", label, CTA_ARTICLE, photo, depth=900,
                  align="flex-end" if photo else "center")


def _logo_chip(uri, h=110, pad=None):
    """A story's logo: placed on the field at its optical size, `h` px tall at most, with no box around it."""
    if not uri or not logo_on_field(uri):
        return ""
    w, lh = logo_size(_aspect(uri) if uri.endswith(".svg") else _raster_aspect(uri), h)
    return f'<img data-logo src="{uri}" style="display:block;flex:none;width:{w}px;height:{lh}px">'


def story_company(logo_uri, name, rows, label, photo="", credit=""):
    """Company file: the company's last headlines, newest first, each with its date, under its logo (on its own
    photo when it has one). rows are (date, headline)."""
    items = "".join(f'<div style="margin-top:{44 if i else 0}px">'
                    f'<div class="num" style="font-size:34px;font-weight:700;color:{MUTE}">{e(d)}</div>'
                    f'<div class="hd" style="margin-top:10px;font-size:{_scale(h, ((55, 56), (80, 50), (999, 46)))}px;font-weight:800;line-height:1.1;letter-spacing:{HEAD_TRACK}">{t(h)}</div></div>'
                    for i, (d, h) in enumerate(rows))
    top = _logo_chip(logo_uri) or _h(t(name), 120, lh=1.0)
    body = (f'{"" if photo else _story_head("Company<br>file")}<div style="flex:1;min-height:40px"></div>{top}'
            f'<div style="margin-top:64px">{items}</div>{_credit(credit)}')
    return _frame(body, "Company file", label, CTA_ARTICLES, photo, depth=860)


def story_person(photo_uri, name, headline, credit, label):
    """In the news: the person of the day in a licensed portrait, full frame, with the headline that put them there."""
    body = (_h(t(name), _scale(name, ((14, 150), (20, 124), (999, 104))), lh=1.0, track=-0.02)
            + _h(t(headline), _scale(headline, ((55, 60), (80, 54), (999, 48))), color=DIM, top=32, weight=500, lh=1.14, track=-0.008)
            + _credit(credit))
    return _frame(body, "In the news", label, CTA_ARTICLE, photo_uri, portrait=True, depth=1180)


def _options(options, size=56, cols=1):
    """Lettered options. data-opt marks each one so the answer story and the tests can read them back."""
    tiles = "".join(f'<div data-opt="{"ABCD"[i]}" style="display:flex;gap:28px;align-items:baseline;padding:30px 36px;border:2px solid {INK}">'
                    f'<span style="font-size:{size - 8}px;font-weight:800;color:{MUTE}">{"ABCD"[i]}</span>'
                    f'<span data-t class="hd" style="font-size:{size}px;font-weight:800;letter-spacing:{HEAD_TRACK};line-height:1.06">{e(o)}</span></div>'
                    for i, o in enumerate(options))
    return f'<div style="display:grid;grid-template-columns:repeat({cols},minmax(0,1fr));gap:20px">{tiles}</div>'


BLANK = f'<span style="display:inline-block;min-width:220px;border-bottom:12px solid {INK}">&nbsp;</span>'


def _marked(headline, mark):
    """The headline as markup with the filled-in value picked out: the one place the answer sits in the sentence."""
    m = re.search(rf"(?<![\w.,$€£]){re.escape(mark)}(?!\w)", headline, re.I) if mark else None
    if not m:
        return e(headline)
    return (f'{e(headline[:m.start()])}<span style="background:{INK};color:{STORY_BG};padding:0 10px;'
            f'box-decoration-break:clone;-webkit-box-decoration-break:clone">{e(m.group(0))}</span>{e(headline[m.end():])}')


# Quiz pairs. The answer is the very next story, so swiping from the question must look like one option lighting up
# in place: both frames come from _qa with the same slots. Every block sits at a fixed position, the options have a
# fixed height and one font size for the pair, so neither a longer title nor the filled-in headline can move them.
QA_TITLE_TOP, QA_TITLE_H = 346, 280          # the highest a title may start (under the wordmark row); two lines at 136 px
QA_PROMPT_GAP, QA_OPT_GAP, QA_FOOT_TOP = 40, 18, 1558
QA_CELL_H = {"bigger": 350, "photo": 104, "text": 116}


def _fit_px(texts, width, base, floor=34, em=0.6):
    """One font size for every text in the set: the largest that sets the longest on one line in `width` px."""
    n = max((len(t) for t in texts), default=1) or 1
    return max(floor, min(base, int(width / (em * n))))


def _qa_slots(options, kind, photo):
    cols = 1 if kind == "bigger" or max((len(o) for o in options), default=0) > (13 if photo else 10) else 2
    cell_h = QA_CELL_H["bigger" if kind == "bigger" else "photo" if photo else "text"]
    rows = -(-len(options) // cols)
    opt_h = rows * cell_h + (rows - 1) * QA_OPT_GAP
    opt_top = QA_FOOT_TOP - 56 - opt_h
    return cols, cell_h, opt_top


def _qa(options, label, *, title, prompt="", prompt_size=60, kind="text", photo="", credit="", chip="",
        right=None, figs=(), subs=(), kinds=(), cta=CTA_ANSWER, text_px=None):
    """One frame of a quiz pair. right=None is the question; an index is the answer with that option lit (ink, as the
    other rows go grey)."""
    cols, cell_h, opt_top = _qa_slots(options, kind, photo)
    cell_w = (936 - (cols - 1) * 20) // cols
    px = text_px or _fit_px(options, cell_w - 64 - 90, 92 if kind == "bigger" else 58 if cols == 1 else 56)
    cells = ""
    for i, o in enumerate(options):
        on = right == i
        look = (f"background:{INK};color:{STORY_BG}" if on else f"color:{MUTE if right is not None else INK}")
        x, y = (i % cols) * (cell_w + 20), (i // cols) * (cell_h + QA_OPT_GAP)
        fig = (f'<span class="num hd" style="position:absolute;right:32px;top:30px;font-size:72px;font-weight:800;letter-spacing:-0.02em">{e(figs[i])}</span>'
               if right is not None and i < len(figs) and figs[i] else "")
        sub_c = SOFT_ON_INK if on else MUTE
        # the headline under a figure only when it fits its one line: cut short with an ellipsis it was clipped text,
        # which the visual gate holds (gate.py)
        sub = (f'<div style="position:absolute;left:32px;right:32px;bottom:26px;font-size:34px;font-weight:600;line-height:1.2;color:{sub_c};'
               f'white-space:nowrap">{e(subs[i])}</div>' if right is not None and i < len(subs) and subs[i]
               and len(subs[i]) * 34 * 0.5 <= cell_w - 64 else "")
        kind_l = (f'<div style="margin-top:12px;font-size:44px;font-weight:600;color:{sub_c if on else DIM}">{e(kinds[i])}</div>'
                  if i < len(kinds) and kinds[i] else "")
        if kind == "bigger":
            inner = (f'<div style="font-size:64px;font-weight:800;line-height:1;color:{STORY_BG if on else MUTE}">{"AB"[i]}</div>'
                     f'<div style="margin-top:22px;white-space:nowrap"><span data-t class="hd" style="font-size:{px}px;font-weight:800;line-height:1;letter-spacing:-0.02em">{e(o)}</span></div>'
                     f'{kind_l}{fig}{sub}')
            pad = "28px 32px"
        else:
            inner = (f'<span style="font-size:{max(px - 6, 34)}px;font-weight:800;width:62px;flex:none;color:{STORY_BG if on else MUTE}">{"ABCD"[i]}</span>'
                     f'<span data-t class="hd" style="font-size:{px}px;font-weight:800;letter-spacing:{HEAD_TRACK};white-space:nowrap">{e(o)}</span>')
            pad = "0 32px"
        flex = "" if kind == "bigger" else "display:flex;align-items:center;gap:20px;"
        cells += (f'<div data-opt="{"ABCD"[i]}"{" data-on" if on else ""} data-box style="position:absolute;left:{x}px;top:{y}px;width:{cell_w}px;'
                  f'height:{cell_h}px;{flex}padding:{pad};border:2px solid {INK if right is None or on else RULE};{look}">{inner}</div>')
    # beside a portrait the title takes one line and the prompt slot holds two lines and the credit; the portrait ends
    # above the title with a hard edge, so no word of the quiz sits on it
    title_h = 116 if photo else QA_TITLE_H
    # the prompt's slot is the room between the title and the options (two lines and the credit beside a portrait)
    slot = 236 if photo else max(round(prompt_size * 1.16), opt_top - 44 - QA_PROMPT_GAP - title_h - QA_TITLE_TOP)
    title_top = opt_top - 44 - slot - QA_PROMPT_GAP - title_h
    bg = ""
    if photo:
        depth = title_top - 40
        pos = _story_pos(photo, 1080, depth - PHOTO_TOP, True)
        bg = (f'<img data-bleed data-photo data-kind="person" src="{photo}" style="position:absolute;left:0;top:{PHOTO_TOP}px;width:1080px;height:{depth - PHOTO_TOP}px;'
              f'object-fit:cover;object-position:{pos}">')
    title_html = (f'<div data-slot="title" style="position:absolute;left:{SIDE}px;right:{SIDE}px;top:{title_top}px;height:{title_h}px;'
                  f'display:flex;align-items:flex-end;justify-content:space-between;gap:24px">'
                  f'<div class="hd" style="font-size:{108 if photo else 136}px;font-weight:800;line-height:1;letter-spacing:-0.02em">{title}</div>{chip}</div>')
    p_top = title_top + title_h + QA_PROMPT_GAP
    prompt_html = (f'<div data-slot="prompt" style="position:absolute;left:{SIDE}px;right:{SIDE}px;top:{p_top}px;height:{opt_top - 44 - p_top}px;'
                   f'display:flex;flex-direction:column;justify-content:flex-end;overflow:hidden">'
                   f'<div class="hd" style="font-size:{prompt_size}px;font-weight:800;line-height:1.16;letter-spacing:{HEAD_TRACK};color:{INK if right is None else DIM};'
                   f'text-wrap:balance">{prompt}</div>{_credit(credit)}</div>')
    return head() + f"""
<div style="position:relative;width:1080px;height:1920px;background:{STORY_BG};color:{INK};font-family:{SANS};overflow:hidden">
{bg}{_kicker("Quiz", label)}{title_html}{prompt_html}
<div data-slot="options" style="position:absolute;left:{SIDE}px;top:{opt_top}px;width:936px">{cells}</div>
<div data-slot="foot" style="position:absolute;left:{SIDE}px;right:{SIDE}px;top:{QA_FOOT_TOP}px">{_foot_row(cta).replace('margin-top:48px', 'margin-top:0')}</div>
</div></body></html>"""


def quiz_pair(title, options, right, label, *, hint="", headline="", mark="", kind="text", photo="", q_credit="", a_credit="",
              logo_uri="", figs=(), subs=(), kinds=()):
    """(question, answer) for one quiz, from one set of slots. hint is the question's headline with ___ for the gap;
    headline and mark are the answer's full headline and the value picked out in it."""
    cols, cell_h, opt_top = _qa_slots(options, kind, photo)
    # the prompt is set as large as the room between the title and the options holds (the longer of the question's and
    # the answer's sentence, so both frames match): at a fixed 56 to 72 px a short quiz left a fifth of the frame empty
    from . import feedlayouts as FL
    room = opt_top - 44 - QA_PROMPT_GAP - QA_TITLE_H - QA_TITLE_TOP
    size = (44 if photo else FL.fill_size(max(hint, headline, key=len), 936, room, lh=1.16, top=104, floor=52)) if (hint or headline) else 60
    px = _fit_px(options, (936 - (cols - 1) * 20) // cols - 64 - 90, 92 if kind == "bigger" else 58 if cols == 1 else 56)
    common = dict(prompt_size=size, kind=kind, photo=photo, figs=figs, subs=subs, kinds=kinds, text_px=px)
    q = _qa(options, label, title=title, prompt=e(hint).replace("___", BLANK), credit=q_credit, **common)
    chip = _logo_chip(logo_uri, 64, "18px 28px") if logo_uri else ""
    title_a = f'<span style="white-space:nowrap">Answer {"ABCD"[right]}</span>'
    if kind == "bigger" and len(figs) == 2 and len(options) == 2:
        # made to be shared: the result as a sentence in the title slot, the options lit in place as on every answer
        title_a = f'<span data-result style="font-size:0.62em;line-height:1.06;letter-spacing:-0.01em;display:block">{bigger_result(options, right, figs, kinds)}</span>'
    a = _qa(options, label, title=title_a, prompt=_marked(headline, mark),
            credit=a_credit, chip=chip, right=right, cta=CTA_ARTICLE, **common)
    return q, a


def _money(fig):
    """(currency, value) of "$6B" or "€5.3 billion", or None."""
    m = re.match(r"^\s*([$€£])\s?(\d[\d,]*(?:\.\d+)?)\s?(B|M|K|T|bn|billion|million|thousand|trillion)?\s*$", fig or "", re.I)
    if not m:
        return None
    mult = {"b": 1e9, "bn": 1e9, "billion": 1e9, "m": 1e6, "million": 1e6, "k": 1e3, "thousand": 1e3, "t": 1e12,
            "trillion": 1e12}.get((m.group(3) or "").lower(), 1)
    return m.group(1), float(m.group(2).replace(",", "")) * mult


def times(a, b):
    """How many times the bigger figure is the smaller, said plainly ("20 times"), or "" when the two are not money
    in the same currency or the gap is under 1.5 times (then "bigger" says enough)."""
    x, y = _money(a), _money(b)
    if not x or not y or x[0] != y[0] or not y[1]:
        return ""
    r = x[1] / y[1]
    if r < 1.5:
        return ""
    return f"{r:.1f}".rstrip("0").rstrip(".") + " times" if r < 10 else f"{round(r):,} times"


def bigger_result(options, right, figs, kinds):
    """The answer to Which is bigger? as a sentence a screenshot carries on its own: "Verizon’s deal value is 20 times
    bigger." (Kerem, 2026-11-27: the answer should be easy to screenshot and pass on.)"""
    win = right
    gap = times(figs[win], figs[1 - win])
    kind = (kinds[win] if kinds else "") or "figure"
    return f"{e(options[win])}&rsquo;s {e(kind)} is {gap + ' ' if gap else ''}bigger."


def story_quiz(hint, label, options=(), title="Guess the<br>company"):
    """The question side of a quiz pair (Guess the company, Fill the number)."""
    return quiz_pair(title, list(options), 0, label, hint=hint)[0]


def story_whois(photo_uri, label, options, credit=""):
    """The question side of Who is this?: the portrait, no name, four names."""
    return quiz_pair("Who is this?", list(options), 0, label, kind="photo", photo=photo_uri, q_credit=credit)[0]


def story_bigger(kind, a, b, label):
    """The question side of Which is bigger?: two companies and the kind of figure compared. No figure."""
    return quiz_pair("Which is<br>bigger?", [a[0], b[0]], 0, label, kind="bigger", kinds=[kind, kind])[0]


def story_answer(letter, options, label, headline="", mark="", logo_uri="", photo_uri="", credit=""):
    """The answer side alone, for callers that have no question; the desk builds both sides with quiz_pair."""
    texts = [o if isinstance(o, str) else o[0] for o in options]
    figs = [("" if isinstance(o, str) else (tuple(o) + ("", ""))[1]) for o in options]
    subs = [("" if isinstance(o, str) else (tuple(o) + ("", ""))[2]) for o in options]
    kind = "bigger" if any(figs) else "photo" if photo_uri else "text"
    return quiz_pair("", texts, "ABCD".index(letter), label, headline=headline, mark=mark, kind=kind, photo=photo_uri,
                     a_credit=credit, logo_uri=logo_uri, figs=figs, subs=subs)[1]


def story_numbers(rows, label):
    """The week in numbers: up to five figures from the week's posts, each with its headline. A row is
    (figure, headline, unit, qualifier); the type steps down with the row count."""
    n = len(rows)
    # three figures fill the frame at this size; the headlines under them are read, not skimmed (round 2, 2026-11-27)
    fig, txt, gap = (150, 46, 60) if n <= 3 else (120, 40, 44) if n == 4 else (104, 36, 34)
    items = ""
    for i, (f, h, *extra) in enumerate(rows):
        u, q = (list(extra) + ["", ""])[:2]
        items += (f'<div style="margin-top:{gap if i else 0}px"><div class="num hd" style="font-size:{fig}px;font-weight:800;letter-spacing:-0.02em;line-height:1">'
                  + (f'<span style="font-size:{fig * 4 // 10}px;letter-spacing:-0.02em;color:{DIM}">{e(q)} </span>' if q else "")
                  + e(f) + (f'<span style="font-size:{fig // 2}px;letter-spacing:-0.03em"> {e(u)}</span>' if u else "") + '</div>'
                  f'<div style="margin-top:8px;font-size:{txt}px;font-weight:600;line-height:1.2;color:{DIM}">{t(h)}</div></div>')
    body = f'{_story_head("The week<br>in numbers", 120)}<div style="flex:1;min-height:40px"></div>{items}'
    return _frame(body, "Week in numbers", label, CTA_ARTICLES)


def story_today(logo_uris, label):
    """In the news today: the logos of the companies in today's headlines."""
    # full rows only: a lone tile on the last row reads as a mistake (2x2, 2x3 or 3x3)
    logo_uris = logo_uris[:9] if len(logo_uris) >= 9 else logo_uris[:6] if len(logo_uris) >= 6 else logo_uris[:4]
    n = len(logo_uris)
    cols = 2 if n <= 4 else 3
    side = (936 - 24 * (cols - 1)) // cols
    tiles = "".join(f'<div style="width:{side}px;height:{side}px;background:#fff;border:2px solid {RULE};'
                    f'display:flex;align-items:center;justify-content:center"><img src="{u}" style="max-width:72%;max-height:56%;object-fit:contain"></div>'
                    for u in logo_uris)
    body = (f'{_story_head("In the news<br>today", 140)}<div style="flex:1;min-height:40px"></div>'
            f'<div style="display:flex;flex-wrap:wrap;gap:24px;width:936px">{tiles}</div>')
    return _frame(body, "Today", label, CTA_ARTICLES)


# Market moves are the one place green and red appear (brand rule): the site's light-theme --up/--down/--soft
# (assets-site/site.css), each above 4.5:1 on paper. The arrow or the word carries the direction too.
UP, DOWN, FLAT = "#ffd84a", "#ffd84a", GREY   # a market move, on the black field (the same two the story frames use)
PAPER_UP, PAPER_DOWN, PAPER_FLAT = UP, DOWN, FLAT


def _move_color(move, paper=True):
    m = (move or "").lstrip()
    return UP if m.startswith(("▲", "Up")) else DOWN if m.startswith(("▼", "Down")) else FLAT


def story_markets(title, rows, label, source, more=False):
    """Markets close: official prints only, one row each. A row is (name, value, move, date); the move is against the
    previous print, set with an arrow; the date is shown only when the print is not today's."""
    # the rows fill the frame: at 50 px with 24 px between, a fifth of the frame stood empty under the title (gate.py)
    gap = 56 if len(rows) <= 5 else 34
    items = "".join(f'<div style="display:grid;grid-template-columns:minmax(0,1fr) auto;column-gap:32px;align-items:center;'
                    f'padding-top:{gap // 2}px;margin-top:{gap // 2 if i else 0}px;border-top:{"2px solid " + INK if not i else "1px solid " + RULE}">'
                    f'<div><div style="font-size:54px;font-weight:700;letter-spacing:-0.02em;line-height:1.05">{e(n)}</div>'
                    + (f'<div class="num" style="margin-top:4px;font-size:32px;font-weight:500;color:{MUTE}">{e(d)}</div>' if d else "")
                    + f'</div><div style="text-align:right;white-space:nowrap"><div class="num" style="font-size:70px;font-weight:800;letter-spacing:-0.03em;line-height:1">{e(v)}</div>'
                    f'<div class="num" data-move style="margin-top:6px;font-size:36px;font-weight:700;color:{_move_color(c)}">{e(c)}</div></div></div>'
                    for i, (n, v, c, d) in enumerate(rows))
    body = (f'{_story_head(e(title), 112)}<div style="flex:1;min-height:40px"></div>{items}'
            f'<div data-credit style="margin-top:36px;font-size:28px;line-height:1.3;color:{MUTE}">{e(source)}</div>')
    return _frame(body, "Markets close", label, "Rates and energy next" if more else "More numbers: link in bio")


def _chart_svg(pts, w=936, h=560, ink=INK, rule=MUTE, halo=FIELD):
    """A bare line chart: the series as one ink line, a dashed line at its first value, the last value marked. halo is the
    ground colour, drawn as a ring round the last point so the dot stands off the line."""
    vals = [v for _, v in pts]
    lo, hi = min(vals), max(vals)
    pad = (hi - lo) * 0.08 or 1
    lo, hi = lo - pad, hi + pad
    # the plot is inset on both sides by the last value's dot and its ring (13 + 6 px), so that neither the dot nor the
    # line's round cap leaves the chart's box into the slide's margins: the dot ran to x=1018 of 1080 (audit 2026-12-02)
    inset = 19
    xy = [(round(inset + i * (w - 2 * inset) / (len(pts) - 1), 1), round(h - (v - lo) / (hi - lo) * h, 1)) for i, (_, v) in enumerate(pts)]
    line = " ".join(f"{x},{y}" for x, y in xy)
    y0 = xy[0][1]
    return (f'<svg data-chart width="{w}" height="{h}" viewBox="0 0 {w} {h}" style="display:block;overflow:visible">'
            f'<line x1="0" y1="{y0}" x2="{w}" y2="{y0}" stroke="{rule}" stroke-width="2" stroke-dasharray="4 10"/>'
            f'<polyline points="{line}" fill="none" stroke="{ink}" stroke-width="6" stroke-linejoin="round" stroke-linecap="round"/>'
            f'<circle cx="{xy[-1][0]}" cy="{xy[-1][1]}" r="13" fill="{ink}"' + (f' stroke="{halo}" stroke-width="6"' if halo else "") + '/></svg>')


def story_chart(name, pts, first, last, move, span, label, source):
    """One series over its last months, from the official prints: the name, the move in words a reader can check
    against the line, the first and last values with their dates under the ends of the line."""
    body = (f'{_h(e(name), 124, lh=1.0, track=-0.02)}'
            f'<div data-move style="margin-top:20px;font-size:54px;font-weight:700;line-height:1.1;letter-spacing:-0.02em;color:{_move_color(move)}">{e(move)}</div>'
            f'<div style="flex:1;min-height:40px"></div>{_chart_svg(pts, h=800)}'
            f'<div class="num" style="margin-top:28px;display:flex;justify-content:space-between;font-size:34px;font-weight:700;color:{MUTE}">'
            f'<span>{e(first)}</span><span style="color:{INK}">{e(last)}</span></div>'
            f'<div data-credit style="margin-top:28px;font-size:28px;line-height:1.3;color:{MUTE}">{e(source)}</div>')
    return _frame(body, f"Chart · {span}", label, "More numbers: link in bio")


def _paper(kicker, inner, brand=BRAND):
    """A 1080x1350 slide on paper for the Last-time cards: `kicker` is "Label · the rest", set as the head row."""
    label, _, meta = kicker.partition(" · ")
    return _page(label, meta, f'{inner}<div style="flex:1"></div>', brand)


def _data_slide(label, meta, inner, brand=BRAND):
    """A slide of the data carousel: the head row, the content, the site at the foot. Nothing in the top-right square
    Instagram's counter covers."""
    return _page(label, meta, f'{inner}<div style="flex:1"></div>', brand)


def feed_chart(name, pts, first, last, move, span, label, source):
    """First slide of the data carousel: the series that moved most over the span, as on the Chart story: the line in ink
    on paper, the first and last values with their dates under its ends."""
    inner = (f'<h2 class="hd" style="margin:44px 0 0;font-size:104px;font-weight:800;line-height:1;letter-spacing:-0.02em">{e(name)}</h2>'
             f'<div data-move style="margin-top:16px;font-size:44px;font-weight:700;line-height:1.1;letter-spacing:-0.02em;color:{_move_color(move)}">{e(move)}</div>'
             f'<div style="margin-top:56px">{_chart_svg(pts, 936, 650)}</div>'
             f'<div class="num" style="margin-top:28px;display:flex;justify-content:space-between;font-size:32px;font-weight:700;color:{GREY}">'
             f'<span>{e(first)}</span><span style="color:{TEXT}">{e(last)}</span></div>'
             f'<div data-credit style="margin-top:28px;font-size:26px;line-height:1.35;color:{GREY}">{e(source)}</div>')
    return _data_slide(f"Chart \u00b7 {span}", label, inner)


def feed_close(groups, label, source):
    """Second slide: the close as a table, every row with its own print date. groups is [(heading, rows)], a row
    (name, value, move, date); moves in green, red or grey, the arrow carrying the direction too."""
    # eleven rows (the full close) ran the foot to y=1328 of 1350 on the old slide; with more than nine rows they tighten
    pad = "11px 0 10px" if sum(len(r) for _, r in groups) <= 9 else "8px 0 7px"

    def row(n, v, c, d):
        return (f'<div style="flex:1;max-height:86px;display:grid;grid-template-columns:1fr 150px 260px 156px;column-gap:16px;white-space:nowrap;align-items:center;'
                f'padding:{pad};border-bottom:1px solid {LINE}">'
                f'<span style="font-size:32px;font-weight:700;letter-spacing:-0.01em">{e(n)}</span>'
                f'<span class="num" style="text-align:right;font-size:34px;font-weight:800;letter-spacing:-0.02em">{e(v)}</span>'
                f'<span class="num" data-move style="text-align:right;font-size:27px;font-weight:700;color:{_move_color(c)}">{e(c)}</span>'
                f'<span class="num" data-date style="text-align:right;font-size:26px;font-weight:500;color:{GREY}">{e(d)}</span></div>')
    blocks = "".join(f'<div style="margin-top:{34 if i else 26}px;padding-bottom:8px;border-bottom:2px solid {HAIR_STRONG};font-size:26px;'
                     f'font-weight:700;color:{GREY}">{e(h)}</div>' + "".join(row(*r) for r in rows)
                     for i, (h, rows) in enumerate(groups))
    inner = (f'<h2 class="hd" style="margin:36px 0 0;font-size:80px;font-weight:800;line-height:1;letter-spacing:-0.02em">Markets close</h2>'
             f'<div style="flex:1;display:flex;flex-direction:column">{blocks}</div>'
             f'<div data-credit style="margin-top:24px;font-size:26px;line-height:1.35;color:{GREY}">{e(source)}</div>')
    return _page("Markets close", label, inner)


def story_follow(handle, line, label):
    # centred and set larger: anchored at the foot, the frame was more than half empty (post QA 2026-11-27)
    body = ('<div style="flex:1"></div>' + _h(e(handle), 168, lh=1.0, track=-0.02)
            + _h(e(line), 112, color=DIM, top=64, weight=500, lh=1.04, track=-0.016)
            + f'<div style="margin-top:80px;font-size:54px;font-weight:500;line-height:1.24;color:{MUTE}">'
              'Written with AI from the reports of named newsrooms, with a link to each one.</div>')
    return _frame(body, "Follow", label, "Tap the name above to follow", align="center")


def story_games(rows, label, link):
    """Today's games: each game's name and puzzle number, then where to play. No hint of any answer."""
    items = "".join(f'<div style="display:flex;justify-content:space-between;align-items:baseline;padding:48px 0;'
                    f'border-top:{"2px solid " + INK if not i else "1px solid " + RULE}"><span class="hd" style="font-size:92px;font-weight:800;letter-spacing:-0.02em">{e(n)}</span>'
                    f'<span class="num" style="font-size:56px;font-weight:600;color:{MUTE}">{e(no)}</span></div>' for i, (n, no) in enumerate(rows))
    # the title under the kicker and the rows grown to fill the frame (gate.py measured a sixth of it empty)
    body = (_h("Today&rsquo;s<br>games", 164, lh=1.0, track=-0.02)
            + f'<div style="flex:1;min-height:56px"></div><div>{items}</div>'
            + f'<div style="margin-top:48px;font-size:60px;font-weight:600;letter-spacing:-0.01em;color:{DIM}">{e(link)}</div>')
    return _frame(body, "Play", label, "Updated daily", align="space-between")


def feed_card(story, brand=BRAND, tag=None):
    return card(story, brand)


pro_card = feed_card  # LinkedIn takes the same card


def daily_cover(day_label, headlines, brand=BRAND):
    """First slide of the Instagram carousel: the date, the count, and the stories in swipe order."""
    items = "".join(f'<li style="padding:14px 0;border-top:1px solid {LINE}">{t(h)}</li>' for h in headlines)
    inner = (f'<h1 class="hd" style="margin:72px 0 0;font-size:132px;font-weight:800;line-height:1;letter-spacing:-0.02em">Today: {len(headlines)} stories</h1>'
             f'<div style="flex:1"></div>'
             f'<ol class="hd" style="list-style:none;margin:0;padding:0;font-size:{34 if len(headlines) <= 5 else 30}px;font-weight:500;line-height:1.22">{items}</ol>')
    return _page("Today", day_label, inner, brand)


def carousel(stories, week_label, brand=BRAND):
    """LinkedIn document post: a cover, then one card per story, printed to PDF."""
    cover = f"""<section style="width:1080px;height:1350px;padding:64px 72px 72px;background:{FIELD};color:{TEXT};font-family:{SANS};display:flex;flex-direction:column;page-break-after:always">
<div><span class="mark" style="font-size:52px">{e(brand['name'])}</span></div><div style="margin-top:28px;font-size:26px;font-weight:500;color:{GREY}">{e(week_label)}</div><div style="flex:1"></div>
<h1 class="hd" style="margin:0;font-size:124px;font-weight:800;line-height:1;letter-spacing:-0.02em">Top {len(stories)} this week</h1></section>"""
    pages = [cover]
    for s in stories:
        inner = card(s, brand).split("<body>", 1)[1].rsplit("</body>", 1)[0]
        pages.append(f'<section style="page-break-after:always">{inner}</section>')
    return head().replace("</style>", "@page{size:1080px 1350px;margin:0}</style>") + "".join(pages) + "</body></html>"


# The daily recap reel: 1080x1920 frames on the black field, in the system of the slides. The opening frame is the wordmark
# and the date, nothing that announces the video.

def _reel_shell(inner):
    return head().replace("<body>", f'<body style="background:{FIELD}">') + (f'<div style="width:1080px;height:1920px;background:{FIELD};color:{TEXT};'
                     f"font-family:{SANS};display:flex;flex-direction:column\">{inner}</div></body></html>")


def reel_cover(date_label, brand=BRAND):
    """date_label is the day, "26 Nov"."""
    return _reel_shell(
        f'<div style="flex:1;display:flex;flex-direction:column;justify-content:center;align-items:flex-start;padding:0 120px">'
        f'<span class="mark" style="font-size:88px">{e(brand["name"])}</span>'
        f'<div class="hd num" style="margin-top:40px;font-size:150px;font-weight:800;letter-spacing:-0.02em;line-height:1">{e(date_label)}</div></div>')


def reel_card(n, total, headline, topic, card_uri=""):
    """One story: the card at full width, centred, under a line big enough to read on a phone. Without the card
    image the headline is set large instead."""
    kicker = (f'<div style="padding:260px 120px 0;display:flex;justify-content:space-between;align-items:baseline;'
              f'font-size:44px;font-weight:700"><span class="num">{n:02d} / {total:02d}</span><span style="color:{GREY}">{e(topic)}</span></div>')
    if card_uri:
        mid = (f'<div style="flex:1;display:flex;align-items:center"><img src="{card_uri}" '
               f'style="width:1080px;height:1350px;display:block"></div>')
    else:
        mid = (f'<div style="flex:1;display:flex;align-items:center;padding:0 120px"><h1 class="hd" style="margin:0;'
               f'font-size:{_size(headline, 104, 92, 78)}px;font-weight:800;line-height:1.08;letter-spacing:{HEAD_TRACK}">{t(headline)}</h1></div>')
    return _reel_shell(kicker + mid + '<div style="height:150px"></div>')


def reel_end(url=None, line="Sources for every story"):
    url = url or domain()
    return _reel_shell(
        f'<div style="flex:1;display:flex;flex-direction:column;justify-content:center;align-items:flex-start;padding:0 120px">'
        f'<span class="mark" style="font-size:60px">{e(BRAND["name"])}</span>'
        f'<div class="hd" style="margin-top:36px;font-size:88px;font-weight:800;letter-spacing:-0.025em;line-height:1.05;white-space:nowrap">{e(url)}</div>'
        f'<div style="margin-top:32px;font-size:56px;font-weight:500;color:{GREY};letter-spacing:-0.01em">{e(line)}</div></div>')


# Every story format is drawn in the look the owner approved on 7 Dec 2026 (aidaily/storyfamily.py); the names stay here so the
# desk, the quiz pairs and the tests call them as before.
from . import storyfamily as _storyfamily  # noqa: E402

for _name in _storyfamily.EXPORTS:
    globals()[_name] = getattr(_storyfamily, _name)
