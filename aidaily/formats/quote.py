"""Quote cards: a short direct quote from a person in a story BoardRead published, word for word from the source article.

The text is the fetched article (sourcetext.fetch) of one of the post's own source links. A quote is shown only when
sourcing.quote_problems finds nothing: it occurs in that text as one unbroken run, it is short, and the text itself
attributes it to the post's person. The role under the name is the title the article gives the person, not a database
entry. The card is dated with the post's day ("Reported ...") because an article's text does not always say when
something was said. A quote that is paraphrased, joined from two passages or only attributed by a pronoun far away is
never shown; nobody is quoted who is not named in a story we published.
"""
import re

from .. import templates as T
from . import sourcing as S
from . import style as ST

QUOTE = re.compile(r'[“"]([^“”"\n]{25,300}?)[”"]')


def candidates(text, person):
    """[(quote, paragraph)] passing every check, best first: 12 to 26 words, ending a sentence."""
    out = []
    for line in text.splitlines():
        for m in QUOTE.finditer(line):
            raw = m.group(1).strip().rstrip(",").strip()
            q = S.norm(raw)
            # a whole utterance, not a fragment of one: it opens with a capital letter
            if not raw[:1].isupper() or S.quote_problems(q, text, person):
                continue
            words = len(q.split())
            score = -abs(words - 19) + (3 if q[-1:] in ".?!" else 0)
            out.append((score, raw, line))
    out.sort(key=lambda x: -x[0])
    return [(q, p) for _, q, p in out]


def make(post, text, url=None, publisher=None):
    """The quote card's data for a post and the text of its source, or raises Unsourced."""
    person = (post.get("person") or "").strip()
    if not person:
        raise S.Unsourced("the story names no person")
    url = url or (post.get("urls") or [""])[0]
    publisher = publisher or (post.get("sources") or [""])[0]
    day = (post.get("created") or "")[:10]
    if not (url.startswith("https://") and publisher and S.iso(day)):
        raise S.Unsourced("the story has no source link, newsroom or date")
    role = S.role_from_text(person, text)
    if not role:
        raise S.Unsourced(f"the article gives no title for {person}")
    found = candidates(text, person)
    if not found:
        raise S.Unsourced(f"no quote by {person} passes the source check")
    quote, para = found[0]
    return {"quote": quote, "person": person, "role": role, "publisher": publisher, "url": url, "date": day, "paragraph": para,
            "headline": (post.get("headlines") or [""])[0], "post": post.get("id", "")}


def _size(q):
    n = len(q)
    return 96 if n < 70 else 84 if n < 100 else 74 if n < 150 else 62 if n < 210 else 54


def _day(d):
    return f"{int(d[8:10])} {S.iso(d):%b %Y}"


def card(c):
    inner = (f'<div>{ST.kicker("Quote", _day(c["date"]))}'
             f'<div class="serif" style="margin-top:30px;font-size:220px;line-height:0.62;height:100px;font-weight:600;color:{ST.TEXT}">\u201c</div></div>'
             # the quote grows in the browser until the slide is full (to one and a half times its starting size at most):
             # centred at a fixed size, a short quote left a sixth of the slide empty
             f'<div class="serif" data-text data-fill data-max="{round(_size(c["quote"]) * 1.5)}" style="margin-top:36px;font-size:{_size(c["quote"])}px;'
             f'font-weight:600;line-height:1.14;letter-spacing:-0.012em">{T.t(c["quote"])}</div>{ST.MID}'
             f'<div><div style="padding-top:30px;border-top:2px solid {ST.RULE}">'
             f'<div class="serif" style="font-size:52px;font-weight:600;letter-spacing:-0.012em">{T.t(c["person"])}</div>'
             f'<div style="margin-top:6px;font-size:34px;color:{ST.MUTED};font-weight:500">{T.t(c["role"])}</div></div>'
             + ST.credit(f'Source: {c["publisher"]}, {_day(c["date"])}', margin=24) + "</div>")
    return ST.shell(inner, foot="Word for word from the source", spread=True)


def context(c):
    para = c["paragraph"]
    shown = para[:520] + ("\u2026" if len(para) > 520 else "")
    inner = (f'<div>{ST.kicker("In context", _day(c["date"]))}{ST.headline(c["headline"], size=64, margin=22)}</div>'
             f'<div style="flex:1;display:flex;flex-direction:column;justify-content:center">'
             f'<div class="serif" style="padding:30px 0;border-top:1px solid {ST.RULE};border-bottom:1px solid {ST.RULE};font-size:{54 if len(shown) < 260 else 46}px;font-weight:500;line-height:1.34;color:{ST.TEXT}">{T.t(shown)}</div>'
             + ST.small("The paragraph above is the source's own text, unchanged.", 28, margin=22) + "</div>"
             + f'<div>{ST.credit(f"{c['publisher']}, {_day(c['date'])}: {S.short_url(c['url'], 60)}", margin=0)}</div>')
    return ST.shell(inner, foot="Read the full story at the source", spread=True)


def build(c):
    cap = [f'“{c["quote"]}”', f'{c["person"]}, {c["role"]}', "", c["headline"], "",
           f'Source: {c["publisher"]}, {_day(c["date"])}, {c["url"]}', "The quote is word for word from the source article.", "",
           "Written by AI from named sources."]
    return {"slides": [("quote", card(c)), ("context", context(c))], "caption": "\n".join(cap), "headline": f'{c["person"]}: {c["quote"][:70]}',
            "alts": [f'Quote card: “{c["quote"]}”, {c["person"]}, {c["role"]}.', f'The paragraph the quote comes from, in {c["publisher"]}.'],
            "sources": [{"publisher": c["publisher"], "url": c["url"], "date": c["date"]}], "topic": "Quote"}
