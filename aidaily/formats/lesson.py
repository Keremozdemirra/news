"""Weekly evergreen carousels: explainers ("What a funding round's valuation means") and guides ("How to read a 10-K").

The text is written once, in content/lessons.json, in plain language: no advice, no forecast, no hype. Nothing is generated
at run time. What the run does is the fact check, before anything is rendered:

  - every slide has evidence, quotes from the cited sources, and each quote must occur in that source's text. The text
    is fetched now (sourcetext.fetch). When a source cannot be read (some publishers refuse scripts), the lesson's own
    "verified" stamp stands in, but only for STAMP_DAYS days; after that the lesson is not rendered until someone
    re-reads it (`python3 -m aidaily.formats verify`);
  - every number on a slide (heading and body) occurs in that slide's evidence;
  - every cited source has publisher, https URL and date.

A lesson that fails any of this is skipped with the reason printed; the week goes without it. Explainers and guides
differ only in the kicker. Lessons rotate in file order, one per ISO week of each kind.
"""
import json
import re
from datetime import date
from pathlib import Path

from .. import templates as T
from . import sourcing as S
from . import sourcetext as TXT
from . import style as ST

DATA = Path(__file__).with_name("content") / "lessons.json"
STAMP_DAYS = 45
KICKER = {"explainer": "Explainer", "guide": "Guide"}
NUM = re.compile(r"\d[\d,.]*\d|\d")


def load(path=None):
    return json.loads(Path(path or DATA).read_text())["lessons"]


def pick(kind, today, lessons=None):
    """The lesson for this ISO week: the kind's lessons in file order, one per week."""
    pool = [l for l in (lessons if lessons is not None else load()) if l["kind"] == kind]
    if not pool:
        return None
    return pool[today.isocalendar().week % len(pool)]


def numbers(text):
    return {n.rstrip(".,") for n in NUM.findall(text)}


def verify(lesson, today, fetch=None):
    """Raises Unsourced unless every statement is carried by its source. fetch(url) -> text ('' when unreadable)."""
    fetch = fetch or (lambda url: TXT.fetch(url, "Mozilla/5.0 (compatible; BoardReadDesk/1.0; +https://boardread.news)"))
    S.need_sources(list(lesson["sources"].values()))
    texts, stale = {}, []
    for key, src in lesson["sources"].items():
        texts[key] = S.norm(fetch(src["url"]))
        if not texts[key]:
            stamp = S.iso(lesson.get("verified"))
            if not stamp or (today - stamp).days > STAMP_DAYS:
                stale.append(src["publisher"])
    if stale:
        raise S.Unsourced(f"cannot read {', '.join(stale)} and the verification stamp is older than {STAMP_DAYS} days")
    for i, sl in enumerate(lesson["slides"], 1):
        if not sl.get("evidence"):
            raise S.Unsourced(f"slide {i} has no evidence")
        for ev in sl["evidence"]:
            q = S.norm(ev["quote"])
            if ev["source"] not in texts:
                raise S.Unsourced(f"slide {i} cites an unknown source {ev['source']}")
            if texts[ev["source"]] and q not in texts[ev["source"]]:
                raise S.Unsourced(f"slide {i}: the quote is not in {lesson['sources'][ev['source']]['publisher']} any more: {q[:70]}")
        proof = numbers(" ".join(S.norm(e["quote"]) for e in sl["evidence"]))
        loose = numbers(sl["heading"] + " " + sl["body"]) - proof
        if loose:
            raise S.Unsourced(f"slide {i} has numbers its evidence lacks: {sorted(loose)}")
    return lesson


def _day(d):
    return f"{int(d[8:10])} {S.iso(d):%b %Y}"


def _src_line(src):
    return f"{src['publisher']}, {src['title']} ({src.get('date_kind', 'published')} {_day(src['date'])})"


def cover(l):
    inner = (f'<div>{ST.kicker(KICKER[l["kind"]])}{ST.headline(l["title"], size=88, margin=34)}'
             f'{ST.small(l["lede"], 38, margin=30)}</div>'
             f'<div style="padding-top:26px;border-top:2px solid {ST.RULE};font-size:30px;color:{ST.MUTED};line-height:1.4">'
             f'{len(l["slides"])} steps. Every statement checked against its source. Swipe.</div>')
    return ST.shell(inner, foot="Evergreen", spread=True)


def step(l, i):
    sl, n = l["slides"][i - 1], len(l["slides"])
    keys = list(dict.fromkeys(e["source"] for e in sl["evidence"]))
    src = "; ".join(_src_line(l["sources"][k]) for k in keys)
    inner = (f'<div>{ST.kicker(KICKER[l["kind"]], f"{i} of {n}")}{ST.headline(sl["heading"], size=70, margin=30)}'
             f'<div style="margin-top:36px;font-size:40px;line-height:1.4;font-weight:500;color:{ST.TEXT}">{T.t(sl["body"])}</div></div>'
             f'<div>{ST.credit("Source: " + src, margin=0)}</div>')
    return ST.shell(inner, foot=l["title"][:46], spread=True)


def sources(l, today):
    rows = "".join(
        f'<div style="padding:20px 0;border-bottom:1px solid {ST.RULE}"><div style="font-size:32px;font-weight:700">{T.t(s["publisher"])}</div>'
        f'<div style="margin-top:4px;font-size:28px;color:{ST.MUTED};line-height:1.3">{T.t(s["title"])}, {T.t(s.get("date_kind", "published"))} {T.t(_day(s["date"]))}</div>'
        f'<div data-credit style="margin-top:4px;font-size:23px;color:{ST.MUTED}">{T.t(S.short_url(s["url"], 64))}</div></div>'
        for s in l["sources"].values())
    inner = (f'<div>{ST.kicker("Sources", _day(today.isoformat()))}<div style="margin-top:20px;border-top:2px solid {ST.RULE}">{rows}</div></div>'
             + ST.small(f"Plain-language summary written by AI. Each statement was checked against the text of these sources on {_day(today.isoformat())}. "
                        "It explains how things work; it is not advice or a forecast.", 28, margin=0))
    return ST.shell(inner, foot="Sources", spread=True)


def build(lesson, today, fetch=None):
    """verify(), then {'slides', 'caption', 'headline', 'alts', 'sources', 'topic'}."""
    l = verify(lesson, today, fetch)
    slides = [("cover", cover(l))] + [(f"step{i}", step(l, i)) for i in range(1, len(l["slides"]) + 1)] + [("sources", sources(l, today))]
    cap = [l["title"], "", l["lede"], ""]
    for i, sl in enumerate(l["slides"], 1):
        cap.append(f"{i}. {sl['heading']} {sl['body']}")
    cap += ["", "Source: " + "; ".join(s["publisher"] for s in l["sources"].values()) + ". Dates and links:"] + [f"{s['publisher']}, {s['title']}, {s.get('date_kind', 'published')} {s['date']}: {s['url']}" for s in l["sources"].values()]
    cap += ["", "Each statement was checked against the text of these sources. It explains how things work; it is not advice or a forecast.",
            "", "Written by AI from named sources."]
    return {"slides": slides, "caption": "\n".join(cap), "headline": l["title"],
            "alts": [f"{KICKER[l['kind']]}: {l['title']}."] + [f"{sl['heading']} {sl['body']}" for sl in l["slides"]] + ["Sources: " + "; ".join(s["publisher"] for s in l["sources"].values()) + "."],
            "sources": list(l["sources"].values()), "topic": KICKER[l["kind"]]}
