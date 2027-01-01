"""BoardRead's news site, built from the committed posts after every run.

Static files only. Scripts are two small vanilla files (copy link, search); no third-party requests: photos are
copied in from the media branch and fonts are self-hosted, so a reader's browser talks to one origin.
Every post that reached a channel appears: published on Instagram, or web tier (status "web").

Where it is served comes from desk.json "site_url". A bare origin (https://boardread.news) puts everything at /;
an origin with a path (https://keremozdemir.de/news) puts everything under that path. One value, no other switch.

  /                      front page: lead, latest, most important, one block per topic, this week, follow
  /latest/               every article, newest first, paged        /latest/page/<n>/
  /t/<topic>/            one topic, paged
  /s/<id>/               one article: photo, report, sources, share, related, previous and next
  /week/                 the last seven days, ranked            /week/<YYYY-Www>/  one finished ISO week
  /archive/              one page per day                       /archive/<YYYY-MM-DD>/
  /search/               client-side search over /search.json
  /play/                 the games hub; /play/<slug>/ one game, copied from games/<slug>/ (see aidaily/play.py)
  /about/ /standards/ /contact/ /impressum/ /privacy/ /404.html
  /feed.xml /weekly.xml /sitemap.xml /news-sitemap.xml /robots.txt
  /og/<id>.jpg           the 1200x630 link-preview image of an article, cut from its photo at build time
  /og/page-<key>-<hash>.jpg  the link-preview image of a page that is not an article (aidaily/pagecards.py), and
                         /og/page-cards.json, the list of them the next build may copy instead of drawing
"""
import hashlib
import html
import json
import os
import re
import secrets
import shutil
import subprocess
import urllib.parse
from datetime import datetime, timedelta, timezone
from email.utils import format_datetime
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from . import bigstory, desk, diff, explainers, focus, history, markets, outlets, piccache, provenance, seo, trust

E = lambda s: html.escape(s or "", quote=True)  # noqa: E731
# DESK_SITE_URL builds the same pages for another address (a local preview, a staging host) without touching desk.json
SITE = (os.environ.get("DESK_SITE_URL") or desk.CONFIG["site_url"]).rstrip("/")
BASE = "/" + SITE.split("/", 3)[3] if SITE.count("/") >= 3 else ""
# GitHub Pages sends no custom headers, so the policy travels in a meta tag on every page, the games included
# (play.secure). Nothing is loaded from another host, so no third-party asset needs an SRI hash. form-action names Buttondown
# because the email signup form posts there; that is the only request that leaves the site, and only when a reader submits it.
CSP = ("default-src 'none'; img-src 'self' data:; font-src 'self'; style-src 'self' 'unsafe-inline'; script-src 'self'; "
       "connect-src 'self'; manifest-src 'self'; form-action 'self' https://buttondown.com; base-uri 'none'")
SECURITY_META = (f'<meta http-equiv="Content-Security-Policy" content="{CSP}">\n'
                 '<meta name="referrer" content="strict-origin-when-cross-origin">')
ORIGIN = "/".join(SITE.split("/")[:3])

# Google AdSense, behind growth.adsense (off until Google approves the site). Only the front page and articles carry it; the games,
# status, legal and privacy pages keep SECURITY_META. Consent in the EEA and UK is Google's own certified CMP (Privacy & messaging,
# European regulations message), which the same tag serves, so the site builds no banner of its own.
# Google supports only a nonce-based strict CSP for the ad code, not a host list, because "the domains that the AdSense ad code uses
# change over time" (support.google.com/adsense/answer/16283098, read 2026-12-01), so an ad page swaps the policy for Google's
# documented one. GitHub Pages cannot vary a response, so the nonce is fresh per page and per build: content that reaches the build
# from a feed cannot know it.
ADSENSE_CLIENT = "ca-" + (desk.CONFIG.get("adsense_pub") or "")
ADSENSE_JS = f"https://pagead2.googlesyndication.com/pagead/js/adsbygoogle.js?client={ADSENSE_CLIENT}"
AD_CSP = "object-src 'none'; script-src 'nonce-{n}' 'unsafe-inline' 'unsafe-eval' 'strict-dynamic' https: http:; base-uri 'none'"
SCRIPT_TAG = re.compile(r"<script(?=[\s>])")


def ads_on():
    return desk.growth("adsense") and bool(desk.CONFIG.get("adsense_pub"))


def ad_slot(where):
    """One manual ad unit ("article": after the article body, "front": after the front page's first section), or "" while ads are
    off or desk.json adsense_slots has no id for it yet. The stylesheet fixes the unit's height, Google's "fixed height" form of a
    responsive unit (support.google.com/adsense/answer/9183363, read 2026-12-01, which drops data-ad-format), so nothing moves."""
    slot = str((desk.CONFIG.get("adsense_slots") or {}).get(where) or "")
    if not ads_on() or not slot:
        return ""
    return (f'<aside class="ad ad-{where}" aria-label="Advertisement"><p class="ad-lab">Advertisement</p>'
            f'<ins class="adsbygoogle" data-ad-client="{E(ADSENSE_CLIENT)}" data-ad-slot="{E(slot)}"></ins></aside>')


def with_ads(html_):
    """An ad page: Google's policy in place of the strict one, the ad tag in the head, and the nonce on every script tag."""
    n = secrets.token_urlsafe(18)
    html_ = html_.replace(SECURITY_META, SECURITY_META.replace(CSP, AD_CSP.format(n=n)), 1)
    tag = f'<script async src="{E(ADSENSE_JS)}" crossorigin="anonymous"></script>'
    tag += f'<script src="{BASE}/assets/ads.js?v={ASSET_V}" defer></script>' if 'class="adsbygoogle"' in html_ else ""
    html_ = html_.replace("</head>", tag + "</head>", 1)
    return SCRIPT_TAG.sub(f'<script nonce="{n}"', html_)

SIGNUP_URL = "https://buttondown.com/api/emails/embed-subscribe/boardread"
BUTTONDOWN_PRIVACY = "https://buttondown.com/legal/privacy"


def signup_source(where):
    """Two hidden fields that tell Buttondown which page surface a signup came from: utm_source "site" and utm_medium the
    surface (foot, about, site-article, ...). Buttondown reads utm_* values in the form body
    (buttondown.com/changelog/2025-09-27, read 2026-12-02). A fixed label per surface, the same for every reader."""
    w = re.sub(r"[^a-z0-9-]", "", str(where).lower()) or "page"
    return f'<input type="hidden" name="utm_source" value="site"><input type="hidden" name="utm_medium" value="{w}">'


def signup_form(where):
    """The daily-email signup. A plain form post to Buttondown (no script, no key); `where` keeps the field ids unique per page."""
    return (f'<form class="signup" action="{SIGNUP_URL}" method="post">'
            f'<label for="em-{where}">Daily email</label>'
            f'<div class="signup-row"><input type="email" id="em-{where}" name="email" autocomplete="email" required>'
            f'<input type="hidden" name="embed" value="1">{signup_source(where)}<button type="submit">Subscribe</button></div>'
            f'<p class="signup-note">Weekdays at 17:30 UTC. <a href="{BASE}/privacy/#email-signup">Privacy</a></p></form>')

NAME = "BoardRead"
TAGLINE = "BoardRead: business and world news"
ASSETS = Path(__file__).resolve().parent.parent / "assets-site"
OG_W, OG_H = 1200, 630
OG_SIDE = 600  # the widest a face photo stands beside the headline
PER = 20  # articles on one listing page
# Order of the section bar and of the blocks on the front page.
TOPICS = {
    "Markets": "Equities, rates, currencies and commodities.",
    "Economy": "Growth, inflation, jobs and central banks.",
    "Business": "Companies, deals, earnings and strategy.",
    "Politics": "Policy, regulation and elections that touch business.",
    "World": "Trade, conflict and geopolitics.",
    "Tech": "Tech companies and their products.",
    "AI": "Models, chips, products and funding.",
    "Culture": "Media, entertainment and consumer trends.",
    "Sport": "Football, Formula 1, the NBA and NFL, tennis, golf, cricket, boxing and the Olympics.",
}
SPORT = "Sport"
EUROPE_PATH = "/europe/"
EUROPE_DESC = "One European company or institution a day: the ECB, the Commission, German and European business."
TOPIC_ORDER = list(TOPICS)  # the section bar and the footer
NEWS_ORDER = [t for t in TOPIC_ORDER if t != SPORT]  # the business sections: the front page blocks come from these, Sport follows them


def is_sport(p):
    return p.get("topic") == SPORT


def topic_path(t):
    """Where a section lives: Sport at /sport/, every other topic at /t/<topic>/."""
    return f"/{t.lower()}/" if t == SPORT else f"/t/{t.lower()}/"
# Same operator as keremozdemir.de, but both legal pages are this site's own: the Impressum (§ 5 DDG, § 18 Abs. 2 MStV for
# journalistic content) and the privacy page, which describes what BoardRead does, not what the personal site does (2026-11-27)
LEGAL = {"impressum": "/impressum/", "privacy": "/privacy/"}
OPERATOR = {"name": "Kerem Özdemir", "street": "Ricarda-Huch-Straße 1", "city": "80807 München", "country": "Germany",
            "email": "kozdemir3523@gmail.com"}
CONTACT_ISSUES = "https://github.com/Keremozdemirra/news/issues"
FOUNDER = {"@type": "Person", "@id": "https://keremozdemir.de#person", "name": OPERATOR["name"], "url": "https://keremozdemir.de/",
           "sameAs": ["https://keremozdemir.de/", "https://github.com/Keremozdemirra", "https://www.linkedin.com/in/keremozdemir23"]}


def published():
    """Posts live on the site: published on Instagram or published to the web tier. Nothing on a page may say
    which one it was, except the Instagram link a post carries only when it has a permalink."""
    rows = [p for p, _ in desk.posts() if p.get("status") in ("published", "web") and p.get("published") and p.get("kind") not in ("story", "data")]
    # a queued post sent to the other platforms while Instagram was blocked already links to its page
    rows += [dict(p, published=p["lead_published"]) for p, _ in desk.posts()
             if p.get("status") == "queued" and p.get("lead_published") and p.get("kind") != "story"]
    return sorted(rows, key=lambda p: p["published"], reverse=True)


CORRECTIONS = {}  # article id -> [{"id", "time", "wrong", "right", "withdrawn"}], oldest first; set by build() from corrections.json


def load_corrections():
    """corrections.json beside desk.json: a list of {"id", "time" (UTC), "wrong", "right", "withdrawn" (optional)}. A missing or broken
    file is no corrections, never a failed build; an entry without an id or a time is skipped."""
    try:
        rows = json.loads((desk.HERE / "corrections.json").read_text())
    except (OSError, ValueError):
        return {}
    out = {}
    for c in rows if isinstance(rows, list) else []:
        if isinstance(c, dict) and c.get("id") and c.get("time"):
            try:
                dt(c["time"])
            except ValueError:
                continue
            out.setdefault(c["id"], []).append(c)
    return {k: sorted(v, key=lambda c: dt(c["time"])) for k, v in out.items()}


def correction_text(c):
    if c.get("withdrawn"):
        return f'Withdrawn. {c.get("right", "")}'.strip()
    return f'Was: {c.get("wrong", "")} Now: {c.get("right", "")}'.strip()


def report_link(p):
    """A GitHub issue with the article's title and address already in it, so a reader sends a correction in two taps."""
    q = lambda s: urllib.parse.quote(s, safe="")  # noqa: E731
    return (f'{CONTACT_ISSUES}/new?title={q("Error: " + clip(p["headlines"][0], 80))}'
            f'&body={q(f"Article: {SITE}/s/{p["id"]}/" + chr(10) * 2 + "What is wrong:" + chr(10) + chr(10) + "What it should say, with a source:")}')


def correction_count(rows=None):
    """(fixes, withdrawals) so far: the numbers the footer, the standards page and /corrections/ show."""
    flat = [c for v in (CORRECTIONS if rows is None else rows).values() for c in v]
    gone = sum(1 for c in flat if c.get("withdrawn"))
    return len(flat) - gone, gone


def count_line(rows=None):
    fixed, gone = correction_count(rows)
    if not fixed and not gone:
        return "No corrections yet."
    parts = [f"{fixed} correction{'s' * (fixed != 1)}"] + ([f"{gone} withdrawal{'s' * (gone != 1)}"] if gone else [])
    return " and ".join(parts) + " so far."


def corrections_page(rows, titles=None):
    """/corrections/: every correction and withdrawal, newest first; "No corrections yet." says so when there are none."""
    flat = sorted((c for v in rows.values() for c in v), key=lambda c: dt(c["time"]), reverse=True)
    titles = titles or {}
    # an article that is on the site (titles) or withdrawn (its address keeps a tombstone) is linked; a held story that
    # never went live has no page, so its correction names it without a link (1 Dec: a dead link failed webcheck)
    linked = set(titles) | {i for i, v in rows.items() if any(c.get("withdrawn") for c in v)}
    names = {**{q["id"]: (q.get("headlines") or [""])[0] for q, _ in desk.posts()}, **titles}

    def name(c):
        text = E(names.get(c["id"]) or c["id"])
        return f'<a href="{BASE}/s/{E(c["id"])}/">{text}</a>' if c["id"] in linked else text
    items = "".join(f'<li><time datetime="{iso(c["time"])}">{when(c["time"])}</time> {name(c)} '
                    f'<span>{E(correction_text(c))}</span></li>' for c in flat)
    return pagehead("Corrections", "Every fix and withdrawal, newest first.") + (
        f'<div class="prose"><p>{count_line(rows)}</p>{trust.corrections_note(BASE)}<ol class="timeline corrlog">{items}</ol></div>' if items
        else '<div class="prose"><p>No corrections yet.</p></div>')


def tombstone(c):
    """What /s/<id>/ shows once an article is withdrawn: that it was, when, and why. The page is not indexed."""
    return (pagehead("This article was withdrawn") + f'<div class="prose"><p>Withdrawn {when(c["time"])}. {E(c.get("right", ""))}</p>'
            f'<p><a href="{BASE}/corrections/">Corrections</a> &middot; <a href="{BASE}/">Front page</a></p></div>')


LEAK = re.compile(r"\{\{|\}\}|\{[a-z_]+\}|%\([a-z_]+\)s|\[\[|\bTODO\b|lorem ipsum|\bundefined\b|<headline>", re.I)
QUARANTINE = []  # [{"id", "reasons"}] of the last build: articles held back from every page, sitemap and feed; the status page lists them


def dek_is_report(p):
    """True for a strong story whose writer gave a full dek and no report sentence: its page carries the dek alone. Two strong
    stories a day (2026-12-08-1251-1, 1625-1: a 9 and an 11 on the score) sat held "empty body" with a checked dek, and the health
    check kept calling it a held strong story. The page is no more than the sources say (the dek is checked like any other text, and
    headline_claims_of reads it), it is marked noindex by indexable() (own words), and the social gate still sends it nowhere:
    desk.social_blocks names "no report under the dek", which files it under the web tier. A weaker story with no report stays held."""
    return (desk.strong_post(p) and len((p.get("dek") or "").split()) >= desk.copy.SHORT_WORDS
            and bool(p.get("urls") or p.get("source_urls")))


def content_problems(p):
    """Why an article is not fit to go on the site, as short reasons; [] when it is. Empty text and a template that leaked into it
    (26 of 91 empty-body articles once passed the audit and went live) are the cases."""
    out = []
    if not (p.get("headlines") or [""])[0].strip():
        out.append("empty headline")
    if not (p.get("body") or "").strip() and not dek_is_report(p):
        out.append("empty body")
    if not (p.get("dek") or "").strip():
        out.append("empty dek")
    text = " ".join([(p.get("headlines") or [""])[0], p.get("dek") or "", p.get("body") or ""])
    if LEAK.search(text):
        out.append("template leak")
    return out


# What Google may index. Google's spam policy on scaled content abuse (developers.google.com/search/docs/essentials/spam-policies)
# targets many pages that add nothing over their sources, so an article built from a single newsroom and a hub with a handful of rows
# stay on the site for readers but are marked noindex and left out of both sitemaps. One constant each, so the bar can move.
# MIN_WORDS (excellence audit E005, 2026-11-30): 27 of the latest 40 articles were 30 words or fewer. Short articles keep being
# published and posted (Kerem wants more news, shorter); only those with about 80 words of their own reach search.
MIN_SOURCES = 2
MIN_HUB = 3
MIN_WORDS = 60  # TODO(2026-12-07): back to 80. A 7-day bridge (2026-11-30) while the writer learns the 80-120 word business report; at 80 no live article was indexed
WORD = re.compile(r"[A-Za-z0-9][\w'’.,%$-]*")


MIN_PAGE_WORDS = 60  # a sitemap page under this many words of its own (in <main>, menus and the closed how-made panel aside) is left out
PAGE_SKIP = re.compile(r"<(script|style|nav|header|footer|details)\b.*?</\1>", re.S | re.I)


def page_words(html_text):
    """Words a reader sees in a built page's <main>: navigation, scripts and the closed how-made panel are not counted."""
    m = re.search(r"<main\b.*?</main>", html_text, re.S | re.I)
    text = html.unescape(re.sub(r"<[^>]+>", " ", PAGE_SKIP.sub(" ", m.group(0) if m else html_text)))
    return len(WORD.findall(text))


def worth_listing(out, url):
    """True when the built page at a sitemap url has MIN_PAGE_WORDS words: an archive index, a quiz or a games page with
    a few dozen words stays on the site but is not offered to search engines."""
    f = Path(out) / urllib.parse.urlsplit(url).path[len(urllib.parse.urlsplit(SITE).path.rstrip("/")):].lstrip("/") / "index.html"
    return not f.exists() or page_words(f.read_text()) >= MIN_PAGE_WORDS


def own_words(p):
    """Words the desk wrote for the article: the dek, the report and the so-what line. Headline, source names and the
    page's fixed text do not count."""
    return len(WORD.findall(" ".join(p.get(k) or "" for k in ("dek", "body", "so_what"))))


def linked_sources(p):
    """Distinct sites the article links as its sources."""
    return len({outlets.host(u) for u in p.get("source_urls") or p.get("urls") or [] if outlets.host(u)})


# Search is sent business news only (E005, 2026-11-30). Sport, culture, politics and world articles are still published and
# posted, but reach search only with a business angle in the headline or dek: a company, a market, a money figure or a regulation.
OFF_BUSINESS = {"Sport", "Culture", "Politics", "World"}
BUSINESS_ANGLE = re.compile(
    # "won" is left out (the verb wins too often in sport) and "trade" and "deal" count only in their business senses
    r"[$€£¥]\s?\d|\d\s?(?:bn|m|billion|million|trillion)\b|\b(?:dollars?|euros?|pounds|yen|yuan|rupees?)\b"
    r"|\b(?:shares?|stocks?|markets?|bonds?|yields?|index|indices|investors?|IPO|earnings|revenue|profit|sales|prices?|inflation"
    r"|GDP|economy|economic|tariffs?|trade (?:war|talks|deal|deficit|surplus|barriers?)|exports?|imports?|budget|tax(?:es)?"
    r"|merger|takeover|acquisition|acquires|to buy|stake|funding|sponsor\w*|broadcast rights|transfer fee|valuation|banks?"
    r"|interest rates?|oil|gas|energy|regulat\w*|antitrust|competition authority|sanctions?|fined?|fines|licen[cs]e|subsid\w+"
    r"|ban on|CEO|chief executive|company|companies|firm|startup|Inc|Corp|plc|Ltd|chipmakers?|chips?|carmaker|airline|lender"
    r"|insurer|retailer|bankrupt\w*|layoffs?|jobs)\b", re.I)


MAJOR_ROOMS = 4  # this many newsrooms make a story news for any reader, whatever its section


def major(p):
    """True for a story at the desk's big-story mark (aidaily/bigstory.py) or reported by MAJOR_ROOMS newsrooms. It needs no business
    angle to reach search: BoardRead covers the large world events too, and on 28 Dec 2026 the US strike on Cuba, four newsrooms,
    was noindex. The other conditions of indexable() stand."""
    return len(outlets.newsrooms(p)) >= MAJOR_ROOMS or bigstory.is_big(p)


def business_angle(p):
    """True for a business section, or for another section's article with a listed company (a ticker) or whose headline or dek
    carries a money figure, a market, a company word or a regulation. The post's company field is no signal here: it names
    clubs, parties and coalitions too."""
    if topic(p) not in OFF_BUSINESS:
        return True
    return bool(p.get("ticker") or BUSINESS_ANGLE.search(" ".join([(p.get("headlines") or [""])[0], p.get("dek") or ""])))


def indexable(p):
    """True when the article is built from at least MIN_SOURCES distinct newsrooms and links as many sites, carries MIN_WORDS
    words of its own, has a business angle or is major(), and is not marked short (copy.short: a dek and one report sentence). The rest are
    for readers only: on the site and on social, noindex and out of both sitemaps."""
    return (len(outlets.newsrooms(p)) >= MIN_SOURCES and linked_sources(p) >= MIN_SOURCES and own_words(p) >= MIN_WORDS
            and not p.get("short") and (business_angle(p) or major(p)))


def index_blockers(p, min_words=None):
    """Why an article is not offered to search, in the words of indexable()'s own conditions; empty when it is indexable.
    min_words: try another own-words bar (the status page counts what each bar would let through)."""
    out = []
    if len(outlets.newsrooms(p)) < MIN_SOURCES:
        out.append("newsrooms")
    if linked_sources(p) < MIN_SOURCES:
        out.append("linked sources")
    if own_words(p) < (MIN_WORDS if min_words is None else min_words):
        out.append("own words")
    if p.get("short"):
        out.append("short")
    if not (business_angle(p) or major(p)):
        out.append("business angle")
    return out


def indexing(rows, now, hours=48):
    """What search can see of the last `hours` of articles, for status.json: how many of them indexable, what keeps the others out,
    and the spread of their own words with the share each bar would let through (the owner's call: MIN_WORDS is a policy, 2026-11-30,
    and the count of 10 indexable of 301 articles on 2026-12-02 was only visible by running the code)."""
    recent = [p for p in rows if p.get("published") and now - dt(p["published"]) <= timedelta(hours=hours)]
    words = sorted(own_words(p) for p in recent)
    blockers = {}
    for p in recent:
        for b in index_blockers(p):
            blockers[b] = blockers.get(b, 0) + 1
    n = len(recent)
    ok = sum(1 for p in recent if not index_blockers(p))
    edges = [(0, 19), (20, 39), (40, 59), (60, 79), (80, None)]
    return {"window_hours": hours, "articles": n, "indexable": ok, "share": round(ok / n, 3) if n else None,
            "all_articles": len(rows), "all_indexable": sum(1 for p in rows if not index_blockers(p)),
            "min_words": MIN_WORDS, "blocked_by": dict(sorted(blockers.items(), key=lambda kv: -kv[1])),
            "own_words": {"median": words[n // 2] if n else None, "max": words[-1] if n else None,
                          "buckets": {f"{a}-{b}" if b is not None else f"{a}+": sum(1 for w in words if w >= a and (b is None or w <= b)) for a, b in edges}},
            "indexable_at_min_words": {str(m): sum(1 for p in recent if not index_blockers(p, m)) for m in (30, 40, 50, 60, 80)}}


def modified(p):
    """The article's last change: its publication time, or the newest correction or update (dateModified, sitemap lastmod)."""
    return max([p["published"]] + [c["time"] for c in CORRECTIONS.get(p["id"], [])] + [u["at"] for u in p.get("updates") or []], key=dt)


class BuildBlocked(RuntimeError):
    """The site is not rebuilt: the last good one stays up."""


def headline_claims_of(p, head_):
    """What a reader of the article cannot find behind this headline: the social gate's own check (desk.post_headline_claims), so a
    story the desk would hold is not live on the site (the 2026-12-01 OpenAI story said $45 billion in 2026 above a report of $40
    billion in the same year; a report's figure for another year is a gap, not a contradiction: desk.figure_conflicts). The
    so-what line counts as page text."""
    return desk.post_headline_claims(p, head_, p.get("so_what") or "")


def supported_headline(p):
    """(the article to show, reasons it is held). A headline the page does not carry is replaced by the first other headline of the
    story that it does carry (the cover headline, then any variant); with none, the article is held back like any other failure.
    Articles from before the gate (desk.HEAD_FROM) are left as they were."""
    if (p.get("created") or "") < desk.HEAD_FROM:
        return p, []
    heads = p.get("headlines") or [""]
    if not headline_claims_of(p, heads[0]):
        return p, []
    for alt in [p.get("cover")] + heads[1:]:
        if alt and alt.strip() and alt != heads[0] and not headline_claims_of(p, alt):
            return dict(p, headlines=[alt] + [h for h in heads if h != alt], headline_shown=alt), []
    return p, [f"headline: {w}" for w in headline_claims_of(p, heads[0])]


def quarantine(rows):
    """(articles that may go on the site, the held ones). Only two global rules stop the build: nothing passes at all, or half of
    six or more fail (the writer is broken, and a thin site would read as a quiet day)."""
    ok, held = [], []
    for p in rows:
        why = content_problems(p)
        if not why:
            p, why = supported_headline(p)
        (held if why else ok).append(dict(id=p["id"], reasons=why) if why else p)
    if rows and not ok:
        raise BuildBlocked(f"every one of {len(rows)} articles failed the content checks: {held[:3]}")
    if len(rows) >= 6 and len(held) * 2 >= len(rows):
        raise BuildBlocked(f"{len(held)} of {len(rows)} articles failed the content checks: {held[:3]}")
    return ok, held


def dt(iso):
    d = datetime.fromisoformat(iso)
    return d.astimezone(timezone.utc) if d.tzinfo else d.replace(tzinfo=timezone.utc)


def when(iso):
    return dt(iso).strftime("%-d %b %Y, %H:%M UTC")


def clock(iso):
    return dt(iso).strftime("%-d %b, %H:%M")


def hhmm(iso):
    return dt(iso).strftime("%H:%M")


def day_of(iso):
    return dt(iso).strftime("%Y-%m-%d")


def today():
    return desk.now().strftime("%Y-%m-%d")


def updated_line(since=False):
    """"Updated 12:29 UTC" from the time of this build, not of the cache. data-built lets the script say when the build is late.
    since: the front page's one line also carries the reader's own "3 new since your last visit", which the script fills and shows."""
    built = desk.now()
    tail = '<span id="since" role="status" hidden></span>' if since else ""
    return f'<p class="upd" data-built="{built.strftime("%Y-%m-%dT%H:%M:%SZ")}">Updated {stamp(built.isoformat())}{tail}</p>'


def stamp(iso, utc=True, ref=None):
    """The one way a time is written in a list: "11:17 UTC" for an article of the day being built, "26 Nov, 11:17 UTC" for any other
    day, so yesterday and today never read alike. utc=False for the narrow places where the footer's "All times UTC" says it."""
    d = dt(iso)
    text = d.strftime("%H:%M") + (" UTC" if utc else "")
    return text if day_of(iso) == (ref or today()) else d.strftime("%-d %b, ") + text


def day_label(day):
    return datetime.strptime(day, "%Y-%m-%d").strftime("%-d %B %Y")


def week_of(iso):
    return dt(iso).strftime("%G-W%V")


def iso(s):
    return dt(s).strftime("%Y-%m-%dT%H:%M:%SZ")


def shared(p):
    i = p.get("insights") or {}
    # shares and saves say a reader found it worth keeping; before the weekly numbers arrive, the news value the front page uses decides
    return ((i.get("shares") or 0) + (i.get("saved") or 0), views.front_score(p))


def topic(p):
    t = p.get("topic")
    return t if t in TOPICS else "Business"


def href(p):
    return f"{BASE}/s/{p['id']}/"


def short(url):
    return url.split("/")[2].removeprefix("www.") if url.count("/") >= 2 else url


def stats():
    """Followers per platform from the latest weekly file, and what the desk itself keeps."""
    latest = sorted((desk.STATE / "insights").glob("*.json"))
    acct = desk._load(latest[-1], {}).get("account", {}) if latest else {}
    followers = {"Instagram": acct.get("followers_count")} if acct.get("followers_count") else {}
    followers.update(desk._load(desk.STATE / "followers.json", {}))
    return followers


ASSET_FILES = ("theme.js", "site.css", "views.css", "paper.css", "play.css", "reader.css", "trust.css", "site.js", "paper.js", "play.js", "reader.js",
               "ads.js", *provenance.ASSETS)
ASSET_V = hashlib.sha1(b"".join((ASSETS / f).read_bytes() for f in ASSET_FILES if (ASSETS / f).exists())).hexdigest()[:8]
# the serif file is cached for a long time: its URL changes with its bytes
FONT_V = hashlib.sha1((ASSETS / "fonts" / "Newsreader-var.woff2").read_bytes()).hexdigest()[:8]
FACES = (
    "@font-face{font-family:'Libre Franklin';font-weight:400;font-style:normal;font-display:swap;src:url('{b}/fonts/LibreFranklin-400.woff2') format('woff2')}"
    "@font-face{font-family:'Libre Franklin';font-weight:500;font-style:normal;font-display:swap;src:url('{b}/fonts/LibreFranklin-500.woff2') format('woff2')}"
    "@font-face{font-family:'Libre Franklin';font-weight:600;font-style:normal;font-display:swap;src:url('{b}/fonts/LibreFranklin-600.woff2') format('woff2')}"
    "@font-face{font-family:'Libre Franklin';font-weight:800;font-style:normal;font-display:swap;src:url('{b}/fonts/LibreFranklin-800.woff2') format('woff2')}"
    # Newsreader (headlines and article text): one variable file, weights 400 to 600 (the only ones the CSS asks for); Source Serif 4 and Georgia stand in
    "@font-face{font-family:'Newsreader';font-weight:400 600;font-style:normal;font-display:swap;src:url('{b}/fonts/Newsreader-var.woff2?v={v}') format('woff2')}"
    # stand-in sized to the web font, so the swap moves nothing
    "@font-face{font-family:'Franklin Fallback';src:local('Arial');size-adjust:103%;ascent-override:92%;descent-override:22%;line-gap-override:0%}"
).replace("{b}", BASE).replace("{v}", FONT_V)


def ld_json(data):
    # "<" escaped so no text inside a field can close the script element
    return '<script type="application/ld+json">' + json.dumps(data, ensure_ascii=False).replace("<", "\\u003c") + "</script>"


def clip(text, n):
    """At most n characters, cut at a word and marked, for fields a consumer truncates or rejects (JSON-LD headline: 110)."""
    text = " ".join((text or "").split())
    return text if len(text) <= n else text[:n - 1].rsplit(" ", 1)[0].rstrip(" ,;:-") + "…"


DEFAULT_OG = f"{BASE}/og-default.png"


# Marks drawn here in one monoline weight (1.25 stroke, round caps, 16-unit grid, currentColor), as keremozdemir.de does:
# a trademark redrawn from memory comes out subtly wrong, so the five platform logos below are the brands' own
# glyphs (BRANDS) and these are generic shapes. x, linkedin and copy are that site's drawings (src/components/icon.tsx), path data unchanged.
SQ = '<rect x="1.6" y="1.6" width="12.8" height="12.8" rx="2.4"/>'
MARKS = {
    "x": SQ + '<path d="M5.2 5.2 10.8 10.8M10.8 5.2 5.2 10.8"/>',
    "linkedin": SQ + '<path d="M5 6.6v4.2M5 4.5v.1"/><path d="M8.2 10.8V6.6M8.2 8.2c0-1 .8-1.6 1.6-1.6s1.4.6 1.4 1.7v2.5"/>',
    "copy": '<rect x="5.6" y="5.6" width="8.8" height="8.8" rx="1.3"/><path d="M10.9 3.2a1.4 1.4 0 0 0-1.3-1.1H3a1.4 1.4 0 0 0-1.4 1.4v6.6c0 .6.4 1.2 1.1 1.3"/>',
    "check": '<path d="m3 8.4 3.4 3.4L13 5.2"/>',
    "rss": '<circle cx="3.6" cy="12.4" r=".9"/><path d="M2.6 7.6a5.8 5.8 0 0 1 5.8 5.8M2.6 2.8a10.6 10.6 0 0 1 10.6 10.6"/>',
    "whatsapp": '<path d="M8 1.9a6.1 6.1 0 0 0-5.2 9.2l-.8 3 3.1-.8A6.1 6.1 0 1 0 8 1.9z"/><path d="m5.6 6 .9 3.8 1.5-2.5 1.5 2.5.9-3.8"/>',
}


# The six platform logos are the brands' own glyphs, not redrawings: path data from Simple Icons (CC0 1.0 for the
# files; the logos stay trademarks of their owners), fetched 2026-11-27 from github.com/simple-icons/simple-icons
# icons/<name>.svg on develop, 24x24, monochrome, drawn filled in currentColor. Used as supplied: no rotation, no
# distortion, no altered shapes (the Meta, Bluesky and Telegram guidelines forbid all three); they are only scaled evenly.
# Guidelines: about.meta.com/brand/resources/instagram, meta.com/brand/resources/instagram/threads,
# about.meta.com/brand/resources/facebook/logo, bsky.social/about/blog/press-faq, telegram.org/tour/screenshots,
# youtube.com/howyoutubeworks/resources/brand-resources (YouTube added 2026-11-27, same source).
BRANDS = {
    "instagram": "M7.0301.084c-1.2768.0602-2.1487.264-2.911.5634-.7888.3075-1.4575.72-2.1228 1.3877-.6652.6677-1.075 1.3368-1.3802 2.127-.2954.7638-.4956 1.6365-.552 2.914-.0564 1.2775-.0689 1.6882-.0626 4.947.0062 3.2586.0206 3.6671.0825 4.9473.061 1.2765.264 2.1482.5635 2.9107.308.7889.72 1.4573 1.388 2.1228.6679.6655 1.3365 1.0743 2.1285 1.38.7632.295 1.6361.4961 2.9134.552 1.2773.056 1.6884.069 4.9462.0627 3.2578-.0062 3.668-.0207 4.9478-.0814 1.28-.0607 2.147-.2652 2.9098-.5633.7889-.3086 1.4578-.72 2.1228-1.3881.665-.6682 1.0745-1.3378 1.3795-2.1284.2957-.7632.4966-1.636.552-2.9124.056-1.2809.0692-1.6898.063-4.948-.0063-3.2583-.021-3.6668-.0817-4.9465-.0607-1.2797-.264-2.1487-.5633-2.9117-.3084-.7889-.72-1.4568-1.3876-2.1228C21.2982 1.33 20.628.9208 19.8378.6165 19.074.321 18.2017.1197 16.9244.0645 15.6471.0093 15.236-.005 11.977.0014 8.718.0076 8.31.0215 7.0301.0839m.1402 21.6932c-1.17-.0509-1.8053-.2453-2.2287-.408-.5606-.216-.96-.4771-1.3819-.895-.422-.4178-.6811-.8186-.9-1.378-.1644-.4234-.3624-1.058-.4171-2.228-.0595-1.2645-.072-1.6442-.079-4.848-.007-3.2037.0053-3.583.0607-4.848.05-1.169.2456-1.805.408-2.2282.216-.5613.4762-.96.895-1.3816.4188-.4217.8184-.6814 1.3783-.9003.423-.1651 1.0575-.3614 2.227-.4171 1.2655-.06 1.6447-.072 4.848-.079 3.2033-.007 3.5835.005 4.8495.0608 1.169.0508 1.8053.2445 2.228.408.5608.216.96.4754 1.3816.895.4217.4194.6816.8176.9005 1.3787.1653.4217.3617 1.056.4169 2.2263.0602 1.2655.0739 1.645.0796 4.848.0058 3.203-.0055 3.5834-.061 4.848-.051 1.17-.245 1.8055-.408 2.2294-.216.5604-.4763.96-.8954 1.3814-.419.4215-.8181.6811-1.3783.9-.4224.1649-1.0577.3617-2.2262.4174-1.2656.0595-1.6448.072-4.8493.079-3.2045.007-3.5825-.006-4.848-.0608M16.953 5.5864A1.44 1.44 0 1 0 18.39 4.144a1.44 1.44 0 0 0-1.437 1.4424M5.8385 12.012c.0067 3.4032 2.7706 6.1557 6.173 6.1493 3.4026-.0065 6.157-2.7701 6.1506-6.1733-.0065-3.4032-2.771-6.1565-6.174-6.1498-3.403.0067-6.156 2.771-6.1496 6.1738M8 12.0077a4 4 0 1 1 4.008 3.9921A3.9996 3.9996 0 0 1 8 12.0077",
    "threads": "M18.263 11.097c-.03-3.486-1.92-5.586-5.111-5.586-2.13 0-3.922.963-4.863 2.499l2.062 1.438c.535-.843 1.272-1.543 2.628-1.543 1.528 0 2.318.85 2.544 2.431a15 15 0 0 0-2.236-.173c-4.125 0-6.068 1.867-6.068 4.336s1.943 3.99 4.804 3.99c3.139 0 5.013-2.115 5.781-4.735.798.361 1.348 1.204 1.348 2.47 0 3.387-3.907 5.232-7.22 5.232-4.885 0-8.077-3.207-8.077-8.424 0-6.392 4.223-10.487 9.9-10.487 3.808 0 5.69 1.671 6.97 3.914l2.108-1.475C21.44 2.078 18.331 0 13.663 0 6.227 0 1.168 5.277 1.168 12.934c0 7 4.953 11.066 10.856 11.066 4.878 0 9.809-2.846 9.809-7.716 0-2.545-1.46-4.231-3.569-5.187m-6.33 4.855c-1.077 0-2.026-.512-2.026-1.453 0-1.483 1.822-1.934 3.606-1.934.678 0 1.34.045 1.927.173-.422 1.927-1.671 3.215-3.508 3.214Z",
    "bluesky": "M5.202 2.857C7.954 4.922 10.913 9.11 12 11.358c1.087-2.247 4.046-6.436 6.798-8.501C20.783 1.366 24 .213 24 3.883c0 .732-.42 6.156-.667 7.037-.856 3.061-3.978 3.842-6.755 3.37 4.854.826 6.089 3.562 3.422 6.299-5.065 5.196-7.28-1.304-7.847-2.97-.104-.305-.152-.448-.153-.327 0-.121-.05.022-.153.327-.568 1.666-2.782 8.166-7.847 2.97-2.667-2.737-1.432-5.473 3.422-6.3-2.777.473-5.899-.308-6.755-3.369C.42 10.04 0 4.615 0 3.883c0-3.67 3.217-2.517 5.202-1.026",
    "telegram": "M11.944 0A12 12 0 0 0 0 12a12 12 0 0 0 12 12 12 12 0 0 0 12-12A12 12 0 0 0 12 0a12 12 0 0 0-.056 0zm4.962 7.224c.1-.002.321.023.465.14a.506.506 0 0 1 .171.325c.016.093.036.306.02.472-.18 1.898-.962 6.502-1.36 8.627-.168.9-.499 1.201-.82 1.23-.696.065-1.225-.46-1.9-.902-1.056-.693-1.653-1.124-2.678-1.8-1.185-.78-.417-1.21.258-1.91.177-.184 3.247-2.977 3.307-3.23.007-.032.014-.15-.056-.212s-.174-.041-.249-.024c-.106.024-1.793 1.14-5.061 3.345-.48.33-.913.49-1.302.48-.428-.008-1.252-.241-1.865-.44-.752-.245-1.349-.374-1.297-.789.027-.216.325-.437.893-.663 3.498-1.524 5.83-2.529 6.998-3.014 3.332-1.386 4.025-1.627 4.476-1.635z",
    "facebook": "M9.101 23.691v-7.98H6.627v-3.667h2.474v-1.58c0-4.085 1.848-5.978 5.858-5.978.401 0 .955.042 1.468.103a8.68 8.68 0 0 1 1.141.195v3.325a8.623 8.623 0 0 0-.653-.036 26.805 26.805 0 0 0-.733-.009c-.707 0-1.259.096-1.675.309a1.686 1.686 0 0 0-.679.622c-.258.42-.374.995-.374 1.752v1.297h3.919l-.386 2.103-.287 1.564h-3.246v8.245C19.396 23.238 24 18.179 24 12.044c0-6.627-5.373-12-12-12s-12 5.373-12 12c0 5.628 3.874 10.35 9.101 11.647Z",
    "youtube": "M23.498 6.186a3.016 3.016 0 0 0-2.122-2.136C19.505 3.545 12 3.545 12 3.545s-7.505 0-9.377.505A3.017 3.017 0 0 0 .502 6.186C0 8.07 0 12 0 12s0 3.93.502 5.814a3.016 3.016 0 0 0 2.122 2.136c1.871.505 9.376.505 9.376.505s7.505 0 9.377-.505a3.015 3.015 0 0 0 2.122-2.136C24 15.93 24 12 24 12s0-3.93-.502-5.814zM9.545 15.568V8.432L15.818 12l-6.273 3.568z",
}


def mark(name):
    """The inline mark for a channel or action, decorative: the link around it carries the accessible name."""
    if name.lower() in BRANDS:
        return (f'<svg class="mk mk-brand" width="16" height="16" viewBox="0 0 24 24" fill="currentColor" role="img" '
                f'aria-label="{E(name)}" focusable="false"><path d="{BRANDS[name.lower()]}"/></svg>')
    return (f'<svg class="mk" width="16" height="16" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.25" '
            f'stroke-linecap="round" stroke-linejoin="round" aria-hidden="true" focusable="false">{MARKS[name.lower()]}</svg>') if name.lower() in MARKS else ""


def chan(name, url, extra=""):
    """A link to one of our channels: the mark, the name (hidden from sight on phones, still read aloud) and what follows."""
    return (f'<a class="chan" href="{E(url)}" rel="me noopener" aria-label="{E(name)}">{mark(name)}<span class="t">{E(name)}</span>{extra}</a>')


def accounts():
    return [a for a in desk.CONFIG.get("accounts", []) if a.get("url")]


# What the masthead counts, set by build() before any page is written: articles in the last 24 hours and the newsrooms behind them.
MARKETS = None  # official rates for the pages that show them, loaded once per build


def crypto_credit():
    return (f' Crypto prices: <a href="{markets.CMC_HOME}" rel="noopener">{markets.CMC_CREDIT}</a>.'
            if (MARKETS or {}).get("crypto", {}).get("coins") else "")
# The main navigation. Key is what a page passes as active; Play is the daily games hub.
# The menu panel: everything that is not a section. Key is what a page passes as active.
NAV = [("/latest/", "Latest", "latest"), ("/brief/", "Brief", "brief"), ("/board/", "Board", "board"), ("/feed/", "Feed", "feed"),
       ("/paper/", "Yesterday\u2019s paper", "paper"), ("/numbers/", "Numbers", "numbers"), ("/play/", "Play", "play"), ("/quiz/", "Quiz", "quiz"),
       ("/week/", "Week", "week"), ("/follow/", "Follow", "follow"), ("/about/", "About", "about"), ("/how-it-works/", "How it works", "how")]


THEME_BTN = ('<button type="button" class="themebtn" aria-label="Switch to the dark theme" aria-pressed="false">'
             '<svg class="sun" width="18" height="18" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.25" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true" focusable="false">'
             '<circle cx="8" cy="8" r="2.6"/><path d="M8 1.6v1.6M8 12.8v1.6M1.6 8h1.6M12.8 8h1.6M3.5 3.5l1.1 1.1M11.4 11.4l1.1 1.1M3.5 12.5l1.1-1.1M11.4 4.6l1.1-1.1"/></svg>'
             '<svg class="moon" width="18" height="18" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.25" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true" focusable="false">'
             '<path d="M13.2 9.6A5.6 5.6 0 0 1 6.4 2.8a5.6 5.6 0 1 0 6.8 6.8z"/></svg></button>')


# Pages that have shipped. A view is built, linked from the menu and the footer only while its key is here.
SHIPPED = {"numbers", "board", "feed", "paper", "play"}


def nav_items():
    # the quiz is in the menu beside the games (E115); before Play ships its page stays at its address, unlinked
    return [(h, n, k) for h, n, k in NAV if k not in ("board", "feed", "paper", "numbers", "play", "quiz") or k in SHIPPED or (k == "quiz" and "play" in SHIPPED)]


def menu_html(active):
    """The menu button and its panel: a details element, so it opens without a script and with the keyboard."""
    items = "".join(f'<li><a href="{BASE}{h}"{" aria-current=\"page\"" if active == k else ""}>{n}</a></li>' for h, n, k in nav_items())
    return (f'<details class="menu"><summary aria-label="Menu"><svg width="20" height="20" viewBox="0 0 20 20" fill="none" stroke="currentColor" stroke-width="1.5" '
            f'aria-hidden="true" focusable="false"><path d="M3 6h14M3 10h14M3 14h14"/></svg><span class="mlab">Menu</span></summary><nav class="mpanel" aria-label="Menu"><ul>{items}</ul></nav></details>')


def section_nav(active):
    links = "".join(f'<a href="{BASE}{topic_path(t)}"{" aria-current=\"page\"" if active == t.lower() else ""}>{t}</a>' for t in TOPIC_ORDER)
    return f'<nav class="sections" aria-label="Sections">{links}</nav>'


# the markets ticker moves above the headline while people read, so only the pages about markets and the news list carry it
TICKER_PAGES = ("/t/markets/", "/numbers/", "/latest/")
SEARCH_LINK = (f'<a class="iconbtn" href="{{b}}/search/" aria-label="Search"><svg width="20" height="20" viewBox="0 0 20 20" fill="none" stroke="currentColor" stroke-width="1.5" '
               f'stroke-linecap="round" aria-hidden="true" focusable="false"><circle cx="9" cy="9" r="5.5"/><path d="m13.2 13.2 4 4"/></svg></a>')


def page(title, body, desc="", path="/", image=None, og_type="website", ld=None, og_title=None, active="", front=False,
         noindex=False, rel=None, main_class="", feed=None, styles=("views",), scripts=(), body_class="", canonical=None, reader=False, ads=False):
    """Every page. path is relative to the site root and becomes the canonical and og:url; image is the
    site-relative link-preview image (the shared default when an article has no photo). rel: {"prev": path, "next": path}.
    styles and scripts name extra files of assets/ (views, paper, play / paper, play) loaded only by the pages that use them.
    ads: a page that may carry Google ads (the front page and articles); it does only while growth.adsense is on."""
    url = SITE + (canonical or path)  # canonical: a page that repeats another one (/paper/) points at the original
    if image is None:  # a page that brings no image of its own gets its share card (pagecards.py) while a build runs
        from . import pagecards
        image = pagecards.plan(canonical or path, title, desc)
    img = ORIGIN + (image or DEFAULT_OG)
    tall = 675 if (image or "").startswith(f"{BASE}/og/card-") else OG_H  # the number of the day is 16:9 (datacard.H)
    og_dims = f'<meta property="og:image:width" content="{OG_W}"><meta property="og:image:height" content="{tall}">\n' \
        if image in (None, DEFAULT_OG) or image.startswith(f"{BASE}/og/") else ""
    links = "".join(f'<link rel="{k}" href="{E(SITE + v)}">' for k, v in (rel or {}).items())
    # a topic or company page offers its own feed beside the site-wide one: feed = (title, path)
    own_feed = f'<link rel="alternate" type="application/rss+xml" title="{E(feed[0])}" href="{E(SITE + feed[1])}">\n' if feed else ""
    now = datetime.now(timezone.utc)
    if front:
        active = "front"
    word = (f'<h1 class="word"><a href="{BASE}/" aria-label="boardread. front page">boardread.</a></h1>' if front
            else f'<a class="word" href="{BASE}/" aria-label="boardread. front page">boardread.</a>')
    nl = desk.CONFIG.get("newsletter_url")
    foot_sections = "".join(f'<li><a href="{BASE}{topic_path(t)}">{t}</a></li>' for t in TOPIC_ORDER)
    if desk.growth("europe_lane"):
        foot_sections += f'<li><a href="{BASE}{EUROPE_PATH}">Europe</a></li>'
    # the footer's Telegram link carries this page's named invite (the join line under the article used to, beside a second
    # copy of every channel: Kerem, 2 Dec 2026, "neden 2 kere var"), so the Invite Links screen still counts joins by place
    place = "site-front" if front else "site-article" if og_type == "article" else {"/about/": "site-about", "/follow/": "site-follow"}.get(path, "")
    follow_links = "".join(f'<li>{chan(a["name"], tg_invite(place) if a["name"] == "Telegram" else a["url"])}</li>' for a in accounts()) + f'<li><a class="chan" href="{BASE}/feed.xml" aria-label="RSS">{mark("rss")}<span class="t">RSS</span></a></li>'
    reader = reader or front  # a page that lists stories opens them in the reader layer
    if reader:
        styles, scripts = (*styles, "reader"), (*scripts, "reader")
    css = f'<link rel="stylesheet" href="{BASE}/assets/{css_bundle(("site", *styles))}?v={ASSET_V}">'
    js = "".join(f'<script src="{BASE}/assets/{n}.js?v={ASSET_V}" defer></script>' for n in scripts)
    out = f"""<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
{SECURITY_META}
<meta name="color-scheme" content="light dark">
<meta name="theme-color" content="#ffffff" media="(prefers-color-scheme: light)"><meta name="theme-color" content="#121212" media="(prefers-color-scheme: dark)">
{lcp_preload(body)}<link rel="preload" href="{BASE}/fonts/LibreFranklin-400.woff2" as="font" type="font/woff2" crossorigin>
<link rel="preload" href="{BASE}/fonts/LibreFranklin-800.woff2" as="font" type="font/woff2" crossorigin>
<link rel="preload" href="{BASE}/fonts/Newsreader-var.woff2?v={FONT_V}" as="font" type="font/woff2" crossorigin>
<style>{FACES}</style>{css}
<script src="{BASE}/assets/theme.js?v={ASSET_V}"></script>
<title>{E(title)}</title><meta name="description" content="{E(desc)}">
{'<meta name="robots" content="noindex">' if noindex else '<meta name="robots" content="max-image-preview:large">'}
<link rel="canonical" href="{E(url)}">{links}
<link rel="icon" href="{BASE}/icon.svg" type="image/svg+xml"><link rel="icon" href="{BASE}/favicon.ico" sizes="32x32"><link rel="apple-touch-icon" href="{BASE}/apple-touch-icon.png"><link rel="manifest" href="{BASE}/manifest.webmanifest">
{own_feed}<link rel="alternate" type="application/rss+xml" title="BoardRead" href="{BASE}/feed.xml">
<link rel="sitemap" type="application/xml" href="{BASE}/sitemap.xml">
<meta property="og:site_name" content="{NAME}"><meta property="og:type" content="{og_type}">
<meta property="og:title" content="{E(og_title or title)}"><meta property="og:description" content="{E(desc)}">
<meta property="og:url" content="{E(url)}"><meta property="og:image" content="{E(img)}">
{og_dims}<meta property="og:locale" content="en_US">
<meta name="twitter:card" content="summary_large_image"><meta name="twitter:title" content="{E(og_title or title)}">
<meta name="twitter:description" content="{E(desc)}"><meta name="twitter:image" content="{E(img)}">
{"".join(ld_json(x) for x in (ld if isinstance(ld, list) else [ld])) if ld else ""}
<script src="{BASE}/assets/site.js?v={ASSET_V}" defer></script>{js}</head>
<body class="{'front-page' if front else 'compact'} {body_class}">
<a class="skip" href="#main">Skip to the news</a>
<header class="mh"><div class="bar"><div class="wrap barin">
<div class="bl">{menu_html(active)}{SEARCH_LINK.replace("{b}", BASE)}</div>
{word}
<div class="br">{THEME_BTN}</div>
</div></div>
<div class="wrap">{section_nav(active)}{markets.strip(MARKETS, BASE) if front or path in TICKER_PAGES else ""}</div></header>
<main id="main" class="wrap {main_class}">{body}</main>
<footer class="foot"><div class="wrap">
<div class="foot-grid">
<div><h2>Sections</h2><ul>{foot_sections}</ul></div>
<div><h2>BoardRead</h2><ul><li><a href="{BASE}/about/">About</a></li><li><a href="{BASE}/follow/">Follow BoardRead</a></li><li><a href="{BASE}/how-it-works/">How it works</a></li><li><a href="{BASE}/rankings/">Rankings</a></li>{f'<li><a href="{BASE}/play/">Play</a></li>' if "play" in SHIPPED else ""}<li><a href="{BASE}/standards/">Standards</a></li><li><a href="{BASE}/corrections/">Corrections ({sum(correction_count())})</a></li>{trust.footer_link(BASE)}<li><a href="{BASE}/contact/">Contact</a></li>{f'<li><a href="{E(nl)}">Newsletter</a></li>' if nl else ''}{f'<li><a href="{E(PREFERRED_URL)}" rel="noopener">Google preferred source</a></li>' if not BASE else ''}<li><button type="button" class="kbd-hint" data-keys hidden>Keyboard shortcuts</button></li></ul></div>
<div><h2>Legal</h2><ul><li><a href="{BASE}{LEGAL['impressum']}">Impressum</a></li><li><a href="{BASE}{LEGAL['privacy']}">Privacy</a></li></ul></div>
<div><h2><a href="{BASE}/follow/">Follow</a></h2><ul>{follow_links}</ul></div>
</div>
{"" if '<form class="signup"' in body else f'<div class="foot-signup">{signup_form("foot")}</div>'}
<div class="foot-base"><span>{'' if og_type == "article" else 'Written by AI from named newsrooms. '}<a href="{BASE}/corrections/">Corrections ({sum(correction_count())})</a> &middot; <a href="{BASE}/contact/">Report an error</a> &middot; All times UTC.{crypto_credit()} &copy; {now.year} BoardRead.</span></div>
</footer>{READER if reader else ""}</body></html>"""
    return with_ads(out) if ads and ads_on() else out


# the full-screen layer a story opens in from a list (reader.js fills it); hidden until a headline is tapped, and a plain link without the script
READER = ('<div class="reader" id="reader" role="dialog" aria-modal="true" aria-label="Article" hidden>'
          '<div class="rbar"><button type="button" class="rclose">Close</button><span class="rpos" aria-live="polite"></span>'
          '<div class="rnav"><button type="button" class="rprev" aria-label="Previous article">&uarr;</button>'
          '<button type="button" class="rnext" aria-label="Next article">&darr;</button></div></div>'
          '<div class="rscroll"><div class="rbody"></div></div></div>')


# ---------------------------------------------------------------- pieces

PHOTOS = {}  # post id -> {"dim": (w, h), "dim_t": (w, h), "focus": (fx, fy), "face": bool}, filled while the images are written


def fit(p, thumb, ratio, fixed=False):
    """(src, (w, h), ratio, object-position) of the photo of p in a box of shape `ratio`.

    w and h are the file's own size, so the browser reserves the right box before the file arrives. The position comes
    from the photo's focal point and the box shape, so a face stays inside every crop; a face is never cut into a strip
    wider than 3:2. The same call serves every page, so the thumbnail in a list and the figure on the article agree."""
    use_thumb = thumb or not p.get("_hires")
    src = f"{BASE}/img/{p['id']}-t.jpg" if use_thumb else f"{BASE}/img/{p['id']}.jpg"
    m = PHOTOS.get(p["id"], {})
    size = m.get("dim_t" if use_thumb else "dim") or ((480, 320) if use_thumb else (960, 640))
    ratio = ratio if fixed else focus.box_ratio(ratio, size, m.get("face"))  # fixed: the stylesheet sets the box, so the shape is not ours to change
    return src, size, ratio, focus.object_position(m.get("focus") or focus.PRIOR_SCENE, size, focus.ratio_value(ratio))


# how wide a photo is shown, measured at 390 and 1280 px on 2026-11-30: a list thumbnail 104 / 148 px, a lead or article
# photo the column (318-350 / 816-853 px); the paper passes its own
OUT = None  # the site folder a build is writing; set by build()


def css_bundle(names):
    """One stylesheet per page type: site.css and the page's own sheets joined in order (site-views-reader.css), so a page
    blocks on one request instead of three (Lighthouse, 2026-11-30: about 300 ms per extra round trip on a phone).
    Written into the build folder the first time a page asks for it; the separate files stay for anything else."""
    name = "-".join(dict.fromkeys(names)) + ".css"
    if OUT is not None and not (OUT / "assets" / name).exists():
        (OUT / "assets").mkdir(parents=True, exist_ok=True)
        (OUT / "assets" / name).write_text("\n".join((ASSETS / f"{n}.css").read_text() for n in dict.fromkeys(names)
                                                     if (ASSETS / f"{n}.css").exists()))
    return name


SIZES_THUMB = "(max-width: 700px) 30vw, 160px"
SIZES_BIG = "(max-width: 700px) calc(100vw - 40px), 860px"  # the column has 20 px each side on a phone


def lcp_preload(body):
    """A preload for the page's first-priority photo (the lead), placed before the fonts so the photo that is the
    largest paint starts with the stylesheets; '' when the page has none."""
    m = re.search(r'<source type="image/webp" srcset="([^"]+)" sizes="([^"]+)"><img [^>]*fetchpriority="high"', body)
    return (f'<link rel="preload" as="image" type="image/webp" imagesrcset="{m.group(1)}" imagesizes="{m.group(2)}" fetchpriority="high">\n'
            if m else "")


def photo_img(p, thumb=True, ratio="3/2", alt="", load="lazy", box=True, fixed=False, sizes=None):
    """The <img> of p. `box`: the tag carries its own aspect-ratio (when no wrapper does), so nothing moves while it loads.
    With WebP copies (webp_set) the tag sits in a <picture> whose srcset lets the browser fetch the width it shows."""
    src, (w, h), ratio, pos = fit(p, thumb, ratio, fixed)
    lazy = 'fetchpriority="high"' if load == "eager" else 'loading="lazy" decoding="async"'
    style = f"aspect-ratio:{ratio};" if box else ""
    img = f'<img src="{src}" width="{w}" height="{h}" alt="{E(alt)}" {lazy} style="{style}object-position:{pos}">'
    widths = PHOTOS.get(p["id"], {}).get("webp")
    if not widths:
        return img
    srcset = ", ".join(f"{BASE}/img/{p['id']}-{x}.webp {x}w" for x in widths)
    return (f'<picture><source type="image/webp" srcset="{srcset}" sizes="{sizes or (SIZES_THUMB if thumb else SIZES_BIG)}">'
            f'{img}</picture>')


def generic_photo(p):
    """True when the picture is a stand-in for the subject (a cash register under an inflation story, an office block under a
    whistleblower), not a picture of the person or company the article names. The desk marks those photo_kind "scene". Cards and the
    article carry it with its "Archive photo from before this event." caption; only the search crops (structured data) leave it out."""
    return p.get("photo_kind") in ("scene", "object") and topic(p) != "Sport"


def shows_photo(p):
    """The article shows its stored photo: never under a type, brief or number card (the card had no photo, so the
    stand-in the desk kept was judged unfit for it), and a non-portrait only when its Commons title shows something
    the headline or dek names (photofit). Audit 2026-12-01: a UN Geneva flag alley under Kim's China visit, an office
    block under a rocket start-up, a bank facade under West Bank church arson."""
    # the card's own visual says whether it carried the photo; a type card with a photo band ("visual": "photo") did
    if p.get("visual") == "none" or (p.get("layout") in desk.PHOTOLESS_LAYOUTS and not p.get("visual")):
        return False
    if p.get("photo_kind") in ("person", "object") or not p.get("photo_file"):
        return True  # an object was looked at before it was drawn (templates.object_photo); no name ties it to the story
    from . import entities, photofit
    if p.get("person") and entities.phrase_in(p["person"], p["photo_file"]):
        return True  # a portrait of the story's person, recorded before photo_kind existed
    known = [p.get("company") or "", p.get("venue") or ""] + list(p.get("orgs") or [])
    return bool(photofit.depicts(p["photo_file"], (p.get("headlines") or [""])[0] + ". " + (p.get("dek") or ""), known))


def pic(p, thumb=False, eager=False, ratio="3/2", alt=""):
    """The photo in a box of the given shape (3:2 unless a page asks for another). The wrapper holds the shape, the image
    fills it, so the page does not shift as photos arrive."""
    if not p.get("_thumb"):
        return ""
    ratio = fit(p, thumb, ratio)[2]
    return f'<span class="pic" style="aspect-ratio:{ratio}">{photo_img(p, thumb, ratio, alt=alt, load="eager" if eager else "lazy", box=False)}</span>'


def by(p):
    return E(", ".join(outlets.newsrooms(p)))




def coverage(p):
    """Distinct newsrooms behind an article, aggregators not counted."""
    return len(outlets.newsrooms(p))


def cover(p):
    """Coverage as text: "4 newsrooms". The names are on the article page."""
    n = coverage(p)
    return f'<span class="cover">{n} newsroom{"" if n == 1 else "s"}</span>' if n else ""


def meta(*parts):
    return '<span class="meta">' + '<span class="sep">&middot;</span>'.join(x for x in parts if x) + "</span>"


def t_tag(p):
    return f'<time datetime="{iso(p["published"])}">{stamp(p["published"])}</time>'


def lead_block(p):
    return (f'<article class="lead"><a class="story-link" href="{href(p)}">{pic(p, eager=True)}'
            f'<span class="kick">{E(topic(p))}</span><h2 class="h-xl">{E(p["headlines"][0])}</h2>'
            f'<p class="dek">{E(p.get("dek", ""))}</p>'
            f'{meta(t_tag(p), cover(p))}</a></article>')


def pair_block(rows):
    cells = "".join(f'<article><a class="story-link" href="{href(p)}">{pic(p, thumb=True)}<span class="kick">{E(topic(p))}</span>'
                    f'<h3 class="h-l">{E(p["headlines"][0])}</h3>{meta(t_tag(p), cover(p))}</a></article>' for p in rows)
    return f'<div class="pair">{cells}</div>' if rows else ""


def stream(rows, n=10):
    out, last = [], None
    days = {day_of(p["published"]) for p in rows[:n]}
    for p in rows[:n]:
        d = day_of(p["published"])
        if len(days) > 1 and d != last:
            out.append(f'<li class="day">{day_label(d)}</li>')
        last = d
        out.append(f'<li><a href="{href(p)}">{meta(f"<time datetime=\"{iso(p['published'])}\">{hhmm(p['published'])}</time>", E(topic(p)))}'
                   f'<span class="h-s">{E(p["headlines"][0])}</span></a></li>')
    return f'<ul class="stream">{"".join(out)}</ul>'


def ranked(rows, n=5):
    items = "".join(f'<li><span class="n" aria-hidden="true">{i}</span><a href="{href(p)}"><span class="h-s">{E(p["headlines"][0])}</span>'
                    f'{meta(E(topic(p)), stamp(p["published"]))}</a></li>' for i, p in enumerate(rows[:n], 1))
    return f'<ol class="rank">{items}</ol>'


def item(p):
    return (f'<li><a class="item{"" if p.get("_thumb") else " text"}" href="{href(p)}"><div>{meta(t_tag(p))}'
            f'<span class="h-m">{E(p["headlines"][0])}</span></div>{pic(p, thumb=True)}</a></li>')


def sec_head(label, link=None, more="", level=2):
    right = f'<a class="more" href="{link}">{more}</a>' if link else ""
    return f'<div class="sec"><h{level}>{label}</h{level}>{right}</div>'


def topic_block(t, rows, used=()):
    """One topic: a featured article and up to three more. An article already shown higher on the page is passed over."""
    if not rows:
        return ""
    fresh = [p for p in rows[:12] if p not in used] or rows[:12]
    feat = max(fresh, key=lambda p: (bool(p.get("_hires")), p.get("score", 0)))
    if isinstance(used, list):
        used.append(feat)
    rest = [p for p in rows if p is not feat][:3]
    return (f'<section class="block" aria-label="{t}">{sec_head(t, f"{BASE}{topic_path(t)}", f"More {t}")}'
            f'<div class="block-grid{"" if rest else " solo"}"><article class="feat"><a class="story-link" href="{href(feat)}">{pic(feat, thumb=True)}'
            f'<h3 class="h-l">{E(feat["headlines"][0])}</h3><p class="dek">{E(feat.get("dek", ""))}</p>'
            f'{meta(t_tag(feat), cover(feat))}</a></article><ul class="list">{"".join(item(p) for p in rest)}</ul></div></section>')


# /follow/: why a reader would pick each channel, one line each, saying only what the desk does there. A channel in desk.json
# accounts without a line here still gets its row, without the reason.
FOLLOW_WHY = {
    "Telegram": "Every top report as it lands, silent unless it is breaking news. A digest follows each evening.",
    "Instagram": "The day's main stories as picture cards and Reels, with Stories through the day.",
    "Threads": "Short text posts, with the sources in a reply.",
    "Bluesky": "Short posts that link the full article.",
    "Facebook": "The day's stories on the BoardRead page.",
    "YouTube": "Shorts on the day's main stories.",
}


def follow_page():
    """/follow/ (E051): one row per channel, Telegram first, then the feeds that need no account."""
    fol, nl = stats(), desk.CONFIG.get("newsletter_url")
    accts = sorted(accounts(), key=lambda a: a["name"] != "Telegram")

    def row(name, url, why, extra="", me=True):
        # A channel with a handful of followers reads as a confession, so the count appears from 100.
        count = f'<span class="n">{fol[name]:,} followers</span>' if isinstance(fol.get(name), int) and fol[name] >= 100 else ""
        rel = ' rel="me noopener"' if me else ""
        line = f'<span class="why">{E(why)}</span>' if why else ""
        return f'<li><a href="{E(url)}"{rel}><span class="who">{mark(name)}<b>{E(name)}</b>{count}</span>{line}{extra}</a></li>'
    rows = "".join(row(a["name"], tg_invite("site-follow") if a["name"] == "Telegram" else a["url"], FOLLOW_WHY.get(a["name"], ""))
                   for a in accts)
    rows += row("RSS", f"{BASE}/feed.xml", "Every article except Sport, in any feed reader. No account needed.", me=False)
    rows += row("Weekly", f"{BASE}/weekly.xml", "The week's top ten in one feed item, once a week.", me=False)
    # The email is a signup form, and this page carries one (the footer's, field em-foot): with no newsletter_url the row points at
    # that form instead of leaving the channel out. The line is the form's own ("Weekdays at 17:30 UTC"); the row said "weekly"
    # while the email goes out every weekday.
    rows += row("Email", nl or "#em-foot", "The daily email, weekdays at 17:30 UTC.", me=False)
    return (pagehead("Follow BoardRead", "Where BoardRead posts.")
            + f'<ul class="follow-list">{rows}</ul>'
            + f'<p class="follow-more">Sections and companies have their own feeds; see <a href="{BASE}/about/">About</a>.</p>')


def tg_invite(place):
    """The Telegram address for one place on the site: its named invite link (desk.telegram_invites, state/telegram-invites.json),
    so the channel's Invite Links screen shows which place a join came from; the plain channel address until that link exists.
    A tag in the address would not do: Telegram reads no query string on a channel link and counts nothing by it."""
    tg = next((a["url"] for a in accounts() if a["name"] == "Telegram"), "")
    made = (desk._load(desk.STATE / "telegram-invites.json", {}).get("links") or {}).get(place, "")
    return made if tg and made.startswith("https://t.me/+") else tg


def join_prompt(place="site-article"):
    """The daily-email signup under an article and on the front page: a plain form (a label, a field, a button and the
    send time). The page's footer then leaves out its own copy of the form, and the channels stay in the footer's Follow
    column alone (page()); a line of them here showed every channel twice (Kerem, 2 Dec 2026). `place` keeps the field id
    unique on the page and names the signup's surface for Buttondown."""
    return f'<aside class="join" aria-label="Daily email">{signup_form(place)}</aside>'


def tab_title(headline, suffix=" · BoardRead", limit=70):
    """The <title> of an article: the headline with the site name when both fit `limit`, else the whole headline alone. Search
    engines match a query against the whole <title> and cut only what they display, so a title cut at 70 characters dropped the
    words a reader searches for ("...affair with suspected Chinese spy" lost "suspected Chinese spy", 2026-12-11)."""
    return headline + suffix if len(headline) + len(suffix) <= limit else headline


def row_time(p):
    """The time in a list row: "3 h ago" (the script works it out) for the last 24 hours, else the clock time, because the day heading above says the day."""
    if desk.now() - dt(p["published"]) < timedelta(hours=24):
        return f'<time class="rel" datetime="{iso(p["published"])}" data-age>{stamp(p["published"], utc=False)}</time>'
    return f'<time datetime="{iso(p["published"])}">{hhmm(p["published"])} UTC</time>'


def day_heading(day):
    """"Today", "Yesterday", then "25 Nov": the day a group of rows belongs to."""
    now = desk.now().date()
    d = datetime.strptime(day, "%Y-%m-%d").date()
    return "Today" if d == now else "Yesterday" if d == now - timedelta(days=1) else f"{d.day} {d.strftime('%b')}"


def listing_row(p, own=False):
    """own: the page is this article's own section, so the row does not say the section again."""
    return (f'<li><a class="row{"" if p.get("_thumb") else " text"}" href="{href(p)}"><div>{meta(*([] if own else [E(topic(p))]), row_time(p), cover(p))}'
            f'<h2 class="h-l">{E(p["headlines"][0])}</h2><p class="dek">{E(p.get("dek", ""))}</p></div>{row_photo(p)}</a></li>')


def row_photo(p):
    """The photo on the right of a row, 4:3, with a one-line "Archive photo" (the small picture has no room for the full caption); nothing when the story has none."""
    shot = pic(p, thumb=True, ratio="4/3")
    return f'<span class="rimg">{shot}<span class="pcap">Archive photo</span></span>' if shot else ""  # the full line is under the lead and in the article


def pager(path, n, total):
    if total <= 1:
        return ""
    link = lambda k, text: f'<a href="{BASE}{path}{"" if k == 1 else f"page/{k}/"}" rel="{"prev" if k < n else "next"}">{text}</a>'  # noqa: E731
    return (f'<nav class="pager" aria-label="Pages">{link(n - 1, "&larr; Newer") if n > 1 else "<span class=ph></span>"}'
            f'<span>Page {n} of {total}</span>{link(n + 1, "Older &rarr;") if n < total else "<span class=ph></span>"}</nav>')


def listing(rows, path, n, total, aside="", own=None, days=True):
    """own: the section this page lists (its rows leave the section out); days: group the rows under Today, Yesterday, 25 Nov."""
    if not rows:
        return '<div class="empty">No articles yet.</div>'
    first = rows[0] if n == 1 and rows[0].get("_hires") else None
    # the headline comes first, then the picture, as on the front page; the picture is capped so it never fills the screen
    shot = pic(first, eager=True, ratio="16/9") if first else ""
    lead = (f'<div class="leadrow"><a class="story-link" href="{href(first)}"><span class="kick">{E(topic(first))}</span>'
            f'<h2 class="h-xl">{E(first["headlines"][0])}</h2><p class="dek">{E(first.get("dek", ""))}</p>'
            f'{meta(row_time(first), cover(first))}{shot}{views.photo_cap(first) if shot else ""}</a></div>') if first else ""
    groups = []
    for p in rows:
        d = day_of(p["published"])
        if days and groups and groups[-1][0] == d:
            groups[-1][1].append(p)
        elif groups and not days:
            groups[-1][1].append(p)
        else:
            groups.append((d, [p]))
    body = ""
    for i, (d, ps) in enumerate(groups):
        items = "".join(listing_row(p, bool(own)) for p in ps if p is not first)
        body += (f'<h2 class="sh dayh">{day_heading(d)}</h2>' if days else "") + (lead if i == 0 else "") + (f"<ol>{items}</ol>" if items else "")
    body += pager(path, n, total)
    if n == total and days:
        body += f'<p class="earlier"><a href="{BASE}/archive/">Earlier</a></p>'  # the days before these, one page each
    # a section with few articles has no "Most important" column; the column still holds its place, so the lead photo is
    # the same size on every listing page
    return f'<div class="listing{"" if aside else " solo"}"><div>{body}</div><aside aria-label="Most important"{"" if aside else " hidden"}>{aside}</aside></div>'


def pagehead(title, sub=""):
    return f'<div class="pagehead"><h1>{E(title)}</h1>{f"<p>{E(sub)}</p>" if sub else ""}</div>'


def share_links(p):
    u, h = f"{SITE}/s/{p['id']}/", p["headlines"][0]
    q = lambda s: urllib.parse.quote(s, safe="")  # noqa: E731
    # X last: its two-letter label inside a 44 px target leaves no hole in the row when nothing follows it
    items = (("Bluesky", f"https://bsky.app/intent/compose?text={q(h + ' ' + u)}"),
             ("LinkedIn", f"https://www.linkedin.com/sharing/share-offsite/?url={q(u)}"),
             ("WhatsApp", f"https://wa.me/?text={q(h + ' ' + u)}"),
             # core.telegram.org/widgets/share, read 2026-11-30: a plain link, url and text URL-encoded
             ("Telegram", f"https://t.me/share/url?url={q(u)}&text={q(h)}"),
             ("X", f"https://x.com/intent/post?text={q(h)}&url={q(u)}"))
    web = "".join(f'<a class="web" href="{E(h2)}" target="_blank" rel="noopener noreferrer" aria-label="Share on {n}">{n}</a>' for n, h2 in items)
    # the script shows "Copy link", or on a phone with a share sheet the one "Share" button in place of the four links
    return ('<div class="share" role="group" aria-label="Share this article">'
            f'<button type="button" class="web" data-copy="{E(u)}" aria-label="Copy link" hidden>Copy link</button>{web}'
            f'<button type="button" data-share data-url="{E(u)}" data-title="{E(h)}" hidden>Share</button></div>')


def crop_image(photo, dest, w, h, at=None, size=None):
    """A w x h JPEG cut from the article's photo: a cover crop whose window is centred on the photo's focal point (the face of a
    portrait), as far as the edges allow. The photos are 1050-1400 px wide in every aspect ratio. ffmpeg is on the Actions image
    and on the desk's Mac. False when the cut fails: the article still builds."""
    px, py = focus.position(at or focus.PRIOR_SCENE, size or focus.jpeg_size(photo) or (w, h), w / h)
    vf = f"scale={w}:{h}:force_original_aspect_ratio=increase,crop={w}:{h}:(iw-{w})*{px:.4f}:(ih-{h})*{py:.4f}"
    def draw():
        try:
            subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(photo), "-vf", vf, "-q:v", "3", str(dest)],
                           check=True, capture_output=True, timeout=60)
        except (OSError, subprocess.SubprocessError):
            return False
        return True
    return piccache.make(dest, ("crop", Path(photo), vf), draw)


def og_image(photo, dest, at=None, size=None):
    """A 1200x630 JPEG cut from the article's photo, for link previews (Facebook, Telegram, Threads, X); the preview falls back to the shared image."""
    return crop_image(photo, dest, OG_W, OG_H, at, size)


# the three shapes Google asks the article's image in (structured data), cut from the same photo as the preview
LD_CROPS = (("16x9", 1200, 675), ("4x3", 1200, 900), ("1x1", 1200, 1200))
CROP_DAYS = 14   # desk.json site_crop_days: structured-data crops only for stories this young (see wants_crops)


def wants_crops(p, t=None):
    """The three 1200 px structured-data crops are 520 KB of a photo story's 900 KB in the Pages artifact, and only the page's
    JSON-LD points at them (8 Dec 2026: 77 of 194 MB, the artifact growing 1 MB an hour against Pages' 1 GB limit). A story
    older than site_crop_days gets none, and its JSON-LD names the og card instead, which every story keeps. No visible
    picture of an article depends on a crop."""
    born = desk._stamp(p.get("published") or "")
    days = desk.CONFIG.get("site_crop_days", CROP_DAYS)
    return born is None or ((t or desk.now()) - born) <= timedelta(days=days)


def card_html(p, photo=None):
    """The share card (the og:image every link preview shows) in the cover system: the photo full bleed under a soft black fade,
    the cover headline in white Libre Franklin 800 on it, "boardread." top left, the site bottom right, the credit small at the
    foot. A photo too small to fill 1200x630 within 1.6 times its pixels is drawn smaller, sharp, on black (never past 1.15 times);
    without a photo the headline stands on black. The fonts are read from the files, as this page is rendered from disk."""
    from . import entities
    from . import templates as T
    head = T.cover_title({"cover": p.get("cover"), "headline": p["headlines"][0]})
    size = 88 if len(head) <= 40 else 76 if len(head) <= 60 else 64 if len(head) <= 85 else 54 if len(head) <= 110 else 46
    if not photo:   # the headline has the whole width: set it larger, so the card is not half empty
        size = round(size * 1.25)
    fonts = ASSETS / "fonts"
    face = "".join(f"@font-face{{font-family:'Libre Franklin';font-weight:{w};src:url('file://{fonts / f'LibreFranklin-{w}.woff2'}') format('woff2')}}" for w in (400, 500, 600, 800))
    m = PHOTOS.get(p.get("id"), {})
    dims = m.get("dim") or (focus.jpeg_size(photo) if photo else None) or (960, 640)
    img = side = ""
    # a face never goes full bleed here: the 1.91:1 window and the headline over it cut heads off (Gates and Putin, 28 Dec 2026).
    # The photo stands beside the headline at its full height, so only its sides can be trimmed
    if photo and m.get("face"):
        col = min(OG_SIDE, round(OG_H * dims[0] / dims[1]))
        pos = focus.object_position(m.get("focus") or focus.PRIOR_PORTRAIT, dims, col / OG_H)
        img = f'<img class="side" src="file://{photo}" style="width:{col}px;object-position:{pos}">'
        size = 72 if len(head) <= 40 else 62 if len(head) <= 60 else 52 if len(head) <= 85 else 44 if len(head) <= 110 else 38
        side = f"h1{{right:{col + 40}px}}.u{{right:auto;left:56px}}.fade,.top{{display:none}}"
    elif photo:
        pos = focus.object_position(m.get("focus") or focus.PRIOR_SCENE, dims, OG_W / OG_H)
        k = max(OG_W / dims[0], OG_H / dims[1])
        if k <= 1.6:
            img = f'<img class="ph" src="file://{photo}" style="object-position:{pos}">'
        else:
            width = min(OG_W, round(dims[0] * 1.15))
            mask = "linear-gradient(to right,transparent 0,#000 80px,#000 calc(100% - 80px),transparent 100%)" if width < OG_W - 1 else "none"
            img = (f'<img class="gr" src="file://{photo}"><img class="sm" src="file://{photo}" style="left:{(OG_W - width) // 2}px;width:{width}px;'
                   f'-webkit-mask-image:{mask}">')
    return f"""<!doctype html><meta charset="utf-8"><style>{face}
*{{box-sizing:border-box;margin:0}}body{{position:relative;width:{OG_W}px;height:{OG_H}px;background:{T.FIELD};color:{T.TEXT};font-family:{T.SANS};overflow:hidden}}
.ph{{position:absolute;inset:0;width:100%;height:100%;object-fit:cover}}
.gr{{position:absolute;inset:-40px;width:calc(100% + 80px);height:calc(100% + 80px);object-fit:cover;filter:blur(40px) brightness(.1)}}
.sm{{position:absolute;top:0;height:auto}}
.fade{{position:absolute;left:0;right:0;bottom:0;height:{OG_H * 0.8:.0f}px;background:linear-gradient(to top,#000 0%,#000 28%,rgba(0,0,0,.82) 50%,rgba(0,0,0,.4) 74%,rgba(0,0,0,0) 100%)}}
.top{{position:absolute;left:0;right:0;top:0;height:170px;background:linear-gradient(to bottom,rgba(0,0,0,.6),rgba(0,0,0,0))}}
.mark{{position:absolute;left:56px;top:40px;font:800 40px/1 {T.SANS};letter-spacing:{T.TRACK};text-shadow:0 2px 12px rgba(0,0,0,.45)}}
h1{{position:absolute;left:56px;right:56px;bottom:72px;font:800 {size}px/1.04 {T.SANS};letter-spacing:{T.HEAD_TRACK};text-wrap:balance;max-height:{OG_H - 190}px;
display:flex;align-items:flex-end}}
.u{{position:absolute;right:56px;bottom:26px;font:500 22px/1 {T.SANS};color:#d6d6d6}}
.side{{position:absolute;right:0;top:0;height:100%;object-fit:cover}}{side}</style>
<body>{img}<div class="fade"></div><div class="top"></div><div class="mark">boardread.</div><h1><span>{T.t(head)}</span></h1><div class="u">boardread.news</div></body>"""


def share_card(p, photo, dest):
    """The article's 1200x630 link-preview image, drawn by headless Chrome (the card the desk's own templates use).
    False when Chrome or ffmpeg is missing; the caller then falls back to the cropped photo."""
    from . import render
    dest = Path(dest)
    png = dest.with_suffix(".png")
    page_ = card_html(p, photo.resolve() if photo else None)

    def draw():
        try:
            render.shoot(page_, png, OG_W, OG_H)
            subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(png), "-q:v", "3", str(dest)], check=True, capture_output=True, timeout=60)
        except (OSError, subprocess.SubprocessError):
            return False
        finally:
            png.unlink(missing_ok=True)
        return dest.exists()
    return piccache.make(dest, ("card", page_, *([Path(photo)] if photo else [])), draw)


def photo_alt(p):
    """Alt text for the photo on the page (photometa.photo_description): never its file name. A stored description written
    for an earlier photo is never used (photometa.own_alt)."""
    from . import photometa
    return photometa.photo_description(p)


def credit_line(p):
    """The photo credit as licensed, after the archive label: no photo the desk finds is of this event (a Macy's store
    front ran unlabelled on the parade's postponement)."""
    from . import entities
    c = entities.clean_credit((p.get("credit") or "").strip())
    if not c or not c.startswith("Photo:"):
        return c
    return f"{entities.archive_label(p.get('photo_kind', ''), p.get('topic', ''))} {c}"


def credit_html(p):
    """credit_line with the licence linked to its deed and "Wikimedia Commons" to the file's page: CC BY asks for both."""
    from . import entities
    line = credit_line(p)
    if not line or not p.get("photo_file"):
        return E(line)
    out = E(line)
    m = re.search(r"(CC BY \d(?:\.\d)?|CC0(?: 1\.0)?|Public domain)", line)
    if m and entities.licence_url(m.group(1)):
        out = out.replace(E(m.group(1)), f'<a href="{E(entities.licence_url(m.group(1)))}" rel="license noopener">{E(m.group(1))}</a>', 1)
    return out.replace("Wikimedia Commons", f'<a href="{E(entities.file_page(p["photo_file"]))}" rel="noopener">Wikimedia Commons</a>', 1)


WEBP_WIDTHS = (240, 480, 720, 960)


def webp_set(photo, folder, pid, quality=70):
    """img/<id>-<w>.webp at each WEBP_WIDTHS width up to the photo's own (never enlarged); the widths written. Pillow is
    the build's one image library (requirements-build.txt); without it, or on any failure, the page keeps its JPEG alone."""
    try:
        from PIL import Image
        with Image.open(photo) as im:
            im = im.convert("RGB")
            done = []
            for w in WEBP_WIDTHS:
                x = min(w, im.width)  # the first width past the photo's own holds the photo at full size, then stop
                dest = folder / f"{pid}-{w}.webp"

                def draw():
                    small = im.resize((x, round(im.height * x / im.width)), Image.LANCZOS) if x < im.width else im
                    small.save(dest, "WEBP", quality=quality, method=4)
                    return True
                piccache.make(dest, ("webp", Path(photo), x, quality), draw)
                done.append(w)
                if w >= im.width:
                    break
            return done
    except Exception:  # noqa: BLE001  no Pillow, no WebP: the JPEG still serves every browser
        return []


def resized(photo, dest, width):
    """The photo at a page-sized width (a 1400 px original is 400-600 KB). Falls back to the original."""
    def draw():
        try:
            subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(photo), "-vf", f"scale='min({width},iw)':-2", "-q:v", "4", str(dest)],
                           check=True, capture_output=True, timeout=60)
        except (OSError, subprocess.SubprocessError):
            return False
        return True
    if not piccache.make(dest, ("page", Path(photo), width), draw):
        shutil.copy(photo, dest)


def article_ld(p, image):
    # Fields follow Google's Article structured data: https://developers.google.com/search/docs/appearance/structured-data/article
    # (headline kept under the ~110 characters it recommends; author and publisher are the Organization, not a person)
    url = f"{SITE}/s/{p['id']}/"
    ld = {"@context": "https://schema.org", "@type": "NewsArticle", "mainEntityOfPage": {"@type": "WebPage", "@id": url},
          "headline": clip(p["headlines"][0], 110), "description": p.get("dek", ""),
          "image": ([f"{ORIGIN}{BASE}/og/{p['id']}-{n}.jpg" for n in p["_crops"]] if p.get("_crops") else [ORIGIN + (image or DEFAULT_OG)]), "datePublished": iso(p["published"]), "dateModified": iso(modified(p)),
          "articleSection": topic(p), "inLanguage": "en", "isAccessibleForFree": True,
          "author": {"@type": "Organization", "name": NAME, "url": SITE + "/about/"},
          "publisher": seo.organization(SITE, NAME, accounts())}
    rooms = outlets.newsrooms(p)
    if rooms:  # the same facts as the visible line under the sources (process_line)
        ld["backstory"] = (f"Written by an AI model from the reporting of {', '.join(rooms)}. "
                           "Code checked every number against the source.")
    fixes = [{"@type": "CorrectionComment", "text": correction_text(c), "datePublished": iso(c["time"])} for c in CORRECTIONS.get(p["id"], [])]
    if fixes:
        ld["correction"] = fixes
    cites = [{"@type": "CreativeWork", "name": o, **({"url": u} if u else {})} for o, u in seat_list(p)]
    if cites:
        ld["citation"] = cites
    if p.get("company"):
        ld["about"] = {"@type": "Organization", "name": p["company"]}
    return ld


def seat_list(p):
    """[(newsroom, url or None)]: one seat per newsroom the article names, linked when the article URLs hold a link to it.
    The meter, the count in the byline and this list all come from the same names, so they always agree."""
    links = {o.lower(): u for o, u in outlets.source_mix(p)}
    return [(n, links.get(n.lower())) for n in outlets.newsrooms(p)]


# Words that say nothing about what a story is about; the rest of a headline and summary is what two stories can share.
_COMMON = {"about", "after", "ahead", "amid", "announces", "before", "could", "from", "have", "into", "more", "other", "over", "says", "than", "that",
           "their", "there", "these", "this", "those", "were", "which", "while", "will", "with", "would", "year", "years", "percent", "first", "second",
           "week", "weeks", "month", "months", "report", "reports", "reported", "plans", "plan", "new", "says", "said", "also", "since", "under"}


# The newsrooms a summary credits ("the Associated Press reported") say nothing about the story: two stories that both quote the AP
# are not related (a Schumer re-election listed an Apple/Siri story, 2026-12-02)
_ATTRIBUTION = {"associated", "press", "reuters", "bloomberg", "reported", "according", "told", "journal", "street", "times", "post",
                "guardian", "financial", "news", "newswire", "afp", "cnbc", "politico", "axios", "report", "reports"}


def _topic_words(p, headline_only=False):
    """The words a story is about: its capitalised names and its longer plain words, lower-cased, from the headline and summary."""
    text = p["headlines"][0] if headline_only else f'{p["headlines"][0]} {p.get("dek", "")}'
    names = {w.lower() for w in re.findall(r"\b[A-Z][A-Za-z0-9&]{2,}", text[1:]) if w.lower() not in _COMMON}
    plain = {w for w in re.findall(r"[a-z]{6,}", text.lower()) if w not in _COMMON}
    return {w.removesuffix("'s") for w in names | plain} - _ATTRIBUTION


# Words that name a kind of body or office, not the one in the story. Two stories that share only these are not about the same thing:
# an Alaska plane seizure listed Quebec's religious symbols ban and a Bombay High Court stay as "related" because all three say
# "Court" (2026-12-01, /s/2026-12-01-2011-2/). "us" and "uk" are in because half the news carries them.
_GENERIC = {"court", "courts", "supreme", "high", "appeals", "appeal", "federal", "district", "justice", "justices", "judge", "judges",
            "house", "senate", "congress", "parliament", "commons", "lords", "government", "cabinet", "ministry", "minister", "ministers",
            "president", "presidents", "prime", "secretary", "department", "committee", "commission", "council", "agency", "authority",
            "national", "state", "states", "united", "city", "county", "central", "general", "international", "global", "public",
            "board", "bank", "banks", "group", "company", "companies", "corp", "inc", "ltd", "plc", "the", "and", "for", "of", "in", "on",
            "us", "uk", "eu", "un", "usa", "america", "american", "british", "european", "chinese", "indian", "russian", "police", "army",
            "military", "party", "union", "association", "institute", "office", "bureau", "service", "services"}


def _entity_key(name):
    """A tagged name as the key two stories can share, or "" when every word of it is generic ("US Supreme Court")."""
    if BODIES.search((name or "").strip()):  # "White House", "Senate": a body of state names no story
        return ""
    words = re.findall(r"[a-z0-9&]+", (name or "").lower().replace("’", "'").replace("'s ", " "))
    return " ".join(words) if any(w not in _GENERIC and w not in _COMMON and len(w) >= 2 for w in words) else ""


def entities_of(p):
    """The named things a story is about, as keys: the tagged company, person and organisations, and the capitalised names in its
    headline and summary that are not generic. Old posts carry no `orgs`, so the text names are what they have."""
    keys = {_entity_key(x) for x in [co_of(p), p.get("person") or ""] + list(p.get("orgs") or [])}
    text = f'{p["headlines"][0]} {p.get("dek", "")}'
    words = re.findall(r"\b[A-Z][A-Za-z0-9&]{2,}", text)
    # the first word of a headline is capitalised whatever it is: it is a name only when it is not an ordinary word ("Spain", "Nvidia"
    # against "Stocks", "Investors")
    if words and text.startswith(words[0]) and (words[0] in views.STOP_FIRST or views.english(words[0])):
        words = words[1:]
    # a three-letter capitalised word is a name only in capitals ("AMD", "SAP"): "Air" joined Air India to the Air Force
    keys |= {w.lower().removesuffix("'s") for w in words if len(w) >= 4 or w.isupper()} - _GENERIC - _COMMON - _ATTRIBUTION
    # a country or city alone does not make two stories one: Canada's Supreme Court and a Canadian cyber intrusion share a country
    return {k for k in keys if k and k not in _COMMON and not desk.R.T.entities.PLACES.fullmatch(k)}


def shared_entities(p, o):
    """The named entities two stories share; empty means the second is not about the first."""
    return entities_of(p) & entities_of(o)


def related(p, rows, n=3, exclude=()):
    """Stories that are about the same thing, closest first: the same company, then the names and words the two share. A story the page
    already links as Older or Newer is not repeated, and a story that shares nothing with this one is not "related": no related
    list is better than the latest items of the section under that heading. Two shared words in the summaries are not enough
    without one the two headlines share: that is what makes the second story about the first. And the two must share a named entity
    (shared_entities): a word like "Court" or "House" is not one."""
    skip = {id(o) for o in exclude} | {id(p)}
    mine, mine_h = _topic_words(p), _topic_words(p, True)
    scored = []
    for o in rows:
        if id(o) in skip:
            continue
        same_co = bool(co_of(p)) and co_of(o).lower() == co_of(p).lower() and bool(_entity_key(co_of(p)))
        shared = len(mine & _topic_words(o))
        if not same_co and (shared < 2 or not mine_h & _topic_words(o, True)):
            continue
        if not shared_entities(p, o):
            continue
        scored.append((6 * same_co + shared + (0.5 if topic(o) == topic(p) else 0), o["published"], o))
    scored.sort(key=lambda x: (x[0], x[1]), reverse=True)
    return [o for _, _, o in scored[:n]]


def co_of(p):
    """The company an article is about: the tagged company, else the first logo name the headline carries."""
    return ((p.get("company") or "").strip() or next((n for n in p.get("logo_names") or [] if n), "")).strip()


def more_on(p, name, rows):
    """True when "More on <name>" leads somewhere: the name is in the text a reader sees on this page, and the search the link
    opens (headline, summary, company) finds at least two other articles."""
    n = name.lower()
    own = " ".join([p["headlines"][0], p.get("dek") or "", p.get("body") or ""]).lower()
    if n not in own:
        return False
    return sum(1 for o in rows if o is not p and n in " ".join([o["headlines"][0], o.get("dek") or "", o.get("company") or ""]).lower()) >= 2


def ticker_html(t):
    """"NASDAQ: NVDA" as a link to Google Finance; plain text for an exchange the desk has no Google code for.
    Never a price: the page names the listing and nothing else."""
    text = desk.R.T.entities.ticker_text(t)
    if not text:
        return ""
    url = desk.R.T.entities.google_finance_url(t)
    return (f'<a class="tk" href="{E(url)}" rel="nofollow noopener">{E(text)}</a>' if url
            else f'<span class="tk">{E(text)}</span>')


def ticker_of(p):
    """The post's ticker, only while it still belongs to the company the page names and the table proves it is that company's."""
    if not p.get("company") or p.get("company") != co_of(p):
        return None
    return desk.R.T.entities.proven(p["company"], p.get("ticker"))


def infer_companies(rows):
    """Give an article with no company tag the company its headline names, when that name is one the desk has tagged on another article
    (an article on Nvidia's results with no tag left /c/nvidia/ two articles short). Names that are plain English words are left alone,
    and only the headline counts. Returns how many articles were assigned."""
    known = {}
    for p in rows:
        n = co_of(p)
        if len(n) >= 4:
            known.setdefault(n.lower(), n)
    n_set = 0
    for p in rows:
        if co_of(p):
            continue
        hit = next((n for n in sorted(known.values(), key=len, reverse=True)
                    if re.search(rf"(?<![\w]){re.escape(n)}(?![\w])", p["headlines"][0]) and not views.english(n)), None)
        if hit:
            p["company"] = hit
            n_set += 1
    return n_set


def co_slug(name):
    """The address part for a name, letters transliterated first: "Pedro Sánchez" is pedro-sanchez, not pedro-s-nchez."""
    import unicodedata
    # lower case first: "Ørsted" was "rsted", since only the small ø had a replacement
    low = name.lower()
    plain = unicodedata.normalize("NFKD", low.replace("ß", "ss").replace("ø", "o").replace("æ", "ae").replace("đ", "d").replace("ł", "l"))
    return re.sub(r"[^a-z0-9]+", "-", plain.encode("ascii", "ignore").decode().lower()).strip("-")


def old_slug(name):
    """The address a name had before transliteration (accented letters dropped), so the old page can point to the new."""
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")


def mentions(name, p):
    """True when the headline or summary names `name` as a whole word, in its own capitals: the article is about it. A name
    in the report only is a passing mention (QA 2026-11-30: a Kim Jong Un story on /p/donald-trump/), and gets no listing."""
    text = " ".join([p["headlines"][0], p.get("dek") or ""])
    return bool(re.search(rf"(?<![\w-]){re.escape(name)}(?![\w-])", text))


# The writer's company tag also holds what a story is about when it is no company: a legislature, a country, a party, a central bank.
# They are subjects, not companies: /week/ ranked "House" and "Estonia" under "Companies ranked by how many articles named them"
# and each had a /c/ page (2026-12-02). A country that carries a ticker or a logo on one of its stories is still taken as the company
# ("Iceland" the grocer); the rest never is. Central banks are listed by name: "Bank of America" and "Bank of Montreal" are companies.
BODIES = re.compile(r"^(?:the )?(?:house|senate|congress|parliament|white house|kremlin|pentagon|government|cabinet|commons|lords|"
                    r"supreme court|bundestag|knesset|duma|nato|opec|imf|wto|who|ecb|federal reserve|(?:european )?central bank|"
                    r"bank of (?:japan|england|canada|korea|china|france|italy|spain|israel|russia|india|mexico|brazil|"
                    r"thailand|indonesia|international settlements|the philippines)|european (?:union|commission|parliament))$|\b(?:party|coalition|parliament|senate|congress|ministry|"
                    r"government|assembly|legislature|committee|democrats|republicans)$|"
                    # tagged as a company on posts, listed under /c/ on 28 Dec 2026: agencies, armed groups, summits, countries
                    r"^(?:cia|fbi|nsa|icc|insee|g7|g20|board of peace|foreign affairs council|national park service|kuomintang|us house|"
                    r"hamas|hezbollah|houthis|niger|south africa|maryland)$", re.I)


def company_like(name, stories=()):
    """False for a tagged name that is a body of state, a party, a central bank or a country, not a company."""
    n = (name or "").strip()
    if BODIES.search(n):
        return False
    resolved = any(p.get("ticker") or p.get("logo_names") for p in stories)
    return resolved or not desk.R.T.entities.PLACES.fullmatch(n)


def companies(rows, minimum=2):
    """{slug: (name, [stories newest first])} for companies with at least `minimum` articles: the articles tagged with the
    company, and (E039) the ones whose headline or summary names it. rows is newest first."""
    by_slug, names = {}, {}
    for p in rows:
        n = co_of(p)
        if n and co_slug(n):
            by_slug.setdefault(co_slug(n), []).append(p)
            names.setdefault(co_slug(n), n)
    for slug in [s for s in names if not company_like(names[s], by_slug[s])]:
        del by_slug[slug], names[slug]
    for slug, name in names.items():
        if len(name) >= 4 and not views.english(name):  # "Apple" the fruit is not, "Meta" the prefix is not checked here
            tagged = {id(p) for p in by_slug[slug]}
            by_slug[slug] = [p for p in rows if id(p) in tagged or mentions(name, p)]
    return {k: (names[k], v) for k, v in by_slug.items() if len(v) >= minimum}


def people(rows, minimum=2, exclude=()):
    """{slug: (name, [stories newest first])} for the people the desk tagged (post "person") who appear in at least
    `minimum` articles, tagged or named in the headline or summary (E039). `exclude`: slugs already taken by a company."""
    names = {}
    for p in rows:
        n = (p.get("person") or "").strip()
        # a full name (one word matches too much) with an address: a name in another script has no letters to make one
        if len(n.split()) >= 2 and co_slug(n) and co_slug(n) not in exclude:
            names.setdefault(co_slug(n), n)
    out = {}
    for slug, name in names.items():
        got = [p for p in rows if (p.get("person") or "").strip() == name or mentions(name, p)]
        if len(got) >= minimum:
            out[slug] = (name, got)
    return out


def link_mentions(html_text, targets, used):
    """The first mention of each name in `targets` ({name: url}) across an article's paragraphs becomes a link to its page.
    html_text is already escaped; `used` collects the names linked so far, so a name is linked once per article."""
    for name, url in sorted(targets.items(), key=lambda kv: -len(kv[0])):
        if name in used:
            continue
        pat = re.compile(rf"(?<![\w-]){re.escape(E(name))}(?![\w-])")
        parts = re.split(r"(<a\b.*?</a>)", html_text, flags=re.S)  # never inside a link made for a longer name
        for i, part in enumerate(parts):
            if not part.startswith("<a") and pat.search(part):
                parts[i] = pat.sub(lambda m: f'<a class="ent" href="{url}">{m.group(0)}</a>', part, count=1)
                used.add(name)
                break
        html_text = "".join(parts)
    return html_text


def feeds_scanned():
    """Working feeds in sources.json: the count the desk fetches every run."""
    try:
        return len(json.loads((desk.HERE / "sources.json").read_text()).get("working", []))
    except (OSError, ValueError):
        return 0


def desk_counts(rows):
    """Live figures for the how-it-works page and the per-story panel, from what is on the site now."""
    rooms = {o.lower() for p in rows for o in outlets.newsrooms(p)}
    return {"feeds": feeds_scanned(), "newsrooms": len(rooms), "stories": len(rows),
            "three_plus": sum(1 for p in rows if coverage(p) >= 3), "companies": len(companies(rows, 1)),
            "photos": sum(1 for p in rows if p.get("credit"))}


def figure_stated(p):
    """The post's figure, when the headline or the dek states it; else "". A figure the text does not state is never set large."""
    fig = (p.get("figure") or "").strip()
    return fig if fig and any(desk._in_text(fig, t) for t in (p["headlines"][0], p.get("dek") or "")) else ""


def number_box(p):
    """"The number": the figure the post carries, set large with the dek sentence that states it. Not when the headline
    already carries it (the box would only repeat the headline), and never a figure the text does not state."""
    fig = (p.get("figure") or "").strip()
    if not fig or desk._in_text(fig, p["headlines"][0]):
        return ""
    dek = p.get("dek") or ""
    if desk._in_text(fig, dek):
        return (f'<aside class="numbox" aria-labelledby="nb"><h2 id="nb">The number</h2><p class="big">{E(fig)}</p>'
                f'<p class="ncap">{E(dek)}</p></aside>')
    return ""


def how_made(p, counts):
    """One short disclosure line that opens into the per-article panel: what the desk read and which fixed checks the text
    passed. Every published article has passed them (copy.verify and desk.audit run before a post is queued and again before it
    is published). The panel is the same on every article, so it stays closed: readers who want it open it."""
    rooms = outlets.newsrooms(p)
    fig = (p.get("figure") or "").strip()
    checks = ["Numbers: each one appears in the source text."
              + (f" The figure {fig} is stated in the text." if figure_stated(p) else ""),
              "Sentences: each is compared with the source text, and any that is mostly absent from it is rejected.",
              "Photo: " + ("licensed for reuse, with the credit shown." if p.get("credit") else "none on this article."),
              "Audit: topic, photo, hashtags and stock phrases."]
    return (f'<details class="made"><summary>Written by AI from the sources listed and checked by code. <span class="how">How it was made</span></summary><div class="made-body">'
            f'<p>An AI model wrote it from the text of {len(rooms)} newsroom{"" if len(rooms) == 1 else "s"}{", plus the primary sources listed under Primary sources," if p.get("context") else ""} and had no other input. '
            f'Code checked it before it went up.</p>'
            f'<dl><dt>Feeds scanned</dt><dd>{counts["feeds"]} feeds, every 30 minutes</dd>'
            f'<dt>Newsrooms used</dt><dd>{E(", ".join(rooms)) or "none listed"}</dd>'
            f'<dt>Checks passed</dt><dd><ul>{"".join(f"<li>{E(c)}</li>" for c in checks)}</ul></dd></dl>'
            f'<p><a href="{BASE}/how-it-works/">How the desk works</a> · <a href="{BASE}/standards/">Standards</a> · '
            f'<a href="{report_link(p)}" rel="noopener nofollow">Report an error</a></p></div></details>')


def process_line(p):
    """The visible authorship line under the sources: who wrote the article (an AI model, not a person), from whose
    reporting, what checked it, and where the standards and the corrections are. It says the same as the JSON-LD author and
    publisher (BoardRead, the Organization) and as the standards page."""
    n = len(outlets.newsrooms(p))
    if not n:
        return ""
    return (f'<p class="process"><b>Written by an AI model</b> from the reporting of the {"newsroom" if n == 1 else f"{n} newsrooms"} '
            f'named above. Code checked every number against the source. '
            f'<a href="{BASE}/about/">About</a> · <a href="{BASE}/standards/">Editorial standards</a> · '
            f'<a href="{BASE}/corrections/">Corrections</a></p>')


def added_line(p, rows=None):
    """What BoardRead added to the newsrooms' report, above the fold: the contribution the desk stored on the post (a figure
    from a primary source, the official series, an earlier BoardRead report, or the checked "why it matters" line), with
    its named source. Nothing when the post carries none: the line is never made up here."""
    from . import contribution
    c = contribution.stored(p)
    if not c:
        return ""
    # an earlier BoardRead report is linked only while its page is on this build: 2026-12-07-1227-7 linked /s/2026-12-02-1446-4/,
    # which answered 404, and the nightly browser check was red four nights on it
    own = re.fullmatch(re.escape(SITE) + r"/s/([^/]+)/?", c.get("url") or "")
    gone = bool(own and rows is not None and own.group(1) not in {r["id"] for r in rows})
    src = (f' <a href="{E(c["url"])}" rel="noopener" target="_blank">{E(c["source"])}</a>' if c.get("url") and c.get("source") and not gone else "")
    return f'<p class="added"><b>{E(c["label"])}.</b> {E(c["text"].strip())}{src}</p>'


def story(p, rows, cos=None, counts=None, ppl=None):
    """One article page. rows is every shown article, newest first; cos is companies(rows), ppl is people(rows)."""
    cos = companies(rows) if cos is None else cos
    counts = counts or desk_counts(rows)
    names = seat_list(p)
    linked = [f'<a href="{E(u)}" rel="nofollow noopener" target="_blank">{E(o)}</a>' if u else E(o) for o, u in names]
    outlets_line = (", ".join(linked[:-1]) + " and " + linked[-1]) if len(linked) > 1 else (linked[0] if linked else "")
    # the sources, as a block under the byline: names and links only, never their text; one newsroom is said to be one
    sources = (f'<p class="srcs"><b>Sources:</b> <span>{outlets_line}</span>' + (' <span class="tag">Single source</span>' if len(names) == 1 else "") + "</p>") if names else ""
    # primary-source facts (growth.enrich): a section built only from them, and each source named by its agency or company
    from . import enrich, promises
    lines = p.get("context") or []
    prim = enrich.primary_sources(lines)
    primary = (f'<p class="srcs prim"><b>Primary sources:</b> <span>' + ", ".join(f'<a href="{E(u)}" rel="noopener" target="_blank">{E(l)}</a>' for l, u in prim)
               + "</span></p>") if prim else ""
    bynum = (f'<section class="bynum" aria-labelledby="bn"><h2 id="bn">{enrich.heading(lines)}</h2><ul>'
             + "".join(f'<li>{E(r["text"])} <a href="{E(r["url"])}" rel="noopener" target="_blank">{E(r["label"])}</a></li>' for r in lines)
             + "</ul></section>") if lines else ""
    insta = f'<p class="reported"><a href="{E(p["permalink"])}" rel="noopener" target="_blank">The post on Instagram &nearr;</a></p>' if p.get("permalink") else ""
    # E039: the first mention of a company or person with a page of their own links to it
    ppl = people(rows, exclude=cos) if ppl is None else ppl
    targets = {**{n: f"{BASE}/c/{s}/" for s, (n, _) in cos.items()}, **{n: f"{BASE}/p/{s}/" for s, (n, _) in ppl.items()}}
    used = set()
    prov = provenance.for_page(p, E, dict(outlets.source_mix(p)))  # growth.provenance: traced figures become buttons
    ph = (lambda f, i, raw, link=lambda h: h: prov.html(f, i, raw, link)) if prov else (lambda f, i, raw, link=lambda h: h: link(E(raw)))
    paras = "".join(f"<p>{ph('b', i, x, lambda h: link_mentions(h, targets, used))}</p>" for i, x in enumerate((p.get("body") or "").split("\n")) if x.strip())
    alt = photo_alt(p)
    fig = (f'<figure>{pic(p, eager=True, ratio="16/9", alt=alt)}'
           f'<figcaption class="meta">{credit_html(p)}</figcaption></figure>') if p.get("_hires") else ""
    # Older and Newer stay inside the article's own section: a step to the next story is a step to a story of the same kind
    same = [o for o in rows if topic(o) == topic(p)]
    i = same.index(p)
    newer, older = (same[i - 1] if i > 0 else None), (same[i + 1] if i + 1 < len(same) else None)
    rel = related(p, rows, exclude=[o for o in (newer, older) if o])
    more = (f'<section class="related" aria-labelledby="rel"><h2 id="rel">Related news</h2><ul>'
            + "".join(f'<li><a href="{href(o)}"><span class="h-s">{E(o["headlines"][0])}</span>{meta(E(topic(o)), t_tag(o))}</a></li>' for o in rel) + "</ul></section>") if rel else ""
    if not rel:  # nothing is about the same thing: the newest of the section, headline and time only, under the section's own name
        newest = [o for o in same if o is not p and o is not older and o is not newer][:3]
        if newest:
            more = (f'<section class="related more" aria-labelledby="rel"><h2 id="rel"><a href="{BASE}{topic_path(topic(p))}">More in {E(topic(p))}</a></h2>'
                    f'<div class="latest">{views.latest_list(newest)}</div></section>')
    nav = "".join(f'<a href="{href(o)}" rel="{r}"><span class="kick">{k}</span><span class="h-s">{E(o["headlines"][0])}</span></a>'
                  for o, r, k in ((older, "prev", "&larr; Older"), (newer, "next", "Newer &rarr;")) if o)
    prevnext = f'<nav class="prevnext{"" if older and newer else " one"}" aria-label="More news">{nav}</nav>' if nav else ""
    image = f"{BASE}/og/{p['id']}.jpg" if p.get("_og") else None
    name = co_of(p)
    company = ""
    if name:
        if co_slug(name) in cos:
            # the whole phrase is the link: "Apple" alone was a 36 px target on a phone (webcheck, 2026-11-30)
            company = f'<span><a href="{BASE}/c/{co_slug(name)}/">About {E(name)}</a></span>'
        elif more_on(p, name, rows):  # a search that finds nothing else is a dead end, and a name the text never uses is unexplained
            company = f'<span><a href="{BASE}/search/?q={urllib.parse.quote(name)}" rel="nofollow">More on {E(name)}</a></span>'
        if ticker_of(p):
            company += f"<span>{ticker_html(ticker_of(p))}</span>"
    ctx = markets.context_for(p, MARKETS, BASE)
    notes = "".join(f'<aside class="corr" role="note"><b>Corrected</b> <time datetime="{iso(c["time"])}">{when(c["time"])}</time>. '
                    f'{E(correction_text(c))}</aside>' for c in CORRECTIONS.get(p["id"], []))
    if ups := p.get("updates"):  # a newer number, not a correction: the time is shown, the earlier text stays on the record
        notes = f'<p class="corr">Updated <time datetime="{iso(ups[-1]["at"])}">{when(ups[-1]["at"])}</time></p>' + notes
    body = f"""<article class="art">
<header class="art-head"><a class="kick" href="{BASE}{topic_path(topic(p))}">{E(topic(p))}</a>
<h1>{ph('h', 0, p['headlines'][0])}</h1>{f'<p class="dek">{ph("d", 0, p["dek"])}</p>' if (p.get("dek") or "").strip() else ""}
<div class="mt art-meta"><span class="by">By <a href="{BASE}/about/">BoardRead</a></span><time datetime="{iso(p['published'])}">{when(p['published'])}</time><span>{cover(p)}</span>{company}</div>{sources}{primary}{process_line(p)}{added_line(p, rows)}{notes}{history.badge(p, BASE)}</header>
{fig}
<div class="art-body">{f'<section class="happened" aria-labelledby="wh"><h2 id="wh" class="lab">What happened</h2><div class="body">{paras}</div></section>' if paras else ""}{bynum}{prov.notes() if prov else ""}{diff.box(p)}
{how_made(p, counts)}
<div class="reportedby">{insta}</div>
{ctx}{number_box(p)}{promises.article_block(p, rows)}{explainers.links_html(explainers.for_story(p), BASE)}
{share_links(p)}</div>
{ad_slot("article")}{more}{prevnext}{join_prompt()}</article>"""  # the Telegram box once, after Related (design audit 2026-11-30)
    crumbs = {"@context": "https://schema.org", "@type": "BreadcrumbList", "itemListElement": [
        {"@type": "ListItem", "position": 1, "name": NAME, "item": SITE + "/"},
        {"@type": "ListItem", "position": 2, "name": topic(p), "item": f"{SITE}{topic_path(topic(p))}"},
        {"@type": "ListItem", "position": 3, "name": clip(p["headlines"][0], 110)}]}
    # no dek: the first sentence of the report, then the headline, so no page goes out without a description
    desc = (p.get("dek") or "").strip() or next((x for x in (p.get("body") or "").split("\n") if x.strip()), "") or p["headlines"][0]
    return page(tab_title(p["headlines"][0]), body, desc, f"/s/{p['id']}/", image, "article",
                [article_ld(p, image), crumbs], p["headlines"][0], active=topic(p).lower(), noindex=not indexable(p), ads=True,
                **(prov.assets() if prov else {}))


# ---------------------------------------------------------------- feeds

def rss(title, link, items, self_path="/feed.xml"):
    """items: (title, url, pubDate, description, extra) where extra may carry category, image (site path) and image_bytes."""
    def one(t, u, d, desc, extra):
        pic_ = extra.get("image")
        return (f'<item><title>{E(t)}</title><link>{E(u)}</link><guid isPermaLink="true">{E(u)}</guid><pubDate>{d}</pubDate>'
                f"<description>{E(desc)}</description>"
                + (f"<category>{E(extra['category'])}</category>" if extra.get("category") else "")
                + f"<dc:creator>{NAME}</dc:creator>"
                + (f'<enclosure url="{E(ORIGIN + pic_)}" length="{extra.get("image_bytes", 0)}" type="image/jpeg"/>'
                   f'<media:content url="{E(ORIGIN + pic_)}" medium="image" type="image/jpeg" width="{OG_W}" height="{OG_H}"/>' if pic_ else "")
                + "</item>")
    return ('<?xml version="1.0" encoding="UTF-8"?><rss version="2.0" xmlns:dc="http://purl.org/dc/elements/1.1/" '
            'xmlns:media="http://search.yahoo.com/mrss/" xmlns:atom="http://www.w3.org/2005/Atom">'
            f'<channel><title>{E(title)}</title><link>{E(link)}</link><description>{TAGLINE}</description>'
            f'<atom:link href="{E(SITE + self_path)}" rel="self" type="application/rss+xml"/>'
            f"<language>en</language><lastBuildDate>{datetime.now(timezone.utc).strftime('%a, %d %b %Y %H:%M:%S +0000')}</lastBuildDate>"
            f"{''.join(one(*i) for i in items)}</channel></rss>")


def urlset(rows):
    """Sitemap protocol: https://www.sitemaps.org/protocol.html. A row's lastmod is "" for a page with no honest date (Google ignores
    lastmod once it learns a site's values do not match the pages' changes), which leaves the tag out."""
    return ('<?xml version="1.0" encoding="UTF-8"?><urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'
            + "".join(f"<url><loc>{E(u)}</loc>{f'<lastmod>{m}</lastmod>' if m else ''}</url>" for u, m in rows) + "</urlset>")


def news_sitemap(rows, now):
    """Google News sitemap, only articles from the last 48 hours:
    https://developers.google.com/search/docs/crawling-indexing/sitemaps/news-sitemap"""
    recent = [p for p in rows if now - dt(p["published"]) <= timedelta(hours=48) and indexable(p)]
    return ('<?xml version="1.0" encoding="UTF-8"?><urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9" '
            'xmlns:news="http://www.google.com/schemas/sitemap-news/0.9">'
            + "".join(f"<url><loc>{E(f'{SITE}/s/{p['id']}/')}</loc><news:news><news:publication><news:name>{NAME}</news:name>"
                      f"<news:language>en</news:language></news:publication><news:publication_date>{iso(p['published'])}</news:publication_date>"
                      f"<news:title>{E(p['headlines'][0])}</news:title></news:news></url>" for p in recent)
            + "</urlset>")


def search_index(rows):
    return json.dumps([{"headline": p["headlines"][0], "dek": p.get("dek", ""), "topic": topic(p), "date": iso(p["published"]),
                        "url": href(p), "company": p.get("company", ""), "sources": ", ".join(p.get("sources") or [])}
                       for p in rows], ensure_ascii=False, separators=(",", ":"))


# ---------------------------------------------------------------- static pages

def contact_lines():
    mail = desk.CONFIG.get("contact_email")
    parts = [f'<li>By email: <a href="mailto:{E(mail)}">{E(mail)}</a></li>'] if mail else []
    parts.append(f'<li>Corrections and tips in public: <a href="{CONTACT_ISSUES}" rel="noopener">open an issue on GitHub</a>.</li>')
    parts += [f'<li>Direct message on <a href="{E(a["url"])}" rel="me noopener">{E(a["name"])}</a>.</li>'
              for a in accounts() if a["name"] in ("Instagram", "Bluesky", "Telegram")]
    return "".join(parts)


# Google's "Preferred sources" (developers.google.com/search/docs/appearance/preferred-sources): a plain link to Google's own page, so
# the site loads nothing from Google. Only a domain-level site is eligible, so a site served from a path gets no link.
# The deeplink format re-read 2026-11-30 at that page ("Deeplink implementation"); its JavaScript button would need Google's
# script, which the CSP and the privacy page rule out.
PREFERRED_URL = f"https://www.google.com/preferences/source?q={urllib.parse.urlsplit(SITE).netloc}"


def preferred_line():
    """The article footer's one line pointing at Google's preferred-source page; nothing on a path-served site."""
    return (f'<p class="pref"><a href="{E(PREFERRED_URL)}" rel="noopener" target="_blank">Add BoardRead as a preferred source on Google</a></p>'
            if not BASE else "")


def about_page():
    PREFERRED = (f'<p>On Google, you can <a href="{E(PREFERRED_URL)}" rel="noopener">add BoardRead as a preferred source</a> '
                 f'to see its stories more often in Top Stories.</p>\n' if not BASE else "")
    follow = "".join(f', <a href="{E(tg_invite("site-about") if a["name"] == "Telegram" else a["url"])}" rel="me noopener">{E(a["name"])}</a>'
                     for a in accounts())
    return pagehead("About BoardRead", "Business news written by AI, with every source linked.") + f"""<div class="prose">
<p>BoardRead covers markets, the economy, politics, world affairs, technology and AI. Every story links to the original reporting.</p>
<h2>How it works</h2>
<ol class="steps">
<li><div><b>Read.</b> Every 30 minutes the desk fetches {feeds_scanned()} feeds from newsrooms and research labs.</div></li>
<li><div><b>Rank.</b> Coverage of one event becomes one article. Only articles above a fixed importance bar and under a day old go on.</div></li>
<li><div><b>Write.</b> An AI model writes a short report from the text of the sources, with no other input and no tools.</div></li>
<li><div><b>Check.</b> Code checks the text before anything is public. Every number must appear in the source. Commentary is rejected. Violence, abuse and death are skipped, with the two exceptions on the standards page.</div></li>
<li><div><b>Publish.</b> Each article names its newsrooms and links to them. Photos are licensed and credited.</div></li>
</ol>
<h2>Limits</h2>
<p>BoardRead does no original reporting. Its articles summarise named newsrooms and say which. Opinion and speculation are not published.</p>
<h2>Follow</h2>
<p>BoardRead is on <a href="{BASE}/feed.xml">RSS</a> (the latest 50, no Sport){follow}. Sport has <a href="{BASE}/sport/feed.xml">its own feed</a>, and so does every section and company. The <a href="{BASE}/follow/">Follow page</a> says what each channel sends.</p>
{PREFERRED}<h2>Daily email</h2>
{signup_form("about")}
<p>BoardRead is run by <a href="{FOUNDER["url"]}">{OPERATOR["name"]}</a>.</p>
<p>See the <a href="{BASE}/standards/">editorial standards and corrections policy</a>, the <a href="{BASE}/contact/">contact page</a> and the <a href="{BASE}{LEGAL['impressum']}">Impressum</a>.</p>
</div>"""


def standards_page():
    return pagehead("Editorial standards and corrections", "What an article promises. What happens when it is wrong.") + f"""<div class="prose">
<h2>Standards</h2>
<ul>
<li><b>Sources are named and linked.</b> Every article lists its newsrooms and links to each original.</li>
<li><b>AI writes each article.</b> An AI model writes it from the source text. Code checks it before publishing: every number must appear in the source, and commentary is rejected. Each article says it was written by an AI model.</li>
<li><b>No original reporting.</b> BoardRead summarises named reporting and has no anonymous sources of its own.</li>
<li><b>Photos are credited.</b> Images are licensed and credited under the picture. A photo shows the topic. A photo may not show the event.</li>
<li><b>Logos are their owners' marks.</b> A company logo is used only from a public-domain source or the company's own press kit, with the source kept on record, and never on a story about a lawsuit, a death, fraud or layoffs. BoardRead is not affiliated with, endorsed by or sponsored by any company whose name or logo appears here.</li>
<li><b>Times are UTC.</b></li>
<li><b>Topics we skip.</b> The desk skips violence, abuse and death. The death of a public figure is reported as news. A war, disaster, accident or political event is reported when four or more newsrooms carry it. That second exception never covers suicide, sexual or domestic violence, a crime against a private person or its trial, or a child as the victim of a crime.</li>
</ul>
<h2>Corrections</h2>
<p>Every fix and withdrawal is on the <a href="{BASE}/corrections/">corrections page</a>. {count_line()} If an article gets a fact, name or number wrong, send the link and the correct information. We check the source first. If the source disagrees with the article, the article is corrected or withdrawn. If the source was corrected, the article follows.</p>
<ul>{contact_lines()}</ul>
<h2>Who is responsible</h2>
<p>The operator named in the <a href="{BASE}{LEGAL['impressum']}">Impressum</a> is responsible for the site and for what the desk writes.</p>
</div>"""


def impressum_page():
    o = OPERATOR
    addr = f'{E(o["name"])}<br>{E(o["street"])}<br>{E(o["city"])}<br>{E(o["country"])}'
    return pagehead("Impressum", "Legal notice.") + f"""<div class="prose">
<h2>Information pursuant to § 5 DDG</h2>
<p>{addr}<br>Contact: <a href="mailto:{E(o["email"])}">{E(o["email"])}</a></p>
<h2>Responsible for the content pursuant to § 18 Abs. 2 MStV</h2>
<p>{E(o["name"])}, address as above.</p>
<h2>How the articles are made</h2>
<p>BoardRead articles are written by an AI system from the reporting of the newsrooms named on each article, and checked by code before publishing: every number must appear in the source. No person reviews each article before it goes up. Errors are corrected once reported: <a href="{BASE}/standards/">standards and corrections</a>.</p>
<h2>Consumer dispute resolution</h2>
<p>I am neither obliged nor willing to take part in dispute resolution proceedings before a consumer arbitration board (§ 36 VSBG).</p>
<h2>Links and sources</h2>
<p>Every article links to the reports it is based on. Those pages are not under my control.</p>
<h2>Copyright</h2>
<p>The text and design of BoardRead are mine unless marked otherwise. Photos and footage carry their author and licence beneath them. Market data shows its source: ECB, U.S. Treasury, U.S. EIA, World Bank. Crypto prices: <a href="{markets.CMC_HOME}" rel="noopener">{markets.CMC_CREDIT}</a>.</p>
</div>"""


# the privacy page's own words while ads are off; growth.adsense swaps in the ADS_ texts below
NOT_DO = '<p>No analytics. No advertising. No tracking pixel, no embeds, no social buttons that load anything (the share buttons are plain links and send nothing until you click one). The site sets no cookies and has no cookie banner. Fonts, photos and scripts all come from boardread.news itself. Opening a page does not send your address to Google or anyone else, and every request a page makes goes to boardread.news, except the email signup form, which sends nothing until you submit it (see Email signup below). I checked this by loading the front page, an article, the games, search and the numbers page and listing every request.</p>'
OTHERS_END = "<p>Links in articles lead to the newsrooms' own sites, which have their own policies. Nothing is sold, and nothing here is used to profile you.</p>"
# growth.adsense: what changes once the front page and articles carry Google ads. What Google requires a site to disclose
# (support.google.com/adsense/answer/1348695) and the revocation link AdSense adds by itself (answer/14852903), both read 2026-12-01.
ADS_PRIVACY_DATE = "1 December 2026"
GOOGLE_PARTNER_SITES = "https://policies.google.com/technologies/partner-sites"
GOOGLE_AD_SETTINGS = "https://adssettings.google.com/"
ADS_NOT_DO = ("<p>No analytics. No tracking pixel, no embeds, no social buttons that load anything (the share buttons are plain links and "
              "send nothing until you click one). BoardRead itself sets no cookies. Fonts, photos and scripts come from boardread.news itself, "
              "except Google's ad code on the front page and on articles (see Advertising below). The games, the legal pages and this page "
              "load nothing from Google.</p>")
ADS_SECTION = ("<h2 id=\"advertising\">Advertising</h2>"
               "<p>The front page and articles show ads from Google AdSense, run by Google Ireland Limited, Gordon House, Barrow Street, "
               "Dublin 4, Ireland. Opening one of those pages makes your browser load Google's ad code, so Google receives your IP address, "
               "the page address and information about your browser.</p>"
               "<p>Google and its partners use cookies and similar technologies to show ads, to measure them and to prevent fraud. Third-party "
               "vendors, including Google, use cookies to serve ads based on your earlier visits to this and other sites, if you allow it.</p>"
               "<p>In the EEA, the UK and Switzerland, Google shows a consent message before that. What Google and its partners may store on "
               "your device and use is up to your choices in that message (Art. 6 (1)(a) GDPR, § 25 (1) TDDDG). Under \"Manage options\" it "
               "lists the partners, with a link to each one's own policy. You can change or withdraw your choice at any time with the "
               "\"Privacy and cookie settings\" link that Google adds to the pages with ads.</p>"
               f"<p>How Google handles this data: <a href=\"{GOOGLE_PARTNER_SITES}\" rel=\"noopener\">How Google uses information from sites or "
               f"apps that use our services</a>. You can turn off personalised ads from Google in its <a href=\"{GOOGLE_AD_SETTINGS}\" "
               "rel=\"noopener\">ad settings</a>. Google LLC in the United States is certified under the EU-U.S. Data Privacy Framework "
               "(Art. 45 GDPR). AdSense shows me totals only, such as page views, clicks and earnings, and nothing about you.</p>")
ADS_PARTY = "<li><b>Google:</b> the ads on the front page and articles, and the consent message that comes with them (above).</li>"
ADS_OTHERS = ("<p>Links in articles lead to the newsrooms' own sites, which have their own policies. BoardRead sells nothing about you. "
              "What Google's ads do is described under Advertising above.</p>")


def privacy_page():
    o = OPERATOR
    # only when such a link exists: until the bot may make them, every place uses the plain public channel address
    named = any(tg_invite(p).startswith("https://t.me/+") for p in (desk._load(desk.STATE / "telegram-invites.json", {}).get("links") or {}))
    telegram = ("<p>The Telegram links on articles, the front page and the About page are separate Telegram invite links, one per place. Inside Telegram, the channel's admins can see how many people joined through each link and which accounts they were, as Telegram shows for any channel. The site and the program that runs it read and store none of this.</p>" if named
                else "<p>The Telegram links on this site open the public channel address. They carry no label that says which page you came from.</p>")
    ads = ads_on()
    imp = f'<a href="{BASE}{LEGAL["impressum"]}">Impressum</a>'
    return pagehead("Privacy", "What this site does with your data, and what the Google ads on it do." if ads else "What this site does with your data. Short version: almost nothing.") + f"""<div class="prose">
<p>Last updated {ADS_PRIVACY_DATE if ads else "30 November 2026"}.</p>
<h2>Who is responsible</h2>
<p>{E(o["name"])}, {E(o["street"])}, {E(o["city"])}, {E(o["country"])}. Email: <a href="mailto:{E(o["email"])}">{E(o["email"])}</a>. Write to that address about anything on this page. There is no data protection officer; a site of this size does not need one. (Art. 4 No. 7 and Art. 13 (1)(a) GDPR.) The full details are in the {imp}.</p>
<h2>What this site does not do</h2>
{ADS_NOT_DO if ads else NOT_DO}
{ADS_SECTION if ads else ""}<h2>Hosting</h2>
<p>BoardRead is served by GitHub Pages, run by GitHub, Inc., 88 Colin P. Kelly Jr. Street, San Francisco, CA 94107, USA. GitHub documents that <a href="https://docs.github.com/en/pages/getting-started-with-github-pages/about-github-pages" rel="noopener">when a GitHub Pages site is visited, the visitor's IP address is logged and stored for security purposes</a>. I never see those logs. The reason is having a website that stays up and is safe from abuse (Art. 6 (1)(f) GDPR). GitHub is in the United States and is certified under the EU-U.S. Data Privacy Framework (Art. 45 GDPR); see the <a href="https://docs.github.com/en/site-policy/privacy-policies/github-general-privacy-statement" rel="noopener">GitHub Privacy Statement</a>. Subscribing to the RSS feeds is an ordinary request and is logged the same way.</p>
<h2>What your browser remembers</h2>
<p>BoardRead writes a few small items to your browser's local storage. None of it is a cookie, none of it is ever sent anywhere, and I cannot read it. Clear your site data and it is gone.</p>
<ul>
<li><b>br:theme</b>: "light" or "dark", after you press the theme button.</li>
<li><b>Only if you install BoardRead as an app</b> (Add to Home Screen, Install): a cache with the site's own styles, scripts, fonts and icons and the last front page you opened, so the app opens without a network. In a browser tab nothing is cached. Uninstall the app or clear the site data to remove it.</li>

<li><b>tickerflip:v1, topfloor:v1, ftf:v1</b>: your results and streak in each daily game.</li>
<li><b>br:play</b>: which of the day's games you finished and your score in each, by date, so the Play page, the front page and each game's end screen can show "Done", your day streak and the game to play next. Written when you finish a game; the last 60 days you played are kept, older ones are removed. Stored on the basis of § 25 (2) no. 2 TDDDG: it is strictly necessary for the game function you asked for.</li>
<li><b>tickerflip:misses, topfloor:misses</b>: your last wrong guesses (up to 200), so the game can say which ones you got wrong before.</li>
<li><b>tickerflip:sound, topfloor:sound, ftf:sound, boardread:hc</b>: sound on or off, and high-contrast colours in the games, after you set them (an older <b>tickerflip:hc</b> is still read).</li>
</ul>
<p>Sharing a game result copies text with your score and a link ending <b>?utm_source=share</b> to your clipboard. Links BoardRead posts on social media can end in <b>utm_source=&lt;platform&gt;</b>. Nothing on this site reads those labels.</p>
{telegram}
<h2 id="email-signup">Email signup</h2>
<p>If you sign up for the daily email, the form sends your address to Buttondown, which keeps the list and sends the email for me under its own <a href="{BUTTONDOWN_PRIVACY}" rel="noopener">privacy policy</a>. The legal basis is your consent (Art. 6 (1)(a) GDPR). Every email has an unsubscribe link; using it stops the emails. BoardRead keeps the address nowhere else.</p>
<h2>Contact</h2>
<p>If you email me, I get your email address and what you write. It stays in my mailbox while the conversation lasts and as long afterwards as the law requires (Art. 6 (1)(b) and (f) GDPR). If you open an issue on the project's GitHub page, your GitHub name and text are public on GitHub, which handles them under its own privacy statement.</p>
<h2>Social accounts and the SOURCE message</h2>
<p>BoardRead posts on Instagram, Threads, Facebook, Bluesky, Telegram and YouTube. Each platform is the controller of its own data about you, under its own privacy policy: Meta (Instagram, Threads, Facebook), Bluesky, Telegram and Google (YouTube). On Threads, Facebook, Bluesky, Telegram and YouTube BoardRead only publishes and counts totals (likes, replies, views, subscribers). It does not read or store your comments, replies or names there.</p>
<p>Instagram is different. Some posts say "Comment SOURCE and we'll DM the links". A program that runs every five minutes reads the comments under posts from the last seven days through Meta's API. Because the data comes from Meta and not from you, this is the information that Art. 14 GDPR requires:</p>
<ul>
<li><b>What is processed:</b> each comment's text, its author's Instagram username, its ID and its time.</li>
<li><b>If your comment contains the word SOURCE:</b> the program sends you one direct message with the article's headline, its link and the link to this page, and posts one short public reply in the thread saying the links went to your DMs. It sends one message per comment.</li>
<li><b>Any other comment</b> may get a short public reply written by an AI model. To write it, the comment text (up to 600 characters) and the post's caption are sent to Anthropic, PBC through its API. The reply is checked by code before it is posted. Spam, hostile and off-topic comments get no reply, and at most 20 such replies are posted a day.</li>
<li><b>Purpose and legal basis:</b> answering a reader's comment, and for SOURCE, sending what was asked for. The basis is Art. 6 (1)(f) GDPR: it is my interest in answering readers, and it is what a person who comments SOURCE is asking for.</li>
<li><b>What BoardRead keeps:</b> your username and your comment text are used while the program runs and are not saved. What is saved is a mark for each comment it has answered, so that it never answers one comment twice: a keyed hash of the comment ID, with the date, in a file in the project's public GitHub repository. A mark is deleted after 14 days. Before 27 November 2026 that file held the plain comment IDs, and earlier versions of it remain in the repository's history. The public run log shows only the first eight characters of the mark. The comment, the public reply and the DM stay on Instagram until you or Meta delete them.</li>
<li><b>Recipients:</b> Meta Platforms Ireland, which runs Instagram and the API; GitHub, which stores the mark and runs the program; Anthropic, for the comments described above and nothing else.</li>
<li><b>Nothing is decided about you automatically</b> in a way that affects you legally, and there is no profiling.</li>
</ul>
<h2>Your right to object</h2>
<p>You can object at any time to this processing of your comment (Art. 21 GDPR). Delete your comment, or write to <a href="mailto:{E(o["email"])}">{E(o["email"])}</a>, and BoardRead will not process it further. To have a message removed that is already in your inbox, delete it in Instagram. BoardRead cannot delete a DM from your account.</p>
<h2>Other parties</h2>
<ul>
<li><b>Buttondown:</b> the email address you enter in the signup form (above).</li>
<li><b>GitHub:</b> hosting, the project repository and the automation that builds the site (above).</li>
<li><b>Meta:</b> the Instagram, Threads and Facebook APIs (above).</li>
<li><b>Anthropic:</b> the comment text and caption described above, for non-SOURCE comments only. See its <a href="https://www.anthropic.com/legal/privacy" rel="noopener">privacy policy</a>.</li>
{ADS_PARTY if ads else ""}<li><b>IndexNow and Google Search Console:</b> after a deploy, the list of new page addresses goes to IndexNow search engines, and Search Console shows me how Google crawls the site. Neither receives anything about visitors.</li>
</ul>
{ADS_OTHERS if ads else OTHERS_END}
<h2>Your rights</h2>
<p>You can ask what I hold about you (Art. 15 GDPR), have it corrected (Art. 16) or deleted (Art. 17), restrict what I do with it (Art. 18) and receive it in a portable form (Art. 20). Art. 19 obliges me to tell recipients about a correction or deletion. In practice I hold your emails and, for 14 days, a mark of your comment if it was answered. To make a request, write to the address above; I answer within a month.</p>
<p>You can also complain to a supervisory authority (Art. 77 GDPR). For Munich that is the <a href="https://www.lda.bayern.de/" rel="noopener">Bayerisches Landesamt für Datenschutzaufsicht (BayLDA)</a>. How the articles are written is described in the {imp} and on the <a href="{BASE}/standards/">standards page</a>.</p>
</div>"""


def contact_page():
    return pagehead("Contact", "Corrections and tips.") + f"""<div class="prose">
<p>Send the link to the article. Corrections are read first.</p>
<ul>{contact_lines()}</ul>
<p>The operator's details are in the <a href="{BASE}{LEGAL['impressum']}">Impressum</a>.</p>
</div>"""


def search_page():
    return pagehead("Search", "Search every article.") + f"""<div class="searchwrap">
<form class="sbox" role="search" action="{BASE}/search/" method="get" data-index="{BASE}/search.json">
<input type="search" name="q" id="q" placeholder="Search the news" aria-label="Search the news" autocomplete="off" autofocus>
<button type="submit">Search</button></form>
<p class="meta" id="sstatus" role="status" aria-live="polite"></p>
<ol class="hits" id="hits"></ol>
<noscript><p class="empty">Search needs JavaScript. Browse the <a href="{BASE}/latest/">latest articles</a> or the <a href="{BASE}/archive/">archive</a> instead.</p></noscript>
</div>"""


def not_found(rows=()):
    """Old shared links end here: a search box and the newest headlines, no script."""
    rows = list(rows)[:5]
    return pagehead("Page not found", "Try search or the latest news.") + f"""<div class="nf"><form class="sbox" role="search" action="{BASE}/search/" method="get">
<input type="search" name="q" placeholder="Search the news" aria-label="Search the news" autocomplete="off">
<button type="submit">Search</button></form>
{'<section class="latest"><h2 class="sh"><a href="' + BASE + '/latest/">Latest</a></h2>' + views.latest_list(rows) + "</section>" if rows else f'<p><a href="{BASE}/latest/">Latest</a></p>'}</div>"""


def llms_txt(shown, news):
    """/llms.txt (llmstxt.org): what the site is, where its sections, newest articles, standards and feeds are, in under 40 lines."""
    lines = [f"# {NAME}", "", f"> {TAGLINE}. Articles are written by an AI system from the sources named on each one and checked by code before publishing. All times UTC.", "",
             "## Sections"]
    lines += [f"- [{t}]({SITE}{topic_path(t)}): {TOPICS[t]}" if t in TOPICS else f"- [{t}]({SITE}{topic_path(t)})" for t in TOPIC_ORDER]
    lines += ["", "## Latest"] + [f"- [{p['headlines'][0]}]({SITE}/s/{p['id']}/)" for p in news[:6]]
    lines += ["", "## Standards", f"- [About]({SITE}/about/)", f"- [How it works]({SITE}/how-it-works/)",
              f"- [Standards and corrections]({SITE}/standards/)", f"- [Corrections]({SITE}/corrections/)", f"- [Contact]({SITE}/contact/)",
              "", "## Feeds", f"- [RSS]({SITE}/feed.xml)", f"- [Sitemap]({SITE}/sitemap.xml)", f"- [News sitemap]({SITE}/news-sitemap.xml)"]
    return "\n".join(lines) + "\n"


# ---------------------------------------------------------------- build

def put(out, path, html_):
    d = out / path.strip("/")
    d.mkdir(parents=True, exist_ok=True)
    (d / "index.html").write_text(html_)


def collection_ld(title, desc, path, rows=()):
    """A list page for search engines: a CollectionPage, and the articles it lists as an ItemList in the order shown."""
    ld = {"@context": "https://schema.org", "@type": "CollectionPage", "name": title, "description": desc, "url": SITE + path, "inLanguage": "en",
          "isPartOf": {"@type": "WebSite", "name": NAME, "url": SITE + "/"}}
    if rows:
        ld["mainEntity"] = {"@type": "ItemList", "itemListElement": [{"@type": "ListItem", "position": i, "url": f"{SITE}/s/{p['id']}/"} for i, p in enumerate(rows, 1)]}
    return ld


def paged(out, path, rows, title, desc, head, active, aside="", sitemap=None, feed=None, own=None, days=True):
    """A listing at path, one page per PER articles: path, path/page/2/, ... A listing under MIN_HUB rows (except Latest) is noindex and
    out of the sitemap; later pages of a long listing stay indexable with their own canonical (Google no longer reads rel=prev/next)."""
    thin = len(rows) < MIN_HUB and path != "/latest/"
    total = max(1, -(-len(rows) // PER))
    for n in range(1, total + 1):
        here = path if n == 1 else f"{path}page/{n}/"
        rel = {}
        if n > 1:
            rel["prev"] = path if n == 2 else f"{path}page/{n - 1}/"
        if n < total:
            rel["next"] = f"{path}page/{n + 1}/"
        chunk = rows[(n - 1) * PER:n * PER]
        put(out, here, page(title + (f" · page {n}" if n > 1 else "") + " · BoardRead",
                            head + listing(chunk, path, n, total, aside if n == 1 else "", own, days),
                            desc if n == 1 else f"{desc} Page {n} of {total}.", here, active=active, rel=rel, feed=feed, ld=collection_ld(title, desc, here, chunk), reader=True, noindex=thin))
        if sitemap is not None and rows and not thin:
            # the page's own newest article, not the list's: all 35 later pages of /latest/ and the sections carried page 1's date
            # (2026-12-02), which tells Google every one of them changed with every new story
            sitemap.append((SITE + here, iso(max(p["published"] for p in chunk))))


def window(rows, hours=24):
    """Articles within `hours` of the newest one: what "today" means on a site that may be a few hours stale."""
    if not rows:
        return []
    top = dt(rows[0]["published"])
    return [p for p in rows if top - dt(p["published"]) <= timedelta(hours=hours)]


def by_score(rows):
    return sorted(rows, key=lambda p: (p.get("score", 0), p["published"]), reverse=True)


def most_covered(rows, n=5):
    """[(name, slug, articles)] companies ranked by articles in the 7 days up to the newest article, ties by newsrooms behind them."""
    if not rows:
        return []
    top = dt(rows[0]["published"])
    tally, tagged = {}, {}
    for p in rows:
        if top - dt(p["published"]) <= timedelta(days=7) and co_of(p):
            name, slug = co_of(p), co_slug(co_of(p))
            c = tally.setdefault(slug, [name, 0, 0])
            c[1] += 1
            c[2] += coverage(p)
            tagged.setdefault(slug, []).append(p)
    tally = {k: c for k, c in tally.items() if company_like(c[0], tagged[k])}
    return [(c[0], k, c[1]) for k, c in sorted(tally.items(), key=lambda kv: (-kv[1][1], -kv[1][2], kv[1][0]))[:n]]


def covered_list(rows, cos, n=5):
    """The ranking as an ordered list; a company with a page links to it, one without to the search. Only companies named by
    two or more articles count, and the module is left out until three companies qualify: a ranking of ones ranks nothing."""
    ranking = [(name, slug, k) for name, slug, k in most_covered(rows, max(n, 50)) if k >= 2][:n]
    if len(ranking) < 3:
        return ""
    out = []
    for i, (name, slug, k) in enumerate(ranking, 1):
        link = f"{BASE}/c/{slug}/" if slug in cos else f"{BASE}/search/?q={urllib.parse.quote(name)}"
        nofollow = "" if slug in cos else ' rel="nofollow"'
        out.append(f'<li><span class="n" aria-hidden="true">{i}</span><a href="{link}"{nofollow}><span class="h-s">{E(name)}</span>'
                   f'{meta(f"{k} articles this week")}</a></li>')
    return f'<ol class="rank">{"".join(out)}</ol>'


def most_covered_block(shown, cos, n=5):
    lst = covered_list(shown, cos, n)
    return (f'<div class="covered">{sec_head("Most covered this week", f"{BASE}/week/", "All", level=3)}{lst}</div>') if lst else ""


from . import views  # noqa: E402 (imports this module, so only once it is loaded)


def build(out=desk.HERE / "_site", page_cards=False):
    """Write the whole site into `out`. page_cards: also draw the share cards of the pages that are not articles
    (pagecards.py). The command line asks for them; a test that builds a site does not, so it starts no browser for them
    and its pages keep the default image."""
    out = Path(out)
    if out.exists():
        shutil.rmtree(out)
    for d in ("img", "og", "assets"):
        (out / d).mkdir(parents=True)
    from . import pagecards
    pagecards.stop()  # nothing planned by a build that died half way
    if page_cards:
        pagecards.start(out)  # planned as the pages are written, drawn at the end
    shutil.copytree(ASSETS / "fonts", out / "fonts")  # Libre Franklin and its OFL licence
    for f in ASSET_FILES:
        if (ASSETS / f).exists():
            shutil.copy(ASSETS / f, out / "assets" / f)
    global OUT
    OUT = out  # css_bundle writes each page's stylesheet bundle here as pages ask for it
    shutil.copy(ASSETS / "words.txt", out / "assets" / "words.txt")  # the guess list of the word game
    shutil.copy(ASSETS / "words-NOTICE.txt", out / "assets" / "words-NOTICE.txt")
    for f in ("og-default.png", "logo.png", "icon.svg", "favicon.ico", "apple-touch-icon.png", "icon-192.png", "icon-512.png"):  # the preview image of every non-story page, the publisher logo, the favicon
        shutil.copy(ASSETS / f, out / f)
    for f in ASSETS.glob("google*.html"):  # Search Console ownership files; they must stay for the property to stay verified
        shutil.copy(f, out / f.name)
    from . import indexnow
    shutil.copy(ASSETS / f"{indexnow.KEY}.txt", out / f"{indexnow.KEY}.txt")  # proves the IndexNow key belongs to this host
    if (ASSETS / "CNAME").exists():  # the custom domain GitHub Pages serves this site under; added at the cut-over
        shutil.copy(ASSETS / "CNAME", out / "CNAME")
    shown = []
    PHOTOS.clear()
    CORRECTIONS.clear()
    CORRECTIONS.update(load_corrections())
    withdrawn = {i: v[-1] for i, v in CORRECTIONS.items() if any(c.get("withdrawn") for c in v)}
    passed, held = quarantine([p for p in published() if p["id"] not in withdrawn])
    QUARANTINE[:] = held
    for h in held:
        print(f"site: held back {h['id']}: {', '.join(h['reasons'])}")
    for p in passed:
        photo = desk.MEDIA / p["id"] / "photo.jpg"
        if photo.exists() and shows_photo(p):
            resized(photo, out / "img" / f"{p['id']}.jpg", 960)
            resized(photo, out / "img" / f"{p['id']}-t.jpg", 480)  # not thumb.jpg: that one is a crop of the Instagram card, text included
            big, small = out / "img" / f"{p['id']}.jpg", out / "img" / f"{p['id']}-t.jpg"
            at, is_face = focus.for_post(p, photo)
            PHOTOS[p["id"]] = {"dim": focus.jpeg_size(big) or (960, 640), "dim_t": focus.jpeg_size(small) or (480, 320), "focus": at, "face": is_face}
            p["_hires"] = p["_thumb"] = True
        # no photo: the story is a text row. media/<id>/thumb.jpg is a crop of the Instagram card with the headline
        # set into it, so it is never used as a picture on the site (it showed "Global stocks" in a tile)
        shown.append(p)  # an article without any picture still has a page: text is the story
    # the photos again as WebP at four widths, so a phone fetches what it shows (the front page was 836 KB, 2026-11-30)
    with ThreadPoolExecutor(max_workers=6) as pool:
        for p, widths in zip(shown, pool.map(lambda p: webp_set(desk.MEDIA / p["id"] / "photo.jpg", out / "img", p["id"])
                                              if p.get("_hires") else [], shown)):
            if widths:
                PHOTOS[p["id"]]["webp"] = widths
    # every story gets a card: the photo-less ones carry the same headline and meter, so a shared link is never the generic image
    def card(p):
        photo = out / "img" / f"{p['id']}.jpg"  # the photo as the site shows it, so a shared card looks like the site
        photo = photo if photo.exists() else None
        dest = out / "og" / f"{p['id']}.jpg"
        m = PHOTOS.get(p["id"], {})
        ok = share_card(p, photo, dest) or bool(photo and og_image(photo, dest, m.get("focus"), m.get("dim")))
        src = desk.MEDIA / p["id"] / "photo.jpg"
        if photo and src.exists() and not generic_photo(p) and wants_crops(p):  # a stand-in photo is not offered to Google as the article's picture
            p["_crops"] = [n for n, w, h in LD_CROPS if crop_image(src, out / "og" / f"{p['id']}-{n}.jpg", w, h, m.get("focus"), m.get("dim"))]
        return ok
    with ThreadPoolExecutor(max_workers=6) as pool:
        for p, ok in zip(shown, pool.map(card, shown)):
            if ok:
                p["_og"] = True
    # E096: a card Chrome failed to draw among six at once gets one more try on its own, so an article without a photo
    # does not fall back to og-default.png (26 of 162 did in a busy local build on 2026-11-30)
    for p in shown:
        if not p.get("_og") and card(p):
            p["_og"] = True
    if piccache.folder():
        got = piccache.sweep()
        print(f"site: pictures {got['kept']} kept from the last build, {got['made']} drawn")
    global MARKETS
    # DESK_SITE_OFFLINE=1 builds from the last good copy of the rates without touching the network (tests, a plane)
    MARKETS = markets.load(live=os.environ.get("DESK_SITE_OFFLINE") != "1")
    coins = markets.crypto() if os.environ.get("DESK_SITE_OFFLINE") != "1" else None
    if coins:  # read at build time for this build only; never written to state (see markets.CMC_URL)
        MARKETS = {**(MARKETS or {"series": {}}), "crypto": coins}
    sm = []
    # Business stays the core: the front page, Latest, the brief, the feeds and every view are made from `news`; sport has
    # its own block on the front page, its own section page and feed, and appears in the archive, search and sitemap.
    infer_companies(shown)
    news = [p for p in shown if not is_sport(p)]
    sport = [p for p in shown if is_sport(p)]
    desc = "Markets, economy, politics, world, tech and AI: every article with its sources."
    from . import datacard  # E110: the number of the day, also the front page's link preview
    card_img = datacard.build(out, sm, MARKETS)
    if news:
        # alternateName: the other ways people type the brand, which Google's site-name docs read from the home page's WebSite
        # (developers.google.com/search/docs/appearance/site-names); "board read" returned no BoardRead page on 2026-12-11
        site_ld = {"@context": "https://schema.org", "@type": "WebSite", "name": NAME, "alternateName": ["Board Read", "BoardRead News"],
                   "url": SITE + "/", "inLanguage": "en",
                   "publisher": seo.organization(SITE, NAME, accounts())}
        put(out, "/", page(TAGLINE, views.front(news, companies(news), MARKETS, sport), desc, "/", ld=site_ld, front=True,
                           image=card_img, ads=True))
    else:
        # a site with no news yet (a new brand's first build, a week of sport only) has a front page nobody should land on from
        # search: noindex, no ad, no sitemap entry
        put(out, "/", page(TAGLINE, '<div class="empty">No articles yet.</div>', desc, "/", front=True, noindex=True))
    sm.append((SITE + "/", iso(shown[0]["published"]) if news else None))
    top5 = lambda rows: ranked(by_score(window(rows))[:5], 5)  # noqa: E731
    aside = lambda rows: (sec_head("Most important", level=2) + top5(rows)) if len(rows) > 3 else ""  # noqa: E731
    paged(out, "/latest/", news, "Latest", desc, pagehead("Latest", "Business, newest first. Sport has its own page.") + updated_line(), "latest", aside(news), sm)  # mixed sections: each row says its own
    for t in TOPIC_ORDER:
        rows = [p for p in shown if topic(p) == t]
        paged(out, topic_path(t), rows, t, TOPICS[t], pagehead(t, TOPICS[t]), t.lower(), aside(rows), sm,
              feed=(f"boardread. {t}", f"{topic_path(t)}feed.xml"), own=t)
    from . import europe
    eu = europe.rows(shown) if europe.enabled() else []
    if europe.enabled():  # E098: the Europe lane's own page and feed, listed even when still short (a short list is noindex)
        paged(out, EUROPE_PATH, eu, "Europe", EUROPE_DESC, pagehead("Europe", EUROPE_DESC), "europe", aside(eu), sm,
              feed=("boardread. Europe", f"{EUROPE_PATH}feed.xml"))
    cos, counts = companies(news), desk_counts(shown)
    ppl = people(news, exclude=cos)
    for p in shown:
        put(out, f"/s/{p['id']}/", story(p, sport if is_sport(p) else news, cos, counts, ppl))
        if indexable(p):
            sm.append((f"{SITE}/s/{p['id']}/", iso(modified(p))))
    days = {}
    for p in shown:
        days.setdefault(day_of(p["published"]), []).append(p)
    put(out, "/archive/", page("Archive · BoardRead", pagehead("Archive", "Every day of BoardRead, newest first.") + '<div class="prose days">'
        + "".join(f'<a href="{BASE}/archive/{d}/">{day_label(d)}<span>{len(ps)} {"article" if len(ps) == 1 else "articles"}</span></a>' for d, ps in days.items())
        + "</div>", "Every day of BoardRead.", "/archive/"))
    sm.append((SITE + "/archive/", iso(shown[0]["published"]) if shown else None))
    for d, ps in days.items():
        paged(out, f"/archive/{d}/", ps, day_label(d), f"BoardRead articles of {day_label(d)}.", pagehead(day_label(d), f"{len(ps)} articles, newest first."), "", "", sm, days=False)
    # weeks: one page per ISO week (the newsletter's issues), and /week/ for the last seven days
    weeks = {}
    for p in news:
        weeks.setdefault(week_of(p["published"]), []).append(p)
    this_week = datetime.now(timezone.utc).strftime("%G-W%V")
    wdesc = "The week’s top stories."

    def top_list(rows, heading, sub, active):
        body = pagehead(heading, sub) + (f'<div class="prose" style="max-width:50rem">{ranked(rows, 10)}</div>' if rows
                                         else '<div class="empty">No articles this week yet.</div>')
        return body

    issues = []
    for wk in sorted(weeks, reverse=True):
        top = sorted(weeks[wk], key=shared, reverse=True)[:10]
        pagecards.register(f"/week/{wk}/", "Top 10", f"Week {wk[-2:]}, {wk[:4]}")   # the page's own heading and the line under it
        put(out, f"/week/{wk}/", page(f"Top 10 · {wk} · BoardRead", top_list(top, "Top 10", f"Week {wk[-2:]}, {wk[:4]}. Ranked by shares and saves, then news value.", "week"),
                                      f"The top ten stories of week {wk[-2:]}, {wk[:4]}.", f"/week/{wk}/", active="week"))
        sm.append((f"{SITE}/week/{wk}/", iso(max(p["published"] for p in weeks[wk]))))
        if wk != this_week:  # an unfinished week is not an issue yet
            issues.append((wk, top))
    last7 = [p for p in news if datetime.now(timezone.utc) - dt(p["published"]) <= timedelta(days=7)] or news[:10]
    span = (f'{dt(last7[-1]["published"]).strftime("%-d %b")} to {dt(last7[0]["published"]).strftime("%-d %b")}' if last7 else "")
    past = "".join(f'<li><a href="{BASE}/week/{w}/">Week {w[-2:]}, {w[:4]}</a></li>' for w in sorted(weeks, reverse=True) if w != this_week)
    mc = covered_list(news, companies(news), 10)
    put(out, "/week/", page("This week · BoardRead", top_list(sorted(last7, key=lambda p: (views.front_score(p), p["published"]), reverse=True)[:10], "This week",
                                                                       f"{span}, ranked by news value.", "week")
        + (f'<div class="prose" style="max-width:50rem"><h2>Most covered this week</h2><p>Companies ranked by how many articles named them in the last seven days.</p>{mc}</div>' if mc else "")
        + (f'<div class="prose"><h2>Past weeks</h2><ul>{past}</ul></div>' if past else ""), wdesc, "/week/", active="week"))
    sm.append((SITE + "/week/", iso(shown[0]["published"]) if shown else None))
    put(out, "/search/", page("Search · BoardRead", search_page(), "Search every BoardRead article.", "/search/", active="search", noindex=True))  # one page for every ?q=: not a page to index
    (out / "search.json").write_text(search_index(shown))
    for key, title, fn, d in (("about", "About", about_page, "What BoardRead is and how the desk works."),
                              ("standards", "Editorial standards and corrections", standards_page, "What a BoardRead article promises and how corrections work."),
                              ("contact", "Contact", contact_page, "Corrections, tips and questions."),
                              ("follow", "Follow", follow_page, "The channels BoardRead is on and what they send."),
                              ("impressum", "Impressum", impressum_page, "Legal notice for boardread.news."),
                              ("privacy", "Privacy", privacy_page, "What BoardRead collects, what your browser stores and what happens to a SOURCE comment.")):
        # the founder carries the @id keremozdemir.de declares for its Person, so engines join the operator's two sites (2026-12-11)
        about_ld = {"@context": "https://schema.org", "@type": "AboutPage", "name": title, "url": f"{SITE}/{key}/", "inLanguage": "en",
                    "about": {**seo.organization(SITE, NAME, accounts()), "founder": FOUNDER}} if key == "about" else None
        put(out, f"/{key}/", page(f"{title} · BoardRead", fn(), d, f"/{key}/", ld=about_ld))
        sm.append((f"{SITE}/{key}/", ""))  # prose that changes when the desk's rules do, not when an article lands
    # E040: the explainers, from the series the build already holds; evergreen, so the sitemap gives them no date
    put(out, "/explain/", page("Explainers · BoardRead", explainers.index(BASE), "The official numbers behind the news: what each one is and who publishes it.", "/explain/"))
    sm.append((SITE + "/explain/", ""))
    for slug, (q, key, _words, text, *_rest) in explainers.EXPLAINERS.items():
        # the card says what the number is, as the page does under its heading (the description would only repeat the
        # question): the series' own sentence, or the explainer's first where the number is not one series
        pagecards.register(f"/explain/{slug}/", q, markets.SERIES[key][4] if key in markets.SERIES else pagecards.first_sentence(text))
        put(out, f"/explain/{slug}/", page(f"{q} · BoardRead", explainers.page(slug, MARKETS, news, BASE, SITE), q, f"/explain/{slug}/"))
        sm.append((f"{SITE}/explain/{slug}/", ""))
    from . import rankingspage  # the data behind the ranking carousels (formats/ranking.py), one page each
    rankingspage.build(out, sm, MARKETS)
    put(out, "/corrections/", page("Corrections · BoardRead", corrections_page(CORRECTIONS, {q["id"]: (q.get("headlines") or [""])[0] for q in news}), "Errors fixed and articles withdrawn.", "/corrections/"))
    sm.append((SITE + "/corrections/", iso(max((c["time"] for v in CORRECTIONS.values() for c in v), key=dt)) if CORRECTIONS else (iso(shown[0]["published"]) if shown else None)))
    # F3 edit history and F5 trust record (aidaily/history.py, aidaily/trust.py): static pages, each behind its own growth switch
    for path, title, body_, desc, index, lastmod in history.pages(shown, BASE) + trust.pages(shown, BASE, indexable):
        if title is None:  # a data file, not a page
            (out / path.strip("/")).write_text(body_)
            continue
        put(out, path, page(title, body_, desc, path, styles=("views", "trust"), noindex=not index))
        if index:
            sm.append((f"{SITE}{path}", iso(lastmod)))
    for i, c in withdrawn.items():  # the address stays: a tombstone, out of the index and out of every list
        put(out, f"/s/{i}/", page("Withdrawn · BoardRead", tombstone(c), "This article was withdrawn.", f"/s/{i}/", noindex=True))
    (out / "404.html").write_text(page("Page not found · BoardRead", not_found(shown), "That page is not here. Try the front page or search.", "/404.html", noindex=True))
    (out / "feed.xml").write_text(rss("BoardRead", SITE + "/", [
        (p["headlines"][0], f"{SITE}/s/{p['id']}/", format_datetime(dt(p["published"])), p.get("dek", ""),
         {"category": topic(p), "image": f"{BASE}/og/{p['id']}.jpg" if p.get("_og") else None,
          "image_bytes": (out / "og" / f"{p['id']}.jpg").stat().st_size if p.get("_og") else 0})
        for p in news[:50]]))
    # an empty channel is no feed: until the first week has finished, the running week's top ten is the one item
    weekly = issues[:12] or [(wk, sorted(weeks[wk], key=shared, reverse=True)[:10]) for wk in sorted(weeks, reverse=True)[:1]]
    (out / "weekly.xml").write_text(rss("boardread weekly", SITE + "/week/", [
        (f"Top 10 · {wk}{'' if wk != this_week else ', so far'}: {top[0]['headlines'][0]}", f"{SITE}/week/{wk}/",
         format_datetime(dt(top[0]["published"]) + (timedelta(days=1) if wk != this_week else timedelta())),
         " · ".join(p["headlines"][0] for p in top), {"category": "Weekly"}) for wk, top in weekly], self_path="/weekly.xml"))
    from . import sitepages  # imports this module, so only once it is loaded
    sitepages.build(out, news, sm, cos, everything=shown, ppl=ppl)
    from . import promises  # the promise ledger (growth.promises): pages from state/promises.json, nothing when off
    promises.build(out, shown, sm)
    sitepages.feed_for(out, sport, "/sport/", "boardread. Sport", f"{SITE}/sport/")
    if europe.enabled():
        sitepages.feed_for(out, eu, EUROPE_PATH, "boardread. Europe", f"{SITE}{EUROPE_PATH}")
    (out / "sitemap.xml").write_text(urlset([(u, m) for u, m in sm if m is not None and worth_listing(out, u)]))
    (out / "news-sitemap.xml").write_text(news_sitemap(shown, datetime.now(timezone.utc)))
    from . import offline  # E052: an installable app with an offline front page
    (out / "manifest.webmanifest").write_text(json.dumps(offline.manifest(BASE, TAGLINE)))
    fonts = sorted(f.name for f in (ASSETS / "fonts").glob("*.woff2"))
    (out / "sw.js").write_text(offline.worker(BASE, ASSET_V, FONT_V, fonts))
    (out / "llms.txt").write_text(llms_txt(shown, news))
    # AdSense seller record (IAB ads.txt). It also proves site ownership to AdSense without loading any Google
    # script; the ad script itself waits for a consent banner (Kerem's account, 1 Dec 2026)
    if desk.CONFIG.get("adsense_pub"):
        (out / "ads.txt").write_text(f"google.com, {desk.CONFIG['adsense_pub']}, DIRECT, f08c47fec0942fa0\n")
    (out / "robots.txt").write_text(f"User-agent: *\nAllow: /\n\nSitemap: {SITE}/sitemap.xml\nSitemap: {SITE}/news-sitemap.xml\n")
    (out / ".nojekyll").write_text("")
    if page_cards:
        made, lost, copied = pagecards.finish()
        print(f"site: {made} page cards, {copied} of them copied from the live site" + (f"; {lost} more show the default image" if lost else ""))
    print(f"site: {len(shown)} articles, {len(weeks)} weeks -> {out}")
    size_report(out)
    return out


def size_report(out):
    """The artifact's size in the run log, with a warning past desk.json site_warn_mb: Pages refuses a site over 1 GB, and the
    only earlier sign was a failed deploy. Which folders weigh most is printed with it."""
    sizes = {}
    for f in Path(out).rglob("*"):
        if f.is_file():
            top = f.relative_to(out).parts[0]
            sizes[top] = sizes.get(top, 0) + f.stat().st_size
    total = sum(sizes.values()) / 1e6
    biggest = ", ".join(f"{k} {v / 1e6:.0f}" for k, v in sorted(sizes.items(), key=lambda kv: -kv[1])[:4])
    print(f"site: {total:.0f} MB built ({biggest} MB)")
    limit = desk.CONFIG.get("site_warn_mb", 600)
    if total > limit:
        print(f"::warning::site is {total:.0f} MB, over site_warn_mb {limit}: GitHub Pages refuses a site over 1000 MB")
    return total


def redirects(out, old_base="/news"):
    """Stubs for the old home of the site (keremozdemir.de/news/...), to be served from the main site's repository
    after the cut-over: every article, topic and week page, plus the front page, sends the reader to the new address
    with a meta refresh, a canonical link and a script. Feeds cannot be redirected this way and are not stubbed."""
    out = Path(out)
    paths = ["/", "/latest/", "/week/", "/search/", "/about/", "/archive/"] + [topic_path(t) for t in TOPIC_ORDER]
    paths += [f"/s/{p['id']}/" for p in published()] + [f"/week/{w}/" for w in {week_of(p["published"]) for p in published()}]
    for path in paths:
        new = f"{SITE}{path}"
        d = out / (old_base.strip("/") + path).strip("/")
        d.mkdir(parents=True, exist_ok=True)
        (d / "index.html").write_text(
            f'<!doctype html><html lang="en"><head><meta charset="utf-8"><title>BoardRead has moved</title>'
            f'<meta name="robots" content="noindex"><link rel="canonical" href="{E(new)}">'
            f'<meta http-equiv="refresh" content="0; url={E(new)}"></head><body><p>BoardRead has moved to '
            f'<a href="{E(new)}">{E(new)}</a>.</p></body></html>')
    print(f"redirects: {len(paths)} stubs -> {out}")
    return out
