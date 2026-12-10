"""A photo goes on a card only when it shows something the headline or dek names (owner, 1 Dec 2026: "no post without
a relevant visual").

Keyword beats chose the pictures before: "West Bank" put a Philadelphia bank's facade over church arson, "retailers" a
shopping cart over a mattress maker, "robots" a fibre-optic pit over China's robot export rules (audit 2026-12-01).
Here the test is the photo itself: its Commons file title must contain a name the headline or dek holds (a company,
a person, an institution, a city), or a building that institution is known by (the ICJ sits in the Peace Palace). A
word every story uses ("Stocks", "Bank") is no name, and neither is a whole country alone (a "US Dollar banknotes"
file is no picture of Malaysia's chip curbs). A photo that shows nothing named leaves the card a type card, and the
desk keeps a type card on the site only (desk.social_allowed)."""
import re

# capitalised words a headline or dek opens with, or uses as plain nouns: not names
GENERIC = {
    "a", "an", "the", "this", "that", "these", "those", "in", "on", "at", "for", "with", "by", "from", "after", "before",
    "as", "and", "but", "or", "of", "to", "its", "his", "her", "their", "our", "it", "he", "she", "they", "we", "new",
    "stocks", "stock", "shares", "markets", "market", "investors", "traders", "banks", "bank", "lenders", "oil", "gold",
    "prices", "price", "rates", "rate", "yields", "bonds", "football", "soccer", "police", "court", "courts", "judge",
    "government", "officials", "lawmakers", "ministers", "minister", "president", "prime", "chief", "ceo", "experts",
    "researchers", "scientists", "workers", "companies", "company", "firms", "exporters", "importers", "users",
    "fans", "players", "managers", "manager", "coach", "team", "clubs", "output", "growth", "inflation", "jobs",
    "trade", "tariffs", "sales", "profits", "profit", "earnings", "spending", "investment", "demand", "supply",
    "monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday", "january", "february", "march",
    "april", "may", "june", "july", "august", "september", "october", "november", "december", "ai", "tech",
    "data", "network", "networks", "satellite", "robots", "phones", "chips", "cars", "car", "ships", "port",
    "lawsuit", "suit", "deal", "plan", "report", "reports", "sources", "says", "said", "will", "would", "could",
    "former", "ex", "senior", "top", "global", "world", "national", "federal", "state", "city", "capital",
}
# a whole country, or a bloc, alone says nothing about what a photo shows
TOO_WIDE = {"us", "u.s.", "usa", "uk", "u.k.", "eu", "america", "american", "europe", "european", "asia", "africa",
            "china", "chinese", "india", "japan", "russia", "germany", "france", "britain", "british", "canada"}
# the building an institution is photographed as: the name in the story, the words the Commons title carries
ALIASES = {
    "icj": ("peace palace", "vredespaleis", "international court of justice"),
    "international court of justice": ("peace palace", "vredespaleis"),
    "icc": ("international criminal court",),
    "european commission": ("berlaymont",),
    "congress": ("capitol",),
    "house": ("capitol",),
    "senate": ("capitol",),
    "white house": ("white house",),
    "federal reserve": ("eccles building", "federal reserve"),
    "fed": ("eccles building", "federal reserve"),
    "ecb": ("european central bank",),
    "european central bank": ("ecb",),
    "bank of england": ("bank of england",),
    "boj": ("bank of japan",),
    "meta": ("facebook headquarters", "facebook offices", "facebook campus"),
    "pentagon": ("pentagon",),
    "kremlin": ("kremlin",),
    "downing street": ("10 downing street",),
}
CONNECT = {"of", "de", "du", "la", "le", "van", "von", "der", "and", "&", "for"}
NAME = re.compile(r"[A-Z][\w&’'.-]*(?:\s+(?:of|de|du|la|le|van|von|der|and|&|for)?\s*[A-Z][\w&’'.-]*)*|\b[A-Z]{2,}\b")


def _norm(s):
    s = re.sub(r"[’']s\b", "", s or "")
    return re.sub(r"[_()\[\],.:;!?\-–—]+", " ", s).lower().split()


def names(text, known=()):
    """The names a headline or dek holds: capitalised phrases with no plain noun left alone, plus `known` (the story's
    company, person, organisations, venue). A phrase keeps its words together: "West Bank" is one name, never "bank"."""
    out = set()
    # a possessive ends a name: "Nvidia's Huang" is Nvidia and Huang, not "Nvidia Huang"
    for m in NAME.finditer(re.sub(r"[’']s\b", ",", text or "")):
        words = [w for w in _norm(m.group(0))]
        # sentence-opening generic words drop off the front: "Stocks Finish" never; "Investors Nvidia" keeps "nvidia"
        # ...but an institution's name keeps its first word: "Bank of Japan", "Court of Appeal"
        while words and words[0] in GENERIC and not (len(words) > 2 and words[1] in CONNECT):
            words.pop(0)
        while words and words[-1] in GENERIC:
            words.pop()
        if words:
            out.add(" ".join(words))
    # the story's own company or venue counts only where the headline or dek names it
    said = " " + " ".join(_norm(text)) + " "
    for k in known:
        if k and f" {' '.join(_norm(k))} " in said:
            out.add(" ".join(_norm(k)))
    return {n for n in out if n and n not in TOO_WIDE and n not in GENERIC}


def depicts(file_title, text, known=()):
    """The name the photo's Commons title shows from the headline or dek, or '' when it shows none of them."""
    title = " " + " ".join(_norm(re.sub(r"\.\w{3,4}$", "", file_title or ""))) + " "
    for n in sorted(names(text, known), key=len, reverse=True):
        for want in (n,) + ALIASES.get(n, ()):
            if f" {' '.join(_norm(want))} " in title:
                return n
    return ""
