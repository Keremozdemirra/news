"""By the numbers: three figures from one story, each printed in the source article.

For a post and the text of its source: every figure (an amount, a percentage, a count with its unit) is found in the
text as written (sourcing.figure_in_text), and the line shown with it is the source's own clause, cut from the sentence
the figure sits in without changing a character. Three figures from three different sentences are needed; with fewer
the card is not rendered. A figure that the post's headline or dek puts differently is not a reason to drop it; the
source is the test.
"""
import re

from .. import templates as T
from . import sourcing as S
from . import style as ST

AMOUNT = r"(?:[A-Z]{0,2}[$€£]\s?\d[\d,]*(?:\.\d+)?(?:[\s-]?(?:trillion|billion|million|thousand|[TBMK]\b|bn|m\b))?)"
PERCENT = r"(?:\d[\d,]*(?:\.\d+)?\s?(?:%|per cent|percent))"
COUNT = (r"(?:\d[\d,]*(?:\.\d+)?\s(?:days|weeks|months|years|hours|minutes|countries|states|members|employees|workers|jobs|"
         r"seats|votes|people|ships|vessels|points|companies|banks|sites|cases|children|troops|flights|users)\b)")
FIGURE = re.compile(f"{AMOUNT}|{PERCENT}|{COUNT}")
JUNK = re.compile(r"recommended|read more|related|subscribe|sign up|advertis|cookie|copyright|\bshare\b|follow us", re.I)
YEAR = re.compile(r"^(?:19|20)\d\d\s(?:years|days|months)$")


def clause(sentence, figure, limit=130):
    """The shortest run of the sentence around the figure: the whole sentence when short, else the comma-bounded clause,
    else the words nearest the figure. Always a substring of the sentence."""
    s = sentence.strip()
    if len(s) <= limit:
        return s
    at = s.find(figure)
    if at < 0:
        return ""
    bounds = [m.end() for m in re.finditer(r"[;:,—]\s", s)]
    start = max([0] + [b for b in bounds if b <= at])
    end = min([len(s)] + [m.start() for m in re.finditer(r"[;:,—]\s", s) if m.start() >= at + len(figure)])
    part = s[start:end].strip(" ,;:—")
    if len(part) > limit:
        return ""   # no clean clause: the figure is skipped rather than shown beside a cut-off phrase
    return part


def candidates(text):
    """[(figure, clause)] one per sentence, in reading order, each figure found in the text as written."""
    out, seen = [], set()
    for k, line in enumerate(text.splitlines()):
        # line 0 is the page title; a line that does not end like a sentence is a headline or a related-story link
        if k == 0 or len(line) < 50 or JUNK.search(line) or line[-1] not in '.!?"\u201d\u2019':
            continue
        for sent in re.split(r"(?<=[.!?])\s+(?=[A-Z\"“])", line):
            for m in FIGURE.finditer(sent):
                f = m.group(0).strip()
                if sent[:m.start()].count("(") > sent[:m.start()].count(")"):   # inside a parenthesis: a conversion, not the finding
                    continue
                if YEAR.match(f) or not S.figure_in_text(f, text) or f in seen:
                    continue
                c = clause(sent, f)
                if c and c[:1].isupper() and f in c and c in text:   # a whole sentence or clause, not a mid-sentence fragment
                    out.append((f, c, len(re.findall(r"\d", f))))
                    seen.add(f)
                break   # one figure per sentence: three different pieces of the story
    return out


def make(post, text, url=None, publisher=None):
    url = url or (post.get("urls") or [""])[0]
    publisher = publisher or (post.get("sources") or [""])[0]
    day = (post.get("created") or "")[:10]
    if not (url.startswith("https://") and publisher and S.iso(day)):
        raise S.Unsourced("the story has no source link, newsroom or date")
    found = candidates(text)
    top = found[:3]   # the story's own order: the first three figures it prints
    if len(top) < 3:
        raise S.Unsourced(f"the source prints {len(found)} usable figures, three are needed")
    return {"figures": [{"figure": f, "clause": c} for f, c, _ in top], "publisher": publisher, "url": url, "date": day,
            "headline": (post.get("headlines") or [""])[0], "post": post.get("id", "")}


def _day(d):
    return f"{int(d[8:10])} {S.iso(d):%b %Y}"


def _clause_html(c, f):
    i = c.find(f)
    return T.t(c[:i]) + f'<span style="color:{ST.TEXT};font-weight:700">{T.t(f)}</span>' + T.t(c[i + len(f):])


def cover(d):
    row = "".join(f'<span class="num serif" style="font-size:{72 if len(x["figure"]) < 9 else 54}px;font-weight:600;letter-spacing:-0.03em;color:{ST.ACCENT if i == 0 else ST.TEXT}">{T.t(x["figure"])}</span>'
                  for i, x in enumerate(d["figures"]))
    inner = (f'<div>{ST.kicker("By the numbers", _day(d["date"]))}{ST.headline(d["headline"], size=80, margin=30)}'
             f'{ST.small("Three figures from the reporting, each as the source prints it.", 36, margin=34)}</div>' + ST.ghost("3") +
             f'<div style="padding-top:30px;border-top:2px solid {ST.RULE};display:flex;flex-wrap:wrap;gap:12px 40px;align-items:baseline">{row}</div>')
    return ST.shell(inner, foot="3 figures, sourced", spread=True)


def figures(d):
    rows = "".join(
        f'<div style="flex:1;display:flex;flex-direction:column;justify-content:center;border-bottom:1px solid {ST.RULE}">'
        f'<div class="num serif" style="font-size:112px;font-weight:600;line-height:1;letter-spacing:-0.04em;color:{ST.ACCENT if i == 0 else ST.TEXT}">{T.t(x["figure"])}</div>'
        f'<div style="margin-top:14px;font-size:34px;line-height:1.35;color:{ST.MUTED}">{_clause_html(x["clause"], x["figure"])}</div></div>'
        for i, x in enumerate(d["figures"]))
    inner = (ST.kicker("By the numbers", _day(d["date"])) + f'<div style="margin-top:14px;border-top:2px solid {ST.RULE};flex:1;display:flex;flex-direction:column">{rows}</div>')
    return ST.shell(inner, foot="Lines are the source's own words", spread=True)


def source(d):
    inner = (f'<div>{ST.kicker("Source", _day(d["date"]))}{ST.headline(d["headline"], size=58, margin=24)}'
             + ST.small(f'Every figure and line on the last slide is printed in this {d["publisher"]} article of {_day(d["date"])}. '
                        "Lines are cut from the article's sentences without changing a word.", 38, margin=34) + "</div>" + ST.ghost("\u2713")
             + f'<div style="padding-top:26px;border-top:2px solid {ST.RULE}">{ST.credit(f"{d['publisher']}, {_day(d['date'])}: {S.short_url(d['url'], 64)}", margin=0)}</div>')
    return ST.shell(inner, foot="Read the full story at the source", spread=True)


def build(d):
    cap = [d["headline"], "", "By the numbers:"] + [f'{x["figure"]}: {x["clause"]}' for x in d["figures"]]
    cap += ["", f'Source: {d["publisher"]}, {_day(d["date"])}, {d["url"]}', "Figures and lines are printed in the source article.", "",
            "Written by AI from named sources."]
    return {"slides": [("cover", cover(d)), ("figures", figures(d)), ("source", source(d))], "caption": "\n".join(cap),
            "headline": f'By the numbers: {d["headline"]}', "alts": [f'By the numbers: {", ".join(x["figure"] for x in d["figures"])}.',
            "; ".join(f'{x["figure"]}: {x["clause"]}' for x in d["figures"]), f'Source: {d["publisher"]}, {_day(d["date"])}.'],
            "sources": [{"publisher": d["publisher"], "url": d["url"], "date": d["date"]}], "topic": "By the numbers"}
