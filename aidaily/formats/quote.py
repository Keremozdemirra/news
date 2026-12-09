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
from . import fullbleed as FB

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
            "headline": (post.get("headlines") or [""])[0], "post": post.get("id", ""),
            "subject": dict(FB.spec_of(post), headline=f"{person}: {quote}")}


def _day(d):
    return f"{int(d[8:10])} {S.iso(d):%b %Y}"


def card(c, pic):
    # a person's own photo names them in the cover's label (cards._named); with any other photo the label must
    return FB.cover(pic[0], pic[1], f"\u201c{c['quote']}\u201d", f"Quote \u00b7 {c['role']}" if pic[1].get("kind") == "person" else f"Quote \u00b7 {c['person']}, {c['role']}")


def context(c, pic):
    para = c["paragraph"]
    shown = para[:520] + ("\u2026" if len(para) > 520 else "")
    size = 40 if len(shown) < 260 else 34 if len(shown) < 400 else 30
    body = (FB.note(f"{c['person']}, {c['role']}", 28, FB.DIM, 0, 700) + FB.head(c["headline"], FB.scale(c["headline"], ((60, 40), (90, 38), (999, 36))), top=8)
            + '<div style="flex:1;min-height:20px"></div>'
            + f'<div data-text style="padding:26px 0;border-top:1px solid {FB.HAIR};border-bottom:1px solid {FB.HAIR};font-size:{size}px;font-weight:500;line-height:1.3;color:{FB.WHITE};text-wrap:pretty">{T.t(shown)}</div>'
            + FB.note("The paragraph above is the source's own text, unchanged.", 26, FB.DIM, 20)
            + FB.credit(f"{c['publisher']}, {_day(c['date'])}: {S.short_url(c['url'], 60)}", top=14))
    return FB.stage(pic[0], pic[1], body, "In context", clear=380, spread=True)


def build(c):
    cap = [f'“{c["quote"]}”', f'{c["person"]}, {c["role"]}', "", c["headline"], "",
           f'Source: {c["publisher"]}, {_day(c["date"])}, {c["url"]}', "The quote is word for word from the source article.", "",
           "Written by AI from named sources."]
    pic = FB.pick(c["subject"], c["headline"], "Quote")
    inner = FB.photos(c["subject"], c["headline"], "Quote", pic, 2)[1]
    return {"slides": [("quote", card(c, pic)), ("context", context(c, inner))], "caption": "\n".join(cap), "headline": f'{c["person"]}: {c["quote"][:70]}',
            "alts": [f'Quote card: “{c["quote"]}”, {c["person"]}, {c["role"]}.', f'The paragraph the quote comes from, in {c["publisher"]}.'],
            "sources": [{"publisher": c["publisher"], "url": c["url"], "date": c["date"]}], "topic": "Quote"}
