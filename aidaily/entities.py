"""Logos and photos for the companies and people a story names.

Logo order: the company's current logo on Wikidata (Commons file), then the
square icon on the company's own site once the site's title names the
company, then nothing (the card prints the name). Photos come only from
Wikimedia Commons under a licence that allows reuse with credit, and a file
whose metadata names a photo agency is skipped even when Commons lists it as
free: on 2026-09-28 every TechCrunch photo of Dario Amodei on Commons said
CC BY 2.0 while its EXIF said "2023 Getty Images".
"""
import functools
import contextlib
import difflib
import html
import json
import math
import unicodedata
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

from . import border

from .feeds import CTX, UA as UA_STRING

CACHE = Path(__file__).resolve().parent.parent / "assets" / "cache"
UA = {"User-Agent": UA_STRING}
# No ShareAlike: a card with the headline set over a photo is an adaptation, and BY-SA would bind the card to the
# photo's licence, which Instagram's terms do not allow. CC BY, CC0 and public domain only.
# CC0, public domain and CC BY of any version (Kerem, 2026-11-27); never OGL, ShareAlike, NonCommercial or NoDerivatives
OK_LICENCES = re.compile(r"^(CC BY \d(?:\.\d)?|CC0(?: 1\.0)?|Public domain)$", re.I)
# public domain in the United States only, or only as a scan of an artwork: not public domain where the brand publishes
US_ONLY = re.compile(r"\b(pd-us(?!gov)[\w-]*|uraa|pd-art|pd-scan|pd-1923|pd-us-expired|pd-us-no-notice|pd-us-not-renewed)\b", re.I)
# Commons' extmetadata gives every public-domain file License "pd"; which kind it is shows only in its categories
# ("PD US no notice", "PD US expired", "PD-Art (PD-old-100)", "PD-ineligible-USonly"). Checked 2026-11-30.
US_ONLY_CAT = re.compile(r"(?:^|\|)\s*(?:PD[ -]US(?![ -]?Gov)[^|]*|PD[ -]Art[^|]*|PD[ -]scan[^|]*|PD[ -]1923[^|]*|[^|]*URAA[^|]*|PD[ -]ineligible[ -]USonly[^|]*)\s*(?=\||$)", re.I)
# a made-up picture is not a photo, whatever the file is called: the title, description or a category says so
AI_MADE = re.compile(r"ai[- ]generated|generated (by|with|using) (an? )?(ai|artificial)|midjourney|dall[-· ]?e|stable diffusion|"
                     r"\bflux\b|\bimagen\b|firefly|\bai art\b|ai-art|artificial intelligence art|text-to-image", re.I)
AGENCIES = re.compile(r"getty|shutterstock|reuters|associated press|\bap photo|afp|alamy|bloomberg|epa\b|imago|\bdpa\b|"
                      r"pa media|pa images|xinhua|kyodo|anadolu|nurphoto|wireimage|tass\b|picture-alliance|picture alliance|"
                      r"keystone|sipa\b|abaca|zuma|\bupi\b|corbis|\brex features|rex/shutterstock|ullstein|mirrorpix|magnum photos|"
                      r"newscom|\banp\b|belga|\befe\b|\bansa\b|europa press|yonhap|jiji|scanpix|\baap\b|\bafp\b|"
                      r"agence france|press association|\bpa wire|cover images|redux|contrasto|sygma|gamma-rapho|polaris images", re.I)


def licence_url(lic):
    """The licence deed a CC BY credit must link to (CC BY 4.0, 3(a)(1)(A)(v))."""
    m = re.match(r"(?i)CC BY (\d(?:\.\d)?)", lic or "")
    if m:
        v = m.group(1) if "." in m.group(1) else m.group(1) + ".0"
        return f"https://creativecommons.org/licenses/by/{v}/"
    if re.match(r"(?i)CC0", lic or ""):
        return "https://creativecommons.org/publicdomain/zero/1.0/"
    if re.match(r"(?i)public domain", lic or ""):
        return "https://creativecommons.org/publicdomain/mark/1.0/"
    return ""


def file_page(filename):
    return "https://commons.wikimedia.org/wiki/File:" + urllib.parse.quote((filename or "").replace(" ", "_"))


def creator(artist):
    """The creator as given, never a raw address: "http://www.president.gov.ua/," is president.gov.ua."""
    a = html.unescape(strip_label(artist)).strip().rstrip(",;")  # "Darwis Triadi &amp; Ministry" was printed as is
    m = re.match(r"^https?://(?:www\.)?([^/\s,]+)", a)
    return m.group(1) if m else a


FB_CACHE = {"on": False}   # while a fallback lookup runs, JSON answers are kept in assets/cache/fb-json for a week
FB_DAYS = 7


def _get(url, raw=False):
    if FB_CACHE["on"] and not raw:
        import hashlib
        f = CACHE / "fb-json" / (hashlib.sha1(url.encode()).hexdigest() + ".json")  # noqa: S324 (a file name, not security)
        try:
            if f.exists() and time.time() - f.stat().st_mtime < FB_DAYS * 86400:
                return json.loads(f.read_text())
        except (OSError, ValueError):
            pass
        body = _get_live(url)
        try:
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_text(json.dumps(body))
        except OSError:
            pass
        return body
    return _get_live(url, raw)


class SearchBusy(OSError):
    """Wikimedia said it was too busy, four times: not the same as "nothing found"."""


def _busy(body):
    """True for Wikimedia's "too busy" answer. It comes with HTTP 200 and no "query" (28 Dec 2026: three of six searches), so it read
    as "no photo", and the portraits already found for the same person were thrown away with it."""
    code = (body.get("error") or {}).get("code", "") if isinstance(body, dict) and isinstance(body.get("error"), dict) else ""
    return code in ("cirrussearch-too-busy-error", "ratelimited", "maxlag", "readonly")


# What the runs keep between them (state/pictures.json, committed with the queue): search answers, the files that have passed
# every check for a subject, and the late tries of stories still without a picture (desk.late_pictures). Off unless a run
# calls keep_answers, so tests and tools write nothing.
ANSWERS = {"path": None, "data": {}}
ANSWER_DAYS, EMPTY_DAYS, ANSWERS_MAX, FOUND_MAX = 7, 1, 600, 6


@contextlib.contextmanager
def keep_answers(path):
    if ANSWERS["path"] == Path(path):   # already open further up: one record, saved once at the end
        yield ANSWERS["data"]
        return
    before = dict(ANSWERS)
    try:
        data = json.loads(Path(path).read_text())
    except (OSError, ValueError):
        data = {}
    ANSWERS.update(path=Path(path), data=data if isinstance(data, dict) else {})
    try:
        yield ANSWERS["data"]
    finally:
        _save_answers()
        ANSWERS.update(before)


def _save_answers():
    path, data = ANSWERS["path"], ANSWERS["data"]
    if not path:
        return
    for key, most in (("search", ANSWERS_MAX), ("found", ANSWERS_MAX)):
        rows = data.get(key) or {}
        data[key] = dict(list(rows.items())[-most:])
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(data, ensure_ascii=False, indent=0, sort_keys=False) + "\n")
    except OSError as e:
        print(f"photo answers not kept: {e}")


def _today():
    return datetime.now(timezone.utc).date()


def _search(query, limit=50):
    """Commons file search rows. A search that stays busy or fails gives none, so files found another way are kept. An answer
    a run already had is read back instead of asked again (a week; a day when it was empty); a failure is never kept."""
    key = f"{limit} {urllib.parse.unquote(query)}"
    kept = (ANSWERS["data"].get("search") or {}).get(key) if ANSWERS["path"] else None
    if kept:
        age = (_today() - datetime.fromisoformat(kept[0]).date()).days
        if age < (ANSWER_DAYS if kept[1] else EMPTY_DAYS):
            return [{"title": t} for t in kept[1]]
    try:
        rows = _get("https://commons.wikimedia.org/w/api.php?action=query&format=json&list=search"
                    f"&srnamespace=6&srlimit={limit}&srsearch={query}")["query"]["search"]
        if ANSWERS["path"]:
            answers = ANSWERS["data"].setdefault("search", {})
            answers.pop(key, None)   # newest last: the cap drops the oldest
            answers[key] = [_today().isoformat(), [r["title"] for r in rows]]
        return rows
    except (OSError, ValueError, KeyError) as e:
        print(f"photo search: no answer for {urllib.parse.unquote(query)[:60]}: {type(e).__name__} {str(e)[:60]}")
        return []


THROTTLED = {}   # host (and "search" for the search index) -> monotonic time until which it is left alone
THROTTLE_REST = 60    # seconds a host that refused four times in a row is not asked at all
SLEPT = {"s": 0.0}    # seconds this process has waited for Wikimedia, all lookups together
SLEEP_BUDGET = 90    # and the most it may wait: four tries each for ninety files would sleep for 46 minutes, a publish job has 15
SIT_OUT = {"on": False}   # only the daily run sits a host's pause out (patient); every other job takes "busy" for an answer
PATIENT_BUDGET = 180      # its budget: two full pauses and the tries around them
PHOTO_SECONDS = 240   # the most a video build may spend in these requests and waits, every subject and every story of the run together
CLOCK = {"on": False, "spent": 0.0}


class SearchOver(SearchBusy):
    """The run's time for picture lookups is used up: nothing more is asked."""


@contextlib.contextmanager
def photo_clock():
    """Inside it every request counts against PHOTO_SECONDS and none starts or runs on past it. The count is kept for the whole
    process and holds only the time spent here, so a voice or a render of some minutes costs the search nothing."""
    before, CLOCK["on"] = CLOCK["on"], True
    try:
        yield
    finally:
        CLOCK["on"] = before


def search_over():
    return CLOCK["spent"] >= PHOTO_SECONDS


def unfinished(e):
    """True when a build found no picture only because the time was up: that says nothing about the story."""
    return search_over() and bool(re.search(r"\bno (?:photo|picture)", str(e)))


def _left():
    return max(0.0, PHOTO_SECONDS - CLOCK["spent"]) if CLOCK["on"] else math.inf


def _read(r, until):
    """The body. With an end time it is read piece by piece: a host that sends a byte now and then never trips a socket timeout."""
    if until == math.inf:
        return r.read()
    parts = []
    while part := r.read1(65536):
        parts.append(part)
        if time.monotonic() > until:
            raise SearchOver("the answer came too slowly")
    if getattr(r, "length", None):
        raise OSError("the answer was cut short")
    return b"".join(parts)


def _nap(seconds):
    """Wait, and True; False without waiting once the process has used up its budget."""
    if seconds >= _left():
        CLOCK["spent"] = PHOTO_SECONDS   # no time for this wait: the search is over, and unfinished() has to know it
        return False
    if SLEPT["s"] + seconds > SLEEP_BUDGET:
        return False
    SLEPT["s"] += seconds
    CLOCK["spent"] += seconds if CLOCK["on"] else 0
    time.sleep(seconds)
    return True


@contextlib.contextmanager
def patient():
    """Inside it a pause the host asked for is waited out, within PATIENT_BUDGET. For the daily run: the publish job, which
    holds the desk's group, keeps the short budget and never waits a pause out (28 Dec 2026, two publish runs hit 15 minutes)."""
    global SLEEP_BUDGET
    before = SLEEP_BUDGET, SIT_OUT["on"]
    SLEEP_BUDGET, SIT_OUT["on"] = PATIENT_BUDGET, True
    try:
        yield
    finally:
        SLEEP_BUDGET, SIT_OUT["on"] = before


def _get_live(url, raw=False):
    # Wikimedia answers a burst with 429 ("Your bot is making too many requests") and the lookups above catch any error
    # as "no photo": a rate limit looked like a subject with nothing on Commons. Wait and ask again before giving up.
    where = urllib.parse.urlsplit(url).netloc + (" search" if "list=search" in url else "")
    # a pause the host was given is sat out, not turned into "no picture": one busy answer failed every later name for a minute
    # (28 Dec 2026, the strike on Cuba among them). Without time left for it, nothing is asked.
    rest = THROTTLED.get(where, 0) - time.monotonic()
    if rest > 0 and not (SIT_OUT["on"] and _nap(rest)):
        raise SearchBusy(f"{where} refused a moment ago")
    THROTTLED.pop(where, None)
    # after a pause the host gets one question, not the four tries again
    for wait in ((None,) if rest > 0 else (3, 8, 20, None)):
        left, began = _left(), time.monotonic()
        if left <= 0:
            raise SearchOver("the run's time for picture lookups is used up")
        req = urllib.request.Request(url, headers=UA)
        try:
            try:
                with urllib.request.urlopen(req, timeout=min(15, left), context=CTX) as r:
                    body = _read(r, began + left)
            finally:
                CLOCK["spent"] += time.monotonic() - began if CLOCK["on"] else 0
            if raw:
                return body
            got = json.loads(body)
            if not _busy(got):
                return got
            why = SearchBusy(got["error"]["code"])
            wait = wait and min(wait, 8)
        except urllib.error.HTTPError as e:
            if e.code not in (429, 503):
                raise
            why = e
            told = (e.headers.get("Retry-After") or "") if e.headers else ""
            if told.isdigit() and wait is not None:
                wait = max(wait, int(told))   # the host said how long: never sooner than that
            elif told.isdigit():
                THROTTLED[where] = time.monotonic() + max(THROTTLE_REST, int(told))
                raise why
        if wait is None or not _nap(wait):
            THROTTLED[where] = time.monotonic() + max(THROTTLE_REST, wait or 0)
            raise why


def _slug(name):
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")


# A story frame is 1080 x 1920 and a landscape photo covers all of it: a 3:2 photo is drawn 1920 px tall. 2560 px across covers
# that from a 4:3 or 3:2 photo within 1.15x enlargement (1600 px was a 1.8x enlargement, soft, owner 8 Dec 2026). Commons rounds a
# thumbnail width up to a standard step and never above the original. 3840 px was throttled (HTTP 429) in a burst, so it is not asked.
PHOTO_WIDTH = 2560
FALLBACK_WIDTH = 1920


def stale_cache(path, info):
    """True when the cached download is narrower than what Commons offers for this file: a copy fetched at the old 1600 px is
    fetched again once, so the stories drawn from it are sharp."""
    from . import focus
    have = (focus.jpeg_size(path) or (0, 0))[0]
    offered = info.get("thumbwidth") or info.get("width") or 0
    return bool(have and offered and have < offered * 0.95)


def _refetch_due(name):
    """True once per file per day: a narrower cached copy is fetched again at most that often, and the attempt is written down
    before it is made, so a run Commons throttles does not ask again on every tick."""
    log = CACHE / "refetch-log.json"
    today = datetime.now(timezone.utc).date().isoformat()
    try:
        seen = json.loads(log.read_text())
    except (OSError, ValueError):
        seen = {}
    if seen.get(name) == today:
        return False
    seen = {k: v for k, v in seen.items() if v == today}
    seen[name] = today
    try:
        log.write_text(json.dumps(seen))
    except OSError:
        pass
    return True


def download_photo(p, info, name):
    """Writes the Commons file to `p`. A throttle (429), a server error or a timeout never costs the photo: the thumbnail is asked
    again at FALLBACK_WIDTH, and a copy already cached stays as it is. Raises only when there is no copy at all."""
    have = p.exists()
    if have and not (stale_cache(p, info) and _refetch_due(name)):
        return
    urls = [info.get("thumburl") or info["url"]]
    if info.get("thumburl") and re.search(r"/\d+px-", info["thumburl"]):
        urls.append(re.sub(r"/\d+px-", f"/{FALLBACK_WIDTH}px-", info["thumburl"]))
    last = None
    for u in urls:
        try:
            data = _get(u, raw=True)
        except Exception as e:  # noqa: BLE001  429, 5xx, timeout, connection reset: the next width, then the cached copy
            last = e
            continue
        if data[:2] == b"\xff\xd8" or not have:
            p.write_bytes(data)
            border.trim(p)
            return
    if not have:
        raise last or OSError("no photo")


def cache_name(filename):
    """The cache file a Commons file is downloaded to. Two long titles sharing their first 80 letters used to share one
    file, so the second card would have drawn the first's picture under its own credit; a name that is cut carries a
    hash of the whole title."""
    slug = _slug(filename)
    if len(slug) <= 80:
        return f"img-{slug}.jpg"
    import hashlib
    return f"img-{slug[:70].rstrip('-')}-{hashlib.sha1(filename.encode()).hexdigest()[:8]}.jpg"  # noqa: S324 (a name, not security)


def _fold(text):
    """"Hernández" and "Hernandez" are one name: accents go before names are compared."""
    text = re.sub("[\u2018\u2019\u02bc]", "'", text or "")   # a curly apostrophe is a letter's neighbour, dropped it made "Zelenskyy\u2019s" one word
    return unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()


def _entity(name):
    q = urllib.parse.quote(name)
    hits = _get(f"https://www.wikidata.org/w/api.php?action=wbsearchentities&format=json&language=en&type=item&limit=1&search={q}")["search"]
    if not hits:
        return None, {}
    qid = hits[0]["id"]
    ent = _get(f"https://www.wikidata.org/wiki/Special:EntityData/{qid}.json")["entities"][qid]
    return ent.get("labels", {}).get("en", {}).get("value", name), ent.get("claims", {})


ROLE_STOP = set("the of and for a an in at to who is was former current born american british politician person "
                "businessman businesswoman people official".split())


def _role_words(text):
    # accents folded and hyphens split: "Hernández" is "hernandez", "Calvert-Lewin" two words
    return {w[:6] for w in re.findall(r"[a-z]+", _fold(text or "").lower()) if len(w) > 2 and w not in ROLE_STOP}


# the words a Wikidata description is made of when it says only nationality and trade: "British politician"
GENERIC_ROLE = set("american british politician businessman businesswoman executive born".split())


def _generic_fits(description, role):
    """A description that is only nationality and trade ("British politician") and agrees with the role on both.
    _role_words drops those words, so such a description shared nothing with any role, and the person had no photo:
    Andy Burnham and Darren Jones on 30 Nov and 1 Dec. A namesake with a description of their own ("Archaeologist",
    "Welsh footballer") still has to share a word with the role."""
    desc = set(re.findall(r"[a-z]+", _fold(description).lower())) - {"the", "of", "and", "a", "an"}
    said = set(re.findall(r"[a-z]+", _fold(role).lower()))
    return bool(desc) and desc <= GENERIC_ROLE and desc - {"born"} <= said and bool(desc & said - {"american", "british"})


# the words a Wikidata description of a business leader uses where the copy step writes a title: Sam Altman is an
# "entrepreneur and investor" there, never a "chief executive", so a leader's role found no entity and no photo
BUSINESS_ROLE = frozenset({"ceo", "cfo", "coo", "cto", "chief", "executive", "founder", "cofounder", "chairman", "chair", "president",
                           "director", "officer", "head", "boss", "owner"})
BUSINESS_DESC = re.compile(r"\b(business\w*|entrepreneur|investor|executive|founder|co-?founder|ceo|cfo|chairman|chair|manager|banker)\b", re.I)


def business_role(role):
    """True when the role is a business title (chief executive, CFO, founder, chairman)."""
    return bool(BUSINESS_ROLE & set(re.findall(r"[a-z]+", _fold(role or "").lower())))


def person_entity(name, role):
    """(label, claims) of the person the story means, or (None, {}). Several people share a name: the top search
    hit for "Andrew Bailey" is an FBI deputy director, and his portrait once ran on a Bank of England governor's
    post. A hit is taken only when its Wikidata description shares a word with the role the copy step gives
    ("Bank of England governor"); with no role, or no hit that matches it, there is no photo."""
    want = _role_words(role)
    if not want:
        return None, {}
    q = urllib.parse.quote(name)
    hits = _get(f"https://www.wikidata.org/w/api.php?action=wbsearchentities&format=json&language=en&type=item&limit=7&search={q}")["search"]
    for h in hits:
        label = h.get("label") or h.get("display", {}).get("label", {}).get("value", "")
        if not _role_words(name) <= _role_words(label):
            continue  # another name altogether
        said = _role_words(h.get("description", ""))
        if want & said or _generic_fits(h.get("description", ""), role) or (business_role(role) and BUSINESS_DESC.search(h.get("description", ""))):
            qid = h["id"]
            ent = _get(f"https://www.wikidata.org/wiki/Special:EntityData/{qid}.json")["entities"][qid]
            # a human (Q5), never a film, a band or a ship that carries the name
            if "Q5" not in _claim_ids(ent.get("claims", {}), "P31"):
                continue
            return ent.get("labels", {}).get("en", {}).get("value", name), ent.get("claims", {})
    return None, {}


# files a free-text search found for a person, which may show a namesake: each must prove itself (see fresh_photo)
SEARCHED = set()


# what a company's Wikidata description says, and what a namesake's says: the TV channel "Minimax" stood in for the AI
# company MiniMax, and "Parliament" found the UK's (logo: the portcullis) on an Indian story (2026-11-27)
COMPANY_DESC = re.compile(r"\b(company|companies|corporation|conglomerate|firm|startup|start-up|developer|maker|manufacturer|"
                          r"producer|supplier|retailer|airline|carrier|bank|insurer|lender|brand|platform|provider|operator|group|"
                          r"chain|publisher|studio|enterprise|business|holding|automaker|carmaker|chipmaker|laborator(?:y|ies)|"
                          r"exchange|network|service|software|games?|website|app|marketplace|fund|investment|asset manager)\b", re.I)
STRONG_COMPANY = re.compile(r"\b(company|corporation|conglomerate|firm|manufacturer|retailer|airline|bank|startup|"
                            r"start-up|chain|automaker|carmaker|chipmaker|publisher|developer|operator|insurer)\b", re.I)
NOT_COMPANY = re.compile(r"\b(television channel|tv channel|youtube channel|television station|legislature|parliament|chamber|city|town|"
                         r"village|country|state of|province|river|mountain|film|novel|album|song|band|given name|surname|"
                         r"family name|genus|species|disambiguation|episode|character|recording|track|single|video game series|game series|television series|film series|book series|"
                         r"handheld|game console|competition|tournament)\b|\b\d{4} (?:video game|film|song)|video game for\b", re.I)


def company_entity_id(name, domain=""):
    """(entity id, label, claims) of the Wikidata entity for a company name, or LookupError when none of the top hits is it.

    The top search hit can be a neighbour of the company: "S&P" finds the S&P 500 index. Logos and tickers
    both come from this one lookup, so they can never disagree about which entity is the company. A hit counts only
    when its description says it is a company and not a channel, a legislature or a place."""
    q = urllib.parse.quote(name)
    hits = _get(f"https://www.wikidata.org/w/api.php?action=wbsearchentities&format=json&language=en&type=item&limit=7&search={q}")["search"]
    ok = [h for h in hits if _named(h.get("label", ""), name)
          and COMPANY_DESC.search(h.get("description", "")) and not NOT_COMPANY.search(h.get("description", ""))]
    # the entity named exactly so goes first: "Nintendo DS" came before "Nintendo" in one search
    # ... when it says it is a company: an exact "Target" is a 1997 video game, after Target Corporation
    hit = next((h for h in ok if _fold(h.get("label", "")).lower() == _fold(name).lower()
                and STRONG_COMPANY.search(h.get("description", ""))), ok[0] if ok else None)
    if hit is None:
        raise LookupError(f"no company named {name!r} on Wikidata")
    ent = _get(f"https://www.wikidata.org/wiki/Special:EntityData/{hit['id']}.json")["entities"][hit["id"]]
    label, claims = ent.get("labels", {}).get("en", {}).get("value", name), ent.get("claims", {})
    extra = (label or "").lower().replace(name.lower(), "", 1) if label and name.lower() in label.lower() else None
    # words may follow the name ("Norse Atlantic Airways", "Meta Platforms") but not precede it, unless they are a
    # legal form: "Congress" found the United States Congress and its seal went on a car-import post as a logo
    starts = (label or "").lower().startswith(name.lower())
    if extra is None or re.search(r"\d", extra) or not (starts or LEGAL_FORM.match(extra)) or not _named(label, name):
        raise LookupError(f"Wikidata's {label!r} is not {name!r}")
    # words beyond the name and a legal form ("Norse Atlantic Airways" for "Norse Atlantic") need the entity's own
    # website to carry the name: a longer label is another organisation as often as the same one
    if not LEGAL_FORM.match(extra or "") and not (GENERIC_TAIL.match(extra or "") and _site_has(claims, name)):
        raise LookupError(f"Wikidata's {label!r} is not certainly {name!r}")
    if domain and _sites(claims) and not any(_host(u).endswith(_host(domain)) or _host(domain).endswith(_host(u)) for u in _sites(claims)):
        raise LookupError(f"Wikidata's {label!r} has another website than {domain!r}")
    return hit["id"], label, claims


HOME = {"groups": frozenset()}   # the story's home countries (homeland.story_home), set by templates.pick_photo
_GROUPS = {}


def _country_groups(ids):
    """The relevance country groups of Wikidata country items."""
    from . import relevance
    ids = [i for i in dict.fromkeys(ids) if i]
    need = [i for i in ids if i not in _GROUPS]
    if need:
        ents = _get("https://www.wikidata.org/w/api.php?action=wbgetentities&format=json&props=labels&languages=en"
                    f"&ids={'|'.join(need[:50])}")["entities"]
        for i in need:
            _GROUPS[i] = frozenset(relevance.countries(((ents.get(i, {}).get("labels") or {}).get("en") or {}).get("value", "")))
    return set().union(*(_GROUPS[i] for i in ids)) if ids else set()


def home_groups(claims):
    """The country groups an entity is of: its country (P17), its country of origin (P495), else that of its headquarters (P159)."""
    ids = _claim_ids(claims, "P17") + _claim_ids(claims, "P495")
    if not ids:
        for qid in _claim_ids(claims, "P159")[:2]:
            ent = _get(f"https://www.wikidata.org/wiki/Special:EntityData/{qid}.json")["entities"][qid]
            ids += _claim_ids(ent.get("claims", {}), "P17")
    return _country_groups(ids)


ELIGIBLE = {}   # name -> how many live companies of that name Wikidata holds (company_for_story_id): more than one is a namesake


def company_for_story_id(name, home, domain="", strict=False):
    """(entity id, label, claims, groups): the Wikidata company called `name` that the story's `home` countries pick out among
    the entities of that name, with the countries it is of. "Woolworths" is Australia's Woolworths Group for a story from Sydney and
    South Africa's Woolworths Holdings for one from Johannesburg; the exact label alone chose the second for both (8 Dec 2026).
    A dissolved company and a website of the name are not candidates. No candidate of the story's home: the lookup of
    company_entity, as before, or with `strict` (logo and ticker: a wrong mark is worse than none) a LookupError when the name
    is shared by several companies. LookupError too when there is no company of the name."""
    q = urllib.parse.quote(name)
    hits = _get(f"https://www.wikidata.org/w/api.php?action=wbsearchentities&format=json&language=en&type=item&limit=7&search={q}")["search"]
    cands = []
    for h in hits:
        desc = h.get("description", "")
        if not (_named(h.get("label", ""), name) and COMPANY_DESC.search(desc) and not NOT_COMPANY.search(desc)) \
                or re.search(r"website|\b\d{4}\s*[–-]\s*\d{4}\b", desc):
            continue
        ent = _get(f"https://www.wikidata.org/wiki/Special:EntityData/{h['id']}.json")["entities"][h["id"]]
        claims = ent.get("claims", {})
        if "P576" in claims:
            continue
        cands.append((h["id"], (ent.get("labels", {}).get("en", {}).get("value", name) or name), claims, home_groups(claims)))
    ELIGIBLE[name] = len(cands)
    if home:
        for c in cands:
            if c[3] & set(home):
                return c
        if strict and len(cands) > 1:
            raise LookupError(f"{name!r} is the name of {len(cands)} companies and none is of the story's country")
    qid, label, claims = company_entity_id(name, domain)
    return qid, label, claims, home_groups(claims)


def company_for_story(name, home):
    """(label, claims, groups) of company_for_story_id."""
    _, label, claims, groups = company_for_story_id(name, home)
    return label, claims, groups


def company_entity(name, domain=""):
    """(label, claims) of the Wikidata entity for a company name; see company_entity_id."""
    _, label, claims = company_entity_id(name, domain)
    return label, claims


def _named(label, name):
    """The label is the name, whole: equal, or the name followed by a space or punctuation and more words. "OpenAIRE"
    starts with "OpenAI" and is another organisation; its logo went on an OpenAI post on 2026-11-27."""
    lab, nm = _fold(label or "").lower().strip(), _fold(name or "").lower().strip()
    # a space or comma must follow: "Disney+" is the streaming service, not the Walt Disney Company
    return bool(nm) and (lab == nm or (lab.startswith(nm) and lab[len(nm)] in " ,"))


def _sites(claims):
    """Official websites (P856) of an entity."""
    out = []
    for c in claims.get("P856", []):
        v = c.get("mainsnak", {}).get("datavalue", {}).get("value")
        if isinstance(v, str):
            out.append(v)
    return out


def _host(url):
    host = urllib.parse.urlparse(url if "://" in url else "https://" + url).netloc.lower()
    return host[4:] if host.startswith("www.") else host


def _site_has(claims, name):
    """The entity's own website is the name: its domain's main label spells it ("meta" in meta.com for Meta
    Platforms). A domain that merely contains it does not count: disney.com's studios and disneyplus.com are
    other entities than the Walt Disney Company."""
    joined = "".join(w for w in re.split(r"[^a-z0-9]+", _fold(name).lower()) if w)
    for u in _sites(claims):
        parts = _host(u).split(".")
        label = parts[-3] if len(parts) >= 3 and parts[-2] in ("co", "com", "org", "ac") else parts[-2] if len(parts) >= 2 else ""
        if label.replace("-", "") == joined:
            return True
    return False


# a company whose Wikidata logo is the wordmark alone, where Commons holds the full mark (icon and wordmark) under a free
# licence; checked by the same licence gate as any logo file (7 Dec 2026: TikTok's note icon was missing)
LOGO_FILE = {"tiktok": "TikTok logo.svg"}


def pick_logo(label, claims):
    """The current logo: no end date, preferred rank first, then a file named after the current label."""
    rows = []
    for c in claims.get("P154", []):
        v = c.get("mainsnak", {}).get("datavalue", {}).get("value")
        if not v or "P582" in c.get("qualifiers", {}):
            continue
        rows.append((c.get("rank") == "preferred", label.lower() in v.lower(), v))
    if not rows:
        return None
    rows.sort(key=lambda r: (r[1], r[0]), reverse=True)
    return rows[0][2]


INFO_AHEAD = {}  # (file, width) -> imageinfo fetched in one request for many files (look_ahead)
LOOKS = {True: 90, False: 30}  # how many files of one subject may be asked about: a person's list is long, and the first 30 of Donald
#                               Trump's were ShareAlike, old or just used while the White House's own portraits stood behind them (28 Dec 2026)



def look_ahead(files, width):
    """Fetch the licence facts of up to 90 files, 30 per request, so a long list costs three requests. A failure costs nothing:
    each file is then asked about on its own."""
    files = [f for f in files if (f, width) not in INFO_AHEAD][:LOOKS[True]]
    for i in range(0, len(files), 30):
        part = files[i:i + 30]
        try:
            q = _get("https://commons.wikimedia.org/w/api.php?action=query&format=json&prop=imageinfo&iiprop=url|timestamp|size|sha1|extmetadata|metadata"
                     f"&iiurlwidth={width}&titles=" + urllib.parse.quote("|".join("File:" + f for f in part)))["query"]
            asked = {n["to"]: n["from"] for n in q.get("normalized", [])}
            for page in q["pages"].values():
                if page.get("imageinfo"):
                    title = page["title"]
                    INFO_AHEAD[(asked.get(title, title)[5:], width)] = page["imageinfo"][0]
        except Exception:  # noqa: BLE001
            return


def _commons_info(filename, width=None):
    if (filename, width) in INFO_AHEAD:
        return INFO_AHEAD[(filename, width)]
    extra = f"&iiurlwidth={width}" if width else ""
    t = urllib.parse.quote("File:" + filename)
    pages = _get(f"https://commons.wikimedia.org/w/api.php?action=query&format=json&prop=imageinfo"
                 f"&iiprop=url|timestamp|size|sha1|extmetadata|metadata{extra}&titles={t}")["query"]["pages"]
    return list(pages.values())[0]["imageinfo"][0]


# Commons authors sometimes write the label into the author field ("Foto: Nebojša Tejić/STA"), which made the card
# read "Photo: Foto: ...". The label is ours to add once.
CREDIT_LABEL = re.compile(r"^\s*(?:photo(?:graph(?:er)?)?|foto(?:grafie|grafia|grafo|grafin|graf)?|bild|author|auteur|autor)"
                          r"(?:\s+by)?\s*[:：]\s*", re.I)
# Commons' multilingual author template leaves its language name in front ("Français : Fonds monétaire international
# (identité du photographe non mentionnée)", audit 2026-12-01): the label goes, and the note in that language after it
LANG_LABEL = re.compile(r"^\s*(?:English|Français|Francais|Deutsch|Español|Espanol|Italiano|Nederlands|Português|Portugues|"
                        r"Polski|Svenska|Dansk|Norsk|Suomi|Čeština|Türkçe|Русский|Українська|日本語|中文|한국어)\s*[:：]\s*")


def strip_label(author):
    while CREDIT_LABEL.match(author or "") or LANG_LABEL.match(author or ""):
        if LANG_LABEL.match(author):
            author = LANG_LABEL.sub("", author, count=1)
            # the parenthesis after a language label is a note in that language, not part of the name
            author = re.sub(r"^([^(,]+?)\s*\([^)]*\)", r"\1", author, count=1)
            continue
        author = CREDIT_LABEL.sub("", author, count=1)
    return (author or "").strip()


def clean_credit(credit):
    """A stored credit line with the label once: "Photo: Foto: X, CC0" becomes "Photo: X, CC0"; an address as the
    author becomes its site ("Photo: http://www.president.gov.ua/, CC BY 4.0" is "Photo: president.gov.ua, CC BY 4.0")."""
    m = re.match(r"^(Photo|Video|Footage):\s*(.*)$", html.unescape(credit or ""), re.S)
    if not m:
        return credit or ""
    rest = strip_label(m.group(2))
    rest = re.sub(r"^https?://(?:www\.)?([^/\s,]+)[^\s,]*,?", r"\1,", rest)
    # a name followed by its address ("Senate Democrats https://www.flickr.com/photos/sdmc/") prints the name only
    rest = re.sub(r"\s*\(?https?://[^\s,)]+\)?", "", rest).strip()
    for wrong, right in AGENCY_NAMES.items():
        rest = re.sub(rf"(?i)\b{re.escape(wrong)}\b", right, rest)
    return f"{m.group(1)}: {rest}"


def edited(credit):
    """The credit with "Edited" after a CC BY licence: every card, story frame and carousel crops the photo and sets
    type over it, and CC BY 4.0 3(a)(1)(B) asks that a change be said. Other licences are returned as they are."""
    c = (credit or "").rstrip()
    if not re.search(r"\bCC BY\b", c) or re.search(r"\bEdited\.?$", c):
        return credit or ""
    return c.rstrip(".") + ". Edited"


def archive_label(kind, topic=""):
    """Every photo the desk can find is an archive photo: Commons holds no picture of today's event."""
    if kind == "scene" and topic == "Sport":
        return "Archive photo of the sport from before this event."
    return "Archive photo from before this event."


# A public-domain original can still reach Commons as a wire copy (a handout "via REUTERS", an "AP Photo"): the agency is named in the
# description or credit rather than the author field. Such a file is not used; the original from its own source is.
WIRE_COPY = re.compile(r"(?i)\b(reuters|ap photo|associated press|getty|afp|epa-efe|handout via|via (?:reuters|ap|afp|getty)|"
                       r"agence france|shutterstock|alamy|pool photo|bloomberg via)\b")
# A file whose own description says the picture was edited or composited to change insignia, flag or setting (a 2020 headshot with a
# different agency's flag photoshopped in) is not a photograph of the person in that role.
EDITED_COMPOSITE = re.compile(r"(?i)photoshop|composit(?:e|ed|ing)\b|digitally (?:altered|edited|manipulated|added|inserted)|"
                              r"(?:flag|seal|insignia|background|uniform) (?:was |were )?(?:added|edited|replaced|inserted|changed)|"
                              r"(?:added|inserted|replaced|swapped) (?:the |a )?(?:flag|seal|insignia|background)")
# A permission text that demands a credit with a live link ("credit www.example.com with an active link") cannot be met on a card or a
# video frame: the file is not used.
LINK_CREDIT = re.compile(r"(?i)active (?:hyper)?link|must (?:include a )?(?:hyper)?link|(?:with|via) a (?:live |clickable |working )?(?:hyper)?link|"
                         r"hyperlink(?:ed)? (?:to|back)|link(?:ed)? back to|a link back|backlink")
NON_COMMERCIAL = re.compile(r"(?i)non-?\s?commercial|not for commercial|no commercial use")


def photo_verdict(info):
    """(ok, credit, why, creator, licence) for one Commons imageinfo: reuse needs a free licence and no agency in author,
    credit, attribution or EXIF copyright. `why` names the rule that failed (empty when ok); creator and licence are what
    Commons says now, whether or not the file passes, so a stored credit can be compared with them (photometa.truth)."""
    meta = info.get("extmetadata", {})
    lic = meta.get("LicenseShortName", {}).get("value", "").strip()
    artist = strip_label(re.sub(r"<[^>]+>", "", meta.get("Artist", {}).get("value", "")))
    exif = " ".join(str(m.get("value", "")) for m in (info.get("metadata") or []) if m.get("name") in ("Copyright", "Artist"))
    credit_line = re.sub(r"<[^>]+>", "", meta.get("Credit", {}).get("value", ""))
    attribution = re.sub(r"<[^>]+>", "", meta.get("Attribution", {}).get("value", ""))
    terms = " ".join(meta.get(k, {}).get("value", "") for k in ("License", "UsageTerms", "LicenseUrl"))
    cats = re.sub(r"<[^>]+>", "", meta.get("Categories", {}).get("value", ""))
    who = creator(artist) or "Wikimedia Commons"
    why = ""
    if re.search(r"\b(SA|NC|ND)\b", lic) or re.search(r"(?i)by-(sa|nc|nd)\b", lic):
        why = f"licence {lic!r} is ShareAlike, NonCommercial or NoDerivatives"
    elif not OK_LICENCES.match(lic):
        why = f"licence {lic!r} is not CC0, public domain or CC BY"
    elif US_ONLY.search(terms) or US_ONLY_CAT.search(cats):
        why = "public domain in the United States only"
    elif NON_COMMERCIAL.search(" ".join((terms, re.sub(r"<[^>]+>", " ", meta.get("ImageDescription", {}).get("value", ""))))):
        why = "a non-commercial use note"
    elif LINK_CREDIT.search(" ".join(re.sub(r"<[^>]+>", " ", meta.get(k, {}).get("value", "")) for k in ("ImageDescription", "Credit", "Attribution", "UsageTerms", "Permission", "Artist"))):
        why = "its permission text demands a credit with a live link"
    elif EDITED_COMPOSITE.search(re.sub(r"<[^>]+>", " ", meta.get("ImageDescription", {}).get("value", ""))):
        why = "an edited composite (its description says insignia or setting was changed)"
    elif WIRE_COPY.search(" ".join(re.sub(r"<[^>]+>", " ", meta.get(k, {}).get("value", "")) for k in ("ImageDescription", "Credit", "Attribution", "ObjectName"))):
        why = "wire copy (an agency is named in the description or credit)"
    elif AGENCIES.search(" ".join((artist, exif, credit_line, attribution))):
        why = "agency photo"
    else:
        said = " ".join(re.sub(r"<[^>]+>", " ", meta.get(k, {}).get("value", "")) for k in ("ImageDescription", "ObjectName", "Categories"))
        if AI_MADE.search(said):
            why = "made by AI"
    if why:
        return False, "", why, who, lic
    return True, f"Photo: {who}, {lic}, via Wikimedia Commons", "", who, lic


def photo_ok(info):
    """(ok, credit). Reuse needs a free licence and no agency in author, credit or EXIF copyright."""
    ok, credit, _, _, _ = photo_verdict(info)
    return ok, credit


LOGO_SOURCES_FILE = Path(__file__).resolve().parent / "logo_sources.json"
PD_LICENCE = re.compile(r"^(CC0(?: 1\.0)?|Public domain)$", re.I)
# A logo under a permissive free licence (Apache 2.0, MIT, BSD, CC BY; owner's decision of 7 Dec 2026) may stand on a cover when the card carries the licence's
# credit ("Logo: Nvidia, Apache 2.0"). Why: the licence grants reuse and adaptation, and the credit is its only condition;
# the credit states the licence, not the brand's consent. ShareAlike, NonCommercial and NoDerivatives stay out.
FREE_LOGO_LICENCE = re.compile(r"^(Apache(?:[- ]License)?[- ]2\.0|CC BY \d(?:\.\d)?|MIT(?: License)?|BSD(?:[- ][1-4][- ]Clause)?(?: License)?)$", re.I)


def press_kit(name):
    """The press-kit entry stored for a company ({file, url, retrieved}), or None. A logo from a brand's own press kit
    is added by hand to logo_sources.json with the kit's page and the day it was read; nothing is scraped."""
    try:
        kits = json.loads(LOGO_SOURCES_FILE.read_text()).get("press_kit", {})
    except (OSError, ValueError):
        return None
    k = kits.get(name.strip().lower())
    return k if k and k.get("file") and str(k.get("url", "")).startswith("https://") and k.get("retrieved") else None


def _homekey(home):
    return ",".join(sorted(home or ()))


def _entity_base(name, home):
    """The cache name of a company's logo and ticker: by name alone when the story has no home (as before), else by the id of the
    Wikidata entity that the story's home picks among companies of the name ("woolworths~Q607272"), read from the index the
    first lookup wrote. None when that lookup has not been made."""
    if not home:
        return _slug(name)
    try:
        qid = json.loads((CACHE / f"entity-{_slug(name)}.json").read_text()).get(_homekey(home))
    except (OSError, ValueError):
        return None
    return f"{_slug(name)}~{qid}" if qid else None


def _remember_entity(name, home, qid):
    idx = CACHE / f"entity-{_slug(name)}.json"
    try:
        got = json.loads(idx.read_text())
    except (OSError, ValueError):
        got = {}
    got[_homekey(home)] = qid
    idx.write_text(json.dumps(got))


def logo_meta(name, home=None):
    """The stored source of a company's logo: {name, file, licence, creator, source, source_url, retrieved}, or None.
    A logo is drawn only when this exists (E028). `home`: the story's country groups, which pick the company among namesakes."""
    k = press_kit(name) if name else None
    if k:
        return {"name": name, "file": k["file"], "licence": "press kit", "creator": name, "source": "press-kit",
                "source_url": k["url"], "retrieved": k["retrieved"]}
    base = _entity_base(name, home)
    if not base:
        return None
    side = CACHE / f"logo-{base}.json"
    try:
        return json.loads(side.read_text())
    except (OSError, ValueError):
        return None


def logo(name, domain="", fetch=True, home=None):
    """Path to a cached logo file, or None. A logo needs a stored source: a public-domain Commons file (its page and
    licence kept beside it) or a press-kit entry. A cached file with no stored source is not used."""
    if not name:
        return None
    CACHE.mkdir(parents=True, exist_ok=True)
    kit = press_kit(name)
    if kit:
        p = Path(__file__).resolve().parent.parent / kit["file"]
        if p.exists():
            return p
    base = _entity_base(name, home)
    for ext in ("svg", "png", "jpg", "none"):
        p = CACHE / f"logo-{base}.{ext}" if base else None
        if p and p.exists():
            if ext == "none":
                return None
            if logo_meta(name, home):
                return p
            break  # a logo cached before sources were stored: fetch it again, with its source, or go without
    if not fetch:
        return None
    try:
        if home:   # the company of the story's country among the companies of the name; cached under its entity id
            qid, label, claims, _ = company_for_story_id(name, home, domain, strict=True)
            if domain and _sites(claims) and not any(_host(u).endswith(_host(domain)) or _host(domain).endswith(_host(u)) for u in _sites(claims)):
                raise LookupError(f"Wikidata's {label!r} has another website than {domain!r}")
            _remember_entity(name, home, qid)
            base = f"{_slug(name)}~{qid}"
        else:
            label, claims = company_entity(name, domain)
            base = _slug(name)
        # a place has a population; its coat of arms is not a company logo ("Alberta", "New York" on 2026-11-27).
        # Wikidata then says nothing about the company; only the company's own site, if the copy gave it, may
        if "P1082" in claims:
            label, claims = name, {}
            if not domain:
                raise LookupError(f"{name!r} is a place on Wikidata")
        f = LOGO_FILE.get(_slug(name)) or pick_logo(label or name, claims)
        if not f:
            raise LookupError("no logo on Wikidata")
        # the same licence gate as a photo (agency, AI-made, US-only rules), then public domain, CC0 or a permissive free
        # licence whose credit the card carries (FREE_LOGO_LICENCE). Nothing is scraped from a website.
        url = _commons_info(f, width=600 if not f.lower().endswith(".svg") else None)
        ok, credit, why, who, lic = photo_verdict(url)
        free = bool(FREE_LOGO_LICENCE.match(lic)) and (ok or "is not CC0" in why)  # a free licence, and nothing else failed
        if not ok and not free:
            raise LookupError(f"logo {f!r} fails the licence check")
        if not (ok and PD_LICENCE.match(lic)) and not free:
            raise LookupError(f"logo {f!r} is {lic!r}, not public domain or a free licence")
        src = url.get("thumburl") or url["url"]
        ext = "svg" if f.lower().endswith(".svg") else "png"
        data = _get(src, raw=True)
        if ext == "svg":  # strip styles and scripts from a file we embed
            s = data.decode("utf-8", "ignore")
            s = re.sub(r"<script.*?</script>", "", s, flags=re.S)
            data = s.encode()
        p = CACHE / f"logo-{base}.{ext}"
        p.write_bytes(data)
        (CACHE / f"logo-{base}.json").write_text(json.dumps(
            {"name": name, "file": f, "licence": lic, "creator": who,
             "source": "public-domain" if PD_LICENCE.match(lic) else "free-licence", "source_url": file_page(f), "retrieved": datetime.now(timezone.utc).date().isoformat()}))
        return p
    except LookupError:  # a real miss is recorded so the next run does not ask again
        if base:
            (CACHE / f"logo-{base}.none").write_text("")
        return None
    except Exception:  # noqa: BLE001  a network error is not an answer: no logo now, ask again next run
        return None


# Wikidata exchange item -> (name shown, Google Finance suffix). Frankfurt and Xetra are one German listing.
EXCHANGES = {
    "Q82059": ("NASDAQ", "NASDAQ"), "Q13677": ("NYSE", "NYSE"), "Q171240": ("LSE", "LON"),
    "Q151139": ("Xetra", "ETR"), "Q819468": ("Xetra", "ETR"), "Q2385849": ("Euronext Paris", "EPA"),
    "Q478720": ("Euronext Amsterdam", "AMS"), "Q661834": ("SIX", "SWX"), "Q217475": ("TSE Tokyo", "TYO"),
    "Q496672": ("HKEX", "HKG"), "Q739514": ("SSE", "SHA"), "Q517750": ("SZSE", "SHE"),
    "Q495364": ("KRX", "KRX"), "Q495372": ("KRX", "KRX"), "Q818723": ("TSX", "TSE"), "Q732670": ("ASX", "ASX"),
}
GOOGLE_SUFFIX = {name: suffix for name, suffix in EXCHANGES.values()}
SYMBOL = re.compile(r"^[A-Z0-9][A-Z0-9.\-]{0,9}$")
# what may follow the company name in Wikidata's label: "Apple Inc." is Apple, "Apple Music" is not
# words a company's full name adds to the short one ("Meta Platforms", "Samsung Electronics"); anything else
# ("Interactive Studios", "Music") names a part or a product of it
GENERIC_TAIL = re.compile(r"^[\s,.]*(platforms|technologies|technology|electronics|airways|airlines|motors|"
                          r"motor company|systems|industries|energy|pharmaceuticals|entertainment|labs|financial|"
                          r"inc|corp|corporation|group|holdings?|plc|ltd|limited|co|company|ag|se|sa|nv|[.,&\s])+$", re.I)
LEGAL_FORM = re.compile(r"^[\s,.]*(inc|incorporated|corp|corporation|plc|ltd|limited|llc|ag|se|nv|sa|"
                        r"co|company|group|holdings?|spa|ab|asa|oyj|kk|\s|[.,&])*$", re.I)


def _starts_after(snak, day):
    """True when a P580 start-time snak is later than `day` (YYYY-MM-DD), or is not a readable date."""
    t = (snak.get("datavalue", {}).get("value") or {}).get("time", "") if isinstance(snak.get("datavalue", {}).get("value"), dict) else ""
    m = re.match(r"^\+(\d{4}-\d{2}-\d{2})", t.replace("-00", "-01"))
    return not m or m.group(1) > day


DIRECTORIES = {"NASDAQ": "https://www.nasdaqtrader.com/dynamic/symdir/nasdaqlisted.txt",
               "NYSE": "https://www.nasdaqtrader.com/dynamic/symdir/otherlisted.txt"}


def us_directory(fetch=True):
    """{(exchange, symbol): security name} of what NASDAQ and NYSE list today, from Nasdaq Trader's public
    symbol directory (refreshed daily), or None when it cannot be read. Wikidata does not know a company
    went private: on 2026-11-26 it still gave Denny's NASDAQ: DENN, ten months after the delisting."""
    out = {}
    for ex, url in DIRECTORIES.items():
        f = CACHE / f"listing-{ex.lower()}.txt"
        try:
            if not f.exists() or datetime.now().timestamp() - f.stat().st_mtime > 86400:
                if not fetch:
                    return None
                f.write_bytes(_get(url, raw=True))
            lines = f.read_text("utf-8", "ignore").splitlines()[1:]
        except Exception:  # noqa: BLE001  without the directory a US ticker cannot be confirmed
            return None
        for line in lines:
            cols = line.split("|")
            if len(cols) < 3 or line.startswith("File Creation"):
                continue
            if ex == "NYSE" and cols[2] != "N":
                continue  # otherlisted also holds NYSE American, Arca and Cboe names
            for sym in {cols[0], cols[3] if ex == "NYSE" and len(cols) > 3 else cols[0]}:
                out[(ex, sym)] = cols[1]
    return out


def pick_ticker(name, label, claims, directory=None):
    """{"exchange", "symbol"} when the company has exactly one current listing on a major exchange, else None.

    Listings that ended (P582), are deprecated or have not started are ignored. NASDAQ and NYSE listings must
    also be in `directory` (what the exchanges list now); other exchanges need a Wikidata reference. If Wikidata marks one or more listings
    preferred, only those count; the same symbol on Frankfurt and Xetra is one listing. Two listings and
    no preferred one is ambiguity, and a wrong ticker is worse than none."""
    low = (label or "").lower()
    rest = low.replace(name.lower(), "", 1) if name.lower() in low else None
    if rest is None or not LEGAL_FORM.match(rest):
        return None
    rows = {}
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    for c in claims.get("P414", []):
        q = c.get("qualifiers", {})
        ex = c.get("mainsnak", {}).get("datavalue", {}).get("value", {})
        qid = ex.get("id") if isinstance(ex, dict) else None
        if c.get("rank") == "deprecated" or "P582" in q or qid not in EXCHANGES:
            continue
        if any(_starts_after(x, today) for x in q.get("P580", [])):
            continue
        us = EXCHANGES[qid][0] in DIRECTORIES
        if not us and not c.get("references"):
            continue  # an unsourced Wikidata edit is not enough outside the US, where nothing else confirms it
        syms = {x["datavalue"]["value"] for x in q.get("P249", []) if "datavalue" in x}
        if len(syms) != 1:
            return None  # a listing with no symbol, or two, cannot be shown honestly
        sym = syms.pop()
        if not isinstance(sym, str) or not SYMBOL.match(sym):
            return None
        key = (EXCHANGES[qid][0], sym)
        # a US listing counts only while the exchange itself lists that symbol under this company's name
        if us and (directory is None or name.lower() not in directory.get(key, "").lower()):
            continue
        rows[key] = rows.get(key, False) or c.get("rank") == "preferred"
    if any(rows.values()):
        rows = {k: v for k, v in rows.items() if v}
    if len(rows) != 1:
        return None
    (exchange, symbol), = rows
    return {"exchange": exchange, "symbol": symbol}


def ticker(name, fetch=True, home=None):
    """{"exchange": "NASDAQ", "symbol": "NVDA"} for a listed company, else None.

    Uses the entity the logo lookup resolves, label check included. A private company, an ambiguous
    listing or a failed lookup gives None. Answers are cached for a week, not forever like logos: a company
    lists (Anthropic, 2026-11-19) and delists. A cached US ticker is checked against the exchange's own
    directory on every read, so a delisting stops it at once. Only a definite answer is cached, so an outage
    is retried."""
    if not name:
        return None
    CACHE.mkdir(parents=True, exist_ok=True)
    base = _entity_base(name, home)
    if base is None and home and fetch:   # the first lookup for this home: which company of the name is it
        try:
            qid, _, _, _ = company_for_story_id(name, home, strict=True)
            _remember_entity(name, home, qid)
            base = f"{_slug(name)}~{qid}"
        except LookupError:
            return None   # a name shared by several companies, none of the story's country: no ticker
        except Exception:  # noqa: BLE001  network trouble is not an answer
            return None
    if base is None:
        return None
    hit, miss = CACHE / f"ticker-{base}.json", CACHE / f"ticker-{base}.none"
    week = datetime.now().timestamp() - 7 * 86400
    if hit.exists() and hit.stat().st_mtime > week:
        found = json.loads(hit.read_text())
        if found["exchange"] not in DIRECTORIES:
            return found
        names = us_directory(fetch)
        return found if names and name.lower() in names.get((found["exchange"], found["symbol"]), "").lower() else None
    if (miss.exists() and miss.stat().st_mtime > week) or not fetch:
        return None
    try:
        label, claims = company_entity(name) if not home else company_for_story(name, home)[:2]
    except LookupError:
        miss.write_text("")
        return None
    except Exception:  # noqa: BLE001  network trouble is not an answer
        return None
    directory = us_directory()
    if directory is None:
        return None
    found = pick_ticker(name, label, claims, directory)
    (miss if found else hit).unlink(missing_ok=True)  # the fresh answer replaces an expired one of the other kind
    if found:
        hit.write_text(json.dumps(found))
    else:
        miss.write_text("")
    return found


LISTINGS = Path(__file__).with_name("listings.json")  # company name -> its own listing and the source that proves it


@functools.lru_cache(maxsize=1)
def _listings():
    return {n.casefold(): {"exchange": r["exchange"], "symbol": r["symbol"]}
            for name, r in json.loads(LISTINGS.read_text())["companies"].items() for n in [name, *r.get("also", [])]}


def listing(name):
    """The company's own listing from the table, or None. A ticker found on an article says nothing about another name on
    it, and a lookup can return a subsidiary or a delisted line (/c/microsoft/ showed AMZN, "Foxconn" had FIH Mobile's
    code, 28 Dec 2026), so only the table is shown."""
    row = _listings().get((name or "").strip().casefold())
    return dict(row) if row else None


def proven(name, t):
    """`t` when it is the listing the table has for `name`, else None."""
    row = listing(name)
    return t if row and t and (t.get("exchange"), t.get("symbol")) == (row["exchange"], row["symbol"]) else None


def google_finance_url(t):
    """The Google Finance page of a ticker, or '' for an exchange whose Google code is not in the map."""
    suffix = GOOGLE_SUFFIX.get((t or {}).get("exchange", ""))
    if not suffix or not SYMBOL.match((t or {}).get("symbol", "")):
        return ""
    return f"https://www.google.com/finance/quote/{urllib.parse.quote(t['symbol'])}:{suffix}"


def ticker_text(t):
    """"NASDAQ: NVDA", or '' for no ticker."""
    return f"{t['exchange']}: {t['symbol']}" if t else ""


def photo(person, fetch=True):
    """(path, credit) for a person's Commons photo, or (None, "")."""
    if not person:
        return None, ""
    CACHE.mkdir(parents=True, exist_ok=True)
    p, c, miss = (CACHE / f"photo-{_slug(person)}.jpg", CACHE / f"photo-{_slug(person)}.txt",
                  CACHE / f"photo-{_slug(person)}.none")
    if p.exists() and c.exists():
        return p, c.read_text()
    if miss.exists() or not fetch:
        return None, ""
    try:
        _, claims = _entity(person)
        files = [x["mainsnak"]["datavalue"]["value"] for x in claims.get("P18", []) if "datavalue" in x["mainsnak"]]
        # the lead image may be an agency shot; the person's Commons category often holds a free one
        cats = [x["mainsnak"]["datavalue"]["value"] for x in claims.get("P373", []) if "datavalue" in x["mainsnak"]]
        for cat in cats[:1]:
            t = urllib.parse.quote("Category:" + cat)
            members = _get(f"https://commons.wikimedia.org/w/api.php?action=query&format=json&list=categorymembers"
                           f"&cmtitle={t}&cmtype=file&cmlimit=30")["query"]["categorymembers"]
            files += [m["title"][5:] for m in members if m["title"].lower().endswith((".jpg", ".jpeg", ".png"))]
        for f in files[:25]:
            info = _commons_info(f, width=PHOTO_WIDTH)
            ok, credit = photo_ok(info)
            if ok:
                download_photo(p, info, f)
                c.write_text(credit)
                return p, credit
        raise LookupError("no reusable photo")
    except Exception:  # noqa: BLE001
        miss.write_text("")
        return None, ""


# "flag" and not "flagship": Louis Vuitton's own flagship store (CC BY 2.0) was thrown out as a flag on 29 Nov
NOT_PHOTO = re.compile(r"logo|icon|wordmark|map|flag(?!ship)|diagram|chart|screenshot|interface|extension|extention|seal|"
                       r"coat of arms|signature|poster|banner|approved|official ball|match ball|"
                       # a made-up picture is not a news photo: "AI generated image of Loab" reached a Character.AI story
                       r"ai.generated|midjourney|dall.e|stable diffusion|\bflux\b|\bimagen\b|firefly|ai art|render|rendering|concept art|mockup|"
                       # a building site is not the building: the ECB tower under construction ran on a 2026 post
                       r"under construction|construction site|groundbreaking|topping.out|construction of|during construction|"
                       r"being built|demolition", re.I)
# a year before 2008 in a title is an archive scan of a place ("Capitol 1860s", "Berlaymont building 1974"); a person
# is still recognisable across the years (OLD_PORTRAIT_FROM), a street is not
OLD_TITLE = re.compile(r"(?<![\d-])(?:1\d{3}|200[0-7])s?(?!\d)")
# a photo of a topic must not put a person on a story they are not in: a search for "press conference"
# once returned the President of the United States for a story about state attorneys general
PEOPLE = re.compile(r"\b(president|minister|senator|governor|secretary|ceo|chairman|mayor|king|queen|prince|pope|"
                    r"press conference|holds|meets|meeting|speaks|speech|visit|delegation|representatives|portrait|"
                    r"interview|summit|ceremony|rally|protest|selfie|headshot|wedding|funeral|team photo|match|players?|"
                    # scenes a reader takes as part of the news: a fighter jet beside an airliner is not "an airline"
                    r"military|fighter|interception|army|navy|war|weapon|missile|police|crash|accident|fire|"
                    r"explosion|disaster|flood|riot|emergency|defen[cs]e|drone|tank|soldier|troops|air force|airbase)\b", re.I)
# a company search matches words, so "Amazon" found a parrot (Amazona aestiva); animals and plants are never the company
NATURE = re.compile(r"\b(bird|parrot|animal|species|flower|plant|tree|insect|fish|mammal|reptile|wildlife|zoo|"
                    r"forest|river|mountain|amazona|rainforest|fungi|fungus|yeast|bacteria|moss|lichen|mushrooms?)\b|\([A-Z][a-z]+ [a-z]+\)")
# a place the story does not name moves the news somewhere else: Taiwan's air defence on a Kuwait story,
# an Irish copper mine on a Latin America story, another airline's jet on a Heathrow story
PLACES = re.compile(r"\b(afghanistan|albania|algeria|argentina|armenia|australia|austria|azerbaijan|bahrain|bangladesh|"
                    r"belarus|belgium|bolivia|bosnia|brazil|bulgaria|cambodia|cameroon|canada|chile|china|colombia|"
                    r"croatia|cuba|cyprus|czech|denmark|ecuador|egypt|estonia|ethiopia|finland|france|georgia|germany|"
                    r"ghana|greece|hungary|iceland|india|indonesia|iran|iraq|ireland|israel|italy|japan|jordan|"
                    r"kazakhstan|kenya|korea|kuwait|latvia|lebanon|libya|lithuania|luxembourg|malaysia|mexico|morocco|"
                    r"netherlands|holland|zealand|nigeria|norway|oman|pakistan|palestine|gaza|peru|philippines|poland|"
                    r"portugal|qatar|romania|russia|saudi|serbia|singapore|slovakia|slovenia|spain|sweden|switzerland|"
                    r"syria|taiwan|thailand|tunisia|turkey|ukraine|emirates|uae|dubai|abu dhabi|britain|england|"
                    r"scotland|wales|venezuela|vietnam|yemen|zimbabwe|cork|dublin|paris|berlin|munich|frankfurt|"
                    r"madrid|rome|milan|tokyo|beijing|shanghai|hong kong|shenzhen|seoul|taipei|moscow|kyiv|istanbul|"
                    r"tehran|riyadh|doha|cairo|mumbai|delhi|sydney|toronto|vancouver|chicago|texas|california|"
                    r"florida|middle east|africa|asia|europe|latin america|south america)\b", re.I)
# museum objects and artworks are never a company's news photo
ART = re.compile(r"\b(museum|painting|textile|fragment|sculpture|statue|artwork|exhibit|exhibition|mosaic|fresco|"
                 r"manuscript|engraving|century|bce|ce|antique|ancient|relic|tapestry)\b", re.I)
# fans, visitors and passers-by are people the story is not about
CROWD = re.compile(r"\b(fan|fans|crowd|cosplay|cosplayer|visitors?|audience|attendees?|man|woman|men|women|girl|boy|"
                   r"people|person|kids?|child|children|queue|line outside|selfie)\b", re.I)
# a show at a venue is not the venue: "One Direction - Lincoln Financial Field" ran on an Eagles result (2026-11-27)
EVENT = re.compile(r"\b(concerts?|tour|live|festival|gig|performing|performance|show|stage|fireworks|wedding|halftime|"
                   r"rally|ceremony|parade|wrestlemania|exhibition match)\b", re.I)
FACE = re.compile(r"cropped|crop\b|portrait|official|headshot", re.I)
# What a company photo may show: the company's own premises or its own sign. A file that only carries the name
# shows whatever the uploader liked: an Nvidia graphics card from 2008 on a credit-rating story, a FIFA
# merchandise truck on a FIFA data-breach story, a "biggest fan" on a Rockstar union vote.
PREMISES = re.compile(r"\b(headquarters?|hq|head ?office|offices?|campus|building|tower|plant|factory|works|lobby|reception|atrium|"
                      r"showroom|interior|"
                      r"refinery|store|shop|flagship|branch|sign|signage|entrance|exterior|facade|fa\u00e7ade|depot|"
                      r"terminal|warehouse|fulfil+ment cent(?:er|re)|data cent(?:er|re))\b", re.I)
# an airline's or a planemaker's news is about its aircraft, and a photo of its own jet names the company
AIRCRAFT = re.compile(r"\b(boeing|airbus|embraer|bombardier|atr|a3\d\d|7[0-8]7|aircraft|airliner|jet)\b", re.I)
AIR_COMPANY = re.compile(r"\b(air|airlines?|airways|aviation|aerospace|boeing|airbus|embraer)\b", re.I)
PEOPLE_ART = re.compile(r"guilty|convicted|impeach|sign|poster|banner|placard|mural|cartoon|caricature|meme|graffiti|"
                        r"effigy|mask|costume|parody|protest|rally|march|vote|ballot|campaign|sticker|flag", re.I)
GROUP = re.compile(r"\b(with|and|meets|meeting|delegation|visit|group|team|family|ceremony|summit|tweet|notes|"
                   r"endorsed|cartoon|meme|caricature|parody|drawing|illustration|graffiti|mural|protest|sign|"
                   r"trump|biden|putin|xi|modi|obama|harris|vance|zuckerberg|bezos|gates|altman|musk|huang|"
                   r"nadella|pichai|amodei|hassabis)\b|[A-Z][a-z]+-[A-Z][a-z]+", re.I)
WORD_ = re.compile(r"[a-z][a-z0-9]+")

# Company names that are also a river, a fruit, a bird, a planet or a shape. A Commons search for the bare name
# finds the other thing ("Amazon" found a parrot, Amazona aestiva), so a file for one of these must show the
# company's side in its own title.
AMBIGUOUS = frozenset({"amazon", "apple", "shell", "oracle", "jaguar", "puma", "mercury", "corona", "delta", "target",
                       "square", "block", "meta", "alphabet", "visa", "uber", "orange", "gap", "ford", "lotus", "snap",
                       "nest", "mars", "sap"})
CORP_WORDS = re.compile(r"\b(headquarters|hq|offices?|stores?|storefront|buildings?|towers?|campus|warehouses?|"
                        r"fulfil+ments?|distribution|signage|sign|trucks?|vans?|aircraft|airliners?|planes?|jets?|"
                        r"data ?cent(?:er|re)s?|factory|showroom|dealership|inc|corp|corporation|ag|plc|ltd|gmbh|llc)\b", re.I)
# the word after a title-case company name that turns it back into a river, a fruit, a place or an animal
WRONG_SENSE = frozenset({"river", "rainforest", "basin", "forest", "jungle", "parrot", "parrots", "tree", "trees",
                         "orchard", "pie", "fruit", "blossom", "blossoms", "juice", "cider", "seed", "seeds", "beach",
                         "island", "islands", "lake", "bay", "valley", "desert", "bird", "birds", "cat", "cats", "virus",
                         "del", "heights", "rapids", "falls", "delta", "peninsula", "bridge"})


def company_context(name, subject):
    """True when a Commons file name `name` can be a photo of the company `subject`, not of what else the word means.

    Words that are only a company some of the time need proof in the title: a corporate word (headquarters, store,
    warehouse, Inc, aircraft ...), or the name in title case leading the title and not followed by a river, fruit
    or other word that gives the other sense."""
    sub = (subject or "").strip()
    if sub.lower() not in AMBIGUOUS:
        return True
    if CORP_WORDS.search(name):
        return True
    if len(sub) <= 3:  # "SAP" is too short to trust a title that merely starts with it
        return False
    for form in dict.fromkeys((sub, sub.capitalize())):  # "SAP" leads a title as "Sap"
        m = re.match(re.escape(form) + r"(?![A-Za-z0-9])[\W_]*([A-Za-z]*)", name)
        if m:
            return m.group(1).lower() not in WRONG_SENSE
    return False


def _words(text):
    return {w for w in WORD_.findall((text or "").lower()) if len(w) > 2}


# Brands a stock photo can show by name. A generic "computer chip" search once put an AMD chip on an Nvidia
# story; a photo whose title or description names a company the story does not name is somebody else's news.
BRANDS = re.compile(r"\b(amd|radeon|ati|intel|nvidia|geforce|qualcomm|snapdragon|tsmc|samsung|apple|iphone|ipad|macbook|"
                    r"google|pixel|microsoft|xbox|windows|meta|facebook|instagram|whatsapp|amazon|alexa|kindle|tesla|"
                    r"spacex|starlink|openai|chatgpt|anthropic|huawei|xiaomi|sony|playstation|nintendo|lg|dell|hp|"
                    r"lenovo|asus|acer|ibm|oracle|cisco|broadcom|arm|micron|sk hynix|asml|boeing|airbus|ford|gm|"
                    r"toyota|volkswagen|vw|bmw|mercedes|audi|porsche|byd|nissan|honda|hyundai|kia|ferrari|uber|lyft|"
                    r"netflix|disney|spotify|tiktok|bytedance|alibaba|tencent|baidu|walmart|costco|target|nike|adidas|"
                    r"coca-cola|pepsi|mcdonald's|starbucks|shell|bp|exxon|chevron|aramco|jpmorgan|goldman|"
                    r"morgan stanley|citi|hsbc|barclays|ubs|deutsche bank|visa|mastercard|paypal)\b", re.I)


def _flat(text):
    """Letters and digits only, one space between, accents folded: "Kim Jong-un" and "Kim Jong Un" are one name, and so
    are "Hernández" and "Hernandez". Commons titles hyphenate and transliterate however the uploader liked."""
    return " ".join(re.findall(r"[a-z0-9]+", _fold(text).lower()))


def phrase_in(name, text):
    """The whole name, as a phrase, in a file name or title ("Rockstar Games", not "rockstar" in another word).
    Hyphens, dots and accents do not count: the search for "Kim Jong Un" found 50 files and every one of the 11 of them
    that name him as "Kim Jong-un" was thrown out for not carrying the phrase."""
    n = _flat(name)
    return bool(n) and re.search(r"(?<![a-z0-9])" + re.escape(n) + r"(?![a-z0-9])", _flat(text)) is not None


# capitalised words that open or sit inside a headline without naming anything
NOT_NAMES = {
    "the", "this", "that", "with", "from", "after", "global", "new", "says", "report", "reports", "monday", "tuesday",
    "wednesday", "thursday", "friday", "saturday", "sunday", "january", "february", "march", "april", "june", "july",
    "august", "september", "october", "november", "december", "german", "american", "african", "asian", "indian",
    "mexican", "european", "korean", "arab", "south", "north", "east", "west", "first", "second", "latest", "what",
    "why", "how", "who", "will", "here", "more", "most", "over", "under", "into", "amid", "still", "just"}
PROPER = re.compile(r"^(?:[A-Z][A-Za-z0-9'’]*|\d+[A-Za-z][A-Za-z0-9]*)$")


def headline_names(headline, skip=()):
    """Proper names a headline carries, in order: runs of capitalised words ("Hugging Face") and single names
    of four letters or more ("Ibiza", "1Password"). The word that opens the sentence only counts inside a longer
    run or with a digit or inner capital, since "Global stocks rally" names nothing. Names in `skip` (the person
    and company already tried) and nationality adjectives are left out."""
    skipped = {x.lower() for x in skip if x}
    runs, cur = [], []

    def flush():
        if cur:
            runs.append(list(cur))
            cur.clear()
    for i, raw in enumerate(re.findall(r"\S+", headline or "")):
        w = re.sub(r"['’]s$", "", raw.strip("'\"‘’“”.,:;!?()[]"))
        ok = (bool(PROPER.match(w)) and w.lower() not in NOT_NAMES and not re.search(r"(?:ese|ish|ian|ean)$", w.lower())
              and "-" not in w)
        if ok:
            cur.append((i, w))
        else:
            flush()
        if raw[-1:] in ",;:" or raw.endswith(("'s", "’s")):
            flush()
    flush()
    out = []
    for run in runs:
        words = [w for _, w in run]
        name = " ".join(words)
        if len(words) == 1:
            w = words[0]
            sentence_start = run[0][0] == 0
            marked = bool(re.search(r"\d", w)) or bool(re.search(r"[a-z][A-Z]", w))
            if len(w) < 4 or (sentence_start and not marked):
                continue
        if name.lower() in skipped or any(name.lower() in x or x in name.lower() for x in skipped) or name in out:
            continue
        out.append(name)
    return out


def is_human(name):
    """True when Wikidata's top hit for `name` is a person; a lookup that fails counts as one, which skips the name."""
    try:
        _, claims = _entity(name)
        return any(c.get("mainsnak", {}).get("datavalue", {}).get("value", {}).get("id") == "Q5"
                   for c in claims.get("P31", []))
    except Exception:  # noqa: BLE001
        return True


# words of a portrait's file name that are not part of the name
_PORTRAIT_WORDS = {"official", "portrait", "photo", "photograph", "image", "crop", "cropped", "president", "presidential",
                   "minister", "prime", "senator", "secretary", "governor", "chairman", "chair", "ceo", "file"}


def person_named(file_, text):
    """True when the person a portrait's file name gives ("Donald Trump official portrait.jpg") is named anywhere in `text`
    (headline, dek or report): by surname or by any name word of four letters or more. The audit held a story that named
    Trump in its headline for 'a person the story does not name' (2026-12-01-2303-1)."""
    stem = re.sub(r"\.\w+$", "", file_ or "")
    run = []
    for raw in re.findall(r"[^\W\d_][\w'\u2019.-]*|[,;:(\[]|\d+", stem):
        if re.match(r"[A-Z\u00C0-\u00DE]", raw) and raw.lower() not in _PORTRAIT_WORDS:
            run.append(raw)
        elif run:
            break
    low = (text or "").lower()
    # a surname match is not enough when the text gives that surname to someone else ("Alice Huang" under a photo of
    # Jensen Huang, 2 Dec 2026): the face is read as the other person's
    # any later word of the run may be the surname ("Jensen Huang Stanford 2026"): each is checked
    if len(run) >= 2 and any(namesake(run[0], w, text, name_words=run) for w in run[1:] if len(w) >= 3):
        return False
    return any(len(w) >= 4 and re.search(r"(?<![a-z])" + re.escape(w.lower().rstrip(".")) + r"(?![a-z])", low) for w in run)


_NAME_TITLES = {"ceo", "chief", "president", "chairman", "chairwoman", "chair", "founder", "boss", "executive", "mr", "ms",
                "mrs", "dr", "sir", "dame", "billionaire", "cfo", "coo", "cto", "senator", "sen", "rep", "governor", "gov",
                "minister", "premier", "judge", "justice", "general", "gen", "king", "queen", "prince", "princess", "pope"}


SUFFIXES = {"jr", "sr", "ii", "iii", "iv"}
_SUFFIX = r"(?:Jr|Sr|JR|SR|II|III|IV)\b\.?"
# a word after a surname that makes a company, product or place of it, not a given name ("Trump Media", "Trump Tower")
_SURNAME_NOUNS = {"media", "account", "accounts", "tower", "towers", "organization", "organisation", "foundation", "group",
                  "university", "hotel", "hotels", "golf", "tariff", "tariffs", "administration", "family", "trust", "card",
                  "gold", "brothers", "company", "corp", "inc", "industries", "mobile", "kennedy", "airlines", "bank",
                  "holdings", "capital", "partners", "motors", "labs", "foods", "hospital", "stadium", "school", "hall"}
_NOT_GIVEN = _NAME_TITLES | {"jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "sept", "oct", "nov", "dec",
                             "monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday", "january",
                             "february", "march", "april", "june", "july", "august", "september", "october", "november",
                             "december", "said", "says", "will", "has", "had", "was", "is"}


def split_name(name):
    """(first, last, suffix) of a person's name: "Donald Trump Jr." is ("Donald", "Trump", "Jr."), "Kim Jong Un" is
    ("Kim", "Un", ""). The surname is the last word that is not a generational suffix."""
    words = (name or "").split()
    suffix = words.pop() if len(words) > 2 and words[-1].rstrip(".").lower() in SUFFIXES else ""
    return (words[0] if words else ""), (words[-1] if words else ""), suffix


def namesake(first, last, text, name_words=()):
    """The other person's name ("Alice Huang") when `text` puts a different given name before the surname `last`, puts a
    given name after it ("Huang Wei", surname first), or names only the Junior or Senior ("Donald Trump Jr."), and never
    names `first last` itself, else ''. A possessive, a title or a company before the surname ("Nvidia's Huang",
    "CEO Huang") points at the same person."""
    text = text or ""
    words = {w.lower().rstrip(".") for w in name_words}
    # a Junior or Senior is another person than the one who shares their name; "Trump Jr. said" is no mention of the father
    if not words & SUFFIXES:
        mine = list(re.finditer(rf"\b{re.escape(first)}\s+(?:[A-Z]\.\s+)?{re.escape(last)}\b(?!\s*,?\s+{_SUFFIX})", text))
        juniors = list(re.finditer(rf"\b(?:{re.escape(first)}\s+(?:[A-Z]\.\s+)?)?{re.escape(last)}\s*,?\s+({_SUFFIX})", text))
        if juniors and not mine:
            return f"{first} {last} {juniors[0].group(1).rstrip('.')}."
    if re.search(rf"\b{re.escape(first)}\s+(?:[A-Z]\.\s+)?{re.escape(last)}\b", text):
        return ""
    for m in re.finditer(rf"\b([A-Z][a-z][\w'’-]*)\s+{re.escape(last)}\b", text):
        word = m.group(1)
        if (word == first or re.search(r"['’]s?$", word) or word.split("-")[-1].lower() in _NAME_TITLES
                or BRANDS.fullmatch(word) or PLACES.fullmatch(word.lower())
                # part of the person's own name ("Chris Van Hollen": the run before "Hollen" is "Van")
                or word.lower() in {w.lower() for w in name_words}):
            continue
        # a company or place before the surname reads as context ("Nvidia Huang", "Taiwan's Huang"): only a word that
        # looks like a given name counts, i.e. one the text never uses as a name on its own elsewhere
        if re.search(rf"\b{re.escape(word)}\b(?!\s+{re.escape(last)})", text):
            continue
        return f"{word} {last}"
    # surname first ("Huang Wei, Nvidia supplier, is arrested", "Huang Xin charged"): a capitalised word straight after the
    # surname that the text never uses on its own is a given name, and the surname is theirs, not the face's
    for m in re.finditer(rf"\b{re.escape(last)}\s+([A-Z][a-z][\w'’-]*)\b", text):
        word = m.group(1)
        low = word.lower()
        if (word == first or low in _SURNAME_NOUNS or low in _NOT_GIVEN or low in {w.lower() for w in name_words}
                or BRANDS.fullmatch(word) or PLACES.fullmatch(low) or re.search(r"['’]s?$", word)
                or re.search(rf"\b{re.escape(word)}\b(?!.{{0,3}}$)", text.replace(m.group(0), " ", 1))):
            continue
        return f"{last} {word}"
    return ""


def surname_named(person, text):
    """True when `text` names the person: the whole name, or the surname as a whole word. A surname of three letters or
    fewer ("Un", "Ng", "Xi", "Li") counts only capitalised and whole, and a middle name or given name alone never counts:
    the audit tested "un" inside "under" and "ng" inside every "-ing" (2 Dec 2026, Kim Jong Un, Leo Ng)."""
    person, text = _fold(person), _fold(text)  # "Sánchez" in a headline is "Sanchez" in a file name, and the other way round
    first, last, _ = split_name(person)
    if not last:
        return False
    full = r"\s+".join(re.escape(w) for w in person.replace(".", " ").split())
    if re.search(rf"(?<![\w]){full}(?![\w])", text.replace(".", " "), re.I):
        return True
    if len(last) <= 3:
        # a short surname must be capitalised and whole; a longer name's other words ("Kim" for Kim Jong Un) may stand for it
        return any(re.search(rf"(?<![\w]){re.escape(w)}(?![\w])", text)
                   for w in [last] + [x for x in person.split()[:-1] if len(x) >= 3 and len(person.split()) >= 3
                                      and x.rstrip(".").lower() not in SUFFIXES])
    return bool(re.search(rf"(?<![\w]){re.escape(last)}(?![\w])", text, re.I))


def foreign_brand(text, allow, own=""):
    """The first brand or place named in `text` that `allow` (headline and subject) does not name, or ''.

    When the file names the story's own company (`own`), brands beside it are context: "Norse Atlantic
    Airways Boeing 787" is Norse's own aircraft, not a Boeing story."""
    allowed = (allow or "").lower()
    if not text:
        return ""
    # a photo of the subject itself (the ECB tower in Frankfurt, Norse's own Boeing) carries its place and
    # maker as context; only a photo of something else must not name another place or brand
    if own and _words(own) and _words(own) <= _words(text):
        return ""
    from . import relevance  # imported here: relevance imports this module
    for m in PLACES.finditer(text):
        word = m.group(1).lower()
        # a city inside a country the story names is the same place: Tokyo on a story about Japan (2026-12-02-0420-1)
        if not re.search(r"\b" + re.escape(word) + r"\b", allowed) and not (relevance.countries(word) & relevance.countries(allow)):
            return m.group(1)
    for m in BRANDS.finditer(text):
        # Italian "dell'Accademia" is a preposition, not Dell (a Netflix story held for a Florence academy's photo)
        if re.match(r"['\u2019][a-z]", text[m.end():m.end() + 2]) and not text[m.end():m.end() + 2].lower().endswith("s"):
            continue
        if not re.search(r"\b" + re.escape(m.group(1).lower()) + r"\b", allowed):
            return m.group(1)
    return ""


# Teams whose kit or badge puts an athlete on the wrong side: a Packers jersey on a Steelers article. A photo whose title,
# description or Commons categories name a team that the article does not name is somebody else's team.
TEAMS = re.compile(
    r"\b(cardinals|falcons|ravens|bills|panthers|bears|bengals|browns|cowboys|broncos|lions|packers|texans|colts|jaguars|chiefs|"
    r"raiders|chargers|rams|dolphins|vikings|patriots|saints|giants|jets|eagles|steelers|49ers|seahawks|buccaneers|titans|commanders|"
    r"redskins|celtics|nets|knicks|76ers|sixers|raptors|bulls|cavaliers|pistons|pacers|bucks|hawks|hornets|heat|magic|wizards|"
    r"nuggets|timberwolves|thunder|trail blazers|jazz|warriors|clippers|lakers|suns|kings|mavericks|rockets|grizzlies|pelicans|spurs|"
    r"arsenal|aston villa|bournemouth|brentford|brighton|burnley|chelsea|crystal palace|everton|fulham|leeds|leicester|liverpool|"
    r"manchester city|manchester united|man city|man united|newcastle|nottingham forest|southampton|sunderland|tottenham|spurs|"
    r"west ham|wolves|wolverhampton|bayern|dortmund|leverkusen|leipzig|real madrid|barcelona|atletico|sevilla|valencia|villarreal|"
    r"juventus|inter milan|ac milan|napoli|roma|lazio|atalanta|psg|paris saint-germain|ajax|benfica|porto|celtic|rangers|"
    r"ferrari|mercedes|red bull|mclaren|aston martin|alpine|williams|haas|sauber|audi|cadillac|racing bulls|alphatauri|renault)\b", re.I)


def foreign_team(text, allow):
    """The first team named in `text` that `allow` (the article's own words) does not name, or ''."""
    allowed = (allow or "").lower()
    for m in TEAMS.finditer(text or ""):
        if not re.search(r"\b" + re.escape(m.group(1).lower()) + r"\b", allowed):
            return m.group(1)
    return ""


# Words that make a capitalised run in a file title an organisation or a place: "Virginia Tech", "Fisherman's Wharf",
# "New York Stock Exchange". A photo of one of them on a story that does not name it is somebody else's news.
ORG_CUE = {"university", "college", "institute", "school", "hospital", "stadium", "museum", "cathedral", "church",
           "wharf", "merch", "tech", "unc", "mit", "exchange", "campus", "academy", "airport", "pier"}


def foreign_names(title, allow):
    """The first organisation or place named in a file title that `allow` (headline, company, person) does not name, or ''.

    A run of capitalised words that holds one of the ORG_CUE words is taken as a name; it passes when any other
    word of the run appears in `allow` ("Heathrow Airport" on a Heathrow story), and a run of cue words alone never does."""
    allowed = _words(allow)
    run = []

    def verdict():
        words = [w for w in run if w.lower() not in ORG_CUE]
        if any(w.lower() in ORG_CUE for w in run) and not any(w.lower() in allowed for w in words if len(w) > 2):
            return " ".join(run)
        return ""
    for raw in re.findall(r"[A-Za-z0-9'’]+|[^\sA-Za-z0-9]", re.sub(r"\.(jpe?g|png)$", "", title or "", flags=re.I)):
        w = re.sub(r"['’]s$", "", raw)
        if re.match(r"^[A-Z][A-Za-z0-9]*$", w) or w.lower() in ORG_CUE and w.isupper():
            run.append(w)
            continue
        found = verdict()
        if found:
            return found
        run = []
    return verdict()


# What a story's named institution or ground may be, by its Wikidata class (P31, direct): only these get the place tier.
VENUE_TYPES = frozenset("""Q66344 Q41487 Q190752 Q1229264 Q11204 Q35749 Q637846 Q375928 Q11691 Q192350 Q327333 Q483110
Q1154710 Q1076486 Q641226 Q484652 Q245065 Q1137809 Q2977 Q16831714 Q43229 Q7188 Q1752346 Q1371037 Q3887 Q17149090
Q33506 Q207694 Q24354 Q1060829 Q15265344 Q2526255 Q14350 Q1774898 Q1262438 Q189445 Q37002670 Q748720 Q1752939""".split())
# a club's own photo is its ground: P115, home venue
CLUB_TYPES = frozenset("Q476028 Q17156793 Q13393265 Q4498974 Q847017 Q103229495 Q20639856 Q17270000".split())


def _claim_ids(claims, prop):
    return [c["mainsnak"]["datavalue"]["value"]["id"] for c in claims.get(prop, []) if "datavalue" in c.get("mainsnak", {})]


# what makes an entity a place a photo can show when its class is not in VENUE_TYPES: a building, a structure or an
# organisation by any chain of "subclass of" ("capitol building", "building of public administration", "senate"): the
# fixed list missed the Berlaymont, the Capitol, the Senate and the Great Hall of the People
VENUE_ROOTS = frozenset({"Q41176", "Q811979", "Q43229"})  # building, structure, organisation
# ...except a business, a party, a band: their photos are products, rallies and concerts, not premises
BUILDING_ROOTS = frozenset({"Q41176", "Q811979"})
# ...and not a city, a region or a country: a place with a population is a skyline, not a building (the head office of
# the NHS's guidance body is "in London", and London's category gave a sculpture)
NOT_VENUE_ROOTS = frozenset({"Q4830453", "Q783794", "Q6881511", "Q7278", "Q215380", "Q2088357",
                             "Q486972", "Q56061"})
CROWD_PLACE = re.compile(r"\b(bazaar|market|souk|square|street|road|beach|festival|station|mall|plaza|promenade)\b", re.I)
VENUE_NOISE = {"building", "buildings", "headquarters", "hq", "complex", "premises", "offices", "office"}
_PARENTS = {}


def _ancestors(qids, depth=5):
    """The classes `qids` are a subclass of, through P279, to `depth` steps (cached: classes are looked up once)."""
    seen, front = set(qids), list(qids)
    for _ in range(depth):
        need = [q for q in front if q not in _PARENTS]
        for i in range(0, len(need), 50):
            ents = _get("https://www.wikidata.org/w/api.php?action=wbgetentities&format=json&props=claims"
                        f"&ids={'|'.join(need[i:i + 50])}")["entities"]
            for q in need[i:i + 50]:
                _PARENTS[q] = _claim_ids(ents.get(q, {}).get("claims", {}), "P279")
        front = [p for q in front for p in _PARENTS.get(q, []) if p not in seen]
        seen.update(front)
        if not front:
            break
    return seen


def _is_venue(claims, roots=VENUE_ROOTS):
    """True when the entity is one place or institution: its class is a venue type, or descends from one of `roots`
    (a building, a structure, an organisation that is no business); it is not itself a class ("hospital", "data
    center") and has a picture or a Commons category."""
    types = set(_claim_ids(claims, "P31"))
    if "P279" in claims or "P1082" in claims or not (claims.get("P18") or claims.get("P373")):
        return False
    if types & VENUE_TYPES and roots is VENUE_ROOTS:
        return True
    if not types:
        return False
    up = _ancestors(types)
    return bool(up & roots) and not up & NOT_VENUE_ROOTS


def venue_entity(name, exact=False):
    """(label, claims) of the institution, building or ground a story names, or (None, {}): the first of seven search
    hits whose label carries the name and which is a place or institution (see _is_venue); a club gives its home
    ground (P115). `exact`: the name is a picture query the writer made up, not a name the story prints: the label
    must be that name and nothing more, and the search tries it shorter ("Parliament House Port Moresby" is
    "Parliament House", which Wikidata describes as in Port Moresby)."""
    words = re.findall(r"[A-Za-z0-9\u00c0-\u024f'.&-]+", name)
    core = [w for w in words if w.lower() not in VENUE_NOISE] or words
    queries = list(dict.fromkeys([name, " ".join(core)] + ([" ".join(core[:k]) for k in range(len(core) - 1, 1, -1)] if exact else [])))
    # "Berlaymont building" is the Berlaymont: the word for what kind of thing it is does not have to be in the label
    want = _stems5(" ".join(core)) or _stems5(name)
    for query in queries:
        q = urllib.parse.quote(query)
        hits = _get(f"https://www.wikidata.org/w/api.php?action=wbsearchentities&format=json&language=en&type=item&limit=7&search={q}")["search"]
        ids = [h["id"] for h in hits]
        if not ids:
            continue
        said = {h["id"]: h.get("description", "") for h in hits}
        ents = _get("https://www.wikidata.org/w/api.php?action=wbgetentities&format=json&props=claims|labels&languages=en"
                    f"&ids={'|'.join(ids)}")["entities"]
        for qid in ids:
            e = ents.get(qid, {})
            label = (e.get("labels", {}).get("en") or {}).get("value", "")
            core_label = _stems5(" ".join(w for w in label.split() if w.lower() not in VENUE_NOISE)) or _stems5(label)
            # "Indian Parliament" is "Parliament of India": words compared by their first five letters
            if not want or not want <= core_label | (_stems5(said[qid]) if exact else set()):
                continue
            # a query the writer made up ("hospital building", "golf course") must name the entity and nothing else: it
            # found a metro station called "Golf Course" and an Institute of Neurosurgery's hospital
            if exact and not core_label - PLACE_GENERIC <= want | PLACE_GENERIC:
                continue
            # a bazaar, a square, a beach is photographed full of people, and nothing in a file's metadata says so: a
            # picture query never resolves to one (Tehran's Grand Bazaar on a story about the rial's record low)
            if exact and CROWD_PLACE.search(label):
                continue
            claims = e.get("claims", {})
            types = set(_claim_ids(claims, "P31"))
            if types & CLUB_TYPES:
                home = _claim_ids(claims, "P115")[:1]
                if home:
                    h = _get(f"https://www.wikidata.org/wiki/Special:EntityData/{home[0]}.json")["entities"][home[0]]
                    return (h.get("labels", {}).get("en") or {}).get("value", ""), h.get("claims", {})
                return None, {}
            if _is_venue(claims):
                return label, claims
    return None, {}


def _stems5(text):
    return {w[:5] for w in _words(text) if w not in ("of", "the")}


# words that name a country but not which building: "United States Capitol" is told apart by "Capitol"
PLACE_GENERIC = {"unite", "state", "natio", "repub", "kingd", "feder"}
# subcategories of a venue that hold views of the building itself
VIEW_CAT = re.compile(r"^(?:exterior|facade|fa\u00e7ade|aerial|views?|buildings?)\b", re.I)


def venue_files(claims, label=""):
    """The venue's Wikidata image, then the files of its Commons category (and of its exterior views) that carry its name
    (a category of the Bank of Japan also holds other Japanese banks), minus people, events and graphics."""
    own = [c["mainsnak"]["datavalue"]["value"] for c in claims.get("P18", []) if "datavalue" in c.get("mainsnak", {})]
    files = list(own)
    cat = [c["mainsnak"]["datavalue"]["value"] for c in claims.get("P373", []) if "datavalue" in c.get("mainsnak", {})]
    if cat:
        got, subs = _category(cat[0])
        for c in [c for c in subs if VIEW_CAT.search(c)][:3]:
            got += _category(c)[0]
        name = _stems5(label)
        # a building is filed as "Capitol Building (123).jpg" under "United States Capitol": the country in its label does
        # not have to be in every title, the words that tell it from other buildings do. Not for an institution: a
        # category of the Supreme Court also holds its Historical Society's building.
        distinct = (name - PLACE_GENERIC) or name
        loose = len(distinct) < len(name) and _is_venue(claims, roots=BUILDING_ROOTS)
        files += [t for t in got if phrase_in(label, t) or len(name & _stems5(t)) >= max(2, len(name))
                  or (loose and distinct <= _stems5(t))]
    # the venue's own name is not what the rules look for: "Great Hall of the People" holds the word "people" and lost every photo
    bare = {f: re.sub(r"(?<![A-Za-z0-9])" + r"[\W_]+".join(map(re.escape, re.findall(r"[A-Za-z0-9]+", label))) + r"(?![A-Za-z0-9])", " ", f, flags=re.I)
            if label else f for f in dict.fromkeys(files)}
    return [f for f, b in bare.items() if not (STRICT_NOT.search(b) or PEOPLE.search(b) or CROWD.search(b) or EVENT.search(b)
                                                or PEOPLE_ART.search(b))]


# a person's own Commons category (P373) by (subject, role): fresh_photo reads it to tell a file filed under the person
# from a namesake's. Files kept on the title alone (the name and a date, no "portrait") are checked against who they depict.
PERSON_CATS = {}
CAT_SPELLINGS = {}  # that category -> the other spellings its subcategories use
RELAXED = set()
FILE_NOISE = re.compile(r"^(?:crop(?:ped)?|edit(?:ed)?|retouched|rotated|version|v?\d+|dsc\w*|img\w*|p\d+|jpe?g|"
                        r"jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?|sep(?:t(?:ember)?)?|"
                        r"oct(?:ober)?|nov(?:ember)?|dec(?:ember)?|[a-z]?\d+[a-z]?)$", re.I)


def _bare(filename, names):
    """The title is the person's name and nothing but dates, numbers and edit marks: "Kim Jong-un (2023-09-13) 01.jpg"."""
    t = " " + _flat(re.sub(r"\.\w{2,4}$", "", filename)) + " "
    for n in sorted((_flat(x) for x in names), key=len, reverse=True):
        t = t.replace(" " + n + " ", " ")
    return not any(not FILE_NOISE.match(w) for w in t.split())


def _respelled(name, subcats):
    """Other spellings of a person's name that the subcategories of their own Commons category use: the category "Gadi Eisenkot"
    holds "Gadi Eizenkot by year" and "Portrait photographs of Gadi Eizenkot", so every portrait of him was dropped for not naming
    him and his story ran with a building (11 Dec 2026). The same number of words, one of them identical and the rest nearly so."""
    mine, out = _flat(name).split(), []
    for c in subcats:
        m = re.match(r"(?:official )?portrait(?:s| photographs?) of (.+)$", c, re.I) or re.match(r"(.+) by year$", c, re.I)
        theirs = _flat(m.group(1)).split() if m else []
        if len(theirs) == len(mine) >= 2 and theirs != mine and set(theirs) & set(mine) and all(
                difflib.SequenceMatcher(None, a, b).ratio() >= 0.8 for a, b in zip(mine, theirs)):
            out.append(m.group(1).strip())
    return list(dict.fromkeys(out))


def _nameless_crop(filename):
    """A crop whose title is an archive number and no words ("160804-D-PB383-018 (28695500081) (cropped).jpg")."""
    words = _flat(re.sub(r"\.\w{2,4}$", "", filename)).split()
    return "cropped" in words and all(FILE_NOISE.match(w) or len(re.sub(r"\d", "", w)) <= 2 for w in words)


def _category(cat):
    """([file titles], [subcategory names]) directly in a Commons category; both empty when it cannot be read."""
    t = urllib.parse.quote("Category:" + cat)
    try:
        got = _get("https://commons.wikimedia.org/w/api.php?action=query&format=json&list=categorymembers"
                   f"&cmtitle={t}&cmtype=file%7Csubcat&cmlimit=100")["query"]["categorymembers"]
    except Exception:  # noqa: BLE001  one subcategory that will not load costs its files, not the person
        return [], []
    return ([m["title"][5:] for m in got if m["title"].startswith("File:")],
            [m["title"][9:] for m in got if m["title"].startswith("Category:")])


DEMONYMS = {"american", "british", "french", "german", "chinese", "russian", "indian", "japanese", "canadian", "australian", "italian",
            "spanish", "dutch", "swedish", "korean", "brazilian", "mexican", "turkish", "israeli", "ukrainian", "polish", "irish"}
# an office a portrait may belong to from before the story's role: its title says it ("Director of National Intelligence")
PREVIOUS_OFFICE = re.compile(r"\b(former|formerly|ex-|director of (?:national )?intelligence|dni|odni|congress(?:man|woman)?|representative|"
                             r"\d{2,3}(?:st|nd|rd|th)\s*cong\w*|candidate|campaign)\b", re.I)


# a description that says the picture was altered: insignia or setting edited in ("photoshopping the CIA's flag in the background")
COMPOSITE_EDIT = re.compile(r"\b(photoshop\w*|composit\w*|superimpos\w*|digitally (?:added|inserted|altered|edited|replaced)|"
                            r"(?:flag|seal|insignia|logo|background|setting)\b[^.]{0,60}\b(?:edited|added|inserted|replaced|superimposed|pasted)|"
                            r"(?:edited|added|inserted|replaced|pasted)\b[^.]{0,30}\b(?:in|into|onto)\b[^.]{0,30}\b(?:flag|seal|insignia|background|setting)|"
                            r"using his old portrait|using her old portrait|old portrait as)\b", re.I)


def photo_evidence(info):
    """The words a Commons file says about itself: description, name, author, credit and attribution, as one string."""
    meta = info.get("extmetadata", {})
    return " ".join(re.sub(r"<[^>]+>", " ", (meta.get(k) or {}).get("value", "")) for k in
                    ("ImageDescription", "ObjectName", "Artist", "Credit", "Attribution", "Copyright"))


# a crop or edit of another Commons file: "- Cropped", "(cropped)", "(cropped 3)", "(crop)", "(edit)" in the title
CROP_TITLE = re.compile(r"\s*(?:[-\u2013]\s*)?\(?\b(?:\d+x\d+(?:\s+(?:close\s+)?cropped)?|(?:close\s+)?cropped|crop|edit|edited|restored|retouched)\b(?:\s*\d+)?\)?(?=(?:\s*\(|\.[A-Za-z0-9]+$|$))", re.I)


def parent_files(filename, info):
    """The Commons files a crop or edit comes from: its title without the "- Cropped" mark, and any file its description links
    ("cropped from [[File:...]]"). Empty for a file that is not marked as one."""
    out = []
    base, dot, ext = filename.rpartition(".")
    stripped = CROP_TITLE.sub("", base).strip(" -\u2013") if base else ""
    if stripped and stripped != base:
        out.append(stripped + dot + ext)
    desc = (info.get("extmetadata", {}).get("ImageDescription") or {}).get("value", "")
    for m in re.finditer(r"(?:wiki/|\[\[)File:([^\"'<>\]|]+\.(?:jpe?g|png|webp|tif+))", desc, re.I):
        name = urllib.parse.unquote(m.group(1)).replace("_", " ")
        if name != filename:
            out.append(name)
    return list(dict.fromkeys(out))


def is_crop(filename):
    """True when the file's title says it is a crop or edit of another file ("(cropped)", "- Cropped", "(3x4)" crops carry the word)."""
    return bool(parent_files(filename, {}))


def derivative_blocked(filename, info, depth=0):
    """True when the file is a crop or edit of another whose licence we do not take. A crop carries its own label ("CC BY 2.5") but
    the picture is the parent's, and the parent's terms bind it: "Donald Trump (29273256122) - Cropped.jpg" says CC BY 2.5, its
    parent is CC BY-SA 2.0, so the cover would be bound by ShareAlike. The stricter licence of the chain decides; a parent that
    cannot be read is no evidence either way. photo_verdict (the video code's) is called, not changed."""
    if depth > 3:
        return False
    for parent in parent_files(filename, info):
        try:
            pinfo = _commons_info(parent)
        except Exception:  # noqa: BLE001
            continue
        ok, _, why, _, _ = photo_verdict(pinfo)
        if not ok and why.startswith("licence"):
            return True
        if derivative_blocked(parent, pinfo, depth + 1):
            return True
    return False


def edited_composite(info):
    """True when the file's own description says insignia or setting were edited in. Such a picture shows a place or an office the
    person was never photographed in: the CIA's "official portrait" of John Ratcliffe is his 2020 DNI photo with the CIA's flag
    photoshopped in (its description says so). Refused wherever a photo is picked (fresh_photo, official_files); photo_verdict,
    which the video code owns, is left alone."""
    return bool(COMPOSITE_EDIT.search(photo_evidence(info)))


# portraits of an earlier office the picker offered: the cover may use one only with its subject cut out on a dark field
FORMER_OFFICE = set()


def _current_role_words(role):
    """The words of the person's role that name the office ("CIA", "director"), without the nationality."""
    return {w for w in _role_words(role or "") if w.lower() not in DEMONYMS}


def official_files(name, role=None):
    """Commons files that may show a person when no Wikidata entity fits the role the copy gave (Ratcliffe: "American
    attorney and politician" against "CIA director"): a search by the full name, keeping only titles that carry the whole name
    and say "official portrait", "official photo", "portrait" or "headshot", official ones first. A portrait of the current role
    comes first and a portrait whose title names an earlier office is refused when one of the current role exists: the 2020 DNI
    headshot put an ODNI seal behind "CIA's Ratcliffe" (the same class of error as "former CEO"). Each file still goes through
    fresh_photo's checks, the licence gate and the face/name check (templates._look)."""
    q = urllib.parse.quote(f'"{_flat(name)}" filetype:bitmap')
    got = _get(f"https://commons.wikimedia.org/w/api.php?action=query&format=json&list=search&srnamespace=6&srlimit=50&srsearch={q}")["query"]["search"]
    files = [m["title"][5:] for m in got]
    keep = [f for f in files if phrase_in(name, f) and re.search(r"\b(official|portrait|headshot)\b", f, re.I)
            and not GROUP.search(re.sub(re.escape(name), " ", f, flags=re.I)) and not PEOPLE_ART.search(f) and not OLD_TITLE.search(f)]
    want = _current_role_words(role)

    def current(f):   # the title names the current office: "Official Portrait of CIA Director John Ratcliffe"
        return bool(want) and want <= _role_words(re.sub(r"[_.]", " ", f))
    ok, former = [], []
    for f in keep[:8]:
        try:
            info = _commons_info(f)
        except Exception:  # noqa: BLE001
            continue
        if edited_composite(info):
            continue   # insignia or setting edited in: never offered
        # a portrait that names an earlier office in its title, credit or description is a former-office image (the ODNI seal behind
        # "CIA's Ratcliffe") unless the title names the current office; with no such portrait the person has no photo, and the story's
        # own organisation or a scene stands in
        if want and not current(f) and PREVIOUS_OFFICE.search(f + " " + photo_evidence(info)):
            former.append(f)
            continue
        ok.append(f)
    now = [f for f in ok if current(f)]
    if now or ok:
        return sorted(now or ok, key=lambda f: (not re.search(r"\bofficial (portrait|photo)", f, re.I), f.lower().endswith(".webp")))
    # no portrait of the current office: a portrait of an earlier one, which the cover may use only with its subject cut out on a dark
    # field (the earlier office's seal and flag stay out of the picture); the picker refuses it without a cut-out (FORMER_OFFICE).
    # Photos of several people are never offered: fading the others left ghosts, and a crop cannot keep them out
    FORMER_OFFICE.update(former)
    return sorted(former, key=lambda f: (not re.search(r"\bofficial (portrait|photo)", f, re.I), f.lower().endswith(".webp")))


# agencies Commons authors spell wrongly or loosely: what the credit prints
AGENCY_NAMES = {"office of the director of intelligence": "Office of the Director of National Intelligence",
                "cia central intelligence agency": "Central Intelligence Agency"}


# Views of the two buildings the news names most, each looked at by eye (10 Dec 2026). Their Commons categories hold mostly scans,
# details and staff: once the few good files were used, the next "Capitol" was a chipped window frame and the next a bell player.
CAPITOL = ("US Capitol Building, East Front towards the House of Representatives Chamber.jpg", "U.S. Capitol east front in 2020.jpg",
           "East Front of the U.S. Capitol at Sunrise (51853453592).jpg", "US Capitol Building, East Front-Senate Side.jpg",
           "The dome of the United States Capitol building.jpg", "East Front of the U.S. Capitol at Sunrise (51854491378).jpg",
           "Capitol Hill, Washington, United States (Unsplash).jpg", "United States Capitol, east front (2014).jpg",
           "Restored Dome of the U.S. Capitol (West Front) Washington (DC) October 2016 (29766573323).jpg",
           "Flickr - USCapitol - Capitol Dome (1).jpg", "West Front of Capitol Sunset (8365553030).jpg",
           "Capitol Dome on Blue Sky day in April (8614606690).jpg", "United States Capitol (5946373214).jpg",
           "Flickr - USCapitol - Capitol Dome.jpg")
FED = ("The Federal Reserve - Washington DC.jpg", "The Federal Reserve Building - Washington D.C..jpg")
VIEWS = {**dict.fromkeys(("united states capitol", "us capitol", "capitol", "capitol building", "united states congress", "us congress", "congress",
                          "united states senate", "us senate", "united states house of representatives", "us house of representatives"), CAPITOL),
         **dict.fromkeys(("federal reserve", "federal reserve system", "federal reserve board", "us federal reserve", "federal reserve building",
                          "marriner s eccles federal reserve board building"), FED)}


def views(subject):
    """The hand-checked views of a named building, best first; () for any other."""
    key = re.sub(r"\s+", " ", (subject or "").lower().replace(".", "")).strip()
    return VIEWS.get(key.removeprefix("the "), ())


ENOUGH_PORTRAITS = 8   # usable names in a person's own categories after which the search index is left alone


def _found_key(subject, person, role):
    return f"{'person' if person else 'thing'} {_flat(subject)} {_flat(role or '')}".strip()


def candidates(subject, person=False, company=False, role=None, venue=False):
    """Commons JPEG names that may show the subject: a person's Wikidata image and category, or a search
    whose hits must name the subject in their own title and must not be photos of people or events.
    With `role`, the person is the Wikidata entity whose description matches it (see person_entity)."""
    files = []
    if venue in FALLBACK_MODES:
        return fallback_files(subject, venue)
    if venue:
        label, claims = venue_entity(subject, exact=venue == "exact")
        files = list(views(subject)) + (venue_files(claims, label) if claims else [])
        if claims and not _is_venue(claims, roots=BUILDING_ROOTS):
            # an institution is photographed as the building it sits in: the Senate's headquarters is the Capitol, the
            # Supreme Court's its courthouse (its own image is a chamber, a seal, a seat chart)
            seats = 0
            # P159 only: P276 ("located in") of the Supreme Court is the Old Senate Chamber it sat in until 1935
            for qid in dict.fromkeys(_claim_ids(claims, "P159")):
                if seats >= 2:
                    break
                ent = _get(f"https://www.wikidata.org/wiki/Special:EntityData/{qid}.json")["entities"][qid]
                if _is_venue(ent.get("claims", {}), roots=BUILDING_ROOTS):
                    seats += 1
                    files += venue_files(ent["claims"], (ent.get("labels", {}).get("en") or {}).get("value", ""))
    elif person:
        label, claims = _entity(subject) if role is None else person_entity(subject, role)
        if role is not None and not claims:
            return official_files(subject, role)
        # the name as the person's Wikidata label spells it ("Kim Jong-un") beside the one the story used ("Kim Jong Un")
        forms = [subject] + ([label] if label and _flat(label) != _flat(subject) else [])
        lead = [x["mainsnak"]["datavalue"]["value"] for x in claims.get("P18", []) if "datavalue" in x["mainsnak"]]
        cats = [x["mainsnak"]["datavalue"]["value"] for x in claims.get("P373", []) if "datavalue" in x["mainsnak"]]
        portraits, main, years = [], [], []
        if cats:
            PERSON_CATS[(subject.lower(), role)] = cats[0]
            # the category itself is mostly signatures, audio and documents; the portraits and the newest years sit in
            # its subcategories ("Portraits of Kim Jong-un", "Kim Jong-un in 2025"), which the 50 files of the top
            # level never reached (Kim Jong Un: one candidate, an agency's)
            top_files, top_cats = _category(cats[0])
            main = top_files
            more = [x for form in list(forms) for x in _respelled(form, top_cats)]
            forms += [x for x in dict.fromkeys(more) if _flat(x) not in {_flat(y) for y in forms}]
            CAT_SPELLINGS[cats[0]] = forms[1:]
            for c in top_cats:
                if re.match(r"(?:official )?portrait(?:s| photographs?)\b", c, re.I) and len(portraits) < 100:
                    portraits += _category(c)[0]
            by_year = next((c for c in top_cats if re.search(r"\bby year$", c, re.I)), "")
            if by_year:
                newest = sorted((c for c in _category(by_year)[1] if re.search(r"\b(19|20)\d\d$", c)),
                                key=lambda c: c[-4:], reverse=True)
                for c in newest[:2]:
                    years += _category(c)[0]
        category = set(portraits + main + years)
        # many people have a handful of files in their category and many more elsewhere; a title that
        # carries the full name and nobody else's is a photo of them
        searched = []
        # the title must name the person, and nobody else from a list of the people news photos pair them with
        words = set().union(*(_words(x) for x in forms))
        own = re.compile(r"\b(" + "|".join(map(re.escape, words)) + r")\b", re.I)

        def named(f):
            # a search hit carries the whole name in order ("Frank Thomas 1997" is a baseball player, not the manager
            # Thomas Frank); a file of the person's own category needs every word of it, short ones too: "Kim Jong Il"
            # shares "Kim" and "Jong" with Kim Jong Un
            if f in category:
                return any(set(_flat(x).split()) <= set(_flat(f).split()) for x in forms)
            return any(phrase_in(x, f) for x in forms)

        def keep(f):
            # the portrait category is Commons' own word for who is shown; a crop in it needs no name in its title
            if f in portraits and _nameless_crop(f):
                return True
            # beyond the Wikidata image, only files whose names say they are a picture of the person: a crop, a portrait,
            # an official photo, or the name and nothing but dates and numbers ("Kim Jong-un (2023-09-13).jpg"). A Commons
            # category also holds protest signs, cartoons and posters about a politician, and one of those once landed
            # on a tariff story.
            if not named(f) or GROUP.search(own.sub("", f)) or PEOPLE_ART.search(f):
                return False
            if FACE.search(f):
                return True
            if _bare(f, forms):
                # in the portrait category Commons has already said who it shows; elsewhere the title is the only word for it
                if f not in portraits or OLD_TITLE.search(f):
                    RELAXED.add(f)
                return True
            return False
        # the person's own categories answer first; the search index, the part of Commons that says "too busy", is asked
        # only when they hold fewer than ENOUGH_PORTRAITS usable names, and by title, since keep() wants the name there
        if len([f for f in dict.fromkeys(portraits + main + years) if keep(f)]) < ENOUGH_PORTRAITS:
            for form in dict.fromkeys(_flat(x) for x in forms):
                got = _search(urllib.parse.quote(f'intitle:"{form}" filetype:bitmap'))
                searched += [m["title"][5:] for m in got]
        files = lead + [f for f in dict.fromkeys(portraits + main + years + searched) if f not in lead and keep(f)]
        SEARCHED.update(f for f in searched if f not in category)
    else:
        if company:
            # the image Wikidata gives the company itself: a search hit needs a premises word in its title, and the
            # company's own pick (the Louis Vuitton flagship, Glico's Running Man sign) often has none; fresh_photo
            # still checks its licence, size, date and who is in it. Its title must name the company: "Post Office"
            # resolves to the generic post office, whose image is a sorting room anywhere
            try:
                _, claims = company_entity(subject)
                files += [f for x in claims.get("P18", []) if "datavalue" in x["mainsnak"]
                          and phrase_in(_fold(subject).lower(), _fold(f := x["mainsnak"]["datavalue"]["value"]).lower())]
            except Exception:  # noqa: BLE001  no entity, no image: the search below still runs
                pass
        said = subject.replace('"', " ").strip()
        q = urllib.parse.quote(f'intitle:"{said}" filetype:bitmap')   # only the title is read below, so only titles are asked
        got = _search(q)
        # the whole name as a phrase: word overlap let "Anthropic" match a museum textile with an "anthropic
        # figure" and "Rockstar Games" match a fan in a branded shirt
        phrase = re.compile(r"(?<![a-z0-9])" + re.escape(subject.strip()) + r"(?![a-z0-9])", re.I)
        for m in got:
            name = m["title"][5:]
            # full-text search matches descriptions too; the title is the only part that says what is shown
            shows = (not company or PREMISES.search(phrase.sub(" ", name))
                     or (AIR_COMPANY.search(subject) and AIRCRAFT.search(name)))
            # a short name is many companies: "ABC" found the Australian broadcaster's Darwin office for a story
            # about the US network
            if company and len(re.sub(r"[^A-Za-z0-9]", "", subject)) <= 4:
                shows = False
            # "<act> - <venue>" is an act's photo filed under the venue's name
            billed = re.search(r"\S\s+[-–]\s+(?=" + re.escape(subject.strip()) + r")", name, re.I)
            if (subject.strip() and phrase.search(name) and shows and not PEOPLE.search(name) and not NATURE.search(name)
                    and not ART.search(name) and not CROWD.search(name) and not EVENT.search(name) and not billed
                    and company_context(name, subject)):
                files.append(name)
    seen, out = set(), []
    for f in files:
        if f not in seen and f.lower().endswith((".jpg", ".jpeg")) and not NOT_PHOTO.search(f):
            seen.add(f)
            out.append(f)
    return out


# The lookups that run after a story's own subjects found nothing (templates.fallback_chances), each a way to a file that
# Commons itself ties to the subject. FALLBACK_MODES are the fourth element of a subject tuple.
#   query  the writer's picture query ("Xpeng P7", "Gaia spacecraft"): files whose title carries that phrase
#   search an institution or place Wikidata holds no building for: files whose title carries its exact name
#   hq     a company's premises: the Commons categories of its headquarters, offices, plants and stores
#   object a thing that no name is tied to ("smart glasses", "aircraft engine"): files whose title carries every word of it. Nothing on
#          Commons says such a file suits the story, so it runs only after somebody looked at it (templates.object_photo)
#   city   a city or country the story names: the lead image Wikidata gives it
#   brand  a company's own products and signs: files in its Commons category tree whose title leads with its name. The
#          tie is the category, so it runs only after somebody looked at it (covers.cover_photo, strong stories only)
FALLBACK_MODES = ("query", "search", "hq", "city", "object", "brand")
BRAND_CATS = 24   # category listings one company's walk may ask for
BRAND_CAT = {}    # file -> the category the walk found it in
PROVEN = set()   # files a Wikidata or Commons-category link shows to be of the subject: their title need not name it
OWN = set()      # files in the own Commons category of a company that the story's country (or its being the only one of the name) verifies:
                 # its offices abroad are its own, so the country gate leaves them alone
# a banknote or coin is a copyrighted design in most countries whatever the photographer's licence says
CURRENCY = re.compile(r"\b(banknotes?|bank notes?|coins?|currency|bills?|notes?)\b", re.I)
HQ_CAT = re.compile(r"\b(headquarters?|head ?offices?|campus|offices?|buildings?|plants?|factor(?:y|ies)|stores?|premises|exterior|"
                    r"showrooms?|towers?)\b", re.I)
# people at work or at an event, which a place or a product is not: a lunch, a cameraman, an awards ceremony, a ride
LIVE = re.compile(r"\b(cameramen|cameraman|camerawoman|journalists?|reporters?|lunch|dinner|awards?|ceremony|conference|summit|meeting|"
                  r"press|keynote|speaks?|speaking|panel|interview|rally|demonstrations?|honou?rees?|egg roll|rides?|riding|"
                  r"drivers?|passengers?|staff|employees?|workers?|students?|pupils?|team)\b", re.I)
# a corner or a detail of a place: a sapling, a hedge, a mounting block, a window ("Mounting block at Dumfries House")
DETAIL = re.compile(r"\b(sapling|hedge|hedges|branch|leaf|leaves|moss|bark|blossoms?|mounting block|plaque|doors?|gates?|fence|bench|"
                    r"chimney|windows?|stairs?|staircase|fireplace|cellar|kitchen|toilets?|gardens?|lawn|bush|bushes|mushrooms?|"
                    r"fung(?:us|i)|rubbish|bins?|ceiling|floor|walls?|tiles?|furniture|chairs?|table)\b", re.I)
# a defect or a building site at the place, filed under the place's name: "Capitol Building Stone Damage" led the site on a
# House vote to ban Chinese cars (10 Dec 2026), and "Cracked Stone on Capitol Building" ran on two more votes
DEFECT = re.compile(r"\b(damag(?:e|es|ed|ing)|crack(?:s|ed|ing)?|crumbl(?:e|es|ed|ing)|deteriorat(?:ed|ing|ion)|corro(?:ded|sion)|leak(?:s|ed|ing)?|"
                    r"scaffold(?:s|ing)?|restoration|renovat(?:ed|ion|ions)|refurbishment|repairs?|repaired|vandali[sz](?:ed|m)|rubble|debris|"
                    r"construction)\b", re.I)


def defect(shown, story_text):
    """The word in a photo's title that says it shows a defect or works at the place, when the story does not say it too; else ''."""
    told = {w.lower()[:5] for w in DEFECT.findall(story_text or "")}
    return next((w for w in DEFECT.findall(shown or "") if w.lower()[:5] not in told), "")


# a game's screenshot is the studio's artwork, whatever licence its uploader chose
SCREENSHOT = re.compile(r"screenshots?|video games?|\bgameplay\b", re.I)


def _search_titles(query, limit=50):
    q = urllib.parse.quote(query + " filetype:bitmap")
    got = _search(q, limit)
    return [m["title"][5:] for m in got]


def _unpeopled(rest):
    """True when what is left of a title, once the subject's own name is taken out, shows no people, animals, art, crowds,
    events or money."""
    return not (PEOPLE.search(rest) or NATURE.search(rest) or ART.search(rest) or CROWD.search(rest) or EVENT.search(rest)
                or PEOPLE_ART.search(rest) or STRICT_NOT.search(rest) or CURRENCY.search(rest) or LIVE.search(rest) or DETAIL.search(rest))


def fallback_files(subject, mode):
    """Commons JPEG names for a subject by one of FALLBACK_MODES; [] when Commons ties no file to it. Every file still goes
    through fresh_photo's licence, size, date, agency and people checks."""
    FB_CACHE["on"] = True
    try:
        return _fallback_files(subject, mode)
    finally:
        FB_CACHE["on"] = False


def _fallback_files(subject, mode):
    subject = (subject or "").strip()
    files = []
    if not subject or CURRENCY.search(subject):
        return files
    if mode in ("query", "search"):
        phrase = re.compile(r"(?<![a-z0-9])" + re.escape(subject) + r"(?![a-z0-9])", re.I)
        files = [n for n in _search_titles('intitle:"' + subject + '"') if phrase_in(subject, n) and _unpeopled(phrase.sub(" ", n))]
    elif mode == "object":
        stems = [re.sub(r"(?:re|er)$", "", w.rstrip("s")) for w in _flat(subject).split()]
        files = [n for n in _search_titles(subject) if all(re.search(r"\b" + re.escape(x), _flat(n)) for x in stems)]
        files = [n for n in files if _unpeopled(re.sub("|".join(map(re.escape, subject.split())), " ", n, flags=re.I))]
    elif mode == "hq":
        try:
            _, _, claims, groups = company_for_story_id(subject, HOME["groups"])
        except LookupError:
            return files
        verified = bool(groups & set(HOME["groups"])) or ELIGIBLE.get(subject, 0) <= 1
        cats = [x["mainsnak"]["datavalue"]["value"] for x in claims.get("P373", []) if "datavalue" in x["mainsnak"]]
        if cats:
            top, subs = _category(cats[0])
            own = []
            for c in [c for c in subs if HQ_CAT.search(c)][:3]:
                own += _category(c)[0]
            own += [f for f in top if PREMISES.search(f) and phrase_in(subject, f)]
            files = [f for f in own if _unpeopled(f)]
            PROVEN.update(f for f in files if f not in top)
            if verified:
                OWN.update(files)
    elif mode == "brand":
        try:
            _, _, claims, _ = company_for_story_id(subject, HOME["groups"])
        except LookupError:
            return files
        todo = [(x["mainsnak"]["datavalue"]["value"], 0) for x in claims.get("P373", []) if "datavalue" in x["mainsnak"]][:1]
        seen = set()
        while todo and len(seen) < BRAND_CATS:
            cat, deep = todo.pop(0)
            if cat in seen:
                continue
            seen.add(cat)
            top, subs = _category(cat)
            # the title leads with the name, its own product or sign: "Nokia Lumia board - SK Hynix chip" is another's
            own = [f for f in top if f not in files and _flat(f).startswith(_flat(subject) + " ") and _unpeopled(f)
                   and not OLD_TITLE.search(f) and not re.search(r"(?i)\b(circa|advertis\w*|postcard|vintage|museum)\b", f)]
            BRAND_CAT.update((f, cat) for f in own)
            files += own
            if deep < 2:   # the subcategories that name the company first: the cap must not be spent on a predecessor's
                todo += [(c, deep + 1) for c in sorted(subs, key=lambda c: not phrase_in(subject, c))]
        PROVEN.update(files)
    elif mode == "city":
        q = urllib.parse.quote(subject)
        hits = _get(f"https://www.wikidata.org/w/api.php?action=wbsearchentities&format=json&language=en&type=item&limit=5&search={q}")["search"]
        for h in hits:
            if _fold(h.get("label", "")).lower() != _fold(subject).lower():
                continue
            ent = _get(f"https://www.wikidata.org/wiki/Special:EntityData/{h['id']}.json")["entities"][h["id"]]
            claims = ent.get("claims", {})
            # a place with a population or a capital is a city, a region or a country; its lead image is what Wikipedia shows
            if "P1082" in claims or "P36" in claims:
                files = [x["mainsnak"]["datavalue"]["value"] for x in claims.get("P18", []) if "datavalue" in x["mainsnak"]]
                PROVEN.update(files)
                break
    # a name written with a capital inside ("MiniMax", "iPhone") is spelled so in its own files: "Minimax Factory" is a
    # fire-protection company's
    if re.search(r"[a-z][A-Z]", subject):
        files = [f for f in files if subject in f]
    seen, out = set(), []
    for f in files:
        if f not in seen and f.lower().endswith((".jpg", ".jpeg")) and not NOT_PHOTO.search(f):
            seen.add(f)
            out.append(f)
    return out


# what a photo of a place or an organisation found by name must not be: people on a street, a march, a talk
STRICT_NOT = re.compile(r"\b(walking|walks?|talk|talking|giving|speaking|speech|standing|sitting|holding|wearing|march(?:ing)?|"
                        r"protest\w*|queue|crowds?|selfie|portrait|interview|octopus|dog|cat|ceiling|interior|inside|detail)\b", re.I)


# a seating plan on a sign is a plan, not the ground: "Selhurst Park.JPG" (categories "Association football venue seating
# diagrams", "Plans of sports venues") stood over an Arsenal draw on 28 Dec 2026
PLAN = re.compile(r"\b(seating (?:plans?|diagrams?|charts?|maps?)|(?:site|floor|ground|stadium) plans?|plans of [a-z ]*venues|(?:architectural )?drawings? of [a-z]+|blueprints?|site maps?)\b", re.I)
POSTCARD = re.compile(r"\bpost ?cards?\b", re.I)   # an old view sold as a card, not a photo of the place as it stands
# what a ground's photo is filed under: "Celtic Cross at the Artillery Park 1.jpg" passed for Celtic's draw on its "Park"
SPORTS_FILE = re.compile(r"\b(stadi(?:um|a)|arenas?|football|soccer|rugby|cricket|basketball|baseball|hockey|tennis|golf|motorsport|"
                         r"racing|velodromes?|racecourses?|sports? (?:venues?|centres?|complex(?:es)?))\b|stadion|estadio|stade\b", re.I)
STREET = r"(?:road|street|avenue|lane|drive|boulevard|terrace|walk|crescent|way|close)"


def street_of(subject, title):
    """True when the title uses the subject's name for a road: "Anfield Road, Liverpool.jpg" is the street outside, not Anfield.
    A subject that is itself a street ("Downing Street", "Wall Street") keeps its own photos."""
    name = re.escape(_fold(subject).strip())
    if not name or re.search(rf"\b{STREET}$", _fold(subject).strip(), re.I):
        return False
    # a tram or bus stop named after the place is not the place either ("Federal Courthouse streetcar stop", Oklahoma)
    return bool(re.search(rf"(?<![a-z0-9]){name}[ _]+(?:{STREET}|(?:streetcar|tram|bus|light rail|transit) (?:stop|station))(?![a-z0-9])",
                          _fold(title), re.I))


# a map, chart or logo is filed under a category that says so even when the file name does not ("2026 FIFA World cup.jpg")
GRAPHIC = re.compile(r"\b(maps?|diagrams?|infographics?|charts?|graphs?|logos?|icons?|flags?|svg|illustrations?)\b", re.I)
# a category that says what the file IS ("Flags of Indonesia", "Maps of Europe", "SVG logos"), not what is in the
# background: "People standing in front of national flag of Indonesia" threw away every official portrait of
# Prabowo Subianto (2026-11-30)
GRAPHIC_CAT = re.compile(r"^(?:(?:svg|png|animated|coloured|colored|historical|old|national|blank|vector)\s+)*"
                         r"(maps?|diagrams?|infographics?|charts?|graphs?|logos?|icons?|flags?|svg|illustrations?)\b", re.I)


def graphic(raw_cats):
    """True when one of the file's Commons categories says it is a map, flag, logo, chart or drawing."""
    return any(GRAPHIC_CAT.search(c.strip()) for c in re.split(r"[|\n]", raw_cats or "") if c.strip())


# A company's photo that is really a photo of a person: "Stella di Musinsa Beauty Festa Pop-Up Store 2025" is a K-pop
# singer at a Musinsa event, and ran on Musinsa's quarterly profit (2026-11-27); fresh_photo keeps such a photo as
# its last resort for the subject and never uses it on bad news. Commons says who is shown three ways: the
# personality-rights template, a category that is a person ("Stella (South Korean pop singer)", "Female vocalists
# from South Korea"), and a "depicts" statement naming a human.
PERSONALITY = re.compile(r"personality rights", re.I)
PERSON_CAT = re.compile(r"\([^)|]*\b(?:singer|actor|actress|rapper|musician|politician|businessperson|businessman|"
                        r"businesswoman|footballer|player|model|presenter|journalist|idol|entertainer|born \d{4})\b[^)|]*\)"
                        r"|\b(?:vocalists|singers|actors|actresses|rappers|musicians|politicians|businesspeople|models|"
                        r"portraits? of|people of|men of|women of)\b", re.I)


# news that is bad for the company: a face at its event must not stand beside it
NEGATIVE = re.compile(r"\b(layoffs?|lay off|job cuts?|cuts? (?:\d|jobs|staff)|loss(?:es)?|lawsuits?|sues?|sued|scandal\w*|"
                      r"probe\w*|investigat\w+|fraud|crim\w+|arrest\w*|charged|accidents?|crash\w*|recalls?|fined|fines?|"
                      r"penalt\w+|bankrupt\w*|collapse\w*|hack\w*|breach\w*|outage|plunge\w*|slump\w*|tumbl\w+|"
                      r"misconduct|abuse|harass\w*|deaths?|injur\w+|strikes?|boycott\w*|ban(?:s|ned)?)\b", re.I)


def _depicted_humans(filename):
    """Labels of the humans a Commons file's "depicts" (P180) statements name; [] when none or on any failure."""
    try:
        t = urllib.parse.quote("File:" + filename)
        ents = _get(f"https://commons.wikimedia.org/w/api.php?action=wbgetentities&format=json&sites=commonswiki&titles={t}")
        ids = [st["mainsnak"]["datavalue"]["value"]["id"] for e in ents.get("entities", {}).values()
               for st in (e.get("statements") or {}).get("P180", []) if "datavalue" in st.get("mainsnak", {})]
        if not ids:
            return []
        items = _get("https://www.wikidata.org/w/api.php?action=wbgetentities&format=json&props=claims|labels&languages=en"
                     f"&ids={'|'.join(ids[:20])}")["entities"]
    except Exception:  # noqa: BLE001  no answer is no evidence either way; the category checks still apply
        return []
    return [(it.get("labels", {}).get("en") or {}).get("value", "") for it in items.values()
            if any(c.get("mainsnak", {}).get("datavalue", {}).get("value", {}).get("id") == "Q5"
                   for c in it.get("claims", {}).get("P31", []))]


def photo_is_of(filename, person):
    """Whether a Commons file shows `person`: True when its title names the surname or Commons "depicts" (P180) lists a
    human with it, False when "depicts" lists only other humans, None when the file says nothing either way. A cover's face is
    read as the person the words name (owner, 2 Dec 2026), so a photo of someone else is never theirs: 2026-12-07-1005-2 ran
    Putin's portrait on a story about CIA director Ratcliffe, picked as another entity the headline names."""
    _, last, _ = split_name(person or "")
    last = _flat(last).split()[-1] if _flat(last) else ""
    if not last:
        return None
    if last in _flat(filename).split():
        return True
    humans = [h for h in _depicted_humans(filename) if _flat(h).split()]
    if humans:
        return any(_flat(h).split()[-1] == last for h in humans)
    return None


def stored_photo(filename):
    """(path, credit) of the Commons file a post already carries, through the same licence gate as any photo, or (None, "").
    A post keeps its photo: picking again gave a different one on each run."""
    try:
        info = _commons_info(filename, width=PHOTO_WIDTH)
        ok, credit = photo_ok(info)
        if not ok or derivative_blocked(filename, info):
            return None, ""
        CACHE.mkdir(parents=True, exist_ok=True)
        p = CACHE / cache_name(filename)
        download_photo(p, info, filename)
        return p, credit
    except Exception:  # noqa: BLE001  no answer: the picker looks again
        return None, ""


def file_names(person, filename):
    """True when a photo's file name carries the person's surname, whatever the spelling of its ending ("Volodymyr Zelensky Official
    portrait" is Zelenskyy's; "Rubio" is not in it)."""
    if surname_named(person, filename):
        return True
    last = split_name(_fold(person))[1].lower()
    return len(last) >= 7 and bool(re.search(rf"(?<![a-z]){re.escape(last[:-2])}[a-z]{{0,3}}(?![a-z])", _fold(filename).lower().replace("_", " ")))


def shows_person(filename, cats, named, depicted=None):
    """The person a non-person photo shows, when the story's text (`named`) does not name them; "" when it shows
    nobody, or only people the text names."""
    low = named.lower()
    people = [m.group(0) for m in PERSON_CAT.finditer(cats)]
    humans = _depicted_humans(filename) if depicted is None else depicted
    for h in humans:
        if h and not all(w.lower() in low for w in h.split()[-1:]):
            return h
    if (people or PERSONALITY.search(cats)) and not humans:
        # who it is comes only from a category: "Stella (South Korean pop singer)" names Stella
        names = [re.sub(r"\s*\(.*", "", c).strip() for c in cats.split("|") if PERSON_CAT.search(c) and "(" in c]
        if not names or not all(n.split()[-1].lower() in low for n in names if n):
            return (names or people or ["a person"])[0]
    return ""


_NEVER = None


def never_use():
    """Files taken off the scene lists (scenes.json "retired"): no path may pick them, by name search or as a scene."""
    global _NEVER
    if _NEVER is None:
        try:
            _NEVER = frozenset(json.loads((Path(__file__).parent / "scenes.json").read_text()).get("retired", []))
        except (OSError, ValueError):
            _NEVER = frozenset()
    return _NEVER


# a person in a present role: up to RECENT_YEARS is one group, to OLD_YEARS only when that group is empty. Older is refused
# in sport, where kit and role change; elsewhere a face still carries the card, so it is the very last choice to LAST_YEARS
RECENT_YEARS, OLD_YEARS, LAST_YEARS = 7, 10, 15
SPORT_ROLE = re.compile(r"\b(football|soccer|tennis|golf|cricket|rugby|basketball|baseball|hockey|boxing|cycling|athlet|coach|"
                        r"driver|player|captain|goalkeeper|striker|quarterback|sprinter|swimmer)", re.I)
PAST_ROLE = re.compile(r"\b(former|late|retired|historical|ex)\b", re.I)
OLD_PORTRAIT_FROM = 2000  # a person's photo older than 2008 is the last resort; older than this, even a face has changed too much


def _filed_under(raw_cats, cat):
    """True when one of the file's Commons categories is the person's own category, or one of its standard children
    ("Kim Jong-un in 2019", "Portraits of Kim Jong-un"): a namesake's files sit under the namesake's category."""
    for c in filter(None, (_flat(x) for x in [cat or "", *CAT_SPELLINGS.get(cat, ())])):
        for x in (raw_cats or "").split("|"):
            f = _flat(x)
            if f == c or f.startswith(c + " in ") or f in (f"portraits of {c}", f"portrait photographs of {c}", f"official portraits of {c}"):
                return True
    return False


PANORAMA = 2.4  # width over height past which a photo cannot fill a 4:5 card or a 9:16 frame sharply
SMALL_PORTRAIT = (720, 900)  # the least an upright portrait may measure to stand in when no full-size photo of the person passes


TRACE = None  # a list while scripts/photo_coverage.py measures: (subject, file, why a candidate was passed over)


def _skip(why, filename, subject):
    if TRACE is not None:
        TRACE.append((subject, filename, why))


def _refusal(info):
    """The class of rule that refused a Commons file, for the coverage measurement."""
    why = photo_verdict(info)[2]
    for key, label in (("ShareAlike", "licence ShareAlike/NC/ND"), ("is not CC0", "licence not CC0, PD or CC BY"),
                       ("United States only", "public domain in the US only"), ("agency", "agency or wire"),
                       ("wire", "agency or wire"), ("composite", "edited composite"), ("AI", "made by AI"),
                       ("credit with a live link", "credit needs a live link"), ("non-commercial", "non-commercial note")):
        if key in why:
            return label
    return why[:40] or "other"


def fresh_photo(subjects, used, fetch=True, allow="", teams=False, strict=False):
    """(path, credit, file) for the first reusable photo, across the subjects in order, that is not in `used`.

    Each subject is (text, is_person). Rotating through a person's whole Commons category is what keeps
    the tenth story about the same founder from carrying the same face.
    """
    if not fetch:
        return None, "", ""
    CACHE.mkdir(parents=True, exist_ok=True)
    for subject in subjects:
        text, is_person = subject[0], subject[1]
        role = subject[2] if len(subject) > 2 else None
        mode = subject[3] if len(subject) > 3 else ""
        place = mode in ("venue", "venue-exact") + FALLBACK_MODES
        if not text:
            continue
        deferred, aged, small, passed, earlier, last = None, None, None, [], [], []
        try:
            # the premises rule is for a company's photos; a place named in the headline (strict) and a sport ground
            # (teams) have their own checks
            names = candidates(text, is_person, company=not (is_person or strict or teams or place), role=role,
                              venue=(mode if mode in FALLBACK_MODES else "exact" if mode == "venue-exact" else True) if place else False)
        except Exception as e:  # noqa: BLE001  one failed lookup moves on to the next subject
            names = []
            _skip(f"lookup failed: {type(e).__name__}", "", text)
        # files that passed for this subject before stand by: a busy search cannot take them away. Each is checked again below.
        found_key = _found_key(text, is_person, role) + (f" {mode}" if mode else "")
        kept = (ANSWERS["data"].get("found") or {}).get(found_key, []) if ANSWERS["path"] and not (teams or strict) else []
        names = list(names) + [f for f in kept if f not in names]
        looked = 0
        if is_person and len(names) > 30:
            look_ahead([f for f in names if f not in used and f not in never_use()], PHOTO_WIDTH)
        for f in names:
            if f in used or f in never_use():
                _skip("used or retired", f, text)
                continue
            # the cap is on Commons lookups, not on the list: the first 30 titles of a person with a dozen portraits
            # already on recent posts were all "used", and the 31st, a fresh one, was never asked about
            if looked >= LOOKS[bool(is_person)]:
                break
            # strict (a place or organisation named in the headline): the title leads with the name, shows no people
            # doing things, and no longer gets the benefit of the doubt for naming other places or brands
            if strict and (not re.match(r"^[\W\d_]*" + re.escape(text.strip()), f, re.I) or STRICT_NOT.search(f)
                           or PEOPLE.search(f) or CROWD.search(f) or PEOPLE_ART.search(f)):
                _skip("strict title", f, text)
                continue
            looked += 1
            try:
                info = _commons_info(f, width=PHOTO_WIDTH)
            except Exception:  # noqa: BLE001
                _skip("lookup failed", f, text)
                continue
            ok, credit = photo_ok(info)
            if ok and (edited_composite(info) or derivative_blocked(f, info)):
                _skip("composite or derivative", f, text)
                continue   # insignia or setting edited in (the CIA's flag photoshopped behind a 2020 DNI portrait); a crop of a ShareAlike file
            desc = re.sub(r"<[^>]+>", " ", (info.get("extmetadata", {}).get("ImageDescription") or {}).get("value", ""))
            # the title says what is shown; a description is often a caption about something else, so it
            # is checked for brands only, and only when the file is not a photo of the story's own subject
            desc_brands = " ".join(BRANDS.findall(desc))
            # a person's own name does not excuse a place: "Claudia Sheinbaum Argentina v Spain" is a football match
            if foreign_brand(f, allow + " " + text, own="" if (strict or is_person) else text) or (
                    not is_person and foreign_names(f, allow + " " + text)) or (
                    not is_person and foreign_brand(desc_brands, allow + " " + text, own=f)):
                _skip("other brand or place named", f, text)
                continue
            if not is_person and defect(f, allow + " " + text):
                _skip("defect or works at the place", f, text)
                continue
            raw_cats = (info.get("extmetadata", {}).get("Categories") or {}).get("value", "")
            cats = raw_cats.replace("|", " ")
            if POSTCARD.search(f"{f} {raw_cats}"):
                _skip("a postcard", f, text)
                continue
            if graphic(raw_cats) or PLAN.search(f"{raw_cats.replace('|', ' | ')} {desc}") or (mode in FALLBACK_MODES and SCREENSHOT.search(raw_cats)):
                _skip("map, plan, flag, logo or screenshot category", f, text)
                continue
            if not is_person and street_of(text, f):
                _skip("a street named after the subject", f, text)
                continue
            # a concert, rally or ceremony at the place is not the place: the title alone let "One Direction - Lincoln
            # Financial Field" through; the categories and description say what the picture shows
            if not is_person and EVENT.search(f"{desc} {cats}"):
                _skip("event photo", f, text)
                continue
            # a file found by name alone may show a namesake: it is filed under the person's own category (a namesake's
            # has another), or its description or categories carry the role. The role words alone threw out the
            # person's own photos whose captions say "Chairman" where Wikidata says "leader".
            if is_person and role is not None and f in SEARCHED:
                if not _filed_under(raw_cats, PERSON_CATS.get((text.lower(), role))) \
                        and not _role_words(role) & _role_words(desc + " " + cats):
                    _skip("namesake (role does not fit)", f, text)
                    continue
            # a file kept on its name and a date alone must not show anyone else: Commons lists who a photo depicts
            if is_person and f in RELAXED:
                # a snapshot ("John Wayne (1963).jpg", the actor in a bus window under an airline's logo) is not a portrait:
                # Commons must say the person is shown, and nobody else, and the title must not date it as a scan
                humans = [h for h in _depicted_humans(f) if h and _flat(h).split()]
                if not humans or any(_flat(h).split()[-1] not in _flat(text).split() for h in humans) or OLD_TITLE.search(f):
                    _skip("snapshot not shown to be the person", f, text)
                    continue
            if teams:
                if foreign_team(f"{f} {desc} {cats}", allow + " " + text):
                    _skip("other team", f, text)
                    continue
                # a club or country name searched alone finds a cathedral, a signpost, a street: for a sport story
                # a photo found by that name is accepted only when the file itself names a ground (craft review
                # 2026-11-30: a "Public Right of Way" sign for England's cricket win, a Barcelona cathedral statue
                # for a match report). A venue lookup is already resolved by its Wikidata class.
                if not is_person and not place and not (GROUND.search(f) and SPORTS_FILE.search(f"{f} {cats}")):
                    _skip("not a ground", f, text)
                    continue
            # an archive scan from 1920 is free to use and wrong for today's news
            when = (info.get("extmetadata", {}).get("DateTimeOriginal") or {}).get("value", "")
            year = re.search(r"\b(1[5-9]\d\d|20\d\d)\b", re.sub(r"<[^>]+>", "", when))   # "circa 1790": a bishop for the Fed's John Williams
            if not is_person and OLD_TITLE.search(re.sub(r"\(\d{6,}\)", "", f)):
                _skip("archive scan", f, text)
                continue
            if is_person and uniformed(text, role, f"{f} {desc} {raw_cats}".replace("|", " | ")):
                _skip("in uniform, the role is civilian now", f, text)
                continue
            if not_the_subject(f, desc, allow + " " + text, is_person):
                _skip("shows something the story does not name", f, text)
                continue
            if not is_person and mode not in ("object", "brand") and \
                    not recognisable(f, f"{desc} {raw_cats}".replace("|", " | "), text, mode, allow, teams):
                _skip("a building nobody would recognise", f, text)
                continue
            # a building as it is now: not a building site, not undated, not as it stood decades ago
            if not is_person and BUILDING.search(f) and (re.search(r"(?i)\bunder construction\b|\bconstruction site\b", f"{f} {desc} {raw_cats}")
                                                        or not year or int(year.group(1)) < datetime.now().year - 20):
                _skip("a building site, or a building as it was long ago", f, text)
                continue
            if not (is_person or strict or teams or mode) and other_organisation(text, f"{f} {desc} {raw_cats}") \
                    and f.replace("_", " ") not in main_pictures(text):
                _skip("another organisation that shares a word with the company", f, text)
                continue
            old_photo = bool(year) and int(year.group(1)) < 2008
            # a person in a present role is shown as they are now: a corner kick from Mikel Arteta's playing days stood on a
            # story about the manager (28 December). The capture year, else the upload year.
            now = is_person and bool(role) and not PAST_ROLE.search(role)
            # a camera clock can be wrong (a 2026 game stamped 2011): a later year the title gives stands. With no capture
            # date the title's year is the date (a 2010 premiere uploaded in 2026), and only then the upload year
            titled = [int(y) for y in re.findall(r"(?<!\d)20[0-4]\d(?!\d)", re.sub(r"\(\d{6,}\)", "", f))]
            dated = [int(year.group(1))] + titled if year else titled
            if not dated and (info.get("timestamp") or "")[:2] == "20":
                dated = [int(info["timestamp"][:4])]
            age = datetime.now(timezone.utc).year - max(dated) if now and dated else 0
            if age > (OLD_YEARS if teams or SPORT_ROLE.search(role or "") else LAST_YEARS):
                _skip("too old for a present role", f, text)
                continue
            # ...but a person is recognisable across the years and a street is not: when nothing newer passes, a portrait
            # of this very person from 2000 on stands in (Thaksin Shinawatra: every file on Commons was 2006 or earlier)
            if old_photo and not (is_person and int(year.group(1)) >= OLD_PORTRAIT_FROM):
                _skip("too old", f, text)
                continue
            # a small or thin image looks broken across a full card; so does a panorama, whose 1600 px download is a
            # strip a few hundred pixels tall, blown up five times to fill a 4:5 card (edge-case renders 2026-12-01)
            w_, h_ = info.get("width") or 0, info.get("height") or 0
            if not ok or w_ < 900 or h_ < 600 or w_ > PANORAMA * h_:
                # a recent upright portrait a little under the card's width still fills its frame cleanly: kept as a
                # last resort for the person (2 Dec 2026: Warren Buffett's one public-domain portrait is 818 px wide, and
                # his obituary would have carried a Berkshire Hathaway "for sale" sign)
                if (ok and is_person and not old_photo and small is None
                        and w_ >= SMALL_PORTRAIT[0] and h_ >= SMALL_PORTRAIT[1] and h_ >= w_):
                    small = (info, credit, f)
                else:
                    _skip("too small or panorama" if ok else "refused: " + _refusal(info), f, text)
                continue
            # a person the headline does not name, in a photo of a company or a place: kept back as a last resort for
            # this subject, used only when it was taken at the subject's own event (its name is in the title) and the
            # news is not bad news, where a bystander's face would tie them to it (Kerem, 2026-11-27)
            if not is_person and shows_person(f, raw_cats, allow + " " + text):
                if deferred is None and phrase_in(text, f) and not NEGATIVE.search(allow):
                    deferred = (info, credit, f)
                else:
                    _skip("shows an unnamed person", f, text)
                continue
            if old_photo:
                if aged is None:
                    aged = (info, credit, f)
                continue
            # relevance first: the subject's candidates come best first, so only the first few that pass every
            # check are compared, and the strongest of them goes on the card (focus.visual_score)
            if age > OLD_YEARS:
                last.append((info, credit, f))
                continue
            if age > RECENT_YEARS:
                earlier.append((info, credit, f))   # only when nothing from the last years passes
                continue
            passed.append((info, credit, f))
            if len(passed) >= RANK_AMONG:
                break
        # a mounted picture (a poster, a print, a stamp: a plain light margin all round) never wins; the next one does
        for tier in (passed, earlier[:RANK_AMONG]):
            got = _strongest(tier, is_person) if tier else (None, "", "")
            if got[2]:
                return _remember(found_key, got)
        for one, keep_it in ((deferred, False), (small, False), (aged, True), *((x, True) for x in last[:RANK_AMONG])):
            if one:
                got = _fetched(*one)
                if not poor(got[0], got[2], is_person):
                    return _remember(found_key, got) if keep_it else got
    return None, "", ""


def _remember(key, got):
    if ANSWERS["path"] and got[2]:
        found = ANSWERS["data"].setdefault("found", {})
        files = [f for f in found.pop(key, []) if f != got[2]]
        found[key] = (files + [got[2]])[-FOUND_MAX:]
    return got


GROUND = re.compile(r"\b(stadi(?:um|a)|stade|estadio|stadion|arena|ground|oval|park|field|pitch|course|circuit|speedway|"
                    r"court|dome|coliseum|bowl|velodrome|ice rink|racecourse|lord'?s|wembley|anfield|old trafford)\b", re.I)
RANK_AMONG = 3  # photos of one subject compared for strength; more would trade relevance for looks


# a civilian is not shown in a uniform they have taken off (Gadi Eisenkot, prime minister, as chief of staff in 2016)
_RANK = (r"(?:(?<!Attorney )(?<!Secretary )(?<!Secretary-)(?<!Surgeon )(?<!Solicitor )(?<!Director )(?<!Director-)(?<!Consul )"
         r"(?<!Inspector )(?<!Postmaster )\bGen(?:\.|eral(?! Secretary| Manager| Assembly))|\b(?:Admiral|Adm\.|Brigadier|Colonel|Col\.|"
         r"Sergeant)|\bChief of (?:the )?General Staff|\b(?:Army|Navy|Air Force|Defen[cs]e Forces?|IDF) Chief of (?:the )?Staff)")
MILITARY_ROLE = re.compile(r"\b(general(?! secretary| manager)|admiral|brigadier|colonel|commander|chief of (the )?(general )?staff|"
                           r"military|army|navy|air force|armed forces|soldier|marine)\b", re.I)


def uniformed(person, role, text):
    """True when the file's title, description or categories show `person` in military service while their present role is
    civilian. Silent without a role, and for a person whose role is military or wholly past."""
    present = [x for x in re.split(r"[,;]| and ", role or "") if x.strip() and not PAST_ROLE.search(x)]
    if not present or any(MILITARY_ROLE.search(x) and not re.search(r"(?i)attorney|secretary|surgeon|director|minister", x)
                          for x in present):
        return False
    names = "|".join(re.escape(w) for w in person.split() if len(w) > 2)
    if names and re.search(rf"{_RANK}\.?\s+(?:[A-Z][\w.'-]*\s+){{0,2}}?(?i:{names})\b", text):
        return True
    return bool(re.search(r"(?i)\bin (?:military |army |navy )uniform\b", text))


OFFICIAL_PORTRAIT = re.compile(r"\bofficial\b.{0,30}\b(portrait|photo)|\bportrait officiel\b", re.I)
OFFICIAL_LEAD = 0.15


# what a file shows that a headline's subject never is (29 December: a wooden post, a drawing of a ballroom, a statue of
# another man, an empty footbridge), and a second named person beside the one the story is about
NOT_THE_SUBJECT = re.compile(r"\b(statues?|busts?|memorials?|renderings?|artist'?s impression|drawings?|passerelle|footbridge|"
                             r"walkway|lamp ?posts?|totem)\b|\bstation\b.{0,20}\bsign\b", re.I)
SECOND_PERSON = re.compile(r"\bwith (?!the\b)[A-Z][\w'-]+ [A-Z][\w'-]+")
FACE_SHARE = 0.08   # the head's height as a share of the picture's: below it a reader cannot tell who it is


def not_the_subject(file_, about, text, person):
    """True when the file shows something the story's words never name: judged on its title and description."""
    if person:
        return bool(SECOND_PERSON.search(re.sub(r"\.\w+$", "", file_)))
    told = (text or "").lower()
    return any(not all(w in told for w in re.findall(r"\w+", m.group(0).lower())) for m in NOT_THE_SUBJECT.finditer(f"{file_} {about}"))


def poor(path, file_, person):
    """True when the downloaded picture cannot stand: a mounted print, or a person's picture the face model (faces.py) finds
    no single recognisable face in. Without the model: the skin finder, which misses most studio and close portraits, so a miss refuses only a wide picture (a driver far off on the grass);
    an upright one is cut around its person. A file that calls itself a portrait is one."""
    from . import faces, focus
    if border.framed(path):
        return True
    found = faces.find(path) if person else None
    if found is not None:
        return bool(faces.problem(found))
    size = focus.jpeg_size(path)
    if not person or not size or re.search(r"(?i)\bportrait\b|\bofficial\b", file_):
        return False
    face = focus.detect_face(path)
    if not face:
        return size[0] > 1.1 * size[1]
    return 1.3 * face[2] * size[0] / size[1] < FACE_SHARE


# a company's or an institution's building says nothing to a reader who cannot tell whose it is (29 December: a tower for
# Tencent, Istanbul towers for a central bank, the old Senate chamber for a Supreme Court ruling)
BUILDING = re.compile(r"\b(buildings?|bldg|headquarters|headquarter|head office|hq|offices?|towers?|skyscraper|campus|capitol|courthouse|court|"
                      r"parliament|ministry|embassy|chamber|cent(?:re|er)|factory|plant)\b", re.I)
PORT = re.compile(r"\b(airport|harbou?r|port)\b", re.I)
# "park" is no ground: it let Apple Park and Menlo Park through
OPEN_SITE = re.compile(r"\b(stadium|arena)\b", re.I)
SIGNED = re.compile(r"\b(signs?|signage|logos?|lettering)\b", re.I)


def _item(name, mode):
    """Wikidata's claims for the company, or the institution or place a venue or picture query names; {} when nobody knows."""
    try:
        return venue_entity(name, mode == "venue-exact")[1] if mode else company_entity(name)[1]
    except Exception:  # noqa: BLE001  no entity: the other ways of knowing a building still stand
        return {}


def other_organisation(name, shown):
    """True when the file has a word of the company's name and not the name: Hyundai Motor drew a Hyundai store's doughnuts."""
    words = [w for w in re.findall(r"\w+", _fold(name).lower()) if w not in ("the", "inc", "corp", "co", "ltd", "plc", "group", "holdings")]
    have = " ".join(re.findall(r"\w+", _fold(shown.replace("_", " ")).lower()))
    return len(words) > 1 and any(f" {w} " in f" {have} " for w in words) and f" {' '.join(words)} " not in f" {have} "


def main_pictures(name, mode=""):
    """The files Wikidata gives the item as its own picture, and those of its head office (P159) when that is a building."""
    claims = [_item(name, mode)]
    try:
        for qid in _claim_ids(claims[0], "P159")[:2]:
            seat = _get(f"https://www.wikidata.org/wiki/Special:EntityData/{qid}.json")["entities"][qid].get("claims", {})
            if _is_venue(seat):   # a city's picture is a skyline
                claims.append(seat)
    except Exception:  # noqa: BLE001  the item's own picture still counts
        pass
    return {x["mainsnak"]["datavalue"]["value"].replace("_", " ") for c in claims for x in c.get("P18", []) if "datavalue" in x["mainsnak"]}


def recognisable(file_, about, name, mode="", told="", sport=False):
    """False for a company's or institution's building that carries no sign or logo, is not the item's or its head office's
    own picture, and is not a landmark the headline names. A branch is not the institution. A sports ground is a building
    like any other unless the story is about sport or the place itself; an airport or a port never is one."""
    shown = f"{file_} {about}"
    venue = bool(mode) and mode != "hq"
    if re.search(r"(?i)\bbranch\b", file_):
        return False
    if (sport or venue) and (GROUND.search(f"{name} {file_}") or OPEN_SITE.search(f"{name} {file_}")) or PORT.search(f"{name} {file_}"):
        return True
    premises = mode == "hq" or BUILDING.search(shown) or OPEN_SITE.search(file_)
    if not premises or SIGNED.search(shown):
        return True
    if venue:
        words = [w for w in re.findall(r"\w{3,}", name.lower()) if w not in ("the", "and", "building", "headquarters")]
        if words and all(re.search(rf"\b{re.escape(w)}\b", told.lower()) for w in words):
            return True
    return file_.replace("_", " ") in main_pictures(name, "" if mode == "hq" else mode)


def _strongest(passed, person=False):
    """The visually strongest of photos that all passed (the first on a tie: it ranked higher for relevance)."""
    from . import focus
    best, best_score = None, None
    for info, credit, f in passed:
        try:
            got = _fetched(info, credit, f)
        except Exception:  # noqa: BLE001  a file that will not load is skipped
            continue
        if poor(got[0], f, person):
            continue
        # among photos of one person an official portrait stands before a candid that only scores a little higher: von der
        # Leyen side on behind somebody's phone beat her portrait of 2020
        score = focus.visual_score(got[0]) + (OFFICIAL_LEAD if OFFICIAL_PORTRAIT.search(f) else 0)
        if best is None or score > best_score + 0.05:
            best, best_score = got, score
    return best or (None, "", "")


def _fetched(info, credit, f):
    p = CACHE / cache_name(f)
    download_photo(p, info, f)
    return p, credit, f
