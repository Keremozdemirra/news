"""Licensed footage for a story: find one video clip we are allowed to reuse, or say there is none.

Prototype, not wired into the pipeline. The rules are in brand/research/video.md; the short version:

  - Only two machine-checkable sources are on the allow-list: the NASA Image and Video Library and Wikimedia
    Commons videos under CC0, CC BY, or "public domain" that credits a US federal author.
  - Never CC BY-SA, ND or NC (a Reel with an edited clip would have to be shared alike, which Instagram's terms
    do not allow), never footage credited to a company or another agency, never press conferences.
  - Relevance is strict like the photo guards: the story's named subject must be in the clip's title or description,
    and the story's other key words must overlap. A clip that fits only the company is archive footage, and the
    Reel says so on screen.
  - Audio is always dropped: licensed music is the one thing Instagram detects and the metadata never states.

match() returns (candidate, why not) so a miss is explained in the log. Standard library only.
"""
import gzip
import json
import re
import subprocess
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

UA = {"User-Agent": "boardread.news build (+https://boardread.news/about/)"}
NASA_API = "https://images-api.nasa.gov"
COMMONS_API = "https://commons.wikimedia.org/w/api.php"

EVENT_DAYS = 7  # a clip this young counts as the event; older is archive footage and is labelled as such
ARCHIVE_DAYS = 3 * 365
MIN_SECONDS, MAX_SECONDS = 6, 600
STOP = set("""a an the and or of to in on at for from with by as is are was were be been it its this that these those
says say said after over into than then will would could may might has have had not no new more less up down out off
about across against between per via who what when where why how also one two three four five six seven eight nine ten
his her their our your you they them he she we us""".split())

# NASA's library holds footage that is not NASA's: contractor, partner and foreign-agency material.
# Checked against the creator field: footage credited to these is theirs, even when NASA hosts it.
THIRD_PARTY_CREATOR = re.compile(r"spacex|boeing|lockheed|northrop|blue origin|sierra space|axiom|\besa\b|jaxa|roscosmos|"
                                 r"\bcsa\b|airbus|ula\b|rocket lab|virgin|firefly|intuitive machines", re.I)
# Checked against the description: words that say someone holds rights.
THIRD_PARTY_RIGHTS = re.compile(r"courtesy|copyright|©|licensed|used with permission|all rights reserved|video provided by", re.I)
# a talking head or a meeting is not footage of an event, and it carries speaker likenesses we cannot clear
NOT_BROLL = re.compile(r"news conference|briefing|press conference|hangout|live (?:\w+ )?(?:coverage|stream)|town hall|"
                       r"interview|podcast|trailer|promo|music|song|full replay|webcast", re.I)
OFFICIAL = {"dvids", "ecav", "whitehouse", "kremlin", "bluesky", "telegram"}  # a government's own footage: people on screen are officials at work, not likenesses to clear
PROMO = re.compile(r"trailer|promo|music|song|podcast|full replay", re.I)
# Commons "public domain" is the uploader's claim; we accept it only when the credit names a US federal author
US_GOV = re.compile(r"\bNASA\b|NOAA|U\.?S\.? (?:Navy|Army|Air Force|Marine|Coast Guard|Department|Geological|Forest|"
                    r"Fish|Space Force|Government)|United States (?:Navy|Army|Air Force|Department|Government)|"
                    r"White House|DVIDS|\bUSGS\b|\bNIST\b|\bFEMA\b|Department of (?:Defense|War|Energy|State)", re.I)


def _get(url, timeout=30):
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=timeout) as r:
            raw = r.read()
    except OSError:  # a CA file that lacks an intermediate certificate (the desk's Mac): curl takes its own route
        raw = subprocess.run(["curl", "-gfsS", "--compressed", "--max-time", str(timeout), "-A", UA["User-Agent"], url],
                             check=True, capture_output=True, timeout=timeout + 5).stdout
    return gzip.decompress(raw) if raw[:2] == b"\x1f\x8b" else raw


def _json(url):
    return json.loads(_get(url))


def _stem(w):
    return re.sub(r"(?:ing|ed|es|s)$", "", w) if len(w) > 4 else w


def words(text):
    """Content words, lightly stemmed so 'launches' meets 'launch'."""
    return {_stem(w) for w in re.findall(r"[a-z0-9][a-z0-9\-]+", (text or "").lower().replace("’", "'")) if w not in STOP and len(w) > 2}


def subjects(post):
    """Named subjects of the story: company, person, and the capitalised names in the headline."""
    head = post["headlines"][0]
    names = [post.get("company"), post.get("person")]
    # a headline's first word is capitalised whatever it is: "Hurricane batters Jamaica" names no hurricane and "Documents say ..." no
    # document. A single first word counts only as the story's own company or person (the record names it); a first word that
    # opens a longer name ("Declan Rice", "Roman Space Telescope") counts as that name.
    for m in re.finditer(r"(?<![.!?] )\b[A-Z][A-Za-z0-9\-]+(?: [A-Z0-9][A-Za-z0-9\-]*)*", head):
        if m.start() == 0 and " " not in m.group(0) and m.group(0).lower() not in {(n or "").lower() for n in names}:
            continue
        names.append(m.group(0))
    out = []
    for n in names:
        n = (n or "").strip()
        if len(n) > 2 and n.lower() not in STOP and n not in out and n.lower() not in {"the", "u.s", "us"}:
            out.append(n)
    return out


# a subject that names an agency, a country or a date names no footage: "NASA" is in every NASA title and "October" in every
# monthly show. A story is matched on its specific subject (a telescope, a mission, a ship, a company); with none there is no clip.
GENERIC = {"nasa", "noaa", "us", "u.s", "u.s.", "usa", "eu", "uk", "un", "white house", "congress", "senate", "house", "pentagon", "washington",
           "america", "american", "united states", "europe", "european union", "china", "russia", "india", "japan", "germany", "france",
           "january", "february", "march", "april", "may", "june", "july", "august", "september", "october", "november", "december",
           "monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday", "the", "first", "new", "report", "says",
           # a country or a nationality is no subject for footage: it is in the title of every documentary about the place, whatever the
           # story is (a fiscal story matched an outback documentary on "Australia")
           "australia", "australian", "australia's", "britain", "british", "england", "english", "scotland", "wales", "ireland", "irish",
           "france", "french", "spain", "spanish", "italy", "italian", "poland", "polish", "ukraine", "ukrainian", "turkey", "turkish",
           "korea", "korean", "south korea", "north korea", "taiwan", "hong kong", "singapore", "indonesia", "indonesian", "pakistan",
           "bangladesh", "iran", "iranian", "israel", "israeli", "saudi arabia", "egypt", "nigeria", "south africa", "kenya", "brazil",
           "brazilian", "argentina", "mexico", "mexican", "canada", "canadian", "venezuela", "cuba", "vietnam", "thailand", "malaysia",
           "philippines", "netherlands", "dutch", "belgium", "sweden", "swedish", "norway", "norwegian", "denmark", "finland", "greece",
           "switzerland", "swiss", "austria", "portugal", "hungary", "romania", "czech", "african", "asian", "arab", "gulf", "middle east"}


_OFFICE = (r"(?:president|vice[- ]president|prime minister|premier|chancellor|minister|secretary|commissioner|senator|sen\.|rep\.|governor|gov\.|"
           r"mayor|king|queen|prince|princess|pope|judge|justice|general|gen\.|admiral|ambassador|chief executive|ceo|chair(?:man|woman)?|"
           r"director|speaker|leader|taoiseach|dr\.|mr\.|mrs\.|ms\.)")
_PARTICLES = {"von", "van", "der", "den", "de", "del", "della", "da", "di", "do", "dos", "bin", "ibn", "al", "el", "la", "le"}
_NOT_SUBJECT = {"western", "eastern", "northern", "southern", "west", "east", "north", "south", "american", "european"}


def not_possessive(text):
    """"Zelenskyy's meeting" and "Rollins' visit" without the possessive, for comparing names; a name's own apostrophe (O'Neill) stays."""
    return re.sub(r"(?<=\w)['\u2019]s\b|(?<=s)['\u2019](?!\w)", "", text or "")


def names_person(person, text):
    """Does the text name this person, in any usual spelling? The full name, or the family name with its particles ("von der Leyen") straight
    after an office ("Commissioner Kubilius"). A bare surname, and a surname after somebody else's first name, is anybody who shares it."""
    from . import entities as E
    from . import people
    text = " ".join(people.surname_key(w) for w in re.findall(r"[\w'-]+|\.", not_possessive(E._fold(text))))
    plain = " ".join(text.replace(".", " ").split())
    for name in [person or "", *people.ALSO.get(person or "", [])]:
        parts = [people.surname_key(w) for w in E._fold(name).replace(".", " ").split()]
        if len(parts) < 2:
            continue
        rest = r"\s+".join(re.escape(w) for w in parts[1:])
        if re.search(rf"(?<!\w){re.escape(parts[0])}(?:\s+\w+)?\s+{rest}(?!\w)", plain):
            return True
        k = next((i for i, w in enumerate(parts[1:], 1) if w in _PARTICLES), len(parts) - 1)
        last = r"\s+".join(re.escape(w) for w in parts[k:])
        if re.search(rf"(?<!\w){_OFFICE.replace(chr(92) + '.', '')}\s+{last}(?!\w)", plain):
            return True
    return False


def known_people():
    from . import people
    return [n for sides in people.GROUPS.values() for names in sides.values() for n in names]


# what is only called after a person or belongs to them: "Trump Tower", "Trump's veto", "Trump-linked"
_THEIR_THING = (r"(?:['\u2019](?:s\b|(?!\w))|-(?:linked|era|backed|branded|appointed|owned)| (?:administration|government|cabinet|era|white house|officials?|aides?|"
                r"allies|tariffs?|tower|library|organi[sz]ation|family|golf|hotel|foundation|media|projects?|accounts?)\b)")
_LEAD = {"former", "ex", "late", "acting", "interim", "deputy", "vice", "prime", "first", "chief", "foreign", "finance", "interior", "attorney", "the", "new"}
_CROWNED = {"king", "queen", "prince", "princess", "pope"}


def _full_names(head):
    """The full names a headline may hold, for Wikidata to settle. A run of capitalised words is cut at an office and the words around it, so
    "Former Canadian Prime Minister Paul Martin" gives Paul Martin; a longer run also gives its last two words ("Comedian Paul Martin")."""
    office = re.compile(rf"{_OFFICE}$", re.I)
    runs, cur = [], []
    for raw in re.sub(r"(?<=\w)['\u2019]s\b|(?<=s)['\u2019](?!\w)", ",", head).split():
        w = re.sub(r"^(?:ex|former)-", "", raw.strip("\"\u201c\u201d\u2018\u2019'()[],;:!?"), flags=re.I)
        bare = w.rstrip(".").lower()
        name = bool(re.match(r"[^\W\d_a-z]", w)) or (cur and bare in _PARTICLES)
        cut = bare in _LEAD or (bool(office.match(w)) or bool(office.match(bare))) and bare not in _CROWNED
        if name and not cut:
            cur.append(w)
        if (not name or cut or raw[-1:] in ",;:!?") and cur:
            runs.append(cur)
            cur = []
    out = []
    for run in runs + [cur]:
        while run and run[-1].lower() in _PARTICLES:
            run = run[:-1]
        solid = [i for i, w in enumerate(run) if w.lower() not in _PARTICLES or w[0].isupper()]
        for pick in ([run] if 2 <= len(solid) <= 3 else []) + ([run[-2:]] if len(run) > 2 else []):
            if all(len(w.rstrip(".")) > 1 and not w.isupper() for w in (pick[0], pick[-1])):
                out.append(" ".join(pick))
    return out


def main_people(post):
    """Whom the story is about: its person field; without one, the well-known people its headline names, by surname too ("Modi opens ..."),
    and a full name in it that Wikidata knows as a person. "Trump administration" is an office and no person."""
    from . import entities as E
    main = (post.get("person") or "").strip()
    if main:
        return [main]
    head = post["headlines"][0]
    known = _known_themselves(head)
    have, found = {E._fold(n).lower() for n in known}, []
    for n in _full_names(head):
        if E._fold(n).lower() not in have and not any(f.endswith(n) for f in found) and not E.PLACES.search(n.lower()) and E.is_human(n):
            found.append(n)
    return known + found


_ALONE = set("trump macron starmer merz modi carney erdogan meloni sheinbaum takaichi leyen zelensky vance rubio bessent lutnick hegseth kushner "
             "witkoff noem gabbard leavitt lagarde nabiullina powell altman nadella pichai zuckerberg musk bezos hassabis dimon newsom desantis "
             "pritzker hochul whitmer frederiksen georgieva".split())


def _headline_known(head):
    """{name: [where a mention ends]} of the well-known people a headline names: by full name, or by a surname that
    means one person in the news (_ALONE). "Johnson" and "Bondi" (the beach) need the first name, and "Starmind" is not Starmer."""
    from . import entities as E
    from . import people
    key = lambda w: people.surname_key(E._fold(w))  # noqa: E731
    everybody, out = known_people(), {}
    for m in re.finditer(r"[^\W\d_][\w]*", head):
        w = key(m.group(0))
        if not m.group(0)[0].isupper():
            continue
        before = [key(x) for x in re.findall(r"[^\W\d_][\w]*", head[:m.start()])[-3:]]
        for n in everybody:
            if w != key(n.split()[-1]):
                continue
            given = key(n.split()[0])
            alone = w in _ALONE
            if given in before or (alone and not E.namesake(n.split()[0], n.split()[-1], head, name_words=n.split())):
                out.setdefault(n, []).append(m.end())
        if m.group(0) == "Xi" and "Xi Jinping" not in out:
            out["Xi Jinping"] = [m.end()]
        if m.group(0) == "Lula":
            out["Luiz In\u00e1cio Lula da Silva"] = [m.end()]
    return out


def _known_themselves(text):
    """The well-known people a text names, without those only a thing is called after ("the Trump tariffs")."""
    return [n for n, spans in _headline_known(text).items() if any(not re.match(_THEIR_THING, text[end:], re.I) for end in spans)]


def people_of(post):
    """Everybody the story is about or its headline names, the story's own people first."""
    main = main_people(post)
    return main + [n for n in _headline_known(post["headlines"][0]) if n not in main]


def _somebody_else(mine, text):
    """A well-known person the text names, by full name or an unmistakable surname, who is not one of `mine`; else ""."""
    alone = _known_themselves(text)
    return next((n for n in known_people() if n not in mine and (n in alone or names_person(n, text))), "")


def names_subject(post, text, countries=True):
    """Does the text name an organisation, a place or a thing of the story? A country in the headline's first word counts ("India builds ...")."""
    from . import entities as E
    first = post["headlines"][0].split()[0].strip(",:'\u2019")
    first = re.sub(r"['\u2019]s$", "", first)
    names = [post.get("venue") or "", *(post.get("orgs") or []), *subjects(post)] + [first] * bool(E.PLACES.fullmatch(first.lower()))
    out = {n.lower() for n in people_of(post)} | {w.lower() for n in people_of(post) for w in n.split()}
    return any(re.search(rf"(?<!\w){re.escape(n)}(?!\w)", text, 0 if len(n) <= 4 else re.I)
               for n in names if n and n.lower() not in _NOT_SUBJECT and n.lower() not in out and (countries or not E.PLACES.fullmatch(n.lower())))


_DEFENCE = re.compile(r"\b(?:military|army|navy|naval|air force|marines?|troops?|soldiers?|missiles?|drills?|defen[cs]e|nato|war|strikes?|drones?|"
                      r"warships?|pentagon|weapons?|arms|forces|jets?)\b", re.I)


def stands_for(post, text, aliases=None, military=False):
    """(ok, why): may a clip whose own words are `text` stand for this story? The one check every clip passes, whatever found it
    (28 Dec 2026: three rules on three paths each let a wrong face through). A story about a person needs that person named; any other
    story an organisation or place of it. A clip that names a well-known person and nobody of the story is somebody else's news.
    `aliases`: an account's own post shows the account, so the account must be the story's person or be named by the story. A country
    is no such name: "Canada" let Mark Carney's tribute open the Short on Paul Martin's death (14 Dec 2026).
    `military`: an armed forces clip names countries of every exercise and visit; under a story that is not about defence they prove nothing."""
    from . import entities as E
    main, mine = main_people(post), people_of(post)
    countries = not military or bool(_DEFENCE.search(post["headlines"][0]))
    if aliases is not None:
        own = [a for a in aliases if not E.PLACES.fullmatch(a.lower())] if main else aliases
        if not names_account(post, own):
            return False, "the account is not the story's own subject"
        if any(re.search(rf"(?<!\w){re.escape(a)}(?!\w)", n, re.I) for a in own for n in main):
            # the person's own account speaks in the first person ("We will build 500,000 homes"): it must be about the story
            shared = words(post["headlines"][0]) - words(" ".join([*aliases, *main])) - _PARTICLES
            if names_subject(post, text) or any(names_person(n, text) for n in mine) or len(shared & words(text)) >= 2:
                return True, "the person's own account on the story's subject"
            return False, "the person's own account on something else"
    other = _somebody_else(mine, text)
    if main:
        if not any(names_person(n, text) for n in main):
            return False, f"does not name {main[0]}"
        # the person with somebody else, and nothing more of the story: von der Leyen welcoming Zelenskyy is not her visit to Belgrade
        if other and not names_subject(post, text, countries) and not any(names_person(n, text) for n in mine if n not in main):
            return False, f"shows {main[0]} with {other}, nothing else of the story"
        return True, f"names {main[0]}"
    if any(names_person(n, text) for n in mine):
        return True, "names a person of the headline"
    if other:
        return False, f"names {other}, nobody of the story"
    return (True, "names a subject of the story") if names_subject(post, text, countries) else (False, "names no subject of the story")


def clip_stands_for(post, c):
    """stands_for of a clip in the library's or the desk's shape. The recording the story was written from (its link is the clip's page)
    needs no such words, unless they name a well-known person and nobody of the story."""
    from .videodesk import told_from
    text = c.get("said") or f"{c.get('title') or c.get('alt') or ''} {_strip(c.get('desc') or '')}"
    if told_from(c, post.get("urls"))[0]:
        mine = people_of(post)
        other = _somebody_else(mine, text)
        if not other or any(names_person(n, text) for n in mine):
            return True, "the story's own recording"
        return False, f"the story's own recording, but it names {other}, nobody of the story"
    return stands_for(post, text, (c.get("aliases") or []) if c.get("source") in ("bluesky", "telegram", "kremlin") else None,
                      military=c.get("source") == "dvids")


def relevance(post, title, desc):
    """(ok, why). The named subject must be in the clip's title, and at least two of the headline's
    other key words in its title or description: 'SpaceX' alone matches every Crew launch, which is not the story."""
    squash = lambda t: re.sub(r"[\s\-]+", "", t.lower().replace("’", "'"))  # noqa: E731  "Space X" meets "SpaceX"
    text = squash(f"{title} {desc}")
    named = [s for s in subjects(post) if s.lower() not in GENERIC]
    if not named:
        return False, "the story names no specific subject (only an agency, a country or a date)"
    # the subject must be in the clip's TITLE: a name that only turns up in a long description matched an actress's biography to a
    # football headline and a lunar charter to a bond sale (the 1-8 Dec measurement, 8 Dec 2026)
    subs = [s for s in named if squash(s) in squash(title)]
    if not subs:  # the story's person under another form of the name: "Sen. Kelly", "President Trump" (surname of 4+ letters, whole word)
        who = (post.get("person") or "").split()
        if len(who) >= 2 and len(who[-1]) >= 4 and who[-1].lower() not in GENERIC and re.search(rf"\b{re.escape(who[-1])}\b", title, re.I):
            subs = [post["person"]]
    if not subs:
        return False, "no named subject of the story appears in the clip's title"
    # the particles and parts of the subject's own name are no further evidence: "von" and "der" beside "Leyen" (17 Dec 2026)
    head_words = words(post["headlines"][0]) - words(" ".join(subjects(post) + people_of(post))) - _PARTICLES
    hits = sorted(head_words & words(f"{title} {desc}"))
    if len(hits) < 2:
        return False, f"subject {subs[0]!r} matches but only {len(hits)} other headline word(s) do ({hits})"
    return True, f"subject {subs[0]!r}, words {hits}"


def age_class(date, now, max_days=ARCHIVE_DAYS):
    days = (now - date).days
    if days < -1:
        return None
    return "event" if days <= EVENT_DAYS else "archive" if days <= max_days else None


def _dt(s):
    s = (s or "").strip()
    m = re.search(r"(\d{4})-(\d{2})-(\d{2})", s)
    if m:
        try:
            return datetime(int(m[1]), int(m[2]), int(m[3]), tzinfo=timezone.utc)
        except ValueError:  # "2023-00-00": a year with no month is a year (measured: 10 of 102 stories died on it)
            return datetime(int(m[1]), 7, 1, tzinfo=timezone.utc)
    m = re.search(r"(\d{1,2}) (\w+) (\d{4})", s)
    if m:
        try:
            return datetime.strptime(f"{m[1]} {m[2][:3]} {m[3]}", "%d %b %Y").replace(tzinfo=timezone.utc)
        except ValueError:
            pass
    m = re.search(r"(\d{4})", s)
    return datetime(int(m[1]), 7, 1, tzinfo=timezone.utc) if m else None


def queries(post):
    """Search strings, narrow first: the headline's key words, then each named subject alone. The search engines
    AND their terms, so the long query finds the exact event and the short one finds archive footage of the subject."""
    head = post["headlines"][0]
    ws = [w for w in re.findall(r"[A-Za-z0-9\-]+", head) if w.lower() not in STOP and len(w) > 2]
    subs = subjects(post)
    rest = [w for w in ws if not any(w.lower() in s.lower() for s in subs)]
    out = [" ".join(ws[:4])] + [f"{s} {k}" for s in subs[:1] for k in rest[:3]] + subs[:2]
    return list(dict.fromkeys(q for q in out if q))


# ---- NASA Image and Video Library ------------------------------------------------------------------------------

def nasa_candidates(post, now):
    seen = set()
    for q in queries(post):
        got = _json(f"{NASA_API}/search?q={urllib.parse.quote(q)}&media_type=video&year_start={now.year - 3}")["collection"]["items"]
        for it in got[:25]:
            d = it["data"][0]
            if d["nasa_id"] not in seen:
                seen.add(d["nasa_id"])
                yield _nasa_item(d)


def _nasa_item(d):
    return {"source": "nasa", "id": d["nasa_id"], "title": d.get("title", ""), "desc": d.get("description", ""),
            "date": _dt(d.get("date_created")), "center": d.get("center", ""),
            "creator": " ".join(filter(None, [d.get("photographer"), d.get("secondary_creator")])),
            "licence": "NASA media, not subject to copyright in the US",
            "page": f"https://images.nasa.gov/details/{urllib.parse.quote(d['nasa_id'])}"}


def nasa_check(c):
    """Problems that make a NASA item unusable even when it matches."""
    out = []
    if not c["center"]:
        out.append("no NASA centre code, so not NASA-produced")
    m = THIRD_PARTY_CREATOR.search(c["creator"]) or THIRD_PARTY_RIGHTS.search(f"{c['title']} {c['desc']}")
    if m:
        out.append(f"third-party marker {m.group(0)!r} in the creator or description")
    return out


def nasa_files(c):
    """The MP4 renditions of an item, best first: (url, label)."""
    items = _json(f"{NASA_API}/asset/{urllib.parse.quote(c['id'])}")["collection"]["items"]
    urls = [i["href"] for i in items if i["href"].lower().endswith(".mp4")]
    rank = {"~large": 0, "~medium": 1, "~orig": 2, "~small": 3, "~mobile": 4}  # 1080p first; orig can be 4K and huge
    urls.sort(key=lambda u: next((v for k, v in rank.items() if k in u), 9))
    return [(u.replace("http://", "https://"), "") for u in urls]


# ---- Wikimedia Commons -----------------------------------------------------------------------------------------

COMMONS_META = "LicenseShortName|Artist|Credit|UsageTerms|AttributionRequired|DateTimeOriginal|ImageDescription|Restrictions|ObjectName"


def _strip(h):
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", h or "")).strip()


def commons_candidates(post, now):
    pages = {}
    for q in queries(post):
        url = (f"{COMMONS_API}?action=query&format=json&generator=search&gsrnamespace=6&gsrlimit=20&gsrsearch="
               f"{urllib.parse.quote('filetype:video ' + q)}&prop=imageinfo&iiprop=url|mime|size|timestamp|mediatype|extmetadata"
               f"&iiextmetadatafilter={COMMONS_META}")
        pages.update(_json(url).get("query", {}).get("pages", {}) or {})
    for p in pages.values():
        ii = (p.get("imageinfo") or [{}])[0]
        m = {k: _strip(v.get("value", "")) for k, v in (ii.get("extmetadata") or {}).items()}
        if ii.get("mediatype") != "VIDEO":
            continue
        yield {"source": "commons", "id": p["title"], "title": p["title"].removeprefix("File:").rsplit(".", 1)[0],
               "desc": m.get("ImageDescription", ""), "date": _dt(m.get("DateTimeOriginal")) or _dt(ii.get("timestamp")),
               "creator": m.get("Artist", ""), "credit": m.get("Credit", ""), "licence": m.get("LicenseShortName", ""),
               "restrictions": m.get("Restrictions", ""), "url": ii.get("url"), "size": ii.get("size", 0),
               "page": "https://commons.wikimedia.org/wiki/" + urllib.parse.quote(p["title"].replace(" ", "_"))}


def commons_check(c):
    out = []
    lic = c["licence"]
    if re.fullmatch(r"CC0.*|CC BY (?:3\.0|4\.0)(?: .*)?|CC BY 2\.\d", lic) and "SA" not in lic and "ND" not in lic and "NC" not in lic:
        pass
    elif re.fullmatch(r"Public domain|PD.*", lic):
        if not US_GOV.search(f"{c['creator']} {c['credit']} {c['desc']}"):
            out.append("'public domain' is the uploader's claim and no US federal author is named")
    else:
        out.append(f"licence {lic!r} is not CC0, CC BY or verified US-government public domain")
    if lic.startswith("CC") and not re.search(r"own work", c["credit"], re.I) and not US_GOV.search(f"{c['creator']} {c['credit']}"):
        out.append("not marked 'Own work' by the uploader: a CC licence on a re-upload cannot be traced to its owner")
    if c["restrictions"]:
        out.append(f"Commons marks a restriction: {c['restrictions']}")
    if THIRD_PARTY_CREATOR.search(f"{c['creator']} {c['credit']}") and not re.search(r"NASA", c["creator"] + c["credit"]):
        out.append("credited to a company or foreign agency")
    return out


# ---- Internet Archive: public-domain footage of US federal agencies -------------------------------------------------
# The Archive's own licence field is the uploader's claim, as on Commons: an item counts only when it is marked public domain (or
# CC0) AND its creator, title or description names a US federal author (US_GOV), and nothing in it says someone holds rights.
# Federal footage may be old: it is labelled archive footage, and is allowed to be 25 years old (the NASA and NOAA catalogues are).
ARCHIVE_API = "https://archive.org"
ARCHIVE_FEDERAL_DAYS = 25 * 365
PD_LICENCE = re.compile(r"publicdomain|/zero/1\.0|/mark/1\.0", re.I)


def archive_candidates(post, now):
    seen = set()
    for q in queries(post)[:3]:
        url = (f"{ARCHIVE_API}/advancedsearch.php?q={urllib.parse.quote('(' + q + ') AND mediatype:movies AND licenseurl:(*publicdomain* OR *zero*)')}"
               "&fl[]=identifier&fl[]=title&fl[]=description&fl[]=creator&fl[]=date&fl[]=licenseurl&rows=12&output=json")
        for d in (_json(url).get("response", {}).get("docs") or [])[:8]:
            if d["identifier"] in seen:
                continue
            seen.add(d["identifier"])
            desc = d.get("description") or ""
            yield {"source": "archive", "id": d["identifier"], "title": d.get("title") or "", "desc": desc if isinstance(desc, str) else " ".join(desc),
                   "date": _dt(d.get("date")), "creator": d.get("creator") if isinstance(d.get("creator"), str) else " ".join(d.get("creator") or []),
                   "licence": d.get("licenseurl") or "", "max_days": ARCHIVE_FEDERAL_DAYS,
                   "page": f"{ARCHIVE_API}/details/{urllib.parse.quote(d['identifier'])}"}


def archive_check(c):
    out = []
    if not PD_LICENCE.search(c["licence"]):
        out.append("not marked public domain or CC0 on the Internet Archive")
    if not US_GOV.search(f"{c['creator']} {c['title']} {c['desc']}"):
        out.append("no US federal author is named: 'public domain' on the Archive is the uploader's claim")
    m = THIRD_PARTY_CREATOR.search(c["creator"]) or THIRD_PARTY_RIGHTS.search(f"{c['title']} {c['desc']}")
    if m:
        out.append(f"third-party marker {m.group(0)!r}")
    return out


def archive_file(c):
    """The MP4 of an Archive item (the smallest derivative at 720 p or more, else the largest), or ''."""
    files = _json(f"{ARCHIVE_API}/metadata/{urllib.parse.quote(c['id'])}").get("files") or []
    mp4 = [f for f in files if str(f.get("name", "")).lower().endswith(".mp4") and f.get("source") in ("derivative", "original")]
    mp4.sort(key=lambda f: -int(f.get("height") or 0))
    return f"{ARCHIVE_API}/download/{urllib.parse.quote(c['id'])}/{urllib.parse.quote(mp4[0]['name'])}" if mp4 else ""


# ---- DVIDS: the Department of Defense's own footage, public domain as a work of US federal employees ------------------
# Its API needs a key; the site's RSS search does not. Search results mix photos and videos, so only /video/ links count. The page
# names the licence and links the CloudFront MP4; a page that does not say PUBLIC DOMAIN, or says courtesy or copyright, is refused.
DVIDS = "https://www.dvidshub.net"
DVIDS_UA = {"User-Agent": "Mozilla/5.0 (compatible; boardread.news build; +https://boardread.news/about/)"}


def dvids_candidates(post, now):
    import xml.etree.ElementTree as ET
    from email.utils import parsedate_to_datetime
    seen = set()
    for q in queries(post)[:3]:
        raw = _get_ua(f"{DVIDS}/rss/search?q={urllib.parse.quote(q)}&type=video", DVIDS_UA)
        for it in ET.fromstring(raw).iter("item"):
            link = it.findtext("link") or ""
            if "/video/" not in link or link in seen:
                continue
            seen.add(link)
            try:
                date = parsedate_to_datetime(it.findtext("pubDate") or "").astimezone(timezone.utc)
            except (TypeError, ValueError):
                date = None
            yield {"source": "dvids", "id": link.rstrip("/").split("/video/")[1].split("/")[0], "title": it.findtext("title") or "",
                   "desc": it.findtext("description") or "", "date": date, "creator": it.findtext("author") or "",
                   "licence": "public domain (US Department of Defense)", "page": link}


def _get_ua(url, headers, timeout=30):
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=timeout) as r:
            return r.read()
    except OSError:  # as _get: a CA file that lacks an intermediate certificate; every DVIDS search failed on it (measured 12 Dec 2026)
        return subprocess.run(["curl", "-gfsS", "--compressed", "--max-time", str(timeout), "-A", headers["User-Agent"], url],
                              check=True, capture_output=True, timeout=timeout + 5).stdout


def dvids_check(c):
    m = THIRD_PARTY_RIGHTS.search(f"{c['title']} {c['desc']}")
    return [f"third-party marker {m.group(0)!r}"] if m else []


def dvids_file(c):
    """The MP4 on the clip's page, or '' when the page does not mark it public domain."""
    html = _get_ua(c["page"], DVIDS_UA).decode("utf-8", "replace")
    if "PUBLIC DOMAIN" not in html.upper():
        return ""
    m = re.search(r"https://[a-z0-9]+\.cloudfront\.net/video/[^\"']+?\.mp4", html)
    return m.group(0) if m else ""


# ---- European Commission Audiovisual Service -----------------------------------------------------------------------
# Terms read 2026-12-12 at https://audiovisual.ec.europa.eu/en/terms-of-use : "Unless otherwise indicated (e.g. in individual copyright
# notices), content owned by the EU on this website is licensed under the Creative Commons Attribution 4.0 International License
# (CC BY 4.0). This means that reuse is allowed provided appropriate credit is given and changes made are clearly indicated."
# The portal is a JavaScript app; its own public JSON gateway (the one the page calls from the browser, no key, no login) lists the
# videos with plain MP4 links on vod.prd.commavservices.eu. Only items whose copyright holder is the EU alone are used: the terms
# do not cover material owned by a third party.
ECAV_API = "https://8hwk2cyeyb.execute-api.eu-west-1.amazonaws.com/parrotfish-prod/media/search"
ECAV_PAGE = "https://audiovisual.ec.europa.eu/en/video/"


def _lang(items, key="content"):
    items = items or []
    return next((i[key] for i in items if i.get("language") == "EN"), items[0][key] if items else "")


def ecav_candidates(post, now):
    seen = set()
    for q in queries(post)[:3]:
        d = _json(f"{ECAV_API}?mediaType=VIDEO&size=20&keywords={urllib.parse.quote(q)}")
        for it in d.get("items") or []:
            if it["reference"] in seen:
                continue
            seen.add(it["reference"])
            files = {f["type"]: f["url"] for f in it.get("solrVideoFiles") or []}
            holders = [h.get("content") for h in (it.get("copyright") or {}).get("holders") or [] if h.get("language") == "EN"]
            title, summary = _strip(_lang(it.get("titles"))), _strip(_lang(it.get("summaries")))
            yield {"source": "ecav", "id": it["reference"], "title": f"{title}: {summary}"[:200], "desc": summary,
                   "date": _dt(it.get("startDateTime")) or _dt(it.get("timestamp")), "creator": ecav_terms(holders)[1],
                   "licence": ecav_terms(holders)[0], "url": files.get("H264_1080") or files.get("H264_720") or "", "max_days": 2 * EVENT_DAYS,  # archive-quality matches on a long summary were junk
                   "holders": holders, "scopes": (it.get("copyright") or {}).get("scopes") or [],
                   "embargo": (it.get("embargo") or "").strip(), "downloadable": bool(it.get("isDownloadable")),
                   "page": ECAV_PAGE + it["reference"]}


# The Commission's library also carries the host's own pictures of a summit. The US State Department filmed the G20 in Miami (Dec 2026): a work
# of the US government, in the public domain, and the library names the holder. "Host G7" and every other holder stay refused.
ECAV_HOLDERS = {"European Union": "CC BY 4.0", "US Department of State": "public domain (US Department of State)"}


def ecav_terms(holders):
    """(licence, author) of a library item by its one named holder; the EU's own terms when the holder is another (ecav_check refuses it)."""
    one = holders[0] if len(holders) == 1 and holders[0] in ECAV_HOLDERS else "European Union"
    return ECAV_HOLDERS[one], one


def ecav_check(c):
    out = []
    if len(c["holders"]) != 1 or c["holders"][0] not in ECAV_HOLDERS or c["scopes"]:
        out.append(f"copyright is not one open holder's ({c['holders']}, {c['scopes']})")
    if not c["downloadable"] or not c["url"]:
        out.append("no downloadable MP4")
    if c["embargo"]:
        out.append("embargoed")
    return out


# ---- kremlin.ru: the Russian presidency's own videos, CC BY 4.0 ---------------------------------------------------------
# Licence read 2026-12-13 on the site's footer (every page) and https://en.kremlin.ru/about/copyrights : "All content on this site is
# licensed under Creative Commons Attribution 4.0 International." with the condition that "any reproduction or broadcasting of the
# website's materials must contain a reference to the original source". The same page excludes photographs of RIA Novosti and TASS
# "when such photographs are posted ... with an indication of the agency and author": a video credited to an agency is refused.
# The owner approved the site's photos on 2 Dec 2026 (they come in through Commons under the same CC BY 4.0).
# The site answers plain HTTP (its https address timed out from the desk's network on 13 Dec 2026), has no login and no bot wall, and its
# robots.txt disallows only /search, so the site search is not used: the list /multimedia/video (newest first) is. The list gives
# date (a day, no time of day), title and length; the item page holds the MP4 on static.kremlin.ru.
KREMLIN = "http://en.kremlin.ru"
KREMLIN_ALIASES = ["Putin", "Vladimir Putin", "Kremlin", "Russian President", "President of Russia"]
KREMLIN_MAX_SECONDS = 2 * 3600  # its videos are whole meetings and speeches; one cut of 90 s is taken from the file
KREMLIN_AGENCY = re.compile(r"\bTASS\b|RIA Novosti|Rossiya Segodnya|Sputnik|Channel One|Pervyy|Rossiya[- ]?(?:1|24)|VGTRK|\bRT\b|NTV|"
                            r"Zvezda|Reuters|\bAP\b|AFP|Getty", re.I)
_PAGES = {}


def _page(url, ttl=600):
    """A page read at most once in `ttl` seconds: match() runs per story and the list is the same for every one."""
    import time
    at, body = _PAGES.get(url, (0, None))
    if body is None or time.time() - at > ttl:
        body = _get_ua(url, UA).decode("utf-8", "replace")
        _PAGES[url] = (time.time(), body)
    return body


def kremlin_list(pages=1):
    """The newest videos on the site's list: [{id, title, page, date (noon UTC of the day), length}]. Newest first."""
    import html as H
    out = []
    for n in range(1, pages + 1):
        body = _page(f"{KREMLIN}/multimedia/video" + (f"/page/{n}" if n > 1 else ""))
        for b in re.split(r'(?=<div class="media media_[a-z]+ media__video")', body)[1:]:
            ref, when = re.search(r'href="(/events/[a-z/-]*?/(\d+)/videos)"', b), re.search(r'datetime="(\d{4}-\d\d-\d\d)"', b)
            title = re.search(r'media__title[^>]*>\s*<a[^>]*>([^<]*)', b)
            if not (ref and when and title):
                continue
            length = re.search(r"Video, ([^<]*)<", b)
            out.append({"id": ref.group(2), "title": re.sub(r"\s+", " ", H.unescape(title.group(1))).strip(), "page": KREMLIN + ref.group(1),
                        "date": datetime.fromisoformat(when.group(1)).replace(hour=12, tzinfo=timezone.utc), "length": length.group(1).strip() if length else ""})
    return out


def kremlin_candidates(post, now):
    text = " ".join([post["headlines"][0], post.get("company") or "", post.get("person") or ""])
    if not any(re.search(rf"(?<![A-Za-z]){re.escape(a)}(?![A-Za-z])", text, re.I) for a in KREMLIN_ALIASES):
        return  # the site's own videos are the president's: only a story that names him or his office
    for v in kremlin_list():
        yield {"source": "kremlin", "id": v["id"], "title": v["title"], "desc": "", "date": min(v["date"], now), "creator": "kremlin.ru",
               "licence": "CC BY 4.0", "page": v["page"], "own": True, "aliases": KREMLIN_ALIASES, "max_seconds": KREMLIN_MAX_SECONDS}


def kremlin_check(c):
    m = KREMLIN_AGENCY.search(c["title"])
    return [f"agency or TV marker {m.group(0)!r}"] if m else []


def kremlin_file(c):
    """The MP4 on the item's page, or '' when the page does not carry the licence statement or credits an agency."""
    html = _page(c["page"])
    if "Creative Commons Attribution 4.0" not in html:
        return ""
    body = html[html.find('class="media__container'):] if 'class="media__container' in html else html
    if KREMLIN_AGENCY.search(re.sub(r"<[^>]+>", " ", body[:6000])):
        return ""
    srcs = re.findall(r'<source[^>]+src="(http://static\.kremlin\.ru/media/[^"]+?\.mp4)"', html)
    return next((u for u in srcs if "/video_high/" in u), srcs[0] if srcs else "")


# ---- an account's own posts: Bluesky and Telegram -------------------------------------------------------------------
# aidaily/own_channels.json is a hand-checked list: for each subject (an institution, a company, a leader) the account that IS the
# subject, the page it was checked on and when. A story gets a clip from such an account only when the story names the subject and
# the post's own text shares two more headline words (own_relevance); an account's post older than a week is not the event.
# Owner (12 Dec 2026): a subject's own post, with credit, is open; agency and TV clips stay closed.
# Bluesky: the AT Protocol's public AppView (public.api.bsky.app) answers without login; the video is the post's HLS playlist.
# Telegram: the public preview t.me/s/<channel> carries a direct MP4 for the smaller videos only; a channel counts only when `confirmed`.
OWN_FILE = Path(__file__).with_name("own_channels.json")
BSKY = "https://public.api.bsky.app/xrpc/app.bsky.feed.getAuthorFeed?filter=posts_with_video&limit=30&actor="


# Members of Congress re-post C-SPAN and network clips (a LIVE bug and chyron on Sen. Warren's Lutnick clip, 13 Dec 2026):
# TV footage, which BoardRead does not use, and nothing in the post's metadata shows it. Their accounts give no footage
# until a frame check can see a broadcaster's overlay.
TV_REPOSTERS = re.compile(r"\.(?:senate|house)\.gov$", re.I)


def own_video_entries():
    # a company's or a club's trailer on its own account is its copyright, not a licence to re-publish it (the GTA VI Reel, Dec 2026): only
    # offices and public bodies are read
    return [e for e in json.loads(OWN_FILE.read_text())["entries"]
            if not e.get("commercial") and not TV_REPOSTERS.search(e.get("bluesky") or "")]


def commercial_accounts():
    """Labels of the companies and clubs whose clips are no longer used; a clip recorded before that leaves the library too."""
    return {e["label"] for e in json.loads(OWN_FILE.read_text())["entries"] if e.get("commercial")}


def names_account(post, aliases):
    text = " ".join([post["headlines"][0], post.get("company") or "", post.get("person") or ""])
    return any(re.search(rf"(?<![A-Za-z]){re.escape(a)}(?![A-Za-z])", text, 0 if len(a) <= 4 else re.I) for a in aliases)


def own_entries(post):
    """The registry entries whose alias the story names (headline, company or person). Aliases of 4 letters or fewer match case-sensitively."""
    return [e for e in own_video_entries() if names_account(post, e["aliases"])]


def own_relevance(post, c):
    """(ok, why): the story names the account's subject (that is why the entry was picked), and the post's text shares at least two
    other words of the headline."""
    alias_words = words(" ".join(c["aliases"]))
    # only the account's own subject is struck from the evidence: "Carney" or "Donald Trump" in a Carney or White House post proves
    # nothing. The story's OTHER named subjects do: a Carney post naming "India" is evidence for "Canada and India agree ..." (13 Dec
    # 2026: the post of the trade deal itself was refused for sharing 1 word, because India counted as a subject and was struck)
    same = [s for s in subjects(post) if words(s) & alias_words]
    hits = sorted((words(post["headlines"][0]) - alias_words - words(" ".join(same))) & words(f"{c['title']} {c['desc']}"))
    if len(hits) < 2:
        return False, f"own post of {c['creator']} shares only {len(hits)} headline word(s) ({hits})"
    return True, f"own post of {c['creator']}, words {hits}"


def bluesky_candidates(post, now):
    for e in own_entries(post):
        if not e.get("bluesky"):
            continue
        for item in _json(BSKY + urllib.parse.quote(e["bluesky"])).get("feed") or []:
            p = item["post"]
            emb = p.get("embed") or {}
            if item.get("reason") or emb.get("$type") != "app.bsky.embed.video#view" or not emb.get("playlist"):
                continue  # a repost is someone else's video
            text = (p.get("record") or {}).get("text", "")
            yield {"source": "bluesky", "id": f"{e['bluesky']}/{p['uri'].rsplit('/', 1)[-1]}", "title": text, "desc": "",
                   "date": _dt((p.get("record") or {}).get("createdAt") or p.get("indexedAt")), "creator": e["label"],
                   "licence": "the account's own post", "url": emb["playlist"], "own": True, "aliases": e["aliases"],
                   "page": f"https://bsky.app/profile/{e['bluesky']}/post/{p['uri'].rsplit('/', 1)[-1]}"}


def own_check(c):
    """An account's own post carries its own rights; a post that says someone else holds them (a courtesy line) is refused."""
    m = THIRD_PARTY_RIGHTS.search(c["title"])
    return [f"third-party marker {m.group(0)!r}"] if m else []


def telegram_candidates(post, now):
    for e in own_entries(post):
        if not (e.get("telegram") and e.get("confirmed")):
            continue
        html = _get_ua(f"https://t.me/s/{e['telegram']}", UA).decode("utf-8", "replace")
        for block in html.split("tgme_widget_message_wrap")[1:]:
            vid = re.search(r'<video[^>]* src="([^"]+)"', block)
            ref = re.search(r'data-post="([^"]+)"', block)
            when = re.search(r'<time[^>]*datetime="([^"]+)"', block)
            if not (vid and ref and when):
                continue
            text = re.search(r'tgme_widget_message_text[^>]*>(.*?)</div>', block, re.S)
            yield {"source": "telegram", "id": ref.group(1), "title": _strip(text.group(1)) if text else "", "desc": "",
                   "date": _dt(when.group(1)), "creator": e["label"], "licence": "the account's own post",
                   "url": vid.group(1).replace("&amp;", "&"), "own": True, "aliases": e["aliases"], "page": f"https://t.me/{ref.group(1)}"}


# ---- the match -------------------------------------------------------------------------------------------------

def match(post, now=None, sources=("dvids", "ecav", "kremlin", "bluesky", "telegram", "nasa", "commons", "archive"), log=None):
    """The best clip for a post, or None. Returns (candidate, rejected) where rejected is a list of
    (title, reason) for the log. Never raises on a network failure: no footage is a normal outcome."""
    now = now or datetime.now(timezone.utc)
    log = log if log is not None else []
    found = []
    gens = {"nasa": nasa_candidates, "commons": commons_candidates, "archive": archive_candidates, "dvids": dvids_candidates,
            "ecav": ecav_candidates, "kremlin": kremlin_candidates, "bluesky": bluesky_candidates, "telegram": telegram_candidates}
    checks = {"nasa": nasa_check, "archive": archive_check, "dvids": dvids_check, "ecav": ecav_check, "kremlin": kremlin_check, "bluesky": own_check, "telegram": own_check}
    for s in sources:
        try:
            cands = list(gens[s](post, now))
        except Exception as e:  # noqa: BLE001
            log.append((s, f"search failed: {str(e)[:80]}"))
            continue
        for c in cands:
            why = None
            # an official speaking is the story when the footage is the government's own camera (owner, 11 Dec 2026): the source
            # is official, or the Commons uploader names a US federal author
            official = s in OFFICIAL or (s == "commons" and US_GOV.search(f"{c['creator']} {c['credit']}"))
            if (PROMO if official else NOT_BROLL).search(c["title"]):
                why = "press conference, briefing, live stream or promo, not footage of an event"
            elif not c["date"] or c["date"] > now + timedelta(days=1):
                why = "undated or in the future"
            elif not age_class(c["date"], now, c.get("max_days", ARCHIVE_DAYS)):
                why = f"older than {c.get('max_days', ARCHIVE_DAYS) // 365} years"
            elif c.get("own") and (now - c["date"]).days > EVENT_DAYS:
                why = "an account's own post older than a week is not the event"
            else:
                bad = checks.get(s, commons_check)(c)
                if bad:
                    why = "; ".join(bad)
                else:
                    ok, r = own_relevance(post, c) if c.get("own") else relevance(post, c["title"], _strip(c["desc"]))
                    if ok:
                        ok, r2 = clip_stands_for(post, c)
                        r = r if ok else r2
                    if not ok:
                        why = r
                    else:
                        c["why"], c["age"] = r, age_class(c["date"], now, c.get("max_days", ARCHIVE_DAYS))
                        found.append(c)
            if why:
                log.append((c["title"][:70], why))
    if not found:
        return None, log
    found.sort(key=lambda c: (c["age"] != "event", -c["date"].timestamp()))
    return found[0], log


def credit(c):
    """The on-screen credit line: what the licence needs, nothing more. CC BY asks for the creator, the licence
    and a note that the work was changed; NASA asks to be named as the source."""
    if c["source"] == "nasa":
        return f"Video: {c['creator']}" if c["creator"].startswith("NASA") else "Video: NASA"
    if c["source"] == "dvids":
        return f"Video: {re.sub(r'\s+', ' ', c['creator']).strip() or 'US Department of Defense'}, DVIDS, public domain"
    if c["source"] == "archive":
        return f"Video: {re.sub(chr(32) + '+', chr(32), c['creator']).strip() or 'US federal agency'}, public domain, via the Internet Archive"
    if c["source"] == "ecav":
        return "Video: \u00a9 European Union, " + f"{c['date']:%Y}, CC BY 4.0, via the European Commission Audiovisual Service. Cropped and edited."
    if c["source"] == "kremlin":  # CC BY 4.0: the source, the licence and a note that it was changed
        return "Video: kremlin.ru, CC BY 4.0. Cropped and edited."
    if c["source"] in ("bluesky", "telegram"):
        return f"Video: {c['creator']}, on {c['source'].capitalize()}"
    who = re.sub(r"\s+", " ", c["creator"]).strip() or "unknown author"
    if c["licence"].startswith("CC0"):
        return "Video: Wikimedia Commons, CC0"
    if c["licence"].startswith("CC BY"):
        return f"Video: {who}, {c['licence']}, via Wikimedia Commons. Cropped and edited."
    return f"Video: {who}, public domain, via Wikimedia Commons"


def download(c, dest):
    """Fetch the clip to dest. NASA: the 1080p rendition; Commons: the original WebM."""
    from pathlib import Path
    dest = Path(dest)
    dest.parent.mkdir(parents=True, exist_ok=True)
    url = nasa_files(c)[0][0] if c["source"] == "nasa" else c["url"]
    subprocess.run(["curl", "-gfsSL", "--max-time", "300", "-A", UA["User-Agent"], "-o", str(dest), url],
                   check=True, capture_output=True, timeout=310)
    return dest


def clip_ok(path):
    """Checked on the downloaded file: long enough to cut 7.9 s from, not a feature film, at least 720 p. Returns problems."""
    j = json.loads(subprocess.run(["ffprobe", "-v", "error", "-show_streams", "-show_format", "-of", "json", str(path)],
                                  capture_output=True, text=True).stdout)
    v = next((s for s in j["streams"] if s["codec_type"] == "video"), {})
    dur = float(j["format"].get("duration") or 0)
    out = []
    if not MIN_SECONDS + 2 <= dur <= MAX_SECONDS:
        out.append(f"duration {dur:.0f} s outside {MIN_SECONDS + 2} to {MAX_SECONDS} s")
    if v.get("height", 0) < 720:
        out.append(f"only {v.get('height')} p")
    return out


def pick_start(path, scan=45):
    """Where to start cutting: NASA clips open on a slate (insignia, contact names, tape number) that must not go on
    air. The slate ends in a hard cut, so the first scene change in the opening scan seconds, plus a beat, is the start;
    a clip with no hard cut starts at 0."""
    r = subprocess.run(["ffmpeg", "-hide_banner", "-t", str(scan), "-i", str(path), "-vf", "select='gt(scene,0.35)',showinfo",
                        "-an", "-f", "null", "-"], capture_output=True, text=True, timeout=300)
    cuts = [float(m) for m in re.findall(r"pts_time:([\d.]+)", r.stderr)]
    return round(cuts[0] + 0.4, 1) if cuts else 0.0


def overlay_meta(c):
    """What video.plan() needs to know about the clip: the on-screen label and credit, and the proof (source, licence, page)."""
    d = c["date"]
    name = {"nasa": "NASA", "dvids": "DVIDS", "ecav": "EU", "kremlin": "Kremlin", "bluesky": c.get("creator", "Official"), "telegram": c.get("creator", "Official")}.get(c["source"], "Commons")
    tag = f"Video · {name} · {d:%-d %b}" if c["age"] == "event" else f"Archive video · {d:%b %Y}"
    return {"tag": tag, "credit": credit(c), "source": c["source"], "licence": c["licence"], "page": c["page"], "id": c["id"]}


def hls_seconds(url):
    """Length of an HLS stream, summed from the playlist of its largest variant (ffprobe reports none for Bluesky's)."""
    text = _get(url).decode("utf-8", "replace")
    if "#EXT-X-STREAM-INF" in text:
        best = max(((int(m.group(1)), m.group(2)) for m in re.finditer(r"BANDWIDTH=(\d+)[^\n]*\n(\S+)", text)), default=None)
        return hls_seconds(urllib.parse.urljoin(url, best[1])) if best else 0.0
    return sum(float(x) for x in re.findall(r"#EXTINF:([\d.]+)", text))


def probe(url):
    """(duration s, height px) of a clip, read from its address: the tallest picture of an adaptive stream, its length from the playlist."""
    j = json.loads(subprocess.run(["ffprobe", "-v", "error", "-show_streams", "-show_format", "-of", "json", str(url)],
                                  capture_output=True, text=True, timeout=120).stdout or "{}")
    heights = [int(s.get("height") or 0) for s in j.get("streams", []) if s.get("codec_type") == "video"]
    dur = float((j.get("format") or {}).get("duration") or 0)
    if not dur and ".m3u8" in str(url):
        dur = hls_seconds(str(url))
    return dur, max(heights, default=0)


def shows_people(url, start, seconds, frames=5):
    """True when a face is found in any of `frames` stills spread over the segment (focus.detect_face, the finder the covers use).
    A clip's metadata cannot say nobody is on screen; the library's rule is that no identifiable person is, so a clip that
    cannot be read is treated as showing people."""
    import tempfile
    from pathlib import Path
    from . import focus
    with tempfile.TemporaryDirectory() as tmp:
        for i in range(frames):
            at = start + seconds * (i + 0.5) / frames
            png = Path(tmp) / f"f{i}.jpg"
            subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-ss", f"{at:.2f}", "-i", str(url), "-frames:v", "1", "-q:v", "3", str(png)],
                           capture_output=True, timeout=120)
            if not png.exists() or not png.stat().st_size:
                return True
            if focus.detect_face(png):
                return True
    return False
