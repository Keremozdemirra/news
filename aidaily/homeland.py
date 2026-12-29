"""Where a story is, and where a picture was taken, so a namesake's premises never stand for the story's company.

2026-12-08-0707-1, "Woolworths shuts online shopping after second cyberattack": Woolworths Group is Australian; the picker
ran "Woolworths Johannesburg.jpg", the South African Woolworths Holdings' store, because a name search finds every
company that carries the name and Wikidata's exact "Woolworths" is the South African one. A name alone never says which.

Three signals, all read from what the desk already holds:
  - the story's home: countries its text names, its currency (A$, AUD, rupee), its market (ASX, JSE), a phrase only one
    country uses ("Everyday Rewards"), and the newsrooms that carry it (a .com.au address, the Sydney Morning Herald);
  - the company's home: the country Wikidata gives the entity that the story's home picks out among entities of one name
    (entities.company_for_story);
  - the picture's home: the countries its title and Commons categories name, and its GPS point when Commons has one.
A premises or place picture whose home is another country than the company's or the story's is refused (templates._look).
It is silent when either side is unknown: no country, no refusal."""
import re

from . import relevance

# a phrase, a currency or a market that only one country uses
CUES = [
    (r"A\$|\bAUD\b|Australian dollar|\bASX\b|Everyday Rewards|Medicare\b", "australia"),
    (r"\bFederal Reserve\b|\bthe Fed\b|\bFed\b(?= (?:lifts?|raises?|cuts?|holds?|votes?|decision|rate|board|chair))", "us"),
    (r"NZ\$|\bNZX\b|New Zealand dollar", "new_zealand"),
    (r"S\$|\bSGX\b|Singapore dollar", "singapore"),
    (r"C\$|\bTSX\b|Canadian dollar", "canada"),
    (r"₹|\bRs\.? ?\d|rupees?\b|\bSensex\b|\bNifty\b|\bNSE\b|\bBSE\b|\bcrore\b|\blakh\b", "india"),
    (r"\bJSE\b|\bZAR\b|\brand\b", "south_africa"),
    (r"£|\bFTSE\b|sterling|\bpence\b", "uk"),
    (r"HK\$|\bHKEX\b|\bHang Seng\b|yuan|renminbi|\bCSRC\b", "china"),
    (r"\bKOSPI\b|\bKRW\b", "korea"),
    (r"\bNikkei\b|\bTOPIX\b", "japan"),
    (r"NT\$|\bTWSE\b", "taiwan"),
    (r"rupiah|\bIDX\b", "indonesia"),
    (r"ringgit|Bursa Malaysia", "malaysia"),
]
_CUES = [(re.compile(rx), g) for rx, g in CUES]

# a newsroom (or an address) of one country; a story's sources together say where it was reported from
SOURCES = [
    (r"\.com\.au\b|\.net\.au\b|\.gov\.au\b|Sydney Morning Herald|The Age\b|Australian Financial Review|ABC News \(Australia\)|"
     r"news\.com\.au|The Australian\b|9News|7News", "australia"),
    (r"\.co\.nz\b|NZ Herald|Stuff\.co\.nz|RNZ\b", "new_zealand"),
    (r"\.co\.za\b|Daily Maverick|News24|BusinessDay|Moneyweb|Mail & Guardian", "south_africa"),
    (r"\.co\.uk\b|\bBBC\b|The Guardian|Financial Times|The Telegraph|Sky News|The Times\b|The Independent", "uk"),
    (r"\.sg\b|Straits Times|Business Times \(Singapore\)|CNA\b|Channel NewsAsia", "singapore"),
    (r"\.in\b|Times of India|Hindustan Times|Economic Times|Mint\b|The Hindu\b|Business Standard|Moneycontrol", "india"),
    (r"\.ca\b|Globe and Mail|Toronto Star|CBC\b|National Post", "canada"),
    (r"\.ie\b|Irish Times|RTE\b|Irish Independent", "ireland"),
]
_SOURCES = [(re.compile(rx, re.I), g) for rx, g in SOURCES]

# a coarse box (south, north, west, east) of a country, for the GPS point of a picture. Boxes overlap at borders; a point in
# several is all of them, and the picture is refused only when none is the company's or the story's.
BOXES = {
    "australia": (-44.0, -10.0, 112.0, 154.0), "new_zealand": (-47.5, -34.0, 166.0, 179.0), "uk": (49.8, 60.9, -8.7, 1.8),
    "ireland": (51.3, 55.5, -10.7, -5.9), "us": (24.5, 49.5, -125.0, -66.9), "canada": (41.6, 83.0, -141.0, -52.0),
    "south_africa": (-35.0, -22.0, 16.0, 33.0), "india": (6.0, 36.0, 68.0, 97.5), "china": (18.0, 54.0, 73.0, 135.0),
    "japan": (24.0, 46.0, 122.0, 146.0), "germany": (47.2, 55.1, 5.8, 15.1), "france": (41.3, 51.1, -5.2, 9.6),
    "singapore": (1.1, 1.5, 103.6, 104.1), "korea": (33.0, 38.7, 124.5, 131.0), "taiwan": (21.8, 25.4, 120.0, 122.1),
    "brazil": (-33.8, 5.3, -74.0, -34.8), "mexico": (14.5, 32.8, -118.5, -86.7), "indonesia": (-11.0, 6.0, 95.0, 141.0),
    "uae": (22.6, 26.1, 51.5, 56.4), "israel": (29.4, 33.4, 34.2, 35.9), "italy": (36.6, 47.1, 6.6, 18.6),
    "spain": (36.0, 43.8, -9.4, 3.4), "netherlands": (50.7, 53.6, 3.3, 7.3),
}


def text_groups(text):
    """The country groups a text names (relevance.COUNTRIES) or implies (CUES)."""
    out = set(relevance.countries(text or ""))
    out |= {g for rx, g in _CUES if rx.search(text or "")}
    return out


def source_groups(story):
    """The countries of the newsrooms and addresses that carry the story."""
    bits = []
    for key in ("sources", "newsrooms", "links", "urls", "source_urls"):
        v = story.get(key) or []
        bits += [v] if isinstance(v, str) else [x for x in v if isinstance(x, str)]
    for key in ("source", "url"):
        if isinstance(story.get(key), str):
            bits.append(story[key])
    text = " | ".join(bits)
    return {g for rx, g in _SOURCES if rx.search(text)}


def story_home(story):
    """The country groups the story is about or was reported from; empty when nothing says."""
    text = " ".join(str(story.get(k) or "") for k in ("headline", "title", "dek", "summary", "body", "company", "venue", "image_query")) \
        + " " + " ".join(story.get("orgs") or [])
    return text_groups(text) | source_groups(story)


def point_groups(lat, lon):
    """The country groups whose box holds the point."""
    return {g for g, (s, n, w, e) in BOXES.items() if s <= lat <= n and w <= lon <= e}


def point_country(lat, lon):
    """{the country at a GPS point} by the nearest Wikidata items that name theirs; empty when nobody can say. The boxes
    below are rough (a Bangladeshi power station fell in "India or China") and know few countries."""
    from . import entities
    try:
        near = entities._get("https://www.wikidata.org/w/api.php?action=query&format=json&list=geosearch&gslimit=20&gsradius=10000"
                             f"&gscoord={lat:.5f}%7C{lon:.5f}")["query"]["geosearch"]
        return _countries_of([n["title"] for n in near])
    except Exception:  # noqa: BLE001  no answer: the boxes still stand
        return set()


def _countries_of(ids):
    """The country most of the Wikidata items name (P17), as the group its name reads as, else the name in lower case."""
    from . import entities
    if not ids:
        return set()
    ents = entities._get("https://www.wikidata.org/w/api.php?action=wbgetentities&format=json&props=claims&ids="
                         + "%7C".join(ids[:40]))["entities"]
    named = [q for e in ents.values() for q in entities._claim_ids(e.get("claims", {}), "P17")[:1]]
    if not named:
        return set()
    top = max(set(named), key=named.count)
    label = entities._get(f"https://www.wikidata.org/w/api.php?action=wbgetentities&format=json&props=labels&languages=en&ids={top}"
                          )["entities"][top]["labels"]["en"]["value"]
    return set(relevance.countries(label)) or {label.lower()}


def picture_groups(file_, cats="", info=None):
    """The countries a picture is of: its title and Commons categories, and its GPS point when Commons has one."""
    title = re.sub(r"\.\w+$", "", file_ or "")
    out = set(relevance.countries(f"{title} {cats}"))
    meta = (info or {}).get("extmetadata") or {}
    try:
        lat = float((meta.get("GPSLatitude") or {}).get("value"))
        lon = float((meta.get("GPSLongitude") or {}).get("value"))
        out |= point_country(lat, lon) or point_groups(lat, lon)
    except (TypeError, ValueError):
        pass
    return out


def wrong_country(file_, cats, info, want):
    """Why a picture is of another country than the company's or the story's, or ''. Silent when either side is unknown."""
    have = picture_groups(file_, cats, info)
    if want and have and not have & set(want):
        return f"photo was taken in {sorted(have)}; the company and the story are of {sorted(want)}"
    return ""
