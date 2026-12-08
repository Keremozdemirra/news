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
from . import fullbleed as FB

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


SUBJECTS = (("ECB", {"venue": "European Central Bank", "topic": "Economy"}),
            ("10-K", [{"venue": "Securities and Exchange Commission", "topic": "Business"}, {"venue": "New York Stock Exchange", "topic": "Business"},
                     {"venue": "Securities and Exchange Commission Headquarters", "topic": "Business"}]),
            ("", {"venue": "Sand Hill Road", "topic": "Tech"}))   # the institution the lesson explains, else the street of venture funding


def subject(l):
    """The lesson's own `subject` (a photo spec), else the institution its title names."""
    return l.get("subject") or next(spec for key, spec in SUBJECTS if key in l["title"])


def label(l, extra=""):
    return KICKER[l["kind"]] + (f" \u00b7 {extra}" if extra else "")


def cover(l, pic):
    return FB.cover(pic[0], pic[1], l["title"], label(l, f"{len(l['slides'])} steps"))


def step(l, i, pic):
    sl, n = l["slides"][i - 1], len(l["slides"])
    keys = list(dict.fromkeys(e["source"] for e in sl["evidence"]))
    src = "; ".join(_src_line(l["sources"][k]) for k in keys)
    ev = sl["evidence"][-1]["quote"]
    ev = ev if len(ev) <= 330 else ev[:327].rsplit(" ", 1)[0] + "\u2026"
    what = "From the source table, one row" if sl["evidence"][-1].get("table") else "What the source says"
    body = (FB.head(sl["heading"], FB.scale(sl["heading"], ((40, 66), (70, 58), (999, 50))))
            + FB.note(sl["body"], 42, FB.WHITE, 22, lh=1.3)
            + '<div style="flex:1;min-height:16px"></div>'
            + FB.rule(0, 0)
            + f'<div data-text style="margin-top:18px;font-size:22px;font-weight:700;letter-spacing:.1em;text-transform:uppercase;color:{FB.DIM}">{T.e(what)}</div>'
            + FB.note(f"\u201c{ev}\u201d", 29, FB.DIM, 10, lh=1.35)
            + FB.credit("Source: " + src, top=14))
    return FB.stage(pic[0], pic[1], body, label(l, f"{i} of {n}"), clear=520, spread=True)


def sources(l, today, pic):
    rows = "".join(
        f'<div style="flex:1;display:flex;flex-direction:column;justify-content:center;border-top:1px solid {FB.HAIR}">'
        f'<div data-text style="font-size:38px;font-weight:800;letter-spacing:-0.025em;line-height:1.1">{T.t(s["publisher"])}</div>'
        f'<div data-text style="margin-top:4px;font-size:26px;color:{FB.DIM};line-height:1.3;font-weight:500">{T.t(s["title"])}, {T.t(s.get("date_kind", "published"))} {T.t(_day(s["date"]))}</div>'
        f'<div data-credit style="margin-top:4px;font-size:22px;color:{FB.MUTE}">{T.t(S.short_url(s["url"], 62))}</div></div>'
        for s in l["sources"].values())
    checks = "".join(f'<div data-text style="padding:4px 0;font-size:26px;line-height:1.3;font-weight:500">\u2713 {T.t(sl["heading"])}</div>' for sl in l["slides"])
    foot = (f'<div style="flex:{1.4 if len(l["slides"]) <= 4 else 2};display:flex;flex-direction:column;justify-content:center;border-top:1px solid {FB.HAIR}">'
            f'<div data-text style="font-size:24px;font-weight:700;letter-spacing:.1em;text-transform:uppercase;color:{FB.DIM}">Checked on {T.t(_day(today.isoformat()))}</div>'
            f'<div style="margin-top:6px">{checks}</div>'
            + FB.note("Plain-language summary written by AI. Each statement above was found in the text of the sources. "
                      "It explains how things work; it is not advice or a forecast.", 22, FB.MUTE, 10) + "</div>")
    return FB.stage(pic[0], pic[1], rows + foot, f"Sources \u00b7 {_day(today.isoformat())}", clear=330, spread=True)


def build(lesson, today, fetch=None):
    """verify(), then {'slides', 'caption', 'headline', 'alts', 'sources', 'topic'}."""
    l = verify(lesson, today, fetch)
    pic = FB.pick(subject(l), l["title"], label(l))
    slides = [("cover", cover(l, pic))] + [(f"step{i}", step(l, i, pic)) for i in range(1, len(l["slides"]) + 1)] + [("sources", sources(l, today, pic))]
    cap = [l["title"], "", l["lede"], ""]
    for i, sl in enumerate(l["slides"], 1):
        cap.append(f"{i}. {sl['heading']} {sl['body']}")
    cap += ["", "Source: " + "; ".join(s["publisher"] for s in l["sources"].values()) + ". Dates and links:"] + [f"{s['publisher']}, {s['title']}, {s.get('date_kind', 'published')} {s['date']}: {s['url']}" for s in l["sources"].values()]
    cap += ["", "Each statement was checked against the text of these sources. It explains how things work; it is not advice or a forecast.",
            "", "Written by AI from named sources."]
    return {"slides": slides, "caption": "\n".join(cap), "headline": l["title"],
            "alts": [f"{KICKER[l['kind']]}: {l['title']}."] + [f"{sl['heading']} {sl['body']}" for sl in l["slides"]] + ["Sources: " + "; ".join(s["publisher"] for s in l["sources"].values()) + "."],
            "sources": list(l["sources"].values()), "topic": KICKER[l["kind"]]}
