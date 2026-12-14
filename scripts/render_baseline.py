"""Render baseline: a manifest of what the desk's own code draws from fixed fixtures, so a refactor that must not change
the live brand's output can prove it (multi-account foundation, step M0: nothing else starts before this exists).

    python3 scripts/render_baseline.py --write    record the manifest (tests/fixtures/render_baseline/manifest.json)
    python3 scripts/render_baseline.py --check    draw everything again; exit 1 and list every file that differs
    python3 scripts/render_baseline.py --list     the card sets and the site files, no manifest involved
    add --require to make a missing tool (ffmpeg, Pillow, Chrome) an error instead of a stated skip (CI does)

Two groups, because pixels depend on the machine and text does not:
  portable  sha256 of the site's text files (HTML, CSS, JS, XML, JSON, txt) and of the HTML of every card, with the
            fixture folder's path written as {WORK}. Needs ffmpeg and Pillow only (focus detection and WebP widths decide
            what the HTML says), never Chrome. A layout change, a copy change, a CSS change, a literal that moved out of
            a template: all show here, on any machine.
  pixels    sha256 of every PNG Chrome draws from those cards and of the images the build writes (og/, img/, share
            images), recorded per environment (OS, CPU, Chrome, ffmpeg, Pillow versions). Checked only against the
            environment that recorded it; another machine says so and checks the portable group alone.

Fixed inputs, no network, no clock: the posts, photos, markets and desk.json are in tests/fixtures/render_baseline/,
the clock is frozen at FROZEN, and the Google Fonts links of the cards are swapped for the font files in assets-site/fonts
(the real links answer differently online and offline, and the fallback font differs per machine).

The one thing read from the checkout's own desk.json is what the modules bind at import: site_url and brand_domain (site.SITE,
BASE, the domain printed on cards). They are the brand's identity, so a change there is a change of output and the baseline
says so; every other key comes from the fixture. DESK_SITE_URL in the environment is refused for the same reason.

Left out on purpose (hash would never hold still, or the file is not an output of the desk):
  - Chrome's and ffmpeg's own bytes are not compared across environments (see "pixels" above), only within one.
  - state/, queue/, reports/ and the real corrections.json: live data, replaced by the fixtures.
  - WebP/JPEG sizes of the og and img folders when Pillow or ffmpeg differ: they are in "pixels", not "portable".
"""
import argparse
import contextlib
import datetime as _dt
import hashlib
import io
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
FIX = ROOT / "tests" / "fixtures" / "render_baseline"
MANIFEST = FIX / "manifest.json"
FROZEN = _dt.datetime.fromisoformat(os.environ.get("RENDER_BASELINE_FROZEN", "2026-12-02T12:00:00+00:00"))  # the override is for proving the clock is frozen (tests/test_render_baseline.py)
TEXT = {".html", ".css", ".js", ".json", ".xml", ".txt", ".svg", ".webmanifest", ".md", ""}
IMAGES = {".png", ".jpg", ".jpeg", ".webp", ".ico", ".gif"}
# read at call time and left unset for the run (DESK_SITE_URL is bound when site.py is imported: compute() refuses to run with it set)
PINNED_OFF = ("DESK_CONTACT_URL", "DESK_SEC_CONTACT", "DESK_MEDIA_REF", "DESK_VIDEO_BASE", "DESK_PUBLISH")
GOOGLE_FONTS = re.compile(r'<link href="https://fonts\.googleapis\.com/css2\?family=([^"&:]+)[^"]*" rel="stylesheet">')
CREDIT = "Photo: Test Author, CC BY 4.0, via Wikimedia Commons"


# ---------------------------------------------------------------- the frozen clock

class _Now(_dt.datetime):
    """datetime whose now() and today() are the fixed day. Subclass of the real class, so isinstance checks hold."""

    @classmethod
    def now(cls, tz=None):
        return FROZEN.astimezone(tz) if tz else FROZEN.replace(tzinfo=None)

    @classmethod
    def utcnow(cls):
        return FROZEN.replace(tzinfo=None)

    @classmethod
    def today(cls):
        return FROZEN.replace(tzinfo=None)


class _Today(_dt.date):
    @classmethod
    def today(cls):
        return FROZEN.date()


@contextlib.contextmanager
def frozen_clock():
    """Every `from datetime import datetime` already bound in a loaded module, the datetime module itself (for modules that
    import it later or as dt), and time.time/localtime read the fixed day. Restored on exit, also on an exception."""
    real_dt, real_date, real_time = _dt.datetime, _dt.date, time.time
    swapped = []
    for mod in list(sys.modules.values()):
        d = getattr(mod, "__dict__", None)
        if d is None or getattr(mod, "__name__", "").startswith(("datetime", "_pydatetime")):
            continue
        for name, val in list(d.items()):
            if val is real_dt:
                swapped.append((d, name, real_dt))
                d[name] = _Now
            elif val is real_date:
                swapped.append((d, name, real_date))
                d[name] = _Today
    _dt.datetime, _dt.date = _Now, _Today
    time.time = lambda: FROZEN.timestamp()
    try:
        yield
    finally:
        _dt.datetime, _dt.date, time.time = real_dt, real_date, real_time
        for d, name, val in swapped:
            d[name] = val


# ---------------------------------------------------------------- tools

def tools():
    """{name: version or None} of what the pixels depend on."""
    from aidaily import render
    chrome = None
    if Path(render.CHROME).exists() if render.CHROME.startswith("/") else shutil.which(render.CHROME):
        try:
            chrome = subprocess.run([render.CHROME, "--version"], capture_output=True, text=True, timeout=30).stdout.strip() or "unknown"
        except (OSError, subprocess.SubprocessError):
            chrome = None
    ff = None
    if shutil.which("ffmpeg"):
        out = subprocess.run(["ffmpeg", "-version"], capture_output=True, text=True).stdout.splitlines()
        ff = out[0].split(" Copyright")[0] if out else "unknown"
    try:
        import PIL
        pil = PIL.__version__
    except ImportError:
        pil = None
    return {"chrome": chrome, "ffmpeg": ff, "pillow": pil}


def environment(t):
    return " | ".join([f"{platform.system()} {platform.machine()}", f"{t['chrome']}", f"{t['ffmpeg']}", f"Pillow {t['pillow']}"])


# ---------------------------------------------------------------- fixtures

def story(headline, photo="", kind="scene", file_="Own.jpg", extras=None, logos=(), **kw):
    """A story as the card templates read it, with its assets already resolved (no network, no logo lookup)."""
    s = {"title": headline, "headline": headline, "topic": "Business", "category": "news", "source": "Reuters",
         "outlets": ["Reuters", "Bloomberg"], "timeline": [0], "published": "2026-12-01T10:00:00+00:00",
         "dek": "The company said the change takes effect next quarter.",
         "_assets": {"photo": photo, "credit": CREDIT if photo else "", "file": file_ if photo else "", "kind": kind,
                     "logo": logos[0] if logos else "", "backer": "", "logos": list(logos),
                     "logo_names": [kw.get("company", "")] if logos else [], "logo_meta": [{"name": kw.get("company", "")}] if logos else [],
                     "alt": "", "ticker": None},
         "_extras": extras or {"portrait": None, "scene": None, "pair": []}}
    s.update(kw)
    return s


def write_fixture_tree(work):
    """work/photos, work/logo.svg, and the folders the desk reads, filled from the fixtures. Returns the paths used."""
    photos = work / "photos"
    shutil.copytree(FIX / "photos", photos)
    logo = work / "northwind.svg"
    logo.write_text('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 160 48" width="160" height="48">'
                    '<rect width="160" height="48" fill="#0b3d91"/><text x="12" y="33" font-family="Arial" font-size="24" '
                    'fill="#fff" font-weight="700">Northwind</text></svg>')
    return photos, logo


def uri(path):
    return Path(path).resolve().as_uri()


def cards(work):
    """[(id, group, html, width, height)]: every card set. Built inside the frozen clock and the patched fixtures, so the
    HTML does not move from one run to the next."""
    from aidaily import covers, datacard, feedlayouts as FL, site
    from aidaily import templates as T
    photos, logo = work / "photos", work / "northwind.svg"
    harbour, portrait, wide, scene = (uri(photos / f) for f in ("harbour.jpg", "portrait.jpg", "wide.jpg", "scene.jpg"))
    lg = uri(logo)
    out = []

    def add(id_, group, html, w=1080, h=1350):
        out.append((id_, group, html, w, h))

    # ---- the Instagram feed layouts (feedlayouts.html), one or two stories each
    pair = [("Ada Lovelace", {"uri": portrait, "credit": CREDIT, "file": "Ada.jpg"}), ("Grace Hopper", {"uri": scene, "credit": CREDIT, "file": "Grace.jpg"})]
    placed = {"portrait": {"uri": portrait, "credit": CREDIT, "file": "Ada.jpg"}, "scene": {"uri": harbour, "credit": CREDIT, "file": "Harbour.jpg"}, "pair": []}
    s_photo = story("Northwind opens a second plant in Rotterdam as demand for container cranes grows", harbour, "company", company="Northwind", logos=[lg])
    s_photo_p = story("Ada Lovelace to chair the new standards panel", portrait, "person", person="Ada Lovelace")
    s_type = story("Parliament delays the vote on the pension bill until January", topic="Politics")
    s_number = story("Retail sales rose 2.4% in November, the statistics office said", topic="Economy", figure="2.4%",
                     dek="Sales rose 2.4% in November from a year earlier.", body="Retail sales rose 2.4% in November from a year earlier, the statistics office said.")
    s_brief = story("Central bank keeps rates unchanged and signals one cut next year", topic="Markets", dek="The decision was unanimous. Officials pointed to slower wage growth.")
    s_split = story("Ada Lovelace and Grace Hopper trade barbs over the compiler budget", wide, "person", extras={"portrait": None, "scene": None, "pair": pair}, topic="Politics")
    s_place = story("Ada Lovelace opens the new Rotterdam harbour terminal", harbour, "person", person="Ada Lovelace", extras=placed, topic="World")
    s_wide = story("Northwind store sign stays lit as the chain closes ten shops", wide, "company", company="Northwind", logos=[lg])
    for name, st in (("photo", s_photo), ("photo-person", s_photo_p), ("type", s_type), ("number", s_number), ("brief", s_brief),
                     ("split", s_split), ("place", s_place), ("type-wide-company-photo", s_wide)):
        add(f"feed-{name}", "feed layout", FL.html(st, name if name not in ("photo-person", "type-wide-company-photo") else name.split("-")[0]))

    # ---- the card of every platform (templates.card): photo, figure, headline, photo with the headline on top, 9:16 still, motion layer
    add("card-photo", "photo", T.card(s_photo))
    add("card-photo-top", "photo", T.card(s_photo, place="top"))
    add("card-photo-reel-still", "photo", T.card(s_photo, height=1920), 1080, 1920)
    add("card-photo-motion-layer", "photo", T.card(s_photo, motion=True, height=1920), 1080, 1920)
    add("card-figure", "number", T.card(story("Retail sales rose 2.4% in November", topic="Economy", figure="$4.7B")))
    add("card-headline", "type", T.card(story("Parliament delays the vote on the pension bill until January", topic="Politics")))

    # ---- the carousel slides after the cover (brief / detail, number, sources)
    body = ("The company trained the model over several months on licensed data.\nCustomers can reach it through the existing interface from Monday.")
    add("slide-detail-brief", "brief", T.detail(s_brief, body, ["Reuters", "Bloomberg"], so_what="Borrowing costs stay where they are for the winter.", source="Central bank statement"))
    add("slide-detail-new-path", "brief", T.detail(s_number, body, ["Reuters"], end=False, info="London, 1 Dec", figure_line="Retail sales, November, year on year"))
    add("slide-number", "number", T.number_slide(s_number))

    # ---- story frames 1080x1920
    for id_, html in (
            ("story-frame", T.story_frame(uri(photos / "harbour.jpg"))),
            ("story-list", T.story_list("Top five today", ["Parliament delays the vote on the pension bill", "Central bank keeps rates unchanged",
                                                           "Northwind opens a second plant", "Retail sales rose 2.4% in November",
                                                           "Ports report record container volumes"], "2 Dec", lead_photo=harbour, lead_credit=CREDIT)),
            ("story-number", T.story_number("2.4%", "Retail sales rose in November, the statistics office said", "2 Dec", qualifier="year on year")),
            ("story-number-photo", T.story_number("$4.7B", "Northwind wins the Rotterdam crane contract", "2 Dec", photo=wide, credit=CREDIT)),
            ("story-company", T.story_company(lg, "Northwind", [("1 Dec", "Opens a second plant"), ("28 Nov", "Wins a crane contract")], "2 Dec")),
            ("story-person", T.story_person(portrait, "Ada Lovelace", "to chair the new standards panel", CREDIT, "2 Dec")),
            ("story-quiz", T.story_quiz("A crane maker with a new plant in Rotterdam", "Quiz", ["Northwind", "Contoso", "Fabrikam", "Tailspin"])),
            ("story-whois", T.story_whois(portrait, "Who is it?", ["Ada Lovelace", "Grace Hopper", "Alan Turing"], CREDIT)),
            ("story-bigger", T.story_bigger("text", "Northwind", "Contoso", "Bigger?")),
            ("story-answer", T.story_answer("B", ["Northwind", "Contoso"], "Answer", headline="Contoso is bigger by revenue", mark="Contoso")),
            ("story-numbers", T.story_numbers([("2.4%", "Retail sales, November"), ("$4.7B", "Crane contract"), ("16", "Plants")], "Week 49")),
            ("story-today", T.story_today([lg], "2 Dec")),
            ("story-follow", T.story_follow(T.BRAND["handle"], "Business news, checked.", "Follow")),
            ("story-games", T.story_games([("Ticker Flip", "No. 5"), ("Top Floor", "No. 5")], "2 Dec", f"{T.domain()}/play"))):
        add(id_, "story frame", html, 1080, 1920)

    # ---- the data carousel (dark, markets)
    # a slow walk, not noise: the chart reads like a market (values from integer arithmetic, so the same on every machine)
    pts_ = [[f"2026-11-{d:02d}", round(1.0800 + 0.0004 * d + 0.0020 * ((d * d) % 5), 4)] for d in range(1, 31)]
    rows = [("EUR/USD", "1.0907", "+0.4%", "1 Dec"), ("Brent", "$91.80", "-1.2%", "24 Nov"), ("US 10-year", "4.93%", "+3 bp", "30 Nov")]
    add("data-chart", "data carousel", T.feed_chart("EUR/USD", pts_, "1.0800", "1.0907", "+1.0% in 30 days", "30 days", "2 Dec", "Source: European Central Bank."))
    add("data-close", "data carousel", T.feed_close([("Currencies", rows[:1]), ("Commodities and yields", rows[1:])], "2 Dec", "Sources: ECB, EIA, US Treasury."))
    add("data-story-chart", "data carousel", T.story_chart("EUR/USD", pts_, "1.0800", "1.0907", "+1.0%", "30 days", "2 Dec", "Source: ECB."), 1080, 1920)
    add("data-story-markets", "data carousel", T.story_markets("Markets close", rows, "2 Dec", "Source: ECB, EIA, US Treasury."), 1080, 1920)

    # ---- covers of the reels and the Shorts, the daily cover, the weekly carousel document
    add("cover-reel-photo", "reel cover", covers.cover(s_photo, "Crane maker builds in Rotterdam", "Northwind opens its second plant.", harbour, CREDIT, "reel"), 1080, 1920)
    add("cover-reel-type", "reel cover", covers.cover(s_number, "Retail sales up", "Sales rose in November.", key="2.4%"), 1080, 1920)
    add("cover-feed", "reel cover", covers.cover(s_photo, "Crane maker builds in Rotterdam", "Northwind opens its second plant.", harbour, CREDIT, "feed"), 1080, 1350)
    add("cover-today-feed", "reel cover", covers.today_card(["Pension vote delayed", "Rates unchanged", "Second plant opens", "Retail sales up 2.4%"], "2 Dec", "feed"))
    add("cover-today-story", "reel cover", covers.today_card(["Pension vote delayed", "Rates unchanged", "Second plant opens", "Retail sales up 2.4%"], "2 Dec", "story"), 1080, 1920)
    add("reel-cover", "reel cover", T.reel_cover("2 Dec"), 1080, 1920)
    add("reel-card", "reel cover", T.reel_card(2, 5, "Central bank keeps rates unchanged", "Markets"), 1080, 1920)
    add("reel-end", "reel cover", T.reel_end(), 1080, 1920)
    add("daily-cover", "reel cover", T.daily_cover("2 Dec 2026", ["Pension vote delayed", "Rates unchanged", "Second plant opens", "Retail sales up 2.4%"]))
    add("weekly-carousel-doc", "reel cover", T.carousel([s_photo, s_type], "Week 49"), 1080, 1350)

    # ---- OG images: the article share card with and without a photo, the number of the day
    p1 = {"id": "2026-12-01-1000-1", "headlines": ["Northwind opens a second plant in Rotterdam as demand for container cranes grows"], "topic": "Business",
          "sources": ["Reuters", "Bloomberg"], "coverage": [["Reuters", "2026-12-01T09:00:00+00:00"], ["Bloomberg", "2026-12-01T09:30:00+00:00"]], "categories": ["deal"]}
    p2 = {"id": "2026-12-01-1100-1", "headlines": ["Parliament delays the vote"], "topic": "Politics", "sources": ["Reuters"], "coverage": [["Reuters", "2026-12-01T09:00:00+00:00"]], "categories": ["policy"]}
    add("og-article-photo", "og image", site.card_html(p1, photos / "harbour.jpg"), site.OG_W, site.OG_H)
    add("og-article-no-photo", "og image", site.card_html(p2), site.OG_W, site.OG_H)
    mk = json.loads((FIX / "markets.json").read_text())
    pick = datacard.pick(mk, "2026-12-01")
    if pick:
        add("og-number-of-the-day", "og image", datacard.image_html(pick, "2026-12-01", site.ASSETS / "fonts"), datacard.W, datacard.H)

    # ---- the share cards of the pages that are not articles (pagecards.py): a page's own words, a ranking, a company beside
    # its logo, a subject's photo full bleed, an upright portrait set whole at the right
    from aidaily import focus
    from aidaily import pagecards as PC
    shot = lambda f, face: {"size": focus.jpeg_size(photos / f), "focus": (0.5, 0.4), "face": face, "head": 0.0}  # noqa: E731
    for name, fragment in (
            ("words", PC.text_html("Markets", "Equities, rates, currencies and commodities.", address="boardread.news/t/markets")),
            ("question", PC.text_html("What is the ECB deposit facility rate?", "The rate banks earn on money left overnight at the ECB.",
                                      address="boardread.news/explain/ecb-deposit-rate")),
            ("ranking", PC.text_html("The most valuable private AI companies", "Read 1 Dec 2026", rows=[("Northwind", "$1.25T"), ("Southwind", "$190B"), ("Eastwind", "$48B")],
                                     address="boardread.news/rankings/private-ai")),
            ("company-logo", PC.text_html("Northwind", "Every BoardRead article about Northwind, newest first.", logo=lg, address="boardread.news/c/northwind")),
            ("photo", PC.photo_html("Northwind", photos / "harbour.jpg", shot("harbour.jpg", False))),
            ("portrait", PC.photo_html("Ada Lovelace", photos / "portrait.jpg", shot("portrait.jpg", True)))):
        add(f"og-page-{name}", "og image", PC.sheet_html([fragment]), PC.W, PC.H)
    return out


def localise(html):
    """The Google Fonts links, which answer differently online and offline, become the font files of the site's own
    assets-site/fonts (400/500/600/800 Libre Franklin, Newsreader variable)."""
    fonts = ROOT / "assets-site" / "fonts"

    def face(m):
        fam = m.group(1).replace("+", " ")
        if fam.startswith("Newsreader"):
            return f"<style>@font-face{{font-family:'Newsreader';font-weight:400 700;src:url('{(fonts / 'Newsreader-var.woff2').as_uri()}') format('woff2')}}</style>"
        return "<style>" + "".join(f"@font-face{{font-family:'{fam}';font-weight:{w};src:url('{(fonts / f'LibreFranklin-{w}.woff2').as_uri()}') format('woff2')}}"
                                   for w in (400, 500, 600, 800)) + "</style>"
    return GOOGLE_FONTS.sub(face, html)


def normalise(text, work):
    """The checkout's and the fixture folder's absolute paths written as {ROOT} and {WORK}: they differ on every machine
    (a font file URI inside a card, a photo path), and must not be what makes two identical pages differ."""
    from urllib.parse import quote
    for path, mark in ((work, "{WORK}"), (ROOT, "{ROOT}")):
        for form in (str(path), quote(str(path))):
            text = text.replace(form, mark)
    return text


def sha(data):
    return hashlib.sha256(data if isinstance(data, bytes) else data.encode()).hexdigest()


# ---------------------------------------------------------------- the site

def post(pid, when, head, dek, body, topic="Business", sources=("Reuters", "Bloomberg"), photo=None, **kw):
    from aidaily import photometa
    p = {"id": pid, "batch": pid.rsplit("-", 1)[0], "n": 1, "created": when, "published": when, "status": "web", "tier": "web", "layout": "photo",
         "cards": ["card.jpg", "detail.jpg"], "caption": head, "urls": [f"https://www.reuters.com/world/{pid}/"], "headlines": [head], "categories": ["statement"],
         "topic": topic, "dek": dek, "body": body, "so_what": "", "sources": list(sources),
         "coverage": [[s, when] for s in sources], "context": [], "short": False, "figure": "", "company": "", "person": "", "orgs": [],
         "source_urls": [f"https://www.reuters.com/world/{pid}/", f"https://www.bloomberg.com/news/articles/{pid}"], "score": 7.0, "by_source": []}
    if photo:
        p.update(photo_file=photo, photo_kind="scene", credit=CREDIT, credit_file=photo, photo_alt="A harbour at dusk",
                 photo_meta=photometa.build(photo, CREDIT))
    p.update(kw)
    return p


BODY = ("The company said on Tuesday that the new plant will employ about 400 people once it reaches full output in 2028. "
        "Officials in the region welcomed the decision and said the permits were granted in October. "
        "Analysts cited by the newsrooms expect the investment to lift regional exports over the next three years, "
        "although they cautioned that demand for container cranes depends on port expansion elsewhere.")


def fixture_posts():
    """Ten published articles over five days: with and without photo, with a company, a figure, in every section, one
    withdrawn by a correction, one corrected."""
    H, L = "Northwind opens a second plant in Rotterdam", "Photo: Test Author, CC BY 4.0, via Wikimedia Commons"
    return [
        post("2026-12-02-0820-1", "2026-12-02T08:20:00+00:00", H, "The plant will employ about 400 people.", BODY, company="Northwind", photo="Harbour at dusk.jpg", score=8.2),
        post("2026-12-02-0910-1", "2026-12-02T09:10:00+00:00", "Central bank keeps rates unchanged and signals one cut next year", "The decision was unanimous, officials said.", BODY, topic="Markets"),
        post("2026-12-01-1530-1", "2026-12-01T15:30:00+00:00", "Parliament delays the vote on the pension bill until January", "Lawmakers want more time to read the amendments.", BODY, topic="Politics", photo="Parliament chamber.jpg"),
        post("2026-12-01-1100-1", "2026-12-01T11:00:00+00:00", "Retail sales rose in November, the statistics office said", "Sales were higher than in October.", BODY, topic="Economy", figure="2.4%"),
        post("2026-12-01-0745-1", "2026-12-01T07:45:00+00:00", "Ports report record container volumes for the year", "Rotterdam and Antwerp led the table.", BODY, topic="World", photo="Harbour at dusk.jpg"),
        post("2026-11-30-1400-1", "2026-11-30T14:00:00+00:00", "Chip designer unveils a new accelerator for data centres", "The company said it ships in the spring.", BODY, topic="Tech", company="Contoso", sources=("Reuters", "The Verge")),
        post("2026-11-30-0930-1", "2026-11-30T09:30:00+00:00", "Model maker releases an open-weight language model", "The weights are available under a permissive licence.", BODY, topic="AI", sources=("Bloomberg", "The Verge")),
        post("2026-11-29-1200-1", "2026-11-29T12:00:00+00:00", "Club wins the cup final in extra time", "The goal came in the 118th minute.", BODY, topic="Sport", photo="Stadium.jpg"),
        post("2026-11-28-1000-1", "2026-11-28T10:00:00+00:00", "Insurer to buy a rival in a deal worth billions", "The boards approved the terms on Friday.", BODY, topic="Markets", company="Fabrikam"),
        post("2026-11-28-0800-1", "2026-11-28T08:00:00+00:00", "Utility raises its dividend after a strong year", "The payout rises for the fifth year running.", BODY, topic="Business", company="Contoso"),
    ]


FIXTURE_CORRECTIONS = {"2026-12-01-1100-1": [{"id": "c1", "time": "2026-12-01T16:00:00+00:00", "wrong": "Sales were higher than in September.", "right": "Sales were higher than in October."}],
                       "2026-11-28-1000-1": [{"id": "c2", "time": "2026-11-29T09:00:00+00:00", "wrong": "", "right": "", "withdrawn": True, "note": "The deal was not agreed."}]}


@contextlib.contextmanager
def desk_env(work):
    """The desk pointed at work/: queue, state, media, corrections and desk.json all from the fixtures. Nothing in the
    live tree is read (checked by running it beside a copy of the repo with its queue/ and state/ emptied)."""
    from aidaily import copy as copy_mod, desk, photometa, photopool, redline, relevance, site, templates
    for d in ("queue", "state", "media"):
        (work / d).mkdir(exist_ok=True)
    cfg = json.loads((FIX / "desk.json").read_text())
    (work / "desk.json").write_text(json.dumps(cfg))
    shutil.copy(FIX / "markets.json", work / "state" / "markets.json")
    (work / "corrections.json").write_text(json.dumps(FIXTURE_CORRECTIONS))
    for p in fixture_posts():
        d = work / "queue" / p["id"]
        d.mkdir()
        (d / "post.json").write_text(json.dumps(p))
        if p.get("photo_file"):
            m = work / "media" / p["id"]
            m.mkdir()
            shutil.copy(FIX / "photos" / {"Harbour at dusk.jpg": "harbour.jpg", "Parliament chamber.jpg": "wide.jpg", "Stadium.jpg": "scene.jpg"}[p["photo_file"]], m / "photo.jpg")
    env = {"DESK_SITE_OFFLINE": "1", "GITHUB_TOKEN": "", "DESK_MEDIA_BASE": "https://raw.example/r/main", "REPLY_STATE_KEY": "baseline"}
    with contextlib.ExitStack() as st:
        st.enter_context(mock.patch.dict(os.environ, env))
        for name in PINNED_OFF:  # settings a developer's shell or a workflow may carry, each of which changes a URL or a header
            os.environ.pop(name, None)
        st.enter_context(mock.patch.dict(desk.CONFIG, cfg, clear=True))
        for name, val in (("QUEUE", work / "queue"), ("STATE", work / "state"), ("PAUSED", work / "PAUSED"), ("HERE", work), ("MEDIA", work / "media")):
            st.enter_context(mock.patch.object(desk, name, val))
        st.enter_context(mock.patch.object(photometa, "DESK", work / "desk.json"))  # photometa.py:16 reads desk.json by its own path
        # Four more modules read desk.json (growth switches, labels) through a HERE of their own, not desk.HERE: left alone,
        # the baseline would follow the checkout's live feature flags (review 2026-12-02). photopool and relevance keep
        # HERE = the aidaily directory and read HERE.parent, so their stand-in is work/aidaily.
        for mod, val in ((copy_mod, work), (redline, work), (photopool, work / "aidaily"), (relevance, work / "aidaily")):
            st.enter_context(mock.patch.object(mod, "HERE", val))
        st.enter_context(mock.patch.object(templates, "NOW", FROZEN))
        st.enter_context(mock.patch("aidaily.voice.api_key", return_value=""))
        yield


def stub_images(site, datacard):
    """The tool-free build: every image the build would draw is a fixed stub, so the pages (which decide on whether an
    image exists and on the widths written) are the same on a machine without Chrome. Their widths follow the real rule."""
    def write(dest, *a, **k):
        Path(dest).write_bytes(b"stub")
        return True

    def share(p, photo, dest):
        return write(dest)

    def webp(photo, folder, pid, quality=70):
        from aidaily import focus
        size = focus.jpeg_size(photo)
        done = []
        for w in site.WEBP_WIDTHS:
            Path(folder, f"{pid}-{w}.webp").write_bytes(b"stub")
            done.append(w)
            if size and w >= size[0]:
                break
        return done

    def resized(photo, dest, width):
        shutil.copy(photo, dest)

    def draw(S, out, c, day):
        write(Path(out) / "og" / f"card-{day}.jpg")
        return f"{S.BASE}/og/card-{day}.jpg"
    return [mock.patch.object(site, "share_card", share), mock.patch.object(site, "og_image", lambda ph, dest, *a, **k: write(dest)),
            mock.patch.object(site, "crop_image", lambda ph, dest, *a, **k: write(dest)), mock.patch.object(site, "webp_set", webp),
            mock.patch.object(site, "resized", resized), mock.patch.object(datacard, "draw", draw)]


def build_site(work, out, real):
    from aidaily import datacard, site
    buf = io.StringIO()
    # site.build leaves its working state in module globals (the folder it wrote, the photos, the corrections, the rates):
    # put them back, so a later test in the same process does not start from this build's
    saved = (site.OUT, site.MARKETS, dict(site.PHOTOS), dict(site.CORRECTIONS), list(site.QUARANTINE))
    try:
        with contextlib.ExitStack() as st, contextlib.redirect_stdout(buf):
            if not real:
                for m in stub_images(site, datacard):
                    st.enter_context(m)
            site.build(out)
    finally:
        site.OUT, site.MARKETS = saved[0], saved[1]
        site.PHOTOS.clear()
        site.PHOTOS.update(saved[2])
        site.CORRECTIONS.clear()
        site.CORRECTIONS.update(saved[3])
        site.QUARANTINE[:] = saved[4]
    return buf.getvalue()


def build_site_ads(work, out):
    """The ad pages (growth.adsense on, a slot for each place). with_ads writes a random CSP nonce into the policy and on
    every script tag: it is the one source of randomness in the build, so it is fixed here instead of left out, which keeps
    ADSENSE_CLIENT, the ad units, the ad CSP and the privacy page's ad wording under the baseline (review 2026-12-02)."""
    from aidaily import desk, site
    cfg = {"growth": dict(desk.CONFIG.get("growth", {}), adsense=True), "adsense_slots": {"article": "1111111111", "front": "2222222222"}}
    with mock.patch.dict(desk.CONFIG, cfg), mock.patch.object(site.secrets, "token_urlsafe", lambda n=32: "fixednonce"):
        return build_site(work, out, real=False)


def site_files(out, work):
    """({relative path: sha256} of the text files, {relative path: sha256} of the images, [names of every file])."""
    text, imgs, names = {}, {}, []
    for f in sorted(out.rglob("*")):
        if not f.is_file():
            continue
        rel = f.relative_to(out).as_posix()
        names.append(rel)
        if f.suffix.lower() in IMAGES and (rel.startswith(("img/", "og/")) or "share" in rel or rel.startswith("play/")):
            imgs[rel] = sha(f.read_bytes())  # drawn by this build: ffmpeg, Pillow, Chrome
        elif f.suffix.lower() in IMAGES or f.suffix.lower() == ".woff2":
            text[rel] = sha(f.read_bytes())  # copied unchanged from assets-site: portable
        elif f.suffix.lower() in TEXT:
            text[rel] = sha(normalise(f.read_text(errors="replace"), work))
        else:
            text[rel] = sha(f.read_bytes())
    return text, imgs, names


# ---------------------------------------------------------------- running

def compute(want_pixels, t, keep=None):
    """{"portable": {...}, "pixels": {...} or None, "notes": [...]}. keep: a folder to leave the PNGs in (for looking)."""
    from aidaily import render
    notes = []
    result = {"portable": {}, "pixels": {}}
    if os.environ.get("DESK_SITE_URL"):  # site.SITE is bound from it at import: every absolute URL would differ from the baseline's
        raise SystemExit("render_baseline: DESK_SITE_URL is set in this environment; unset it, it changes every absolute URL")
    with tempfile.TemporaryDirectory(prefix="render-baseline-") as tmp, frozen_clock():
        work = Path(tmp).resolve()
        write_fixture_tree(work)
        with desk_env(work):
            html = {}
            for id_, group, page, w, h in cards(work):
                page = normalise(localise(page), work)
                html[id_] = (group, page, w, h)
                result["portable"][f"cards/{id_}.html"] = sha(page)
            out = work / "_site_stub"
            build_site(work, out, real=False)
            text, _imgs, names = site_files(out, work)
            result["portable"].update({f"site/{k}": v for k, v in text.items()})
            result["portable"]["site/_files.txt"] = sha("\n".join(names))
            ads_out = work / "_site_ads"
            build_site_ads(work, ads_out)
            ads_text, _i, ads_names = site_files(ads_out, work)
            result["portable"].update({f"site-ads/{k}": v for k, v in ads_text.items() if text.get(k) != v})  # only the pages the ads change
            result["portable"]["site-ads/_files.txt"] = sha("\n".join(ads_names))
            if want_pixels:
                shots = Path(keep) if keep else work / "png"
                shots.mkdir(parents=True, exist_ok=True)
                def draw(item):
                    id_, (group, page, w, h) = item
                    png = shots / f"{id_}.png"
                    render.shoot(page.replace("{WORK}", str(work)).replace("{ROOT}", str(ROOT)), png, w, h)  # a profile of its own per call: safe side by side
                    return f"cards/{id_}.png", sha(png.read_bytes())
                with ThreadPoolExecutor(max_workers=4) as pool:
                    result["pixels"].update(dict(pool.map(draw, html.items())))
                if t["ffmpeg"] and t["pillow"]:
                    real_out = work / "_site_real"
                    build_site(work, real_out, real=True)
                    _text, imgs, _names = site_files(real_out, work)
                    result["pixels"].update({f"site/{k}": v for k, v in imgs.items()})
                else:
                    notes.append("site images skipped: ffmpeg or Pillow missing")
    return result, notes


def diff(old, new, label):
    """Lines naming every file that differs: changed, missing now, new now."""
    lines = []
    for k in sorted(set(old) | set(new)):
        if k not in new:
            lines.append(f"  {label} missing now:  {k}")
        elif k not in old:
            lines.append(f"  {label} new:          {k}")
        elif old[k] != new[k]:
            lines.append(f"  {label} changed:      {k}")
    return lines


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--write", action="store_true")
    g.add_argument("--check", action="store_true")
    g.add_argument("--list", action="store_true")
    ap.add_argument("--require", action="store_true", help="a missing tool is an error, not a stated skip")
    ap.add_argument("--no-pixels", action="store_true", help="portable group only")
    ap.add_argument("--if-same-tools", action="store_true",
                    help="when ffmpeg or Pillow differ from the ones the baseline was recorded with, say so and exit 0 without comparing "
                         "(the tests and CI use this: their ffmpeg is not the recorder's, and a baseline that cannot be read there must not turn main red)")
    ap.add_argument("--keep", help="folder to leave the rendered PNGs in")
    ap.add_argument("--manifest", default=str(MANIFEST))
    a = ap.parse_args(argv)
    t = tools()
    missing = [k for k in ("ffmpeg", "pillow") if not t[k]]
    if missing:
        print(f"render_baseline: needs {', '.join(missing)} for the focus and WebP decisions the pages depend on: "
              + ("FAIL (--require)" if a.require else "SKIPPED, nothing was checked"))
        return 1 if a.require else 0
    mine = {k: t[k] for k in ("ffmpeg", "pillow")}
    if a.check and a.if_same_tools and Path(a.manifest).exists():
        recorded = json.loads(Path(a.manifest).read_text()).get("portable_tools")
        if recorded != mine:
            print(f"render_baseline: the baseline was recorded with {recorded}, this machine has {mine}: not compared. "
                  "To arm the check here, record the baseline on this machine (--write) and commit it.")
            return 0
    pixels = not a.no_pixels and bool(t["chrome"])
    if not t["chrome"] and not a.no_pixels:
        print("render_baseline: Chrome not found: the pixel group is SKIPPED (the portable group is still checked)" + (" (--require: FAIL)" if a.require else ""))
        if a.require:
            return 1
    env = environment(t)
    res, notes = compute(pixels, t, a.keep)
    for n in notes:
        print(f"render_baseline: {n}")
    if a.list:
        for k in sorted(res["portable"]):
            print(k)
        for k in sorted(res["pixels"]):
            print(k)
        return 0
    path = Path(a.manifest)
    if a.write:
        old = json.loads(path.read_text()) if path.exists() else {"pixels": {}}
        man = {"frozen_at": FROZEN.isoformat(), "portable_tools": {k: t[k] for k in ("ffmpeg", "pillow")},
               "portable": dict(sorted(res["portable"].items())), "pixels": old.get("pixels", {})}
        if pixels:
            man["pixels"][env] = dict(sorted(res["pixels"].items()))
        path.write_text(json.dumps(man, indent=1) + "\n")
        print(f"render_baseline: wrote {len(man['portable'])} portable hashes" + (f" and {len(res['pixels'])} pixel hashes for [{env}]" if pixels else ", no pixels") + f" -> {path}")
        return 0
    man = json.loads(path.read_text())
    bad = diff(man["portable"], res["portable"], "portable")
    checked = f"{len(res['portable'])} portable"
    if pixels:
        if env in man["pixels"]:
            bad += diff(man["pixels"][env], res["pixels"], "pixels  ")
            checked += f" and {len(res['pixels'])} pixel"
        else:
            print(f"render_baseline: no pixel baseline for this environment [{env}]; recorded for: " + "; ".join(man["pixels"]) + ". Pixels not compared.")
            if a.require:
                bad.append("  pixels  : no baseline for this environment (--require)")
    if bad:
        print(f"render_baseline: {len(bad)} files differ from the baseline:")
        print("\n".join(bad))
        return 1
    print(f"render_baseline: OK, {checked} hashes match")
    return 0


if __name__ == "__main__":
    sys.exit(main())
