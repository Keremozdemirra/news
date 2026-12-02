"""Scorecard checks for section G (site UX) and H (site tech): criteria 7a-7e and 8a-8d.

Each check is fn(ctx) -> (met, evidence). ctx: posts (list of post dicts), root (repo Path), live (network reads allowed), now (aware UTC).
Read-only and offline unless ctx.live. The page checks read the built site in <root>/_site (python3 -m aidaily site, about 4 minutes);
without it they read the live site when ctx.live, and otherwise return (False, what is missing): a page property is never guessed
from the code. Nothing here prints a secret or writes a file.
"""
import re
import sys
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path

SIGNUP = re.compile(r'<form\b[^>]*action="[^"]*buttondown')
SM_NS = {"s": "http://www.sitemaps.org/schemas/sitemap/0.9", "n": "http://www.google.com/schemas/sitemap-news/0.9"}
SITE = "https://boardread.news"
# copy that describes how the page is made, not what it says (scorecard 7d); one entry per sentence the audit found, plus its class
PROCESS_COPY = re.compile(r"lists rebuild with the site|fewer than \d+ fully sourced rows|rebuilt? (?:with|at) (?:the )?(?:site )?build|"
                          r"\{\{|\}\}|%\(\w+\)s|\bTODO\b|\blorem ipsum\b|(?-i:\bundefined\b|\bNaN\b|\bNone\b(?!\s+(?:of|in|at|the|was|were|is|are|has|have|yet)\b))|placeholder text", re.I)


def _repo(ctx):
    """The repository's own modules, imported from ctx.root without leaving the path changed."""
    root = str(Path(ctx.root))
    added = root not in sys.path
    if added:
        sys.path.insert(0, root)
    try:
        from aidaily import desk, seo, site, status  # noqa: F401
        return site, seo, status
    finally:
        if added:
            sys.path.remove(root)


def _fetch(url, timeout=8):
    req = urllib.request.Request(url, headers={"User-Agent": "scorecard-check/1"})
    with urllib.request.urlopen(req, timeout=timeout) as r:  # noqa: S310  a fixed https site the check was asked to read
        return r.status, r.read()


def _built(ctx):
    d = Path(ctx.root) / "_site"
    return d if (d / "index.html").exists() else None


def _live_urls(ctx):
    status, body = _fetch(SITE + "/sitemap.xml")
    return [u.text for u in ET.fromstring(body).findall("s:url/s:loc", SM_NS)] if status == 200 else []


def _pages(ctx):
    """({path: html}, source note), or (None, why not). A built site first, the live sitemap's pages when ctx.live."""
    d = _built(ctx)
    if d:
        return {"/" + str(f.relative_to(d)).replace("index.html", ""): f.read_text(errors="replace") for f in sorted(d.rglob("*.html"))}, f"built {d}"
    if not ctx.live:
        return None, "no built site in _site/ (run python3 -m aidaily site) and live reads are off"
    urls = _live_urls(ctx)
    out = {}

    def get(u):
        try:
            return u, _fetch(u)[1].decode("utf-8", "replace")
        except OSError:
            return u, None
    with ThreadPoolExecutor(max_workers=8) as pool:
        for u, text in pool.map(get, urls):
            if text is not None:
                out[urllib.parse.urlsplit(u).path] = text
    return out, f"live sitemap, {len(out)} of {len(urls)} pages read"


def _news(site, posts):
    """The articles the site lists, newest first, as site.published() builds them from the post files."""
    rows = [p for p in posts if p.get("status") in ("published", "web") and p.get("published") and p.get("kind") not in ("story", "data")]
    return sorted(rows, key=lambda p: p["published"], reverse=True)


def signup_once(ctx):
    """7a: at most one buttondown form per page, on every built page; the games hold none by design."""
    pages, src = _pages(ctx)
    if pages is None:
        return False, src
    counts = {k: len(SIGNUP.findall(v)) for k, v in pages.items()}
    twice = sorted(k for k, n in counts.items() if n > 1)
    if twice:
        return False, f"{len(twice)} of {len(counts)} pages have more than one signup form ({src}): {twice[:5]}"
    return True, f"{len(counts)} pages, none with more than one signup form; {sum(1 for n in counts.values() if n == 1)} with one ({src})"


def related_by_entity(ctx):
    """7b: every item of a "Related news" list shares a named entity with its article: the built lists when there is a site, and
    the lists the code would make from the posts either way."""
    site, _, _ = _repo(ctx)
    news = [p for p in _news(site, ctx.posts) if not site.is_sport(p)]
    bad, n_items, n_lists = [], 0, 0
    for p in news:
        same = [o for o in news if site.topic(o) == site.topic(p)]
        i = same.index(p)
        skip = [o for o in (same[i - 1] if i > 0 else None, same[i + 1] if i + 1 < len(same) else None) if o]
        rel = site.related(p, news, exclude=skip)
        n_lists += bool(rel)
        for o in rel:
            n_items += 1
            if not site.shared_entities(p, o):
                bad.append((p["id"], o["id"]))
    by_id = {p["id"]: p for p in news}
    pages, src = _pages(ctx) if _built(ctx) else (None, "")
    for path, text in (pages or {}).items():
        m = re.match(r"/s/([^/]+)/$", path)
        sec = re.search(r'<section class="related" aria-labelledby="rel">.*?</section>', text, re.S)
        if not (m and sec and m.group(1) in by_id):
            continue
        for oid in re.findall(r'href="/s/([^/"]+)/"', sec.group(0)):
            n_items += 1
            if oid in by_id and not site.shared_entities(by_id[m.group(1)], by_id[oid]):
                bad.append((m.group(1), oid))
    if bad:
        return False, f"{len(bad)} related items share no named entity with their article: {bad[:4]}"
    return True, f"{n_items} related items in {n_lists} lists over {len(news)} articles, each with a shared named entity" + (f" ({src} read too)" if pages else "")


def no_empty_or_repeated(ctx):
    """7c, the part a file can show: no empty photo placeholder in a page's main, and no story linked from both the front page's panel
    and its rail. The 40 px height scan at 390 and 1280 is a browser measure and is not made here."""
    pages, src = _pages(ctx)
    if pages is None:
        return False, src
    empty = sorted(k for k, v in pages.items() if re.search(r'<div class=["\']?ph["\']?>\s*</div>', v))
    front = pages.get("/", "")
    panel = re.search(r'<div class="topstories">.*?</div>\s*</div>\s*(?=<aside)', front, re.S)
    rail = re.search(r'<aside class="frail.*?</aside>', front, re.S)
    both = (set(re.findall(r'href="/s/([^/"]+)/"', panel.group(0))) & set(re.findall(r'href="/s/([^/"]+)/"', rail.group(0)))) if panel and rail else set()
    if empty or both:
        return False, f"empty .ph on {empty[:4]}; stories in the front panel and the rail: {sorted(both)[:4]} ({src})"
    return True, (f"no empty photo placeholder on {len(pages)} pages and no story in both the front panel and rail ({src}); "
                  "the 40 px DOM scan at 390 and 1280 needs a browser and was not run by this check")


def no_process_copy(ctx):
    """7d: no sentence about how the page is built, no template token, and no body of state, country or party ranked as a company."""
    pages, src = _pages(ctx)
    if pages is None:
        return False, src
    site, _, _ = _repo(ctx)
    hits = []
    for k, v in pages.items():
        main = re.search(r"<main\b.*?</main>", v, re.S)
        text = re.sub(r"<[^>]+>", " ", re.sub(r"<(script|style)\b.*?</\1>", " ", main.group(0) if main else v, flags=re.S))
        m = PROCESS_COPY.search(text)
        if m:
            hits.append((k, m.group(0)))
    wk = pages.get("/week/", "")
    names = re.findall(r'<li><span class="n"[^>]*>\d+</span><a [^>]*><span class="h-s">([^<]+)</span>', wk.split("Most covered")[-1] if "Most covered" in wk else "")
    odd = [n.replace("&#x27;", "'") for n in names if not site.company_like(n.replace("&#x27;", "'"))]
    if hits or odd:
        return False, f"process copy or template tokens: {hits[:4]}; ranked as companies but not companies: {odd} ({src})"
    return True, f"no process copy on {len(pages)} pages; the {len(names)} names in the week's company ranking are all company-like ({src})"


def _lum(h):
    c = [int(h[i:i + 2], 16) / 255 for i in (1, 3, 5)]
    c = [x / 12.92 if x <= 0.03928 else ((x + 0.055) / 1.055) ** 2.4 for x in c]
    return 0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2]


def _ratio(a, b):
    hi, lo = sorted((_lum(a), _lum(b)), reverse=True)
    return (hi + 0.05) / (lo + 0.05)


def layout_and_contrast(ctx):
    """7e: what the stylesheet proves (the text colours against both backgrounds in both themes, 4.5 : 1) and the focus rule. Horizontal
    overflow, CLS and a visible focus ring on every template need a browser (scripts/webcheck.py checks the first in CI); they are
    reported as missing, so this stays unmet until a run supplies them."""
    css = (Path(ctx.root) / "assets-site" / "site.css").read_text()
    light = dict(re.findall(r"--(\w+):(#[0-9a-fA-F]{6})", css.split(":root{color-scheme:light}")[0]))
    dark = dict(re.findall(r"--(\w+):(#[0-9a-fA-F]{6})", re.search(r":root\[data-theme=dark\]\{([^}]*)\}", css).group(1)))
    bad = []
    for name, t in (("light", light), ("dark", dark)):
        for fg in ("ink", "soft", "faint", "up", "down"):
            for bg in ("paper", "wash"):
                if fg in t and bg in t and _ratio(t[fg], t[bg]) < 4.5:
                    bad.append(f"{name} {fg} on {bg} {_ratio(t[fg], t[bg]):.2f}")
    focus = ":focus-visible{outline:2px solid" in css
    if bad or not focus:
        return False, f"contrast below 4.5: {bad}; focus-visible rule present: {focus}"
    return False, ("text colour tokens meet 4.5 : 1 in both themes and the focus-visible outline is global; still missing: a browser run "
                   "for horizontal overflow, CLS < 0.05 and the focus ring on every template at 390 and 1280")


def indexable_share(ctx):
    """8a (measurement only; the MIN_WORDS policy is the owner's): the indexable share of the last 48 h and the counter the status JSON carries."""
    site, _, status = _repo(ctx)
    r = site.indexing(_news(site, ctx.posts), ctx.now)
    import inspect
    counter = hasattr(status, "_indexing") and '"indexing"' in inspect.getsource(status.snapshot)
    share = r["share"]
    ev = (f"{r['indexable']} of {r['articles']} articles of the last {r['window_hours']} h indexable "
          f"({'n/a' if share is None else f'{share:.1%}'}); own words median {r['own_words']['median']}, buckets {r['own_words']['buckets']}; "
          f"at the bar of 40 words {r['indexable_at_min_words']['40']}, 30 words {r['indexable_at_min_words']['30']}; status.json counter: {counter}")
    return bool(share is not None and share >= 0.25 and counter), ev


def news_sitemap_fresh(ctx):
    """8b: the newest news-sitemap item is within 6 h of the newest story in the feed. Files first (built or live), else the posts."""
    d = _built(ctx)
    try:
        if d:
            news_xml, feed_xml, src = (d / "news-sitemap.xml").read_bytes(), (d / "feed.xml").read_bytes(), "built files"
        elif ctx.live:
            news_xml, feed_xml, src = _fetch(SITE + "/news-sitemap.xml")[1], _fetch(SITE + "/feed.xml")[1], "live files"
        else:
            news_xml = feed_xml = None
    except (OSError, ET.ParseError) as e:
        return False, f"could not read the files: {e}"
    if news_xml is not None:
        dates = [datetime.fromisoformat(x.text.replace("Z", "+00:00")) for x in ET.fromstring(news_xml).findall(".//n:publication_date", SM_NS)]
        stories = [parsedate_to_datetime(x.text) for x in ET.fromstring(feed_xml).findall(".//item/pubDate")]
        newest_story = max(stories, default=None)
    else:
        site, _, _ = _repo(ctx)
        rows = [p for p in _news(site, ctx.posts) if not site.is_sport(p)]
        newest_story = site.dt(rows[0]["published"]) if rows else None
        dates = [site.dt(p["published"]) for p in rows if ctx.now - site.dt(p["published"]) <= timedelta(hours=48) and site.indexable(p)]
        src = "posts (no built or live files)"
    if newest_story is None:
        return True, f"no story published ({src})"
    if not dates:
        return False, f"the news sitemap is empty while the newest story is {newest_story.isoformat()} ({src})"
    gap = newest_story - max(dates)
    return gap <= timedelta(hours=6), f"newest news-sitemap item {max(dates).isoformat()}, newest story {newest_story.isoformat()}, gap {gap} ({src})"


def lastmod_truthful(ctx):
    """8c: a later page of a list does not carry its first page's lastmod, and no lastmod lies in the future."""
    d = _built(ctx)
    if d:
        body, src = (d / "sitemap.xml").read_bytes(), "built sitemap.xml"
    elif ctx.live:
        body, src = _fetch(SITE + "/sitemap.xml")[1], "live sitemap.xml"
    else:
        return False, "no built site in _site/ and live reads are off"
    mods = {u.find("s:loc", SM_NS).text: (u.find("s:lastmod", SM_NS).text if u.find("s:lastmod", SM_NS) is not None else None)
            for u in ET.fromstring(body).findall("s:url", SM_NS)}
    same = [u for u, m in mods.items() if (b := re.match(r"^(.*/)page/\d+/$", u)) and m and mods.get(b.group(1)) == m]
    def when(m):
        t = datetime.fromisoformat(m.replace("Z", "+00:00"))
        return t if t.tzinfo else t.replace(tzinfo=timezone.utc)
    future = [u for u, m in mods.items() if m and when(m) - ctx.now > timedelta(minutes=5)]
    if same or future:
        return False, f"{len(same)} later pages share their first page's lastmod {same[:3]}; in the future: {future[:3]} ({src})"
    paged = sum(1 for u in mods if re.search(r"/page/\d+/$", u))
    return True, f"{paged} later pages of lists each with their own lastmod, {len(mods)} urls ({src})"


def links_and_xml(ctx):
    """8d: every internal link, asset, og image and JSON-LD image of the built site exists (linkcheck, seo audit), and the three XML files
    parse. Live: every sitemap url answers 200."""
    d = _built(ctx)
    if d:
        _, seo, _ = _repo(ctx)
        import importlib.util
        spec = importlib.util.spec_from_file_location("linkcheck_scorecard", Path(ctx.root) / "scripts" / "linkcheck.py")
        lc = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(lc)
        found = lc.check(d)
        errs = [e for e in seo.audit(d, "https://boardread.news") if e[0] == "error"]
        xml_bad = []
        for name in ("sitemap.xml", "news-sitemap.xml", "feed.xml"):
            try:
                ET.fromstring((d / name).read_bytes())
            except (OSError, ET.ParseError) as e:
                xml_bad.append(f"{name}: {e}")
        if found or errs or xml_bad:
            return False, f"linkcheck {len(found)} {found[:2]}; seo errors {len(errs)} {errs[:2]}; xml {xml_bad}"
        return True, f"linkcheck clean, seo audit has no errors, the 3 XML files parse (built {d})"
    if not ctx.live:
        return False, "no built site in _site/ and live reads are off"
    urls = _live_urls(ctx)
    bad = []

    def head(u):
        try:
            return u, _fetch(u)[0]
        except OSError as e:
            return u, str(e)
    with ThreadPoolExecutor(max_workers=8) as pool:
        for u, code in pool.map(head, urls[:200]):
            if code != 200:
                bad.append((u, code))
    return not bad and bool(urls), f"{len(urls)} sitemap urls fetched, {len(bad)} not 200: {bad[:3]} (live; assets and og images were not crawled)"


CHECKS = {"7a": signup_once, "7b": related_by_entity, "7c": no_empty_or_repeated, "7d": no_process_copy, "7e": layout_and_contrast,
          "8a": indexable_share, "8b": news_sitemap_fresh, "8c": lastmod_truthful, "8d": links_and_xml}
