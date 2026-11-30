"""Number provenance (desk.json growth.provenance): every figure in an article's headline, dek and body that the desk can
trace to a sentence of its sources becomes a button that shows that sentence, the outlet, the primary source where
enrichment found one, and how many sources hold the figure.

What is stored (post.json "provenance") is the figure's position and one quoted clause of at most 12 words around it, with
an ellipsis where it was cut, never a source's whole sentence or text (E022: feed text stays out of the public repo). A figure no source sentence holds is left plain: a
button that says "source unknown" is worse than none. The match reuses enrich.py's gate (number_problems,
unit_problems) and copy.scale_gaps, so a figure matches a source only where the desk's own checks would let it through.

Standard library only. site.py calls for_page(p) once per article and then prepare/html/notes; assets-site/provenance.js
and provenance.css do the rest. Without the script the buttons look like plain text and the notes list stays open at the
end of the article.
"""
import re
from urllib.parse import urlsplit

from . import copy, enrich

SWITCH = "provenance"
VERSION = 1
# Legal pass 2026-11-30: the quote is evidence for our figure (§ 51 UrhG, attributed and linked, § 63) and stays a very
# short extract (§ 87g(2) Nr. 4 UrhG): the clause that holds the figure, 12 words at most. Stored quotes over the cap are
# never shown, so a change of this number can only shorten what the page repeats.
QUOTE_WORDS = 12    # the most words of any one source sentence the page repeats
CLAUSE = re.compile(r"\s*(?:[,;:()]|\s[–—-]\s)\s*")  # where a sentence divides into clauses
MIN_SHARED = 2      # content stems the article's sentence and the source's sentence must share before a number counts as the same fact
ASSETS = ("provenance.css", "provenance.js")
OPEN, SEP, CLOSE = "", "", ""   # private-use marks around a figure while the text is escaped and linked

MONTHS = {m.lower() for m in enrich.MONTHS} | {m[:3].lower() for m in enrich.MONTHS}
# a number that is part of a name or a date, not a claim: "S&P 500", "Dow 30", "12 November", "Nov 12"
NAMED = {"s&p", "dow", "nasdaq", "fortune", "russell", "ftse", "stoxx", "nikkei", "dax", "cac", "formula", "windows", "ios", "iphone",
         "galaxy", "gpt", "claude", "gemini", "boeing", "airbus", "model", "chapter", "section", "article", "phase", "round", "week", "day"}
FIG = re.compile(
    r"(?<![\w.,/&-])(?P<cur>[$€£¥]\s?)?(?P<num>(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?)"
    r"(?P<unit>\s?(?:%|percent\b|per ?cent\b|percentage points?\b|trillion\b|billion\b|million\b|thousand\b)|(?:bn|tn|mn|m|k)\b)?(?![\w%])",
    re.I)


def on():
    return copy.switch(SWITCH)


def _words(s):
    return re.findall(r"[A-Za-z&]+", s)


def figures(text):
    """[(start, end, figure)] for each figure worth tracing in `text`: money, rates, counts and sizes. Years, dates, names that
    carry a number and a bare small count ("3 people") are not claims a source sentence can confirm, so they are skipped."""
    out = []
    for m in FIG.finditer(text or ""):
        num, unit, cur = m.group("num"), m.group("unit"), m.group("cur")
        if not (unit or cur):
            if re.fullmatch(r"(19|20)\d\d", num):
                continue
            if "," not in num and "." not in num and int(num) <= 10:
                continue
        before = _words(text[max(0, m.start() - 12):m.start()])
        after = _words(text[m.end():m.end() + 12])
        if not (unit or cur) and ((before and before[-1].lower() in NAMED) or (before and before[-1].lower() in MONTHS)
                                  or (after and after[0].lower() in MONTHS)):
            continue
        out.append((m.start(), m.end(), m.group(0).strip()))
    return out


def _stems(s):
    return copy._stems(s, short=True) - enrich.GENERIC


def holds(fig, sentence):
    """The source sentence states this figure with the same number, unit and scale."""
    return not enrich.number_problems(fig, sentence) and not enrich.unit_problems(fig, sentence) and not copy.scale_gaps(fig, sentence)


def same_fact(article_sentence, source_sentence):
    return len(_stems(article_sentence) & _stems(source_sentence)) >= MIN_SHARED


def quote(sentence, fig, limit=QUOTE_WORDS):
    """The clause of `sentence` that holds the figure, or the `limit` words of it around the figure, marked "…" where cut."""
    words = sentence.split()
    if len(words) <= limit:
        return " ".join(words)
    digits = re.sub(r"\D", "", fig)
    parts = [c for c in CLAUSE.split(sentence) if c.strip()]
    clause = next((c for c in parts if digits and digits in re.sub(r"\D", "", c)), "")
    if clause and len(clause.split()) <= limit:
        first, last = parts[0] == clause, parts[-1] == clause
        return ("" if first else "… ") + " ".join(clause.split()) + ("" if last else " …")
    digits = re.sub(r"\D", "", fig)
    at = next((i for i, w in enumerate(words) if digits and digits in re.sub(r"\D", "", w)), 0)
    start = max(0, min(at - limit // 2, len(words) - limit))
    cut = " ".join(words[start:start + limit])
    return ("… " if start else "") + cut + (" …" if start + limit < len(words) else "")


def _sentences(text):
    return [s.strip() for s in copy.sentences(text or "") if s.strip()]


def trace(fig, sentence, texts, context):
    """One record of where `fig` (stated in the article's `sentence`) comes from, or None when no source sentence holds it.
    texts: [{"outlet", "url", "text"}], the lead first. context: the post's primary-source facts."""
    hits = []
    for t in texts:
        for s in _sentences(t.get("text")):
            if holds(fig, s) and same_fact(sentence, s):
                hits.append((t, s))
                break
    primary = next(({"label": f["label"], "url": f["url"], "text": f["text"]} for f in context or []
                    if f.get("url") and f.get("label") and holds(fig, f.get("text", ""))
                    and _stems(sentence) & _stems(f["text"])), None)
    if not hits and not primary:
        return None
    outlets_hit = list(dict.fromkeys(t.get("outlet", "") for t, _ in hits if t.get("outlet")))
    if hits:
        t, s = hits[0]
        rec = {"quote": quote(s, fig), "outlet": t.get("outlet", ""), "url": t.get("url", "")}
        rec["primary"] = {"label": primary["label"], "url": primary["url"]} if primary else None
    else:
        rec = {"quote": quote(primary["text"], fig), "outlet": primary["label"], "url": primary["url"], "primary": None}
    # the newsrooms that state it, and the primary source when it does too; a figure only the primary source holds is one source
    rec["n"] = len(outlets_hit) + (1 if primary else 0) if hits else 1
    return rec


def build(headline, dek, body, texts, context=None):
    """The provenance block of one article: {"v", "items"} or None when no figure traced. One item per traced figure position."""
    items = []
    fields = [("h", 0, headline or "")] + [("d", 0, dek or "")] + [("b", i, x) for i, x in enumerate((body or "").split("\n"))]
    for f, i, text in fields:
        if not text.strip():
            continue
        spans = [(a, b, fig) for a, b, fig in figures(text)]
        if not spans:
            continue
        sents = [(text.find(s), s) for s in _sentences(text)] or [(0, text)]
        for a, b, fig in spans:
            sentence = next((s for at, s in reversed(sents) if at <= a), text)
            rec = trace(fig, sentence, texts, context)
            if rec:
                items.append({"f": f, "i": i, "at": a, "s": text[a:b], **rec})
    return {"v": VERSION, "items": items} if items else None


def texts_of(story):
    """The source texts of a ranked story (rank.py's shape) as trace() reads them: the lead first, then the other newsrooms'
    reports. Only the sentence a figure sits in is kept afterwards."""
    out = [{"outlet": story.get("source", ""), "url": story.get("url", ""),
            "text": f"{story.get('title', '')}. {story.get('summary', '')}"}]
    out += [{"outlet": r.get("outlet", ""), "url": r.get("url", ""), "text": f"{r.get('title', '')}. {r.get('summary', '')}"}
            for r in story.get("reports") or []]
    return out


def for_story(story, headline, dek, body):
    """Called when a post is written; {} stored as nothing."""
    if not on():
        return None
    return build(headline, dek, body, texts_of(story), story.get("context") or [])


# ---------------------------------------------------------------- the page

def _http(url):
    return url if urlsplit(url or "").scheme in ("http", "https") and urlsplit(url).netloc else ""


class Page:
    """The valid provenance of one article. An item is kept only where the figure still stands at its place in the text the page
    prints, so an edited or corrected article never carries a note for words it no longer has."""

    def __init__(self, p, E, links):
        self.E, self.items, self.notes_, self.ids = E, {}, [], {}
        raw = (p.get("provenance") or {}).get("items") or []
        texts = {("h", 0): (p.get("headlines") or [""])[0], ("d", 0): p.get("dek") or ""}
        for i, x in enumerate((p.get("body") or "").split("\n")):
            texts[("b", i)] = x
        for it in raw:
            t = texts.get((it.get("f"), it.get("i")), "")
            s, at = it.get("s") or "", it.get("at")
            if not (isinstance(at, int) and s and t[at:at + len(s)] == s and it.get("quote")
                    and len(it["quote"].replace("…", " ").split()) <= QUOTE_WORDS):
                continue
            key = (it["s"], it["quote"], it.get("outlet", ""))
            if key not in self.ids:
                self.ids[key] = len(self.ids) + 1
                url = _http(it.get("url")) or links.get((it.get("outlet") or "").lower(), "")
                self.notes_.append({**it, "id": self.ids[key], "url": _http(url)})
            self.items.setdefault((it["f"], it["i"]), []).append((at, s, self.ids[key]))

    def __bool__(self):
        return bool(self.items)

    def html(self, f, i, raw, link=lambda h: h):
        """`raw` escaped (and linked by `link`) with each traced figure as a button."""
        marks = sorted(self.items.get((f, i), []))
        pos, parts = 0, []
        for at, s, n in marks:
            parts += [raw[pos:at], f"{OPEN}{n}{SEP}{s}{CLOSE}"]
            pos = at + len(s)
        parts.append(raw[pos:])
        out = link(self.E("".join(parts)))
        # a figure inside a link made for a name stays plain: a button inside a link is not valid
        pieces = re.split(r"(<a\b.*?</a>)", out, flags=re.S)
        for k, piece in enumerate(pieces):
            if piece.startswith("<a"):
                pieces[k] = re.sub(f"{OPEN}\\d+{SEP}(.*?){CLOSE}", r"\1", piece)
            else:
                pieces[k] = re.sub(
                    f"{OPEN}(\\d+){SEP}(.*?){CLOSE}",
                    lambda m: (f'<span class="pvw"><button type="button" class="pv" data-n="{m.group(1)}" aria-expanded="false">{m.group(2)}</button></span>'), piece)
        return "".join(pieces)

    def notes(self):
        """The footnote list: the whole feature without the script, and the text the popover shows with it."""
        E = self.E
        lis = []
        for n in self.notes_:
            src = (f'<a href="{E(n["url"])}" rel="nofollow noopener" target="_blank">{E(n["outlet"])}</a>' if n["url"] else E(n["outlet"]))
            pri = n.get("primary") or {}
            prim = (f' <span class="pv-pri">Primary source: <a href="{E(pri["url"])}" rel="noopener" target="_blank">{E(pri["label"])}</a></span>'
                    if _http(pri.get("url")) and pri.get("label") else "")
            conf = f' <span class="pv-conf">Confirmed by {int(n["n"])} sources</span>' if int(n.get("n") or 0) >= 2 else ""
            lis.append(f'<li id="pvn-{n["id"]}"><b class="pv-fig">{E(n["s"])}</b> <q class="pv-q">{E(n["quote"])}</q> '
                       f'<span class="pv-src">{src}</span>{prim}{conf}</li>')
        return ('<section class="pv-notes" id="pv-notes" aria-labelledby="pvh"><h2 id="pvh">Where the figures come from</h2>'
                f'<ul>{"".join(lis)}</ul></section>')

    def assets(self):
        return {"styles": ("views", "provenance"), "scripts": ("provenance",)}


def for_page(p, E, links=None):
    """The Page of article `p`, or None: switch off, nothing traced, or nothing left that still matches the text."""
    if not on() or not p.get("provenance"):
        return None
    page = Page(p, E, {k.lower(): v for k, v in (links or {}).items()})
    return page or None


# ---------------------------------------------------------------- backfill

def backfill(days=7, items=None, write=True, now=None):
    """Trace the figures of the published articles of the last `days` days. The desk stores no source text (E022), so the texts
    are the feeds' current items matched by the article's own URLs: an article whose newsroom items have left the feed
    is traced from its primary-source facts only. `items` (url -> {"title", "summary"}) is passed in by a test; otherwise
    every working feed is fetched once. Returns {"posts", "traced", "figures", "without_text"}."""
    from datetime import datetime, timedelta, timezone
    from . import desk, outlets
    if items is None:
        from . import __main__ as cli, feeds
        from concurrent.futures import ThreadPoolExecutor
        srcs = cli.load_sources(cli.DEFAULT_SOURCES)
        with ThreadPoolExecutor(max_workers=12) as ex:
            got = list(ex.map(feeds.fetch, srcs.values()))
        items = {i["url"]: i for rows, _ in got for i in rows}
    from . import tdm
    reserved = tdm.reserved_domains()
    items = {u: i for u, i in items.items() if not tdm.is_reserved(u, reserved)}  # TDM reservation: no quote from it
    cut = (now or datetime.now(timezone.utc)) - timedelta(days=days)
    stats = {"posts": 0, "traced": 0, "figures": 0, "without_text": 0}
    for post, path in desk.posts():
        if post.get("status") != "published" or not (post.get("headlines") and (post.get("dek") or post.get("body"))):
            continue
        try:
            when = datetime.fromisoformat(post["published"])
        except (KeyError, ValueError, TypeError):
            continue
        if when < cut:
            continue
        stats["posts"] += 1
        urls = list(dict.fromkeys((post.get("source_urls") or []) + (post.get("urls") or [])))
        texts = [{"outlet": outlets.outlet_of(u), "url": u, "text": f"{items[u]['title']}. {items[u].get('summary', '')}"} for u in urls if u in items]
        stats["without_text"] += not texts
        got = build(post["headlines"][0], post.get("dek", ""), post.get("body", ""), texts, post.get("context") or [])
        if got:
            stats["traced"] += 1
            stats["figures"] += len(got["items"])
        if write and (post.get("provenance") or None) != got:
            if got:
                post["provenance"] = got
            else:
                post.pop("provenance", None)
            desk._save(path, post)
    return stats
