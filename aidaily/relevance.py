"""A photo must be of the story's own country, sport and subject (E045 follow-up, QA 2026-11-30).

Live posts carried Westminster and a UK polling booth on a Spanish election, a shot putter on a marathon story, a
soccer goal on a ski race, a footpath sign on a cricket result and a cathedral statue on a football match. The
lookups that find a photo (a name search, a venue, a scene list) each have their own checks; this is the one gate
after them, read from the Commons file title, its description (alt) and its categories, and from the story's text.

A country the photo's title names that the story never mentions is always a reject. For sport, a photo of another
sport is a reject, and a photo of a company, place or venue must itself name the story's sport. When nothing
passes, the caller goes on to the next list, then the beat pool, then no photo: never a wrong one.
Read only while desk.json growth.photo_relevance is true."""
import json
import re
from pathlib import Path

from . import entities

HERE = Path(__file__).resolve().parent

# group -> names (a place that says the country: a capital, a landmark, a demonym). Short capitalised forms (UK, US)
# are matched case-sensitively. A story about the United Kingdom counts as one about England, Scotland and Wales.
COUNTRIES = {
    "uk": r"UK|United Kingdom|Britain|British|England|English|Scotland|Scottish|Wales|Welsh|Northern Ireland|London|Westminster|"
          r"Whitehall|Downing Street|Manchester|Liverpool|Birmingham|Edinburgh|Glasgow|Cardiff|Berkshire|Thames",
    "us": r"US|USA|United States|America|American|Washington|New York|Manhattan|California|Texas|Florida|Chicago|Boston|"
          r"Seattle|Los Angeles|San Francisco|Capitol Hill|Wall Street|Connecticut|Vermont|Colorado|Pennsylvania",
    "spain": r"Spain|Spanish|Madrid|Barcelona|Catalonia|Catalan|Seville|Valencia|Bilbao|Andalusia|Canary Islands|Tenerife",
    "france": r"France|French|Paris|Marseille|Lyon|Toulouse|Strasbourg",
    "germany": r"Germany|German|Berlin|Munich|Hamburg|Frankfurt|Bundestag|Bavaria|Cologne",
    "italy": r"Italy|Italian|Rome|Milan|Naples|Venice|Turin|Florence",
    "portugal": r"Portugal|Portuguese|Lisbon|Porto",
    "netherlands": r"Netherlands|Dutch|Amsterdam|Rotterdam|The Hague|Holland",
    "belgium": r"Belgium|Belgian|Brussels|Antwerp",
    "switzerland": r"Switzerland|Swiss|Geneva|Zurich|Bern",
    "austria": r"Austria|Austrian|Vienna",
    "poland": r"Poland|Polish|Warsaw|Krakow",
    "greece": r"Greece|Greek|Athens",
    "turkey": r"Turkey|Turkish|Istanbul|Ankara",
    "russia": r"Russia|Russian|Moscow|Kremlin|Siberia",
    "ukraine": r"Ukraine|Ukrainian|Kyiv|Kiev",
    "china": r"China|Chinese|Beijing|Shanghai|Shenzhen|Hong Kong",
    "japan": r"Japan|Japanese|Tokyo|Osaka|Okinawa",
    "korea": r"Korea|Korean|Seoul",
    "india": r"India|Indian|Delhi|Mumbai|Bangalore|Kolkata",
    "pakistan": r"Pakistan|Pakistani|Islamabad|Karachi",
    "israel": r"Israel|Israeli|Jerusalem|Tel Aviv",
    "iran": r"Iran|Iranian|Tehran",
    "saudi": r"Saudi|Riyadh",
    "uae": r"UAE|Emirates|Dubai|Abu Dhabi",
    "egypt": r"Egypt|Egyptian|Cairo",
    "nigeria": r"Nigeria|Nigerian|Lagos",
    "kenya": r"Kenya|Kenyan|Nairobi",
    "south_africa": r"South Africa|South African|Johannesburg|Cape Town",
    "czech": r"Czech|Czechia|Brno|Prague|Ostrava",
    "bulgaria": r"Bulgaria|Bulgarian|in Sofia",
    "brazil": r"Brazil|Brazilian|Sao Paulo|São Paulo|Rio de Janeiro",
    "argentina": r"Argentina|Argentine|Buenos Aires",
    "mexico": r"Mexico|Mexican",
    "canada": r"Canada|Canadian|Toronto|Ottawa|Vancouver|Montreal|Alberta|Ontario|Quebec",
    "australia": r"Australia|Australian|Sydney|Melbourne|Brisbane|Perth|Adelaide",
    "new_zealand": r"New Zealand|Auckland|Wellington",
    "ireland": r"Ireland|Irish|Dublin",
    "sweden": r"Sweden|Swedish|Stockholm",
    "norway": r"Norway|Norwegian|Oslo",
    "denmark": r"Denmark|Danish|Copenhagen",
    "finland": r"Finland|Finnish|Helsinki",
    "indonesia": r"Indonesia|Indonesian|Jakarta",
    "singapore": r"Singapore",
    "thailand": r"Thailand|Thai|Bangkok",
    "vietnam": r"Vietnam|Vietnamese|Hanoi",
    "philippines": r"Philippines|Filipino|Manila",
    "malaysia": r"Malaysia|Malaysian|Kuala Lumpur",
    "taiwan": r"Taiwan|Taiwanese|Taipei",
}
SHORT = re.compile(r"^[A-Z]{2,3}$")
_RX = {}
for _g, _names in COUNTRIES.items():
    _caps = [n for n in _names.split("|") if SHORT.match(n)]
    _rest = [n for n in _names.split("|") if not SHORT.match(n)]
    _RX[_g] = (re.compile(r"(?<![A-Za-z])(?:" + "|".join(_caps) + r")(?![A-Za-z])") if _caps else None,
               re.compile(r"(?<![A-Za-z])(?:" + "|".join(_rest) + r")(?![A-Za-z])", re.I))

# sport -> words that say it, in a story or on a photo's title and categories
SPORTS = {
    "football": r"football|soccer|premier league|la liga|bundesliga|serie a|champions league|stadium|goal ?post|striker|midfielder|"
                r"fifa|uefa|fc\b|derby|goalkeeper|penalty kick",
    "cricket": r"cricket|wicket|t20|test match|ashes|innings|batsman|bowler|\bodi\b",
    "skiing": r"\bski\b|skiing|slalom|downhill|giant slalom|alpine skiing|snowboard|biathlon|world cup .{0,20}(slalom|ski)|piste",
    "athletics": r"athletics|marathon|sprint|shot put|javelin|long jump|high jump|hurdles|track and field|world athletics|"
                 r"decathlon|half marathon|running",
    "tennis": r"tennis|wimbledon|grand slam|\batp\b|\bwta\b|davis cup",
    "golf": r"\bgolf|pga|ryder cup|masters tournament",
    "basketball": r"basketball|\bnba\b",
    "nfl": r"\bnfl\b|american football|quarterback|super bowl|touchdown|gridiron",
    "baseball": r"baseball|\bmlb\b|home run",
    "hockey": r"ice hockey|\bnhl\b|puck",
    "rugby": r"rugby|six nations|\ball blacks\b",
    "f1": r"formula (?:1|one)|\bf1\b|grand prix|motorsport|racing circuit",
    "cycling": r"cycling|tour de france|peloton",
    "swimming": r"swimming|swimmer|diving pool",
    "boxing": r"\bboxing|boxer|heavyweight title",
}
_SP = {k: re.compile(r"(?<![A-Za-z])(?:" + v + r")(?![A-Za-z])", re.I) for k, v in SPORTS.items()}
# a Commons file named after a person doing something: "Yemisi Ogunleye in 2024 World Athletics ..."
PERSON_TITLE = re.compile(r"^[A-Z][\w'’.-]+(?: [A-Z][\w'’.-]+){1,3} (?:in|at|during|competing|competes|playing|with|and)\b")
LANDSCAPE = re.compile(r"\b(pico|mount(?:ain)?|peak|volcano|lake|beach|valley|national park|waterfall|glacier|forest|cliff|"
                       r"footpath|public right of way|signpost|cathedral|church|chapel|statue|monastery)\b", re.I)


# a ground is named for itself ("Portman Road aerial", "Petco Park Stadium"); a team's story is shown at its ground
VENUE = re.compile(r"\b(?:stadium|stadion|arena|park|ground|grounds|field|road|lane|coliseum|colosseum|dome|garden|gardens|circuit|"
                   r"speedway|raceway|oval|pitch|bowl|ballpark|velodrome|centre|center)\b", re.I)
_GENERIC_GROUND = re.compile(r"\b(?:stadium|arena)\b", re.I)


# Heavy industry in a file title or description, in English and in the languages Commons files are named in. A steel
# converter hall (a Kazakh plant, "Конвертерный цех Qarmet") ran on a Samsung phone-import story, 1 Dec 2026: the story
# names no industry and none of the photo's words.
INDUSTRY = re.compile(r"\b(steel|steelworks?|iron ?works?|mills?|smelters?|foundr(?:y|ies)|furnaces?|converters?|blast|mines?|mining|quarr(?:y|ies)|"
                      r"refiner(?:y|ies)|shipyards?|cement|chemical plants?|power stations?|smokestacks?|heavy industry|ladle|slag|rolling mill)\b|"
                      r"(?<!\w)(?:цех\w*|завод\w*|комбинат\w*|шахт\w*|металлург\w*|сталь\w*|конвертер\w*|"
                      r"stahlwerk\w*|hütte\w*|fabrik\w*|acier\w*|usine\w*|siderurg\w*|fábrica\w*|fabbrica\w*|工場|製鉄\w*|钢铁\w*)",
                      re.I)
_WORD = re.compile(r"[^\W\d_]{4,}", re.U)


def shares_a_word(shown, story_text):
    """True when the photo's title or description holds a word of four letters or more that the story holds too."""
    have = {w.lower() for w in _WORD.findall(shown or "")}
    return bool(have & {w.lower() for w in _WORD.findall(story_text or "")})


def is_venue(file_):
    """True for a Commons file named after a stadium, arena, park or ground."""
    return bool(VENUE.search(re.sub(r"\.\w+$", "", file_ or "")))


def enabled():
    """desk.json growth.photo_relevance; read on each call so a test or a config edit takes effect at once."""
    try:
        return bool(json.loads((HERE.parent / "desk.json").read_text()).get("growth", {}).get("photo_relevance"))
    except (OSError, ValueError):
        return False


def countries(text):
    out = {g for g, (caps, rest) in _RX.items() if (caps and caps.search(text or "")) or rest.search(text or "")}
    return out


def sports(text):
    return {k for k, rx in _SP.items() if rx.search(text or "")}


def story_sport(text):
    """The one sport a story is about (most distinct hits), or ''."""
    hits = sorted(((len(_SP[k].findall(text or "")), k) for k in SPORTS), reverse=True)
    return hits[0][1] if hits and hits[0][0] and (len(hits) < 2 or hits[0][0] > hits[1][0]) else ""


def categories(file_):
    """The Commons categories of a file, '' when they cannot be read (offline)."""
    try:
        info = entities._commons_info(file_)
        return (info.get("extmetadata", {}).get("Categories") or {}).get("value", "").replace("|", " ")
    except Exception:  # noqa: BLE001
        return ""


def cats_of(info):
    return ((info.get("extmetadata", {}) or {}).get("Categories") or {}).get("value", "").replace("|", " ")


def own_subject(title, venue=""):
    """True when a photo's title names the venue the story is about (the post's own field, the pipeline's pick), so the
    place beside it is where that institution sits: "ICC - The International Criminal Court - The Hague" on a story about
    the ICC (2026-12-02-0318-3, held for "netherlands"). Every word of the venue must be in the title. Only the venue
    counts: an acronym the title and the story share would excuse a World Cup photo from Russia on a Qatar story."""
    words = {w.lower() for w in re.findall(r"[A-Za-z0-9]+", title or "")}
    need = [w for w in re.findall(r"[a-z0-9]+", (venue or "").lower()) if w not in {"the", "of", "and", "de", "la", "le"}]
    return bool(need) and all(w in words for w in need)


OWN_HQ = re.compile(r"\b(?:headquarters?|hq|head ?offices?|campus)\b", re.I)


def own_headquarters(title, names):
    """True when a photo's title says it is the head office of one of `names` (the company and organisations the story names): the town
    beside it is where that company sits. "Meta Platforms Headquarters Menlo Park California" was refused on Meta's launch in the UAE as a
    picture of the US (2026-12-10-1208-2). A namesake's head office is the country check's business (homeland.wrong_country)."""
    return bool(OWN_HQ.search(title or "")) and any(n and entities.phrase_in(n, title) for n in names)


AGENCY = re.compile(r"\b(?:commission|securities|administration|bureau|authority)\b", re.I)
PLACE_WORD = re.compile(r"\b(?:building|headquarters|hq|office|exterior|fa[cç]ade|station place|\d+ [A-Z] street)\b", re.I)
PERSON_SIGNAL = re.compile(r"\b(?:portrait|official photo|chair(?:man|woman|person)?|commissioner|director|secretary|speaking|testif\w*)\b", re.I)
# the words of an agency's own name and of a place: what is left capitalised after them can be a person ("Gary Gensler")
AGENCY_NAME = re.compile(r"\b(?:United|States|U\.?S\.?|Securities|Exchange|Commission|Administration|Bureau|Authority|Federal|SEC|Washington|D\.?C\.?|"
                         r"Station|Place|Building|Headquarters|Office|Exterior|Facade|Street|NE|Of|The|And)\b")


def _names_a_person(title):
    """A capitalised two-word personal name, or a person signal (portrait, chair, commissioner ...), in the title."""
    rest = re.sub(r"\([^)]*\)", " ", AGENCY_NAME.sub(" ", title))
    return bool(PERSON_SIGNAL.search(title) or re.search(r"\b[A-Z][a-z]+(?: [A-Z]\.)? [A-Z][a-z]+\b", rest))


def _agency_file(title, kind="", place=False):
    """True for a file named after an agency that shows no person: the agency word with a building or place word beside it
    ("SEC headquarters, Station Place exterior"), or, for a photo the picker found in the category of a venue it resolved on
    Wikidata (kind "place"), the agency's own name ("United States Securities and Exchange Commission (SEC) (55266859043).jpg").
    A title that names a chair, a commissioner, a portrait or a two-word personal name stays a portrait."""
    if not AGENCY.search(title) or _names_a_person(title):
        return False
    return bool(PLACE_WORD.search(title)) or kind == "place"


def _person_title(title, kind=""):
    """PERSON_TITLE, unless the capitalised lead is an organisation or a building ("Google Headquarters in Ireland ..."
    is no portrait: 2026-12-01-2339-4 was held as 'a person the story does not name'), or an agency's building (_agency_file)."""
    m = PERSON_TITLE.match(title)
    if not m:
        return False
    if _agency_file(title, kind):
        return False
    lead = [w for w in re.findall(r"[A-Za-z]+", title[:m.end()])[:-1]]
    return not any(w.lower() in entities.ORG_CUE or entities.CORP_WORDS.fullmatch(w) for w in lead)


REGIONAL_BANK = re.compile(r"Federal Reserve Bank(?: Building)?,?\s+(?:of\s+)?([A-Z][a-z]+(?:\s[A-Z][a-z]+)?)")
RESELLER = re.compile(r"\b(mac\s?store|istore|re:store|resellers?|authori[sz]ed (?:dealer|reseller)|premium (?:reseller|partner)|franchise)\b", re.I)


def problem(file_, story_text, kind="", topic="", alt="", cats="", headline="", venue="", owners=()):
    """Why this photo does not suit the story, or '' when it does. `kind` is person, company, place or scene. `venue` is
    the institution or ground the story names (the post's own field), whose place name on the file is its location; `owners` are the company and
    organisations whose head office may stand in another country than the news."""
    title = re.sub(r"\.\w+$", "", file_ or "")
    shown = f"{title} {alt}"
    want, have = countries(story_text), countries(shown)
    # one UK story names England, Scotland or Wales; "UK" on a file also fits a story about a UK nation's town
    # a person's photo may be from a visit abroad; every other photo must be of the story's own country
    # a story that names no country (a minister, a council) cannot be contradicted by one
    if kind != "person" and have and want and not (have & want) and not own_subject(title, venue) and not own_headquarters(title, owners) and file_ not in entities.views(venue):
        return f"photo {file_!r} names {sorted(have)}, which the story does not"
    s_sport = story_sport(headline or story_text) or story_sport(story_text)
    # "stadium" alone puts a baseball park or an NFL ground under football: only a named sport counts
    p_sport = sports(_GENERIC_GROUND.sub(" ", f"{shown} {cats}"))
    if (topic == "Sport" or s_sport) and p_sport and s_sport and s_sport not in p_sport:
        return f"photo {file_!r} shows {sorted(p_sport)}, not {s_sport}"
    # a company or club name found by search must itself show the sport; a venue is resolved by its Wikidata class and
    # only has to be no other sport's ground
    if kind == "company" and s_sport and s_sport not in p_sport and not is_venue(title):
        return f"photo {file_!r} does not show {s_sport}"
    # a regional Reserve Bank is not the Fed that sets rates: Boston's tower stood for "the Fed lifts rates" (10 Dec 2026)
    bank = REGIONAL_BANK.search(title)
    if kind in ("company", "place") and bank and bank.group(1).lower() not in (story_text or "").lower():
        return f"photo {file_!r} is of the Federal Reserve Bank of {bank.group(1)}, which the story does not name"
    # a shop that sells a company's products is not the company's own premises (a Mexican MacStore under an Apple story)
    if kind in ("company", "place") and RESELLER.search(title):
        return f"photo {file_!r} is of a reseller, not of the company's own premises"
    if kind in ("company", "place") and _person_title(title, kind) and not is_venue(title):
        return f"photo {file_!r} is of a person the story does not name"
    if kind in ("company", "place") and entities.defect(title, f"{story_text} {venue}"):
        return f"photo {file_!r} shows {entities.defect(title, f'{story_text} {venue}').lower()} the story does not mention"
    # a plant or mill that shares no word with the story and that the story never hints at is another company's picture;
    # a company's own premises found by its name (kind "company") are the subject, the rest are not
    if kind != "company" and INDUSTRY.search(shown) and not INDUSTRY.search(story_text or "") and not shares_a_word(shown, story_text):
        return f"photo {file_!r} shows heavy industry the story does not mention"
    # the company's own headquarters, offices or plant is its premises wherever it stands ("Fountain Valley", Hyundai)
    premises = kind == "company" and bool(entities.PREMISES.search(shown))
    if kind in ("company", "place") and LANDSCAPE.search(shown) and not LANDSCAPE.search(story_text or "") and not premises:
        return f"photo {file_!r} is a landscape, sign or monument, not the subject"
    return ""
