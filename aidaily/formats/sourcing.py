"""The source rules every format shares. A card whose source cannot be shown is not rendered: the builders raise
Unsourced, and the queue step prints why and goes on without the card. Nothing here fetches.

- a quote must occur in the fetched article text, word for word (only quotation marks, apostrophes, dashes and runs
  of white space are normalised: never a word), it must be one unbroken run (no "..." joining two passages), short, and
  attributed in the text to the person named;
- a figure must occur in the fetched text as written;
- a named source needs a publisher, an https URL and a date; a data row without one is dropped, and a ranking with
  fewer than its minimum rows left is not rendered.
"""
import re
from datetime import date

MAX_QUOTE_WORDS = 32
TITLE = re.compile(r"\b(?:President|Chancellor|Minister|Prime Minister|Secretary|Governor|Chair(?:man|woman)?|CEO|Chief Executive|"
                   r"Director|Commissioner|Spokes(?:man|woman|person)|Founder|Co-founder|Senator|Mayor|Ambassador|Leader|Vice-President|PM)\b")


class Unsourced(Exception):
    """The card has a claim the source does not carry, or no source to show."""


def norm(s):
    """Text for comparison: quotes, apostrophes and dashes made plain, white space collapsed. Words are never touched."""
    s = (s or "").replace(" ", " ")
    s = re.sub(r"[‘’ʼ`]", "'", s)
    s = re.sub(r"[“”„«»]", '"', s)
    s = re.sub(r"[‐-―−]", "-", s)
    return re.sub(r"\s+", " ", s).strip()


def surname(person):
    return (person or "").replace("-", " ").split()[-1] if (person or "").strip() else ""


def quote_problems(quote, text, person):
    """[] when the quote may be shown, else why not."""
    q = norm(quote).strip('" ')
    out = []
    if not q:
        return ["empty quote"]
    if "..." in q or "…" in q:
        out.append("the quote joins two passages with an ellipsis")
    if len(q.split()) > MAX_QUOTE_WORDS:
        out.append(f"the quote is longer than {MAX_QUOTE_WORDS} words")
    if len(q.split()) < 5:
        out.append("the quote is too short to carry a thought")
    t = norm(text)
    if t.find(q) < 0:
        return out + ["the quote is not in the source text word for word"]
    if not attributed(q, [norm(l) for l in text.splitlines() if l.strip()], person):
        out.append(f"the text does not attribute the quote to {person}")
    return out


VERB = r"(?:said|says|told [^,.]{0,50}|added|stressed|warned|wrote|argued|explained|insisted|noted|continued|replied)"
NAME = r"(?:(?:Mr|Mrs|Ms|Dr|Prime Minister|President|Chancellor|Minister|Chair|Governor)\.?\s+)?((?:[A-Z][\w'.-]+)(?:\s(?:[A-Z][\w'.-]+|de|van|von|al|bin))*)"


def attributed(q, paras, person):
    """The text names the person as the speaker next to the quote, and nobody else. `paras` is the normalised text, one
    paragraph per item.

    Accepted: "<quote>," said <Name> / <Name> told ... / <Name> said: "<quote>". A bare pronoun ("he said") counts only
    when the paragraph holding the quote, or the one right before it, opens with the person's name as its subject: a
    voter's words, or an opponent's, in a story about the person are not the person's. A surname merely somewhere
    nearby is not enough."""
    name = surname(person)
    i = next((k for k, p in enumerate(paras) if q in p), -1)
    if i < 0 or not name:
        return False
    para = paras[i]
    at = para.find(q)
    after = para[at + len(q): at + len(q) + 200]
    m = re.match(r'["\',\s]*' + VERB + r'\s+' + NAME, after) or re.match(r'["\',\s]*' + NAME + r'\s+' + VERB, after)
    if m:
        return surname(m.group(1)) == name
    b = re.search(NAME + r'\s+' + VERB + r'[^"]{0,60}["\']?$', para[max(0, at - 160):at])
    if b:
        return surname(b.group(1)) == name
    pron = re.match(r'["\',\s]*(?:he|she|they)\s+' + VERB + r'\b', after) or re.match(r'["\',\s]*' + VERB + r'\s+(?:he|she)\b', after)
    if not pron:
        return False
    subject = re.compile(r'^(?:[A-Z][a-z]+\.?\s+){0,2}' + NAME.replace("((?:", "((?:", 1))
    for cand in (para, paras[i - 1] if i else ""):
        m = subject.match(cand)
        if m and surname(m.group(1)) == name:
            return True
    return False


def role_from_text(person, text):
    """The person's title as the article itself writes it: up to four capitalised words in front of the name ("German
    Chancellor Friedrich Merz", "UK PM Burnham"), ending in a title word. "" when the text gives none; a card without
    a role is not rendered."""
    t = norm(text)
    for who in dict.fromkeys([norm(person), surname(person)]):
        for m in re.finditer(r"\b" + re.escape(who) + r"\b", t):
            lead = t[max(0, m.start() - 60):m.start()].rstrip(" ,")
            words = re.findall(r"[A-Za-z][\w'-]*", lead)[-4:]
            for n in range(len(words), 0, -1):
                cand = " ".join(words[-n:])
                if TITLE.search(cand) and re.fullmatch(r"(?:[A-Z][\w'-]*\s?)+", cand + " ") and cand.split()[-1] != "the":
                    return cand.strip()
    return ""


def figure_in_text(figure, text):
    """The figure, as written, occurs in the text and is not part of a longer number."""
    f = norm(figure)
    return bool(f) and re.search(r"(?<![\d.,])" + re.escape(f) + r"(?![\d]|[.,]\d)", norm(text)) is not None


def iso(d):
    try:
        return date.fromisoformat((d or "")[:10])
    except ValueError:
        return None


def source_ok(src):
    """A source row: publisher, https URL and a real date."""
    return bool(src and src.get("publisher") and str(src.get("url", "")).startswith("https://") and iso(src.get("date")))


def need_sources(sources):
    bad = [s for s in sources if not source_ok(s)]
    if not sources or bad:
        raise Unsourced("a source is missing its publisher, https URL or date: " + "; ".join(str(s)[:80] for s in (bad or [{}])))
    return sources


def short_url(url, n=46):
    u = re.sub(r"^https://(www\.)?", "", url).split("?")[0].rstrip("/")
    return u if len(u) <= n else u[:n - 1] + "…"
