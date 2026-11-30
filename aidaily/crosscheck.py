"""The cross-check log: for one story, what each newsroom's own title and summary say about the headline's figure.

Built at post time from the same texts the copy step checked its words against (the lead's and the other newsrooms'
title and summary, copy.source_text) and the primary-source facts enrich.py added. A row is one source:

    {"outlet", "url", "span", "figure", "verdict"}   verdict: "agree" (the source states the figure), "differ" (it states another
                                           figure for the same thing) or "silent" (it does not give a figure)
    primary: the same shape plus "label", from enrich's checked facts, or None

The figure test is enrich's own: number_problems and unit_problems say whether a text holds a figure as written, with
its scale and unit; copy._scaled reads the other figures in a sentence when it does not. The span is a run of at most
SPAN_WORDS words taken word for word from the source's text around the figure, never more than a short extract (the EU
press publishers' right and the desk's own QUOTE_WORDS rule); the log stores nothing of a paywalled article, because
only the feed's title and summary are read.

Stored as post.json "crosscheck" behind desk.json growth.crosscheck_log. The Short (replay.py) reads it; nothing else
does yet. Standard library only.
"""
import re

from . import copy, enrich

SPAN_WORDS = 12          # under the 15 words the desk allows a quote; shorter keeps the extract plainly an extract
MIN_ROWS = 2             # a log needs at least two sources that state a figure, or there is nothing to cross-check
TOPIC_SHARE = 0.25       # share of the claim's content stems a sentence must carry to be about the same thing
CLOSE = 0.015            # two figures within 1.5% of each other are one figure rounded two ways
# a figure worth checking: money, a share, or a count with a scale word; a bare "3" or a year is not a claim
FIGURE = re.compile(r"(?:[$€£¥]\s?\d[\d,]*(?:\.\d+)?\s?(?:billion|million|trillion|thousand|bn|mn|m|b|tn|k)?\b"
                    r"|\d[\d,]*(?:\.\d+)?(?:%|\s?(?:percent|per cent|billion|million|trillion|thousand|bn|mn)\b))", re.I)
SCALE_X = {"%": 1, "percent": 1, "per cent": 1, "k": 1e3, "thousand": 1e3, "m": 1e6, "mn": 1e6, "million": 1e6,
           "b": 1e9, "bn": 1e9, "billion": 1e9, "tn": 1e12, "trillion": 1e12}
NUMBER = re.compile(r"(\d[\d,]*(?:\.\d+)?)\s?(%|percent\b|per cent\b|billion\b|million\b|trillion\b|thousand\b|bn\b|mn\b|tn\b|b\b|m\b|k\b)?", re.I)


def figure_of(headline):
    """The first money or percentage figure in the headline as written ("$4.7 billion"), or ""."""
    m = FIGURE.search(headline or "")
    return m.group(0).strip() if m else ""


def _value(text):
    """(number, scale kind) of one figure: 4.7 billion -> (4.7e9, "money-or-count"); 12% -> (12, "%")."""
    m = NUMBER.search(text or "")
    if not m:
        return None
    n = float(m.group(1).replace(",", ""))
    unit = (m.group(2) or "").lower()
    if unit in ("%", "percent", "per cent"):
        return n, "%"
    return n * SCALE_X.get(unit, 1), "n"


def _values(text):
    out = []
    for m in NUMBER.finditer(text or ""):
        v = _value(m.group(0))
        if v:
            out.append(v)
    return out


def _same(a, b):
    return a[1] == b[1] and abs(a[0] - b[0]) <= CLOSE * max(abs(a[0]), abs(b[0]), 1e-9)


WORDED = ((re.compile(r"(?<=\d)\s?(?:bn|b)\b", re.I), " billion"), (re.compile(r"(?<=\d)\s?(?:mn|m)\b", re.I), " million"),
          (re.compile(r"(?<=\d)\s?tn\b", re.I), " trillion"), (re.compile(r"(?<=\d)\s?per ?cent\b", re.I), "%"),
          (re.compile(r"(?<=\d)\s?percent\b", re.I), "%"))


def worded(text):
    """"$4.7bn" as "$4.7 billion", "12 per cent" as "12%": the forms newsrooms use for one figure."""
    for rx, full in WORDED:
        text = rx.sub(full, text)
    return text


def holds(sentence, figure):
    """True when the sentence states the figure as written, scale and unit included (enrich's own gate)."""
    sentence, figure = worded(sentence), worded(figure)
    return not enrich.number_problems(figure, sentence) and not enrich.unit_problems(figure, sentence) and not copy.scale_gaps(figure, sentence)  # the same three checks provenance.holds makes


def span(sentence, figure, words=SPAN_WORDS):
    """At most `words` words of the sentence, word for word, around the figure's first appearance: from the start of its
    clause when that fits (after a comma), to the end of the clause when that fits, else a window centred on the figure."""
    toks = sentence.split()
    lit = re.sub(r"^[$€£¥]", "", figure.split()[0]).strip(",.").lower()
    at = next((i for i, t in enumerate(toks) if lit and lit in t.lower().replace(",", "")), 0)
    starts = [0] + [i + 1 for i, t in enumerate(toks) if t.endswith((",", ";", ":"))]
    fits = [x for x in starts if x <= at and at - x <= words - 3]
    lo = max(fits) if fits else max(0, min(at - words // 2, len(toks) - words))
    win = toks[lo:lo + words]
    ends = [i + 1 for i, t in enumerate(win) if i >= at - lo and t.endswith((",", ";", ":", ".", "!", "?"))]
    if ends and len(win) == words:
        win = win[:ends[0]]
    return " ".join(win).strip(" ,;:")


AROUND = 5  # words either side of a figure that say what it is a figure of


def _around(text, at, end):
    """Content stems of the words next to the figure at text[at:end], figures left out."""
    before = re.findall(r"[A-Za-z][\w'’-]*", text[:at])[-AROUND:]
    after = re.findall(r"[A-Za-z][\w'’-]*", text[end:])[:AROUND]
    return copy._stems(" ".join(before + after), short=True) - enrich.GENERIC


def other_figure(sentence, want, claim="", figure=""):
    """The first figure of the sentence that is of the wanted kind (a share or an amount), not the wanted value, and a
    figure of the same thing, as written ("$5.1 billion"), or "". Same thing: its neighbouring words share a content
    word with the claim's figure's ("pay", "buy", "Ashland"), so "revenue of $2 billion" in a deal story never reads as
    a different deal price."""
    mine = None
    if claim and figure and figure in claim:
        i = claim.index(figure)
        mine = _around(claim, i, i + len(figure))
    for m in FIGURE.finditer(sentence):
        v = _value(m.group(0))
        if not v or v[1] != want[1] or _same(v, want) or not _comparable(figure, m.group(0), want, v):
            continue
        if mine is None or mine & _around(sentence, m.start(), m.end()):
            return m.group(0).strip()
    return ""


# "$5.5 billion" in one outlet and "$4.7 billion" in another is a currency, not a disagreement, when one is A$ and the
# other US$ (Daiichi Life and Challenger, 30 Nov 2026): the gap between two real figures of one deal is small
CURRENCY = re.compile(r"\b(?:A|C|S|NZ|HK|US|AU|CA|R)\$|\b(?:Australian|Canadian|Singapore|Hong Kong|New Zealand|US|U\.S\.) dollars?\b|"
                      r"\b(?:AUD|CAD|SGD|NZD|HKD|USD|EUR|GBP|JPY|CNY|INR)\b", re.I)
MAX_GAP = 0.10  # an amount that differs by more than a tenth is read as another currency or another measure


def _comparable(claim_fig, other_fig, want, got):
    """True when two figures can be called a disagreement: the same currency symbol, no currency qualifier in either, and
    for an amount a gap of at most MAX_GAP."""
    sym = lambda f: (re.match(r"[$€£¥]", f.strip()) or [""])[0]  # noqa: E731
    if sym(claim_fig) != sym(other_fig) or CURRENCY.search(claim_fig) or CURRENCY.search(other_fig):
        return False
    if want[1] == "n" and abs(want[0] - got[0]) > MAX_GAP * max(want[0], got[0]):
        return False
    return True


def judge(text, claim, figure):
    """(verdict, sentence, stated figure) of one source's text: the best sentence about the claim's subject that holds
    the figure ("agree"), else the best one that gives another figure of the same kind ("differ"), else
    ("silent", "", "")."""
    want = _value(figure)
    mine = copy._stems(claim, short=True) - enrich.GENERIC
    # the subject is read from the whole title and summary (a summary sentence often says "the deal" where the title
    # names the companies); the figure is read sentence by sentence
    whole = copy._stems(text, short=True) - enrich.GENERIC
    share = len(mine & whole) / max(1, len(mine))
    best = {"agree": (0, ""), "differ": (0, "")}
    for s in copy.sentences(text) if share >= TOPIC_SHARE else []:
        if holds(s, figure):
            kind = "agree"
        elif want and other_figure(s, want, claim, figure) and not any(_same(v, want) for v in _values(s)):
            kind = "differ"
        else:
            continue
        theirs = len(mine & (copy._stems(s, short=True) - enrich.GENERIC))
        if theirs >= best[kind][0]:
            best[kind] = (theirs, s)
    if best["agree"][1]:
        return "agree", best["agree"][1], figure
    if best["differ"][1] and not (CURRENCY.search(text) or CURRENCY.search(claim)):
        return "differ", best["differ"][1], other_figure(best["differ"][1], want, claim, figure)
    return "silent", "", ""


def _url_for(outlet, urls):
    from . import outlets as O
    return next((u for u in urls if O.outlet_of(u).lower() == outlet.lower()), "")


def primary_row(figure, claim, facts):
    """The primary-source fact that holds the figure, else one that gives another figure of the same kind, else None."""
    for kind in ("agree", "differ"):
        for f in facts or []:
            if not isinstance(f, dict) or not f.get("text") or not str(f.get("url", "")).startswith("https://"):
                continue
            v, s, stated = judge(f["text"], claim, figure)
            if v == kind:
                return {"label": f.get("label", ""), "url": f["url"], "span": span(s, stated, 15), "figure": stated, "verdict": v}
    return None


def build(story, headline, urls=(), facts=None):
    """The cross-check log for one story, or {} when there is nothing to check: no figure in the headline, or fewer than
    MIN_ROWS sources that state a figure. story: the ranked story (title, summary, source, url, reports). urls: the
    post's article URLs. facts: the checked primary-source facts (post["context"])."""
    figure = figure_of(headline)
    if not figure:
        return {}
    lead = {"outlet": story.get("source", ""), "url": story.get("url", ""), "text": f"{story.get('title', '')}. {story.get('summary', '')}"}
    reports = [{"outlet": r.get("outlet", ""), "url": r.get("url") or _url_for(r.get("outlet", ""), urls),
                "text": f"{r.get('title', '')}. {r.get('summary', '')}"} for r in story.get("reports") or []]
    rows, seen = [], set()
    for r in [lead] + reports:
        key = enrich_key(r["outlet"])
        # one outlet once, and one article once: arXiv's category feeds carry the same paper under four names
        if not r["outlet"] or key in seen or (r["url"] and r["url"] in seen):
            continue
        seen.update({key, r["url"]} - {""})
        verdict, sentence, stated = judge(r["text"], headline, figure)
        rows.append({"outlet": r["outlet"], "url": r["url"], "span": span(sentence, stated) if sentence else "",
                     "figure": stated, "verdict": verdict})
    stated = [r for r in rows if r["verdict"] != "silent"]
    if len(stated) < MIN_ROWS:
        return {}
    prim = primary_row(figure, headline, facts)
    agree = sum(r["verdict"] == "agree" for r in rows)
    differ = sum(r["verdict"] == "differ" for r in rows) + int(bool(prim and prim["verdict"] == "differ"))
    verdict = "differ" if differ and agree else "agree" if agree >= MIN_ROWS and not differ else "thin"
    return {"claim": headline, "figure": figure, "rows": rows, "primary": prim, "verdict": verdict,
            "agree": agree + int(bool(prim and prim["verdict"] == "agree")), "differ": differ}


def enrich_key(name):
    return copy._outlet_key(name)


def score(log):
    """How worth a Short a log is: independent confirmations of the figure (the primary source counts); a checked
    disagreement edges ahead of an equal number of agreements because it is the rarer thing to see."""
    if not log or log.get("verdict") not in ("agree", "differ"):
        return 0
    return log.get("agree", 0) + (1 if log["verdict"] == "differ" else 0)
