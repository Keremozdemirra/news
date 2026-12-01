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
    return 74 if n < 90 else 66 if n < 150 else 58 if n < 210 else 50


def _day(d):
    return f"{int(d[8:10])} {S.iso(d):%b %Y}"


def card(c):
    inner = (ST.kicker("Quote", _day(c["date"]))
             + f'<div style="margin-top:18px;font-size:190px;line-height:0.8;font-weight:800;color:{ST.ACCENT};height:110px">“</div>'
             + f'<div style="margin-top:14px;font-size:{_size(c["quote"])}px;font-weight:600;line-height:1.16;letter-spacing:-0.02em">{T.t(c["quote"])}</div>'
             + f'<div style="margin-top:52px;padding-top:30px;border-top:2px solid {ST.RULE}">'
               f'<div style="font-size:46px;font-weight:700;letter-spacing:-0.02em">{T.t(c["person"])}</div>'
               f'<div style="margin-top:6px;font-size:32px;color:{ST.MUTED};font-weight:500">{T.t(c["role"])}</div></div>'
             + ST.credit(f'Source: {c["publisher"]}, {_day(c["date"])}', margin=26))
    return ST.shell(inner, foot="Word for word from the source")


def context(c):
    para = c["paragraph"]
    inner = (ST.kicker("In context", _day(c["date"]))
             + ST.headline(c["headline"], size=56, margin=22)
             + f'<div style="margin-top:36px;padding:30px 0 30px 32px;border-left:4px solid {ST.ACCENT};font-size:34px;line-height:1.38;color:{ST.TEXT}">'
               f'{T.t(para[:520] + ("…" if len(para) > 520 else ""))}</div>'
             + ST.small("The paragraph above is the source's own text, unchanged.", 28, margin=22)
             + ST.credit(f'{c["publisher"]}, {_day(c["date"])}: {S.short_url(c["url"], 60)}', margin=22))
    return ST.shell(inner, foot="Read the full story at the source")


def build(c):
    cap = [f'“{c["quote"]}”', f'{c["person"]}, {c["role"]}', "", c["headline"], "",
           f'Source: {c["publisher"]}, {_day(c["date"])}, {c["url"]}', "The quote is word for word from the source article.", "",
           "Written by AI from named sources."]
    return {"slides": [("quote", card(c)), ("context", context(c))], "caption": "\n".join(cap), "headline": f'{c["person"]}: {c["quote"][:70]}',
            "alts": [f'Quote card: “{c["quote"]}”, {c["person"]}, {c["role"]}.', f'The paragraph the quote comes from, in {c["publisher"]}.'],
            "sources": [{"publisher": c["publisher"], "url": c["url"], "date": c["date"]}], "topic": "Quote"}
