"""Card templates. The owner approved this system on 2026-09-28.

One family (Libre Franklin), white or near-black ground, no accent colour:
colour comes from the company's logo and the person's photo. A card shows a
logo, the key figure when there is one, the headline and the source, and
nothing else. Three layouts, picked by what the story has:

- photo: a person the story is about, with a reusable Commons photo
- figure: a number in the headline (a round, a price, a percentage)
- headline: everything else
"""
import html
import re
from datetime import datetime, timedelta, timezone

from . import entities, photofit, photometa, relevance, scenes

FONTS = "https://fonts.googleapis.com/css2?family=Libre+Franklin:wght@400;500;700;800&display=swap"
BRAND = {"name": "boardread.", "handle": "@boardread"}
# brand v2 (brand/v2/BRAND.md, 2026-11-26): ink, paper, grey and hairline; black and white only, flat surfaces
WHITE, BLACK, GREY, GREY_DARK, LINE = "#FFFFFF", "#121212", "#5A5A5A", "#C9C9C9", "#E2E2E2"
# The kicker, the brand mark's full stop and the short bar before the kicker. It was a warm amber (#FFC24B) from 1 Dec; the
# owner on 2 Dec 2026: no yellow and no accent colour at all, "the colours of the visuals and of the company logos are
# enough". Neutral until the design/v3 system replaces these covers; colour comes from photos, video and logos only.
ACCENT = "#D6D6D6"
COVER_BG = "#0D0D0D"
DK_MUTED, DK_LINE = "#B8B8B8", "#2A2A2A"  # secondary text and hairlines on COVER_BG (carousel slides, video cards)
# Stamped on every post when its images are drawn. Bump it when the covers or slides change look: restyle.run draws the
# images of a queued, unsent post again when its stamp is older (no stamp: render 1, the white system).
RENDER_VERSION = 3
TRACK = "-0.03em"  # Franklin 800 headlines and the wordmark, as the site and the brand sheet set them
LABEL = {"funding": "Funding", "launch": "Launch", "research": "Research", "policy": "Policy",
         "statement": "Statement", "markets": "Markets", "business": "Business", "news": "News"}
FIGURE = re.compile(r"(?:(?<![A-Za-z])(?:[A-Z]{1,2})?[$€£]\s?\d[\d,.]*\s?(?:[BMK]\b|billion|million|trillion|bn)?|\b\d[\d,.]*\s?(?:%|percent))", re.I)


def cover_title(story):
    """What the cover sets: the writer's 6-to-9 word cover headline when it passed its checks, else the full headline.
    Everywhere else (site, slide 2, alt text, Bluesky) the full headline stays."""
    return story.get("cover") or story.get("headline") or story.get("title") or ""


def e(s):
    return html.escape(s or "", quote=True)


def typo(s):
    """Typographer's quotes and apostrophes for text set large on a card: 'fake' reads as a typo at 88 px."""
    s = s or ""
    s = re.sub(r"(?<=\w)'(?=\w)", "\u2019", s)               # it's, Nvidia's
    s = re.sub(r"(^|[\s(\[{\u2014-])'", "\\1\u2018", s)     # opening single
    s = s.replace("'", "\u2019")                               # closing single, and plural possessive
    s = re.sub(r'(^|[\s(\[{\u2014-])"', "\\1\u201c", s)     # opening double
    s = s.replace('"', "\u201d")
    # a word joiner after the hyphen of a compound keeps its halves on one line: "10-" over "man", "ex-" over
    # "police" and a "1-" over "0" scoreline were set that way on published cards (craft review 2026-11-30)
    return re.sub(r"(?<=[A-Za-z0-9])-(?=[A-Za-z0-9])", "-\u2060", s)


def t(s):
    """Escaped, with typographer's quotes: every headline and report line on a card or slide goes through this."""
    return e(typo(s))


def key_figure(text):
    m = FIGURE.search(text or "")
    if not m:
        return ""
    f = m.group(0).strip()
    f = re.sub(r"\s?billion", "B", f, flags=re.I)
    f = re.sub(r"\s?million", "M", f, flags=re.I)
    return re.sub(r"\s?percent", "%", f, flags=re.I)


def short_figure(fig):
    """"C$8.5 billion" -> "C$8.5B", "40 percent" -> "40%": the unit words shortened, every other character kept
    (key_figure would read "$8.5 billion" out of it and drop the C)."""
    f = re.sub(r"\s?billion\b", "B", fig or "", flags=re.I)
    f = re.sub(r"\s?million\b", "M", f, flags=re.I)
    f = re.sub(r"\s?trillion\b", "T", f, flags=re.I)
    return re.sub(r"\s?percent\b", "%", f, flags=re.I).strip()


def day(story):
    try:
        return datetime.fromisoformat(story["published"]).strftime("%-d %b %Y")
    except (KeyError, TypeError, ValueError):
        return ""


def in_headline(name, headline):
    """The name, or its first word when that is distinctive ("Norse" for Norse Atlantic Airways), is in the headline."""
    n = name.lower().strip()
    first = n.split()[0] if n.split() else ""
    return n in headline or (len(first) > 3 and re.search(rf"\b{re.escape(first)}\b", headline) is not None)


# Commons files already on recent posts; the desk fills it before a render so no photo repeats for weeks
USED = set()
LAST = {}  # file -> when a post last used it, for the scene photos' least-recently-used rotation
BATCH = set()  # scene files this run's cards carry: none twice in one batch


def pick_photo(story, head_, co, fetch=True, sport=False):
    """(path, credit, Commons file, kind, alt) of the photo a story carries; kind is person, company or scene.

    Every story gets a picture: the named person, else the company's own photos (its aircraft, its headquarters),
    else a hand-vetted scene that fits the article (scenes.fits). Searching Commons for the other proper names in a
    headline was dropped on 2026-11-27: it gave a Ford car museum for Ontario's premier Doug Ford, an Ebola
    symptoms diagram, Trump at a UFC fight and a satellite view of Russia."""
    allow = head_ + " " + (co or "")
    title = story.get("headline") or story.get("title") or ""
    ph, credit, file_, kind, alt = None, "", "", "", ""
    # a club name finds a city, a street or a bridge ("Sunderland"); sport looks for the named ground instead
    # the person's role picks the right one of several people with the name (entities.person_entity); the company's
    # own photo only when the headline names the company, like its logo: a Stellantis plant in France once ran over
    # a headline about Ontario's premier
    own_co = co if co and in_headline(co, head_) else ""
    # then the named institution or ground (a central bank, a court, a parliament, a stadium; a club's home ground),
    # resolved by its Wikidata class: Bank of Japan's head office, not Antwerp's cranes
    venue = story.get("venue", "") or (co if sport else "")
    # a sport story's person is checked too: "Thomas Frank" found an American author for a Palace manager's first win
    role = story.get("person_role", "") or ("football soccer basketball tennis cricket golf racing driver boxer athlete "
                                             "player manager coach sportsperson" if sport else "")
    # what a photo may show: the names in the headline and dek, and the story's own company, venue and organisations
    named = title + ". " + (story.get("dek") or story.get("summary") or "")
    known = [co or "", story.get("venue") or ""] + list(story.get("orgs") or [])
    from . import leaders
    # every other entity the story names, then the company's leader: "no photo" is never a reason to hold (owner, 2026-12-01)
    # a face goes on the card only for a person the cover headline names: the reader sees the face and the headline, not
    # the report (2026-12-01-1359-1: Kristen Michal's face under "Estonia closes its Friendship Bridge")
    face = story.get("person", "")
    if face and not entities.surname_named(face, cover_title(story)):
        face = ""
    chances = [(tag, subject, None) for tag, subject in [("person", (face, True, role)),
                                                          ("company", (story.get("image_query", "") if sport else own_co, False)),
                                                          ("place", (venue, False, None, "venue"))]]
    # the picture the writer asked for names a place often enough ("Berlaymont building", "Parliament House Port
    # Moresby"): resolved on Wikidata like the venue, by exact name, so "golf course" finds nothing
    iq = (story.get("image_query") or "").strip()
    if iq and not sport and iq.lower() != (venue or "").lower():
        chances.append(("place", (iq, False, None, "venue-exact"), None))
    if not sport:
        try:
            chances += leaders.more_subjects(story, head_, co)
        except Exception:  # noqa: BLE001  a lookup of the extra subjects never costs the card its own
            pass
    story.pop("_leader", None)
    # first a photo no recent post carries; when no subject has one, the named subject's photo that last ran more than
    # two days ago (the desk's own repeat gate is 48 h, desk.REPEAT_HOURS) before any generic scene: Chuck Schumer has
    # four official portraits on Commons, all on posts of the last 45 days, and his story ran with no photo at all
    for fresh_only in (True, False):
        if not fresh_only and (file_ or not fetch or not (reusable := _reusable())):
            break
        ph, credit, file_, kind, alt = _look(story, chances, USED if fresh_only else USED - reusable, allow, sport, title,
                                             named, known, role, fetch)
        if file_:
            break
    if not file_ and fetch:
        ph, credit, file_, alt = scenes.photo(named, story.get("topic", ""), USED, LAST, fetch=fetch, sport=sport,
                                              title=title, batch=BATCH, known=known)
        kind = "scene" if file_ else ""
    if file_:
        USED.add(file_)
        BATCH.add(file_)
        LAST[file_] = _now().isoformat(timespec="seconds")
    return ph, credit, file_, kind, alt


REPEAT_AFTER_HOURS = 50  # a named subject's photo may come back once this long has passed; the audit's gate is 48 (desk.REPEAT_HOURS)
NOW = None  # a replay sets the day it replays


def _now():
    return NOW or datetime.now(timezone.utc)


def _reusable():
    """Files on recent posts whose last use is more than REPEAT_AFTER_HOURS ago, and not in this batch."""
    cut = (_now() - timedelta(hours=REPEAT_AFTER_HOURS)).isoformat(timespec="seconds")
    return {f for f in USED if LAST.get(f) and LAST[f] < cut and f not in BATCH}


def _look(story, chances, used, allow, sport, title, named, known, role, fetch):
    """(path, credit, file, kind, alt) of the first subject in `chances` with a photo not in `used` that passes the
    relevance and fit checks, else (None, "", "", "", "")."""
    from . import leaders
    ph, credit, file_, kind, alt = None, "", "", "", ""
    for tag, subject, leader in chances:
        rejected = set()
        for _ in range(4):
            ph, credit, file_ = entities.fresh_photo([subject], used | rejected, fetch=fetch, allow=allow, teams=sport)
            if not file_:
                break
            # the photo must be of the story's country, sport and subject (relevance.py); else the next one, then the
            # next list, then the pool, then none
            why = relevance.problem(file_, title + " " + story.get("summary", ""), tag, story.get("topic", ""),
                                    cats=relevance.categories(file_), headline=title) if relevance.enabled() else ""
            # a company's or venue's photo must show it by name: the headline or dek names what the Commons title
            # shows (photofit; audit 2026-12-01: an Orlando stadium for the Browns, a Melbourne skyline for the RBA)
            if not why and tag != "person" and not photofit.depicts(file_, named, known):
                why = "photo shows nothing the headline or dek names"
            if not why:
                break
            rejected.add(file_)
            ph, credit, file_ = None, "", ""
        if file_:
            kind = tag
            if leader:
                story["_leader"] = {"name": leader[0], "company": leader[1]}
                alt = leaders.alt_text(*leader)
            return ph, credit, file_, kind, alt
    return None, "", "", "", ""


def logo_hash(uri):
    """What a logo file is, not what it is called: "Samsung" and "Samsung Electronics" are cached under two names and
    hold the same image (1 Dec 2026, two identical chips). The uri itself when the file cannot be read."""
    import hashlib
    from urllib.parse import unquote, urlparse
    try:
        with open(unquote(urlparse(uri).path), "rb") as f:
            return hashlib.sha1(f.read()).hexdigest()  # noqa: S324 (identity of a file, not security)
    except (OSError, ValueError):
        return uri


def assets(story, fetch=True):
    """Logos and a photo for a story, resolved once and kept on the story."""
    if "_assets" not in story:
        co = story.get("company", "")
        # a club or event is a subject for a photo; its badge is a trademark, so sport shows no logo
        sport = story.get("lane") == "sport" or story.get("topic") == "Sport"
        head_ = (story.get("headline") or story.get("title") or "").lower()
        # a lawsuit, a death, fraud or layoffs: the company is named in type and its mark stays off (E028)
        crit = bool(photometa.critical(head_)) and photometa.on("logo_gate")
        nologo = sport or crit
        lg = None if nologo else entities.logo(co, story.get("company_domain", ""), fetch=fetch)
        bk = entities.logo(story.get("backer", ""), fetch=fetch) if story.get("backer") and not nologo else None
        lg = lg if lg and entities.logo_meta(co) else None
        bk = bk if bk and entities.logo_meta(story.get("backer", "")) else None
        # a logo says "this story is about us": only an organisation the headline names gets one. BCG was quoted
        # in an FCC/SpaceX story and its logo on the card read as if BCG were the news.
        names = []
        for n in ([] if nologo else [co, story.get("backer", "")] + list(story.get("orgs") or [])):
            if n and n.lower() not in {x.lower() for x in names} and in_headline(n, head_):
                names.append(n)
        logos, logo_names, logo_meta = [], [], []
        # the main company without a logo of its own: another organisation's logo alone would read as its story
        if co and co in names and not lg:
            names = []
        for n in names[:3]:
            f = lg if n == co else entities.logo(n, fetch=fetch)
            meta = entities.logo_meta(n) if f else None
            # "Samsung" and "Samsung Electronics" share one wordmark: one chip per logo file (1 Dec 2026, two Samsung chips)
            if f and logo_hash(f.as_uri()) in {logo_hash(x) for x in logos}:
                continue
            if f and meta:  # a logo with no stored source is not drawn
                logos.append(f.as_uri())
                logo_names.append(n)
                logo_meta.append(meta)
        ph, credit, file_, kind, alt = pick_photo(story, head_, co, fetch, sport)
        # a ticker names a listed company, so it follows the logo rule: the story's own company, named in the headline
        tk = entities.ticker(co, fetch=fetch) if co and co in names else None
        story["_assets"] = {"logo": lg.as_uri() if lg else "", "backer": bk.as_uri() if bk else "", "ticker": tk,
                            "logos": logos, "logo_names": logo_names, "logo_meta": logo_meta,
                            "photo": ph.as_uri() if ph else "",
                            "credit": credit, "file": file_, "kind": kind, "alt": alt}
    return story["_assets"]


def _own_logo(story):
    """(logo uri, name) for the story's company, only when the headline names it: on 2026-11-27 Stellantis's logo
    headed a slide about Ontario's premier because the company was named further down the report."""
    a = assets(story)
    co = story.get("company", "")
    if co and co in (a.get("logo_names") or []):
        return a["logo"], co
    if co and not a.get("logo") and in_headline(co, (story.get("headline") or story.get("title") or "").lower()):
        return "", co  # no logo file: the name is set in type, and only because the headline names it too
    return "", ""


def layout(story):
    a = assets(story)
    if a["photo"]:
        return "photo"
    if story.get("figure") or _headline_figure(story):
        return "figure"
    return "headline"


def _headline_figure(story):
    """The headline's own figure, unless the copy step left the figure out on purpose (a word, or a number with a
    qualifier such as "more than £400m" that a giant "£400m" would drop)."""
    from . import copy
    title = story.get("headline") or story.get("title") or ""
    fig = key_figure(title)
    return fig if fig and copy.figure_ok(fig, title) and copy.figure_ok(fig, story.get("dek", "")) else ""


def head():
    return (f'<!doctype html><html lang="en"><head><meta charset="utf-8"><link href="{FONTS}" rel="stylesheet">'
            "<style>body{margin:0}*{box-sizing:border-box}h1,h2{text-wrap:balance}"
            # a word wider than its column (a German compound, a 13-digit figure) breaks rather than running off the
            # frame; text the browser sizes to fit (data-fill, data-fit) is left alone, since its fit steps down first
            "body{overflow-wrap:break-word}[data-fill],[data-fit]{overflow-wrap:normal}"
            ".num{font-variant-numeric:tabular-nums}.kick{font-weight:700}</style></head><body>")


TOPICS = {"AI", "Tech", "Business", "Markets", "Economy", "Politics", "World", "Culture", "Sport"}


def _meta(story):
    topic = story.get("topic") if story.get("topic") in TOPICS else LABEL.get(story.get("category"), "News")
    parts = [topic, day(story)]
    return " · ".join(p for p in parts if p)


def domain():
    from . import desk  # desk imports render, which imports this module: resolved at call time
    return desk.brand_domain()


def _breaking(story, dark=False):
    """A label before the meta line of a card whose story scores at the desk's breaking bar, the way Bloomberg,
    CNBC and the FT flag one on Instagram. Ink on a white chip over a photo, white on ink on paper."""
    from . import desk
    if (story.get("score") or 0) < desk.CONFIG.get("breaking_score", 99):
        return ""
    fg, bg = (BLACK, WHITE) if dark else (WHITE, BLACK)
    return (f'<span data-breaking style="display:inline-block;margin-right:16px;padding:5px 14px 4px;background:{bg};color:{fg};'
            f'font-weight:800;letter-spacing:2px;text-transform:uppercase">Breaking</span>')


def _meta_card(story):
    """The topic and date line of a card, with how many newsrooms carried it (the footer's right side is the domain)."""
    return f"{_meta(story)} · {_sourceline(story)}"


def _meta_html(text, ink):
    """The meta line as the site sets it: the kicker (the topic, before the first " · ") in Franklin 700 ink, the
    rest in 500 secondary, figures tabular."""
    kick, _, rest = text.partition(" · ")
    rest = f'<span style="font-weight:500"> · {e(rest)}</span>' if rest else ""
    return f'<span class="num"><span class="kick" style="color:{ink}">{e(kick)}</span>{rest}</span>'


def _sourceline(story):
    if story.get("primary"):
        return f"Announced by {re.sub(r' [Bb]log$', '', story['primary'])}"
    from . import desk  # resolved at call time: desk imports render, which imports this module
    names = desk.outlets(story, story)
    n = len(names)
    return f"Reported by {n} newsrooms" if n > 1 else f"Source: {names[0] if names else desk.outlet(story['source'])}"


def _logo_tile(uri, size):
    return (f'<div style="width:{size}px;height:{size}px;overflow:hidden;outline:1px solid {LINE};'
            f'background:#fff;display:flex;align-items:center;justify-content:center">'
            f'<img src="{uri}" style="width:100%;height:100%;object-fit:contain"></div>')


_POS = {}


def _pos(uri, w, h, about=None):
    """CSS object-position for the photo at `uri` in a w x h box, centred on its focal point (the face of a portrait), so the crop
    does not cut the forehead or the chin. `about`: a dict with person / photo_file of the story, or None for a portrait."""
    from urllib.parse import unquote, urlparse
    from . import focus
    path = unquote(urlparse(uri).path) if uri.startswith("file:") else ""
    if (path, bool(about)) not in _POS:
        at = focus.for_post(about if about is not None else {"person": "portrait"}, path)[0] if path else focus.PRIOR_SCENE
        _POS[path, bool(about)] = (at, focus.jpeg_size(path) or (w, h))
    at, size = _POS[path, bool(about)]
    return focus.object_position(at, size, w / h)


def _aspect(uri):
    """Width over height of a local SVG from its viewBox or width/height; 4 (a wordmark) when unreadable."""
    try:
        from urllib.parse import unquote, urlparse
        head_ = open(unquote(urlparse(uri).path), encoding="utf-8", errors="replace").read(4000)
        vb = re.search(r'viewBox="\s*[-\d.]+[\s,]+[-\d.]+[\s,]+([\d.]+)[\s,]+([\d.]+)', head_)
        if vb:
            return float(vb.group(1)) / float(vb.group(2))
        w, h = re.search(r'\swidth="([\d.]+)', head_), re.search(r'\sheight="([\d.]+)', head_)
        return float(w.group(1)) / float(h.group(1)) if w and h else 4.0
    except (OSError, ValueError, ZeroDivisionError):
        return 4.0


# One logo chip everywhere (feed cards, the video card, stories): white, square like every brand v2 surface, the same
# padding on all four sides as a share of its height, the logo centred in the box left inside. Logos are sized
# optically, to about the same inked area: a square symbol takes the box's full height, a long wordmark less. Kerem,
# 2026-11-27: a wordmark sat 44 px tall in a 96 px chip beside a symbol 76 px tall, so the white around them differed.
CHIP_H, CHIP_PAD, CHIP_AREA, CHIP_RADIUS = 96, 0.22, 2.6, 0.18  # radius: Kerem prefers the rounded chip of 26 Nov to the square one (2026-11-27)  # area: a logo covers about CHIP_AREA squares of the box height


def logo_size(aspect, box):
    """(width, height) of a logo of this width/height ratio in a box `box` px tall."""
    aspect = max(aspect, 0.2)
    h = min(box, round((CHIP_AREA * box * box / aspect) ** 0.5))
    w = round(h * aspect)
    if w > box * 5:  # a very long wordmark is capped by width
        w, h = box * 5, round(box * 5 / aspect)
    return w, h


def _raster_aspect(uri):
    from urllib.parse import unquote, urlparse
    from . import focus
    path = unquote(urlparse(uri).path) if uri.startswith("file:") else ""
    try:
        with open(path, "rb") as f:
            head_ = f.read(32)
        if head_[:8] == b"\x89PNG\r\n\x1a\n":
            w, h = int.from_bytes(head_[16:20], "big"), int.from_bytes(head_[20:24], "big")
            return w / h if h else 1.0
    except OSError:
        return 1.0
    size = focus.jpeg_size(path)
    return size[0] / size[1] if size else 1.0


def logo_chip(uri, h=CHIP_H):
    """The logo chip, `h` px tall. Same padding on every side; width follows the logo."""
    pad = round(h * CHIP_PAD)
    box = h - 2 * pad
    aspect = _aspect(uri) if uri.endswith(".svg") else _raster_aspect(uri)
    w, lh = logo_size(aspect, box)
    return (f'<div data-chip style="box-sizing:border-box;height:{h}px;padding:{pad}px;border-radius:{round(h * CHIP_RADIUS)}px;background:#fff;display:inline-flex;'
            f'align-self:flex-start;align-items:center;justify-content:center;flex:none">'
            f'<img src="{uri}" style="width:{w}px;height:{lh}px;object-fit:contain;display:block"></div>')


def _logo_block(uri, name, h=60, invert=False):
    """A vector logo sits as a wordmark; a raster site icon gets a tile."""
    if not uri:
        return f'<div style="font-size:40px;font-weight:800">{e(name)}</div>' if name else ""
    if uri.endswith(".svg"):
        inv = "filter:invert(1);" if invert else ""
        # a symbol-only logo (Meta's loop) at wordmark height reads as a speck; give it twice the height
        if _aspect(uri) < 1.6:
            h *= 2
        return f'<img src="{uri}" style="height:{h}px;max-width:560px;object-fit:contain;object-position:left;{inv}display:block">'
    return _logo_tile(uri, int(h * 2.4))


def credit_line(story, edited=True):
    """The photo credit as every card sets it: the archive label first (no photo the desk finds is of this event) and
    "Edited" after a CC BY licence (CC BY 4.0 3(a)(1)(B): a crop with text over it is a modification, still or moving)."""
    credit = entities.clean_credit(assets(story)["credit"])
    if credit.startswith("Photo:"):
        credit = f'{entities.archive_label(assets(story).get("kind", ""), story.get("topic", ""))} {credit}'
    return entities.edited(credit) if edited else credit


def _foot(story, brand, dark=False, edited=True):
    grey = GREY_DARK if dark else GREY
    credit = credit_line(story, edited)
    # archive footage says so where it can be read on a phone; a photo credit stays small
    # 22 px is the least a credit may be on a 1080 px card and still be read on a phone (visual gate, gate.py)
    size = 22
    c = f'<div data-credit style="margin-top:10px;font-size:{size}px;line-height:1.3;color:{grey}">{e(credit)}</div>' if credit and layout(story) == "photo" else ""
    return (f'<div><div style="display:flex;justify-content:space-between;align-items:baseline;font-size:24px">'
            f'<span style="font-size:34px;font-weight:800;letter-spacing:{TRACK}">{e(brand["name"])}</span>'
            f'<span style="color:{grey}">{e(domain())}</span></div>{c}</div>')


def _size(text, big, mid, small):
    n = len(text)
    return big if n < 55 else mid if n < 85 else small


REEL_SAFE_RIGHT, REEL_SAFE_BOTTOM = 180, 420  # px on 1080x1920; tests/test_safe_area.py measures every text layer against them


def card(story, brand=BRAND, motion=False, height=1350, place="bottom"):
    """4:5 card for every platform.

    motion: the photo layout without its photo, on a transparent ground, for cardvideo.py to lay over the moving
    photo; its parts carry class names so the video can bring them in one by one. height 1920 is the same card as a
    9:16 Reel, with the text kept clear of the bands Instagram draws its own buttons and caption over.
    place "top" sets the headline in the top of a 4:5 photo card, for a photo whose subject or detail is low
    (feedlayouts.quiet_side picks it)."""
    a = assets(story)
    title = story.get("headline") or story["title"]
    kind = layout(story)
    if kind == "photo" and (motion or height > 1350):
        return _motion_card(story, brand, motion, height)
    if kind == "photo":
        # the photo fills the card; logos of every organisation in the story sit on white chips over it
        # a company photo that shows the company's own sign ("A modern Verizon retail store") carries the brand
        # already: a chip of the same logo over it says it twice (Verizon, 2026-11-30)
        shown = a.get("file", "") if a.get("kind") == "company" else ""
        chips = "".join(logo_chip(u) for u, n in card_logos(story, a, shown))
        tall = height > 1350
        # tall: clear of the bands Instagram Reels and YouTube Shorts draw over (no official numbers for organic
        # posts; third-party estimates put the right-hand action column at 96-192 px and the caption bar at 300+ px)
        top, side, bottom = (240, REEL_SAFE_RIGHT, REEL_SAFE_BOTTOM) if tall else (64, 72, 72)
        grad = ("rgba(0,0,0,.35) 0%,rgba(0,0,0,0) 18%,rgba(0,0,0,0) 34%,rgba(0,0,0,.84) 58%,rgba(0,0,0,.94) 100%" if tall else
                "rgba(0,0,0,.35) 0%,rgba(0,0,0,0) 22%,rgba(0,0,0,0) 38%,rgba(0,0,0,.82) 66%,rgba(0,0,0,.94) 100%")
        photo = "" if motion else (f'<img src="{a["photo"]}" style="position:absolute;inset:0;width:1080px;height:{height}px;object-fit:cover;'
                                   f'object-position:{_pos(a["photo"], 1080, height, {"person": story.get("person"), "photo_file": story.get("photo_file")})}">')
        return head().replace("<body>", "<body style=\"background:transparent\">" if motion else "<body>") + f"""
<div style="position:relative;width:1080px;height:{height}px;background:{'transparent' if motion else BLACK};color:{WHITE};font-family:'Libre Franklin',sans-serif;overflow:hidden">
{photo}
{_top_text(story, title, brand, chips) if place == "top" and not tall and not motion else f'''<div class="c-grad" style="position:absolute;inset:0;background:linear-gradient(180deg,{grad})"></div>
<div class="c-chips" style="position:absolute;left:64px;right:64px;top:{top}px;display:flex;gap:18px;flex-wrap:wrap">{chips}</div>
<div style="position:absolute;left:72px;right:{side}px;bottom:{bottom}px;display:flex;flex-direction:column">
<span class="c-meta" style="font-size:26px;color:#D6D6D6">{_breaking(story, True)}{_meta_html(_meta_card(story), WHITE)}</span>
<h1 class="c-head" style="margin:{22 if tall else 28}px 0 {56 if tall else 60}px;font-size:{_size(title, 88, 78, 66) if tall else _size(title, 98, 86, 72)}px;font-weight:800;line-height:1.02;letter-spacing:{TRACK}">{t(title)}</h1>
<div class="c-foot">{_foot(story, brand, dark=True)}</div></div>'''}</div></body></html>"""
    if kind == "figure":
        # one way to set a big figure: "C$8.5 billion" from the copy step reads "C$8.5B", like every other card
        fig = short_figure(story["figure"]) if story.get("figure") else _headline_figure(story)
        # its size is capped by the card's width too, by its longest unbroken run ("1hr 59min 30sec" wraps at its spaces):
        # Franklin 800 figures run about 0.62 em, and a 13-digit figure set at 205 px ran off the right edge
        run = max((len(w) for w in fig.split()), default=1)
        fig_px = min(300 if len(fig) <= 4 else 250 if len(fig) == 5 else 205, int(936 / (0.62 * run)))
        # "Backed by" says an investor put money in: only on a funding round, never on a buyout or a loan
        funding = re.search(r"\b(raises?|raised|funding|round|valuation|valued)\b", title, re.I)
        backer = (f'<div style="margin-top:26px;display:flex;align-items:center;gap:14px;font-size:26px;color:{GREY}"><span>Backed by</span>'
                  f'{_logo_block(a["backer"], story.get("backer", ""), 30)}</div>') if story.get("backer") and funding else ""
        return head() + f"""
<div style="width:1080px;height:1350px;padding:72px;background:{WHITE};color:{BLACK};font-family:'Libre Franklin',sans-serif;display:flex;flex-direction:column">
<div style="font-size:24px;color:{GREY}">{_breaking(story)}{_meta_html(_meta_card(story), BLACK)}</div>
<div style="margin-top:88px">{_logo_block(*_own_logo(story), 62)}</div>
<div class="num" style="margin-top:52px;font-size:{fig_px}px;font-weight:800;line-height:0.82;letter-spacing:{-12 if fig_px >= 205 else round(-12 * fig_px / 205)}px">{e(fig)}</div>
<div style="flex:1"></div>
<h1 style="margin:0;font-size:{_size(title, 76, 70, 60)}px;font-weight:800;line-height:1.04;letter-spacing:{TRACK}">{t(title)}</h1>
{backer}<div style="margin-top:64px">{_foot(story, brand)}</div></div></body></html>"""
    return head() + f"""
<div style="width:1080px;height:1350px;padding:72px;background:{WHITE};color:{BLACK};font-family:'Libre Franklin',sans-serif;display:flex;flex-direction:column">
<div style="font-size:24px;color:{GREY}">{_breaking(story)}{_meta_html(_meta_card(story), BLACK)}</div>
<div style="margin-top:88px">{_logo_block(*_own_logo(story), 62)}</div>
<div style="flex:1"></div>
<h1 style="margin:0;font-size:{_size(title, 104, 92, 78)}px;font-weight:800;line-height:1.0;letter-spacing:{TRACK}">{t(title)}</h1>
{_hook(story, title)}<div style="margin-top:64px">{_foot(story, brand)}</div></div></body></html>"""


def _motion_card(story, brand, motion, height):
    """The photo card of the videos and the 9:16 stills, in the dark system of the feed cover: the photo full-bleed under a
    fade into ink, the brand mark top left, the round logo badge, the accent kicker, the white sentence-case headline and
    the foot with the credit. Every part carries the class the video layers by (cardvideo.layer_html). The text keeps clear
    of the bands Instagram Reels and YouTube Shorts draw over (no official numbers for organic posts; third-party estimates
    put the right-hand action column at 96-192 px and the caption bar at 300+ px)."""
    from . import feedlayouts as FL
    a = assets(story)
    title = cover_title(story)
    tall = height > 1350
    top, side, bottom = (240, REEL_SAFE_RIGHT, REEL_SAFE_BOTTOM) if tall else (FL.FEED_SAFE_Y, FL.FEED_SAFE, FL.FEED_SAFE_B)
    pos = _pos(a["photo"], 1080, height, {"person": story.get("person"), "photo_file": story.get("photo_file")})
    photo = "" if motion else (f'<img src="{a["photo"]}" style="position:absolute;inset:0;width:1080px;height:{height}px;object-fit:cover;object-position:{pos}">')
    grad = ("rgba(13,13,13,.7) 0%,rgba(13,13,13,0) 18%,rgba(13,13,13,0) 36%,rgba(13,13,13,.88) 62%,#0D0D0D 100%")
    badge = FL._badge(story, a, size=128 if tall else 132)
    topic = story.get("topic") if story.get("topic") in TOPICS else LABEL.get(story.get("category"), "News")
    meta = _meta_card(story).partition(" · ")[2]
    credit = credit_line(story)
    size = _size(title, 84, 74, 64) if tall else _size(title, 96, 84, 70)
    return head().replace("<body>", "<body style=\"background:transparent\">" if motion else "<body>") + f"""
<div style="position:relative;width:1080px;height:{height}px;background:{'transparent' if motion else COVER_BG};color:{WHITE};font-family:'Libre Franklin',sans-serif;overflow:hidden">
{photo}
<div class="c-grad" style="position:absolute;inset:0;background:linear-gradient(180deg,{grad})"></div>
<div data-text class="c-chips" style="position:absolute;left:72px;top:{top}px;font-size:32px;font-weight:800;letter-spacing:{TRACK};text-shadow:0 1px 14px rgba(0,0,0,.5)">{e(brand["name"].rstrip("."))}<span style="color:{ACCENT}">.</span></div>
<div style="position:absolute;left:72px;right:{side}px;bottom:{bottom}px;display:flex;flex-direction:column">
<div class="c-chips" style="display:flex;margin-bottom:26px">{badge}</div>
<div data-text class="c-meta" style="display:flex;align-items:center;gap:16px;font-size:26px;font-weight:700;letter-spacing:0.2em;text-transform:uppercase;color:{ACCENT}"><span style="display:inline-block;width:44px;height:6px;background:{ACCENT}"></span>{e(topic)}</div>
<h1 class="c-head" style="margin:22px 0 {44 if tall else 40}px;font-size:{size}px;font-weight:700;line-height:1.06;letter-spacing:-0.02em">{t(title)}</h1>
<div class="c-foot"><div data-text class="num" style="display:flex;justify-content:space-between;align-items:baseline;font-size:24px;color:{DK_MUTED}"><span>{e(meta)}</span><span>{e(domain())}</span></div>{f'<div data-credit style="margin-top:12px;font-size:22px;line-height:1.3;letter-spacing:-0.01em;color:#8E8E8E">{e(credit)}</div>' if credit else ""}</div></div></div></body></html>"""


def card_logos(story, a, shown=""):
    """(logo uri, name) pairs the photo card carries: the story's own company, never another organisation's mark.
    Audit 2026-12-01: an Amazon photo dropped Amazon's own chip as already shown and left Microsoft's alone on Amazon's
    story, which reads as Microsoft's news; 2026-11-30-0843-2 ("Amazon announces ... to rival Microsoft") drew Microsoft's
    badge on the cover and Amazon's on slide 2. A badge is the company's or none: a rival, a backer or an organisation
    the headline also names is named in type only. No company, no badge."""
    pairs = list(zip(a.get("logos", []), a.get("logo_names", []) or [""] * len(a.get("logos", []))))
    subject = (story.get("company") or "").lower().strip()
    if not pairs or not subject:
        return []
    pairs = [x for x in pairs if (x[1] or "").lower().strip() == subject]
    if not pairs:
        return []  # the subject has no logo of its own: a bystander's alone would read as the subject
    if shown and pairs[0][1] and entities.phrase_in(pairs[0][1], shown):
        return []  # the photo shows the subject's own sign; a chip of the others would mislead
    out, seen = [], set()
    for uri, name in pairs:
        h = logo_hash(uri)  # one chip per image, whatever the companies it stands for are called
        if h not in seen:
            seen.add(h)
            out.append((uri, name))
    return out


def _top_text(story, title, brand, chips):
    """The 4:5 photo card turned over: meta and headline on a scrim at the top, the logos and the footer at the foot."""
    grad = "rgba(0,0,0,.94) 0%,rgba(0,0,0,.84) 30%,rgba(0,0,0,0) 56%,rgba(0,0,0,0) 66%,rgba(0,0,0,.88) 90%,rgba(0,0,0,.94) 100%"
    return f"""<div class="c-grad" style="position:absolute;inset:0;background:linear-gradient(180deg,{grad})"></div>
<div data-text style="position:absolute;left:72px;right:72px;top:72px;display:flex;flex-direction:column">
<span class="c-meta" style="font-size:26px;color:#D6D6D6">{_breaking(story, True)}{_meta_html(_meta_card(story), WHITE)}</span>
<h1 class="c-head" style="margin:28px 0 0;font-size:{_size(title, 98, 86, 72)}px;font-weight:800;line-height:1.02;letter-spacing:{TRACK}">{t(title)}</h1></div>
<div data-text style="position:absolute;left:72px;right:72px;bottom:72px;display:flex;flex-direction:column;gap:28px">
<div class="c-chips" style="display:flex;gap:18px;flex-wrap:wrap">{chips}</div>
<div class="c-foot">{_foot(story, brand, dark=True)}</div></div>"""


def hook_shown(story):
    """True when a text-only card carries its dek. Only a dek that adds two content words to the headline, short enough
    for three lines, and only when the report has more to say: the detail slide then prints the report alone, so no
    sentence is read twice across the two slides."""
    if story.get("_card_dek"):  # a feed layout (feedlayouts.py) set the dek on the card
        return True
    return layout(story) == "headline" and dek_adds(story)


def dek_adds(story):
    """The dek may stand under the headline on a card: it adds two content words, fits three lines, and the report
    has more to say on the detail slide."""
    from . import copy, desk
    title = story.get("headline") or story.get("title") or ""
    dek = (story.get("dek") or "").strip()
    return (bool(dek) and len(dek) <= 150 and bool(desk.body(story))
            and len(copy._stems(dek) - copy._stems(title, short=True)) >= 2)


def _hook(story, title):
    """The dek under a text-only headline: the second fact, set where the card was empty paper. Only a dek that adds
    to the headline, and short enough to stay a line or three."""
    if not hook_shown(story):
        return ""
    dek = story["dek"].strip()
    return (f'<div style="margin-top:36px;padding-top:28px;border-top:2px solid {BLACK};font-size:38px;font-weight:500;'
            f'line-height:1.28;color:{GREY}">{t(dek)}</div>')


def detail(story, body, outlets, brand=BRAND, so_what="", label="What it means", end=True, fill=False, source="", info="",
           figure_line=""):
    """Second slide of a single-story post: the checked report text and who reported it.
    A labelled note sits under the report when there is one: what BoardRead added (contribution.py: "From the filing",
    "BoardRead check", "Earlier on BoardRead"), with its source in small type, or the checked "what it means" line.
    end: the carousel's last slide, which carries the follow and site ask; otherwise the wordmark row. The report
    text shrinks in the browser if it would push the foot off the slide (a long report did, 2026-11-28, and the
    gate held the post). fill: the report grows until the slide is full, for a report so short that even its largest
    stepped size leaves an empty band (gate.DEAD): a two-sentence report left two fifths of the slide white (craft
    review 2026-11-30)."""
    from . import feedlayouts as FL
    a = assets(story)
    title = story.get("headline") or story["title"]
    lines = [p for p in (body or story.get("dek", "")).split("\n") if p.strip()]
    if info or figure_line:  # the new slide 2: one short line per sentence, four at most
        from . import copy
        lines = [x for p in lines for x in copy.sentences(p) if x.strip()][:4]
    paras = "".join(f'<p style="margin:0 0 28px">{t(p)}</p>' for p in lines)
    n = sum(len(x) for x in lines) if info or figure_line else len(body or "")
    # a short report set at body size left a third of the slide empty (post QA 2026-11-27): it steps up instead
    size = 68 if n < 220 else 60 if n < 300 else 52 if n < 380 else 44 if n < 520 else 38
    if fill:
        size = 120
    # slide 2 adds to the cover instead of repeating it (content audit 2026-12-01): no second headline; a small "What was
    # reported" label, the date and place, the key figure with its source, then the report in short lines
    figure = ""
    fig = (short_figure(story["figure"]) if story.get("figure") else _headline_figure(story)) if figure_line else ""
    if figure_line and fig:
        size = max(size - 10, 34)
        figure = (f'<div style="margin-top:36px;padding-top:28px;border-top:1px solid {DK_LINE};display:flex;align-items:baseline;gap:32px">'
                  f'<div class="num" style="font-size:{min(150, int(430 / (0.62 * max(len(fig), 1))))}px;font-weight:800;line-height:0.9;'
                  f'letter-spacing:-0.04em;flex:none">{e(fig)}</div><div><div style="font-size:30px;line-height:1.3;font-weight:500">{t(figure_line)}</div>'
                  f'<div style="margin-top:10px;font-size:22px;color:{DK_MUTED}">Source: {e(desk_reported(outlets, story))}</div></div></div>')
    new_path = bool(info or figure_line)
    # the cover sets the short cover headline: the full one stands here once, so a slide Instagram shows on its own still
    # names the story. With no cover headline the cover already set it, and a second copy only repeats it
    full = story.get("headline") or story.get("title") or ""
    headline_h2 = ""
    if not new_path or (story.get("cover") and story["cover"] != full):
        headline_h2 = (f'<h2 style="margin:{56 if not new_path else 40}px 0 0;font-size:{52 if not new_path else 42}px;font-weight:800;'
                       f'line-height:1.08;letter-spacing:{TRACK}">{t(title)}</h2>')
    label_div = (f'<div data-text style="margin-top:{40 if headline_h2 else 48}px;font-size:22px;font-weight:700;letter-spacing:0.2em;'
                 f'text-transform:uppercase;color:{WHITE}">What was reported</div>') if new_path else ""
    where = (f'<div style="margin-top:18px;font-size:26px;font-weight:500;color:{DK_MUTED}">{e(info)}</div>' if info else "")
    meaning = ""
    if so_what:
        size = max(size - 6, 34)  # the extra block needs the room
        # the note never outgrows the report it stands under: a filled slide (size 120) once set it at 110 px
        meaning = (f'<div style="margin-top:8px;padding-top:36px;padding-bottom:28px;border-top:1px solid {DK_LINE}">'
                   f'<div style="font-size:22px;font-weight:700;letter-spacing:3px;text-transform:uppercase;color:{DK_MUTED}">{e(label)}</div>'
                   f'<div style="margin-top:16px;font-size:{min(max(size - 4, 34), 48)}px;font-weight:700;line-height:1.28;letter-spacing:-0.3px">{t(so_what)}</div>'
                   + (f'<div style="margin-top:14px;font-size:22px;color:{DK_MUTED}">Source: {e(source)}</div>' if source else "") + '</div>')
    from . import desk
    src = desk.reported_by(outlets) if outlets else story.get("source", "")
    return head() + f"""
<div data-col style="width:1080px;height:1350px;padding:64px 72px 72px;background:{COVER_BG};color:{WHITE};font-family:'Libre Franklin',sans-serif;display:flex;flex-direction:column">
{dk_head(topic_label(story), day(story), _detail_logo(story))}
{headline_h2}{label_div}{where}
<div data-fill data-max="{size}" style="margin-top:{28 if new_path else 40}px;font-size:{size}px;font-weight:500;line-height:1.32;letter-spacing:-0.3px">{paras}</div>{figure}{meaning}
<div style="flex:1"></div>
<div style="padding-top:24px;border-top:1px solid {DK_LINE};font-size:24px;color:{DK_MUTED};line-height:1.4">Reported by {e(src)}</div>
{_end_cta(brand) if end else _wordmark_row(brand)}
</div>{FL.FIT}</body></html>"""


def desk_reported(outlets, story):
    from . import desk
    return desk.reported_by(outlets) if outlets else story.get("source", "")


def _wordmark_row(brand):
    """The foot of a dark slide that is not the last: the site, right. The brand mark is at the top of every slide."""
    return (f'<div style="margin-top:28px;display:flex;justify-content:flex-end;align-items:baseline;font-size:24px">'
            f'<span style="color:{DK_MUTED}">{e(domain())}</span></div>')


def _end_cta(brand):
    """The foot of a carousel's last slide: what to do next, in plain words. Follow for the next story, and where the
    whole story and its sources are. It replaced the wordmark and the bare domain, which asked for nothing."""
    return (f'<div style="margin-top:26px;display:flex;justify-content:space-between;align-items:center;gap:24px">'
            f'<div style="background:{WHITE};color:{BLACK};padding:16px 26px;font-size:32px;font-weight:800;letter-spacing:-0.01em">'
            f'Follow {e(brand["handle"])}</div>'
            f'<div style="text-align:right;font-size:26px;line-height:1.25;color:{WHITE}"><span style="font-weight:700">Full story and sources</span>'
            f'<br><span style="color:{DK_MUTED}">{e(domain())}</span></div></div>')


# Instagram draws its slide counter ("2/2") in the top right of a carousel slide: nothing of ours goes in a square
# this big there. The detail slide's logo sat in that corner, squeezed into a square tile (OpenAI post, 2026-11-27).
IG_COUNTER = 120


def topic_label(story):
    return story.get("topic") if story.get("topic") in TOPICS else LABEL.get(story.get("category"), "News")


def _detail_logo(story):
    """The story's own logo on the detail slide: the shared chip, on the left before the section line, sized so the
    logo stands about as tall as the meta line's capitals. Nothing when the logo is not certainly the company's."""
    uri = _own_logo(story)[0]
    if not uri:
        return ""
    # no border: a white chip on white paper is the logo alone (Kerem, 2026-11-30). At 52 px a wordmark was a speck;
    # at 68 it stands about twice the meta line's x-height, readable on a phone
    # the chip's own padding would indent the logo from the margin the text starts at: it is pulled back by it
    return logo_chip(uri, 68)


def dk_head(label, meta="", chip=""):
    """The top of a dark slide, the cover's own pieces: the brand mark with its accent full stop, then the accent kicker with
    a short bar before it and the date after it. Nothing sits in the top-right 120 px square (Instagram's slide counter)."""
    return (f'<div data-text style="font-size:32px;font-weight:800;letter-spacing:{TRACK};color:{WHITE}">{e(BRAND["name"].rstrip("."))}'
            f'<span style="color:{ACCENT}">.</span></div>'
            f'<div style="margin-top:30px;display:flex;align-items:center;gap:20px">{chip}'
            f'<div data-text class="kick" style="display:flex;align-items:center;gap:16px;font-size:26px;font-weight:700;letter-spacing:0.2em;'
            f'text-transform:uppercase;color:{ACCENT}"><span style="display:inline-block;width:44px;height:6px;background:{ACCENT}"></span>{e(label)}'
            f'<span class="num" style="letter-spacing:0.02em;text-transform:none;font-weight:500;color:{DK_MUTED}">{e(meta)}</span></div></div>')


def _slide(story, kicker, inner, brand=BRAND, end=False):
    """A paper slide of the extended carousel: kicker row on the 2px section rule, the content column (which may grow
    its headline to fill, feedlayouts.FIT), and the foot: the wordmark, or on the last slide the follow and site ask."""
    from . import feedlayouts as FL
    foot = _end_cta(brand) if end else _wordmark_row(brand)
    return head().replace("<body>", f'<body style="background:{COVER_BG}">') + f"""
<div data-col style="width:1080px;height:1350px;padding:64px 72px 72px;background:{COVER_BG};color:{WHITE};font-family:'Libre Franklin',sans-serif;display:flex;flex-direction:column">
{dk_head(kicker, day(story))}
{inner}
{foot}
</div>{FL.FIT}</body></html>"""


def number_line(story):
    """The sentence that states the post's figure, as written ("€550M" is "€550 million" in the dek), from a sentence
    the cover does not already show: the cover always carries the headline, and the dek when it sets it (hook_shown).
    The dek first, then the report's sentences in order; the detail slide then leaves that sentence out
    (desk.detail_text). "" when no such sentence states the figure: then there is no number slide (the headline
    twice in one carousel read badly, 2026-11-28-0736-1)."""
    from . import copy, desk
    fig = short_figure(story["figure"]) if story.get("figure") else _headline_figure(story)
    raw = story.get("figure") or fig
    # a bare year or a score set huge says nothing on its own ("2029" for a contract, "2-1" for a match)
    if not fig or re.fullmatch(r"(?:19|20)\d\d|\d+\s?[-–]\s?\d+", raw.strip()):
        return ""
    report_ = desk.body(story) if story.get("linkedin_post") else (story.get("body") or "")
    dek = "" if hook_shown(story) else (story.get("dek") or "").strip()
    for x in [dek] + copy.sentences(report_):
        if x and (desk._in_text(raw, x) or desk._in_text(fig, x) or key_figure(x) == fig) and copy.figure_ok(raw, x):
            return x
    return ""


def number_slide(story, brand=BRAND):
    """The number and its context: the figure set as wide as the slide takes it, the headline or dek sentence that
    states it grown to fill the space below (no empty band, gate.py), and who reported it. None when the post has no
    figure its own text states (a figure the reader cannot find is not set large)."""
    from . import desk
    from . import feedlayouts as FL
    line = number_line(story)
    if not line:
        return None
    fig = short_figure(story["figure"]) if story.get("figure") else _headline_figure(story)
    names = desk.outlets(story, story)
    src = f"Source: {desk.reported_by(names)}" if names else ""
    size = min(360, int(936 / (0.72 * max(len(fig), 1))))  # a "$935M" set at 0.64 em a glyph broke its M onto a second line
    inner = (f'<div class="num" data-figure style="margin-top:64px;font-size:{size}px;font-weight:800;line-height:0.86;letter-spacing:-0.045em;white-space:nowrap">{e(fig)}</div>'
             f'<div style="flex:1;min-height:40px"></div>'
             f'<div style="border-top:3px solid {WHITE};padding-top:40px">{FL._headline_sans(line, 112, lines=4, floor=60)}</div>'
             f'<div style="margin-top:36px;font-size:28px;color:{DK_MUTED}">{e(src)}</div><div style="flex:1;min-height:40px"></div>')
    return _slide(story, "The number", inner, brand)


def sources_slide(story, outlets, cta=False, brand=BRAND):
    """Every newsroom that reported it, in the order they ran it, and where the links are. The list is spread over the
    slide's height (rows of 40 px left half of it empty, gate.py); the foot asks for the follow and names the site."""
    from . import feedlayouts as FL
    names = list(outlets) or [story.get("source", "")]
    shown = names[:8]
    n = len(shown)
    fs = 84 if n <= 2 else 70 if n <= 3 else 56 if n <= 5 else 46
    rows = "".join(f'<li style="display:flex;gap:32px;align-items:baseline;border-bottom:1px solid {DK_LINE};padding:8px 0">'
                   f'<span class="num" style="color:{DK_MUTED};flex:none;white-space:nowrap;min-width:{fs}px;font-size:{fs * 0.6:.0f}px">{i:02d}</span><span>{e(nm)}</span></li>'
                   for i, nm in enumerate(shown, 1))
    more = f'<div style="margin-top:20px;font-size:30px;color:{DK_MUTED}">and {len(names) - 8} more</div>' if len(names) > 8 else ""
    # the foot already says where the full story and its sources are; the slide adds only the comment ask
    ask = ("Comment SOURCE and we'll DM the links." if cta else
           "The link to their report is on our article." if len(names) == 1 else "")
    head_ = f"Reported by {len(names)} newsrooms" if len(names) > 1 else f"Reported by {names[0]}"
    # one newsroom is named in the heading; a list of one would say it twice
    listed = (f'<ol style="list-style:none;margin:44px 0 0;padding:0;font-size:{fs}px;font-weight:700;line-height:1.15;'
              f'border-top:1px solid {DK_LINE};flex:1;display:flex;flex-direction:column;justify-content:space-evenly">'
              f'{rows}</ol>{more}') if len(names) > 1 else ""
    # one newsroom: its name is the slide, centred in the space a list would take
    # two lines at most for "Reported by 3 newsrooms", three for one newsroom's name, which is set a step smaller
    top = (f'<div style="margin-top:56px">{FL._headline_sans(head_, 150, lines=2, floor=80)}</div>' if len(names) > 1 else
           f'<div style="flex:1"></div>{FL._headline_sans(head_, 170, lines=3, floor=80)}'
           f'<div style="margin-top:36px;font-size:48px;font-weight:500;line-height:1.2;color:{DK_MUTED}">One newsroom has reported this so far.</div>'
           + (f'<div style="margin-top:64px;padding-top:44px;border-top:3px solid {WHITE};font-size:76px;font-weight:700;'
              f'line-height:1.12;letter-spacing:-0.02em">{e(ask)}</div>' if ask else "")
           + '<div style="flex:1"></div>')
    bottom = f'<div style="margin-top:40px;font-size:40px;font-weight:600;line-height:1.25">{e(ask)}</div>' if ask and len(names) > 1 else ""
    inner = f'{top}{listed}{bottom}'
    return _slide(story, "Sources", inner, brand, end=True)


# Instagram stories, 1080x1920. Brand v2 (brand/v2/BRAND.md): ink #121212 and paper only, Libre Franklin 800 headlines
# tracked -0.03em, photos full-bleed and full colour with their credit. Instagram draws its profile row and progress
# bar over the top ~250 px and the reply bar over the bottom ~250 px, so everything a reader must see sits between
# them. The profile row already says "boardread", so the top carries only the format and the date; the wordmark
# anchors the bottom block with the call to action, the way a newspaper puts its flag on the fold.
# The Graph API publishes no sticker on a story (link, poll, quiz: "not supported", IG User Media reference,
# updated 2026-09-28), so every call to action is set in the image: a quiz points to the next story, the rest to
# the article behind the link in the profile.
STORY_BG = "#121212"
INK, DIM, MUTE, RULE = "#ffffff", "#e2e2e2", "#8f8f8f", "#5a5a5a"
SAFE_TOP, SAFE_BOTTOM, SIDE = 250, 250, 72
CTA_ARTICLE, CTA_ARTICLES, CTA_ANSWER = "Full article: link in bio", "Full articles: link in bio", "Answer in the next story"


def _story_pos(uri, w, h, portrait=True):
    """CSS object-position that keeps the photo's focal point (the face of a portrait) in a w x h frame."""
    try:
        return _pos(uri, w, h, None if portrait else {"scene": True})
    except Exception:  # noqa: BLE001  an unreadable file: a portrait is held at its upper third, a scene at its centre
        return "50% 28%" if portrait else "50% 45%"


def _kicker(kicker, label, on_photo=False, dk=False):
    if dk:  # the cover system's kicker: the accent bar and accent caps, the date in the muted grey
        return (f'<div style="position:absolute;left:{SIDE}px;right:{SIDE}px;top:{SAFE_TOP}px;display:flex;justify-content:space-between;'
                f'align-items:center;font-size:34px;font-weight:700;letter-spacing:3px;text-transform:uppercase">'
                f'<span style="display:flex;align-items:center;gap:20px;color:{ACCENT}"><span style="display:inline-block;width:52px;height:7px;background:{ACCENT}"></span>{e(kicker)}</span>'
                f'<span style="color:{DK_MUTED}">{e(label)}</span></div>')
    shade = "text-shadow:0 2px 18px rgba(0,0,0,.45);" if on_photo else ""
    return (f'<div style="position:absolute;left:{SIDE}px;right:{SIDE}px;top:{SAFE_TOP}px;display:flex;justify-content:space-between;'
            f'align-items:baseline;font-size:34px;font-weight:700;letter-spacing:3px;text-transform:uppercase;{shade}">'
            f'<span>{e(kicker)}</span><span style="color:{DIM if on_photo else MUTE}">{e(label)}</span></div>')


def _foot_row(cta, dk=False):
    """The bottom of every story: the wordmark and what to do next, on one baseline."""
    mark = f'boardread<span style="color:{ACCENT}">.</span>' if dk else "boardread."
    return (f'<div style="margin-top:56px;display:flex;justify-content:space-between;align-items:baseline">'
            f'<span style="font-size:58px;font-weight:800;letter-spacing:-0.03em">{mark}</span>'
            f'<span style="font-size:34px;font-weight:700;color:{DIM}">{e(cta)}</span></div>')


def _frame(body, kicker, label, cta, photo="", portrait=False, depth=1060, align="flex-end", fit=False, dk=False):
    """The 9:16 canvas. A photo runs edge to edge from the top of the frame, `depth` px deep, and fades into the ink
    ground, so the type below never sits on a face; it is cropped on its focal point. body is the bottom-anchored
    column; it grows upward from the foot row."""
    bg = ""
    ground = COVER_BG if dk else STORY_BG
    if photo:
        pos = _story_pos(photo, 1080, depth, portrait)
        bg = (f'<img data-bleed src="{photo}" style="position:absolute;left:0;top:0;width:1080px;height:{depth}px;object-fit:cover;object-position:{pos}">'
              f'<div style="position:absolute;left:0;top:0;width:1080px;height:{depth + 2}px;background:linear-gradient(180deg,'
              f'rgba(18,18,18,.72) 0px,rgba(18,18,18,.35) 300px,rgba(18,18,18,0) 460px,rgba(18,18,18,0) {depth - 420}px,rgba(18,18,18,.85) {depth - 150}px,{STORY_BG} {depth}px)"></div>')
    if not fit:
        # a column set at fixed sizes grows upward from the foot row; with a long name and three long headlines it ran
        # past the top into Instagram's band (a company file without a logo, the week in numbers). It is scaled down
        # as one block until it fits, so every size keeps its ratio to the others.
        body = (f'<div data-shrink style="flex:1;min-height:0;display:flex;flex-direction:column;justify-content:{align}">'
                f'{body}{CENTRE_PAD if align == "center" else ""}</div>')
    return head() + f"""
<div style="position:relative;width:1080px;height:1920px;background:{ground};color:{INK};font-family:'Libre Franklin',sans-serif;overflow:hidden">
{bg}{_kicker(kicker, label, bool(photo), dk)}
<div {"data-col " if fit else ""}style="position:absolute;left:{SIDE}px;right:{SIDE}px;top:{SAFE_TOP + 90}px;bottom:{SAFE_BOTTOM}px;display:flex;flex-direction:column;justify-content:{"flex-start" if fit else align}">
{body}{CENTRE_PAD if align == "center" and fit else ""}{_foot_row(cta, dk)}</div></div>{_fit_script() if fit else SHRINK}</body></html>"""


CENTRE_PAD = "<div style='flex:1'></div>"
SHRINK = """<script>(document.fonts?document.fonts.ready:Promise.resolve()).then(()=>{document.querySelectorAll('[data-shrink]').forEach(b=>{
const kids=[...b.children].filter(k=>k.getBoundingClientRect().height>0);if(!kids.length)return;
const need=()=>kids[kids.length-1].getBoundingClientRect().bottom-kids[0].getBoundingClientRect().top;
let z=1;while(z>0.5&&need()>b.getBoundingClientRect().height+1){z-=0.02;b.style.zoom=z}})})</script>"""


def _fit_script():
    from . import feedlayouts as FL
    return FL.FIT


def _h(text_html, size, color=INK, top=0, weight=800, lh=0.98, track=-0.035):
    return (f'<div style="margin-top:{top}px;font-size:{size}px;font-weight:{weight};line-height:{lh};letter-spacing:{track}em;'
            f'color:{color};text-wrap:balance">{text_html}</div>')


def _scale(text, steps):
    """The largest size whose length bound the text fits: steps is ((max_chars, px), ...), the last px is the floor."""
    for n, px in steps:
        if len(text) <= n:
            return px
    return steps[-1][1]


def _credit(text, size=28):
    """A photo credit is part of the licence, so it is always set, in the same place in the bottom block."""
    # a story frame crops the photo too (audit 2026-12-01: whois, last12 and number frames left "Edited" out)
    text = entities.edited(entities.clean_credit(text))
    return f'<div data-credit style="margin-top:28px;font-size:{size}px;line-height:1.3;color:{MUTE}">{e(text)}</div>' if text else ""


def _story_head(text, size=150, top=0):
    """The big line a typographic story opens with. Markup is passed, so a <br> can place the break."""
    return _h(text, size, top=top, lh=0.9, track=-0.04)


def _story_foot(text):
    return _foot_row(text)


def story_frame(card_uri, kicker="New post"):
    """The post's card on the story canvas: there is something new on the feed."""
    body = (f'<div style="flex:1;display:flex;align-items:center;justify-content:center">'
            f'<img src="{card_uri}" style="width:936px;height:1170px;object-fit:cover;border-radius:10px"></div>')
    return _frame(body, kicker, "", "Comment SOURCE for the links")


# Headlines and names on a story frame go through t() as on the cards: the frames set "Senegal's" with a straight
# apostrophe at 100 px (edge-case renders 2026-12-01).
# Story grids use minmax(0,1fr), not 1fr: a 1fr column grows to its longest word, and "Bundesverfassungsgericht" pushed
# the list off the right edge of the frame instead of breaking.
def _rows(items, size, gap, num_size=None, fit=False):
    """Numbered rows: big numeral, headline beside it. No rules: the numerals and the space carry the rhythm.
    fit: sized in em inside one block the browser grows until the frame is full (feedlayouts.FIT), so a list of
    short headlines and a list of long ones both fill the frame without running into Instagram's top band."""
    num_size = num_size or size
    if fit:
        k = lambda px: f"{px / size:.3f}em"  # noqa: E731
        rows = "".join(f'<div style="display:grid;grid-template-columns:{k(int(num_size * 1.25))} minmax(0,1fr);gap:{k(12)};margin-top:{k(gap) if i > 1 else 0};align-items:baseline">'
                       f'<span style="font-size:{k(num_size)};font-weight:800;color:{MUTE};letter-spacing:-0.03em">{i}</span>'
                       f'<span style="font-size:1em;font-weight:800;line-height:1.08;letter-spacing:-0.025em;text-wrap:pretty">{t(h)}</span></div>'
                       for i, h in items)
        return f'<div data-fill data-max="{int(size * 1.6)}" style="font-size:{size}px">{rows}</div>'
    return "".join(f'<div style="display:grid;grid-template-columns:{int(num_size * 1.25)}px minmax(0,1fr);gap:12px;margin-top:{gap if i > 1 else 0}px;align-items:baseline">'
                   f'<span style="font-size:{num_size}px;font-weight:800;color:{MUTE};letter-spacing:-0.03em">{i}</span>'
                   f'<span style="font-size:{size}px;font-weight:800;line-height:1.08;letter-spacing:-0.025em;text-wrap:pretty">{t(h)}</span></div>'
                   for i, h in items)


def story_list(title, headlines, label, foot=CTA_ARTICLES, lead_photo="", lead_credit="", kicker="Briefing"):
    """A numbered list: the last 12 hours, the day's top five, a topic board, the most shared and saved.
    With a photo for the first headline the list becomes a front page: the lead on the photo, the rest under it.
    Without one, the title is set large and the rows fill the frame from the bottom up."""
    n = len(headlines)
    if lead_photo and n >= 3:
        lead, rest = headlines[0], list(enumerate(headlines[1:], 2))
        size = 38 if n >= 5 else 42
        body = (_h(title, 64, color=DIM, lh=1, track=-0.03)
                + f'<div style="margin-top:28px;display:grid;grid-template-columns:78px minmax(0,1fr);gap:12px;align-items:baseline">'
                f'<span style="font-size:70px;font-weight:800;letter-spacing:-0.03em">1</span>'
                + _h(t(lead), _scale(lead, ((50, 76), (75, 68), (999, 60)))) + '</div>'
                + _credit(lead_credit)
                + f'<div style="margin-top:52px">{_rows(rest, size, 30, 46)}</div>')
        return _frame(body, kicker, label, foot, lead_photo, depth=900)
    size, gap = ((70, 56) if n <= 3 else (58, 44) if n == 4 else (48, 34))
    body = (f'{_story_head(title, 150 if n <= 3 else 130 if n == 4 else 112)}'
            f'<div style="flex:1;min-height:60px"></div>{_rows(list(enumerate(headlines, 1)), size, gap, 72, fit=True)}')
    return _frame(body, kicker, label, foot, fit=True)


def story_number(figure, headline, label, unit="", qualifier="", photo="", credit=""):
    """One figure from a published post and the headline it belongs to. A quantity carries its unit; a qualifier the
    headline puts before it ("Up to") stays, so the figure is never stated more firmly than it was."""
    size = 440 if len(figure) <= 3 else 360 if len(figure) <= 4 else 290 if len(figure) <= 6 else 220
    pre = _h(e(qualifier), 72, color=DIM, lh=1) if qualifier else ""
    unit_html = _h(e(unit), 110, top=8, lh=1) if unit else ""
    # without a photo the frame is all type: the figure and the headline grow into the space the photo held
    head = _scale(headline, ((50, 64), (75, 58), (999, 52))) if photo else _scale(headline, ((50, 112), (75, 100), (999, 88)))
    # Franklin 800 figures run near 0.75 em: at 0.62 "$300M" ran off the frame and the gate held it (2026-11-28); the
    # photo frame had no cap at all, and "$1,234,567,890" ran off it at 220 px (there it is capped by the longest run
    # without a space, since "2.5 billion won" wraps)
    if photo:
        # lower-case letters run narrower than figures, about 0.6 em ("billion" fits at 220 px)
        run = max((sum(0.6 if c.islower() else 0.75 for c in w) for w in figure.split()), default=0.75)
        size = min(size, int(936 / run))
    if not photo:
        size = min(int(size * 1.3), int(936 / (0.75 * max(len(figure), 1))))
        if size < 300:  # a long figure set smaller leaves room: the headline takes it
            head = _scale(headline, ((50, 132), (75, 118), (999, 104)))
    body = (pre + _h(e(figure), size, top=8 if qualifier else 0, lh=0.84, track=-0.055) + unit_html
            + _h(t(headline), head, top=56 if photo else 72, lh=1.06) + _credit(credit))
    return _frame(body if photo else f'<div style="flex:1"></div>{body}', "The number", label, CTA_ARTICLE, photo, depth=900,
                  align="flex-end" if photo else "center")


def _logo_chip(uri, h=110, pad=None):
    """A story's logo chip: the one chip spec (logo_chip) at the story's size."""
    return logo_chip(uri, round(h / (1 - 2 * CHIP_PAD))) if uri else ""


def story_company(logo_uri, name, rows, label, photo="", credit=""):
    """Company file: the company's last headlines, newest first, each with its date, under its logo (on its own
    photo when it has one). rows are (date, headline)."""
    items = "".join(f'<div style="margin-top:{44 if i else 0}px">'
                    f'<div style="font-size:34px;font-weight:700;letter-spacing:3px;text-transform:uppercase;color:{MUTE}">{e(d)}</div>'
                    f'<div style="margin-top:10px;font-size:{_scale(h, ((55, 54), (80, 48), (999, 44)))}px;font-weight:800;line-height:1.08;letter-spacing:-0.025em">{t(h)}</div></div>'
                    for i, (d, h) in enumerate(rows))
    top = _logo_chip(logo_uri) or _h(t(name), 120, lh=0.95)
    body = (f'{"" if photo else _story_head("Company<br>file.")}<div style="flex:1;min-height:40px"></div>{top}'
            f'<div style="margin-top:64px">{items}</div>{_credit(credit)}')
    return _frame(body, "Company file", label, CTA_ARTICLES, photo, depth=860)


def story_person(photo_uri, name, headline, credit, label):
    """In the news: the person of the day in a licensed portrait, full frame, with the headline that put them there."""
    body = (_h(t(name), _scale(name, ((14, 150), (20, 124), (999, 104))), lh=0.9, track=-0.045)
            + _h(t(headline), _scale(headline, ((55, 60), (80, 54), (999, 48))), color=DIM, top=36, weight=700, lh=1.12, track=-0.02)
            + _credit(credit))
    return _frame(body, "In the news", label, CTA_ARTICLE, photo_uri, portrait=True, depth=1180)


def _options(options, size=56, cols=1):
    """Lettered options. data-opt marks each one so the answer story and the tests can read them back."""
    tiles = "".join(f'<div data-opt="{"ABCD"[i]}" style="display:flex;gap:28px;align-items:baseline;padding:30px 36px;border:3px solid {RULE};border-radius:18px">'
                    f'<span style="font-size:{size - 8}px;font-weight:800;color:{MUTE}">{"ABCD"[i]}</span>'
                    f'<span data-t style="font-size:{size}px;font-weight:800;letter-spacing:-0.025em;line-height:1.04">{e(o)}</span></div>'
                    for i, o in enumerate(options))
    return f'<div style="display:grid;grid-template-columns:repeat({cols},minmax(0,1fr));gap:20px">{tiles}</div>'


BLANK = f'<span style="display:inline-block;min-width:220px;border-bottom:12px solid {INK}">&nbsp;</span>'


def _marked(headline, mark):
    """The headline as markup with the filled-in value picked out: the one place the answer sits in the sentence."""
    m = re.search(rf"(?<![\w.,$€£]){re.escape(mark)}(?!\w)", headline, re.I) if mark else None
    if not m:
        return e(headline)
    return (f'{e(headline[:m.start()])}<span style="background:{INK};color:{STORY_BG};padding:0 10px;border-radius:8px;'
            f'box-decoration-break:clone;-webkit-box-decoration-break:clone">{e(m.group(0))}</span>{e(headline[m.end():])}')


# Quiz pairs. The answer is the very next story, so swiping from the question must look like one option lighting up
# in place: both frames come from _qa with the same slots. Every block sits at a fixed position, the options have a
# fixed height and one font size for the pair, so neither a longer title nor the filled-in headline can move them.
QA_TITLE_TOP, QA_TITLE_H = 330, 280          # two lines at 140 px
QA_PROMPT_GAP, QA_OPT_GAP, QA_FOOT_TOP = 40, 18, 1558
QA_CELL_H = {"bigger": 350, "photo": 104, "text": 116}


def _fit_px(texts, width, base, floor=34, em=0.6):
    """One font size for every text in the set: the largest that sets the longest on one line in `width` px."""
    n = max((len(t) for t in texts), default=1) or 1
    return max(floor, min(base, int(width / (em * n))))


def _qa_slots(options, kind, photo):
    cols = 1 if kind == "bigger" or max((len(o) for o in options), default=0) > (13 if photo else 10) else 2
    cell_h = QA_CELL_H["bigger" if kind == "bigger" else "photo" if photo else "text"]
    rows = -(-len(options) // cols)
    opt_h = rows * cell_h + (rows - 1) * QA_OPT_GAP
    opt_top = QA_FOOT_TOP - 56 - opt_h
    return cols, cell_h, opt_top


def _qa(options, label, *, title, prompt="", prompt_size=60, kind="text", photo="", credit="", chip="",
        right=None, figs=(), subs=(), kinds=(), cta=CTA_ANSWER, text_px=None):
    """One frame of a quiz pair. right=None is the question; an index is the answer with that option lit."""
    cols, cell_h, opt_top = _qa_slots(options, kind, photo)
    cell_w = (936 - (cols - 1) * 20) // cols
    px = text_px or _fit_px(options, cell_w - 64 - 90, 92 if kind == "bigger" else 58 if cols == 1 else 56)
    cells = ""
    for i, o in enumerate(options):
        on = right == i
        look = (f"background:{INK};color:{STORY_BG};border-color:{INK}" if on else
                f"color:{MUTE if right is not None else INK}")
        x, y = (i % cols) * (cell_w + 20), (i // cols) * (cell_h + QA_OPT_GAP)
        fig = (f'<span style="position:absolute;right:32px;top:30px;font-size:72px;font-weight:800;letter-spacing:-0.03em">{e(figs[i])}</span>'
               if right is not None and i < len(figs) and figs[i] else "")
        sub_c = "#3a3a3a" if on else MUTE
        # the headline under a figure only when it fits its one line: cut short with an ellipsis it was clipped text,
        # which the visual gate holds (gate.py)
        sub = (f'<div style="position:absolute;left:32px;right:32px;bottom:26px;font-size:34px;font-weight:600;line-height:1.2;color:{sub_c};'
               f'white-space:nowrap">{e(subs[i])}</div>' if right is not None and i < len(subs) and subs[i]
               and len(subs[i]) * 34 * 0.5 <= cell_w - 64 else "")
        kind_l = (f'<div style="margin-top:12px;font-size:44px;font-weight:700;color:{sub_c if on else DIM}">{e(kinds[i])}</div>'
                  if i < len(kinds) and kinds[i] else "")
        if kind == "bigger":
            inner = (f'<div style="font-size:64px;font-weight:800;line-height:1;color:{STORY_BG if on else MUTE}">{"AB"[i]}</div>'
                     f'<div style="margin-top:22px;white-space:nowrap"><span data-t style="font-size:{px}px;font-weight:800;line-height:1;letter-spacing:-0.035em">{e(o)}</span></div>'
                     f'{kind_l}{fig}{sub}')
            pad = "28px 32px"
        else:
            inner = (f'<span style="font-size:{px - 6}px;font-weight:800;width:62px;flex:none;color:{STORY_BG if on else MUTE}">{"ABCD"[i]}</span>'
                     f'<span data-t style="font-size:{px}px;font-weight:800;letter-spacing:-0.025em;white-space:nowrap">{e(o)}</span>')
            pad = "0 32px"
        flex = "" if kind == "bigger" else "display:flex;align-items:center;gap:20px;"
        cells += (f'<div data-opt="{"ABCD"[i]}"{" data-on" if on else ""} data-box style="position:absolute;left:{x}px;top:{y}px;width:{cell_w}px;'
                  f'height:{cell_h}px;{flex}padding:{pad};border:3px solid {RULE};border-radius:18px;{look}">{inner}</div>')
    bg = ""
    if photo:
        depth = opt_top - 150
        pos = _story_pos(photo, 1080, depth, True)
        bg = (f'<img data-bleed src="{photo}" style="position:absolute;left:0;top:0;width:1080px;height:{depth}px;object-fit:cover;object-position:{pos}">'
              f'<div style="position:absolute;left:0;top:0;width:1080px;height:{depth + 2}px;background:linear-gradient(180deg,'
              f'rgba(18,18,18,.72) 0px,rgba(18,18,18,.35) 300px,rgba(18,18,18,0) 460px,rgba(18,18,18,0) {depth - 520}px,'
              f'rgba(18,18,18,.9) {depth - 160}px,{STORY_BG} {depth}px)"></div>')
    # with a portrait the title and the prompt sit low, over the fade, so the face keeps the top of the frame
    # one line of title and a short prompt slot (two lines and the credit) beside a portrait
    title_h = 140 if photo else QA_TITLE_H
    title_top = opt_top - 44 - 210 - QA_PROMPT_GAP - title_h if photo else QA_TITLE_TOP
    title_html = (f'<div data-slot="title" style="position:absolute;left:{SIDE}px;right:{SIDE}px;top:{title_top}px;height:{title_h}px;'
                  f'display:flex;align-items:flex-end;justify-content:space-between;gap:24px">'
                  f'<div style="font-size:{132 if photo else 140}px;font-weight:800;line-height:.9;letter-spacing:-0.045em">{title}</div>{chip}</div>')
    p_top = title_top + title_h + QA_PROMPT_GAP
    prompt_html = (f'<div data-slot="prompt" style="position:absolute;left:{SIDE}px;right:{SIDE}px;top:{p_top}px;height:{opt_top - 44 - p_top}px;'
                   f'display:flex;flex-direction:column;justify-content:flex-end;overflow:hidden">'
                   f'<div style="font-size:{prompt_size}px;font-weight:800;line-height:1.14;letter-spacing:-0.025em;color:{INK if right is None else DIM};'
                   f'text-wrap:balance">{prompt}</div>{_credit(credit)}</div>')
    return head() + f"""
<div style="position:relative;width:1080px;height:1920px;background:{STORY_BG};color:{INK};font-family:'Libre Franklin',sans-serif;overflow:hidden">
{bg}{_kicker("Quiz", label, bool(photo))}{title_html}{prompt_html}
<div data-slot="options" style="position:absolute;left:{SIDE}px;top:{opt_top}px;width:936px">{cells}</div>
<div data-slot="foot" style="position:absolute;left:{SIDE}px;right:{SIDE}px;top:{QA_FOOT_TOP}px">{_foot_row(cta).replace('margin-top:56px;', '')}</div>
</div></body></html>"""


def quiz_pair(title, options, right, label, *, hint="", headline="", mark="", kind="text", photo="", q_credit="", a_credit="",
              logo_uri="", figs=(), subs=(), kinds=()):
    """(question, answer) for one quiz, from one set of slots. hint is the question's headline with ___ for the gap;
    headline and mark are the answer's full headline and the value picked out in it."""
    size = (44 if photo else _scale(max(hint, headline, key=len), ((50, 72), (75, 64), (999, 56)))) if (hint or headline) else 60
    cols, cell_h, _ = _qa_slots(options, kind, photo)
    px = _fit_px(options, (936 - (cols - 1) * 20) // cols - 64 - 90, 92 if kind == "bigger" else 58 if cols == 1 else 56)
    common = dict(prompt_size=size, kind=kind, photo=photo, figs=figs, subs=subs, kinds=kinds, text_px=px)
    q = _qa(options, label, title=title, prompt=e(hint).replace("___", BLANK), credit=q_credit, **common)
    chip = _logo_chip(logo_uri, 64, "18px 28px") if logo_uri else ""
    title_a = f'<span style="white-space:nowrap">Answer {"ABCD"[right]}</span>'
    if kind == "bigger" and len(figs) == 2 and len(options) == 2:
        # made to be shared: the result as a sentence in the title slot, the options lit in place as on every answer
        title_a = f'<span data-result style="font-size:0.62em;line-height:1.04;letter-spacing:-0.02em;display:block">{bigger_result(options, right, figs, kinds)}</span>'
    a = _qa(options, label, title=title_a, prompt=_marked(headline, mark),
            credit=a_credit, chip=chip, right=right, cta=CTA_ARTICLE, **common)
    return q, a


def _money(fig):
    """(currency, value) of "$6B" or "€5.3 billion", or None."""
    m = re.match(r"^\s*([$€£])\s?(\d[\d,]*(?:\.\d+)?)\s?(B|M|K|T|bn|billion|million|thousand|trillion)?\s*$", fig or "", re.I)
    if not m:
        return None
    mult = {"b": 1e9, "bn": 1e9, "billion": 1e9, "m": 1e6, "million": 1e6, "k": 1e3, "thousand": 1e3, "t": 1e12,
            "trillion": 1e12}.get((m.group(3) or "").lower(), 1)
    return m.group(1), float(m.group(2).replace(",", "")) * mult


def times(a, b):
    """How many times the bigger figure is the smaller, said plainly ("20 times"), or "" when the two are not money
    in the same currency or the gap is under 1.5 times (then "bigger" says enough)."""
    x, y = _money(a), _money(b)
    if not x or not y or x[0] != y[0] or not y[1]:
        return ""
    r = x[1] / y[1]
    if r < 1.5:
        return ""
    return f"{r:.1f}".rstrip("0").rstrip(".") + " times" if r < 10 else f"{round(r):,} times"


def bigger_result(options, right, figs, kinds):
    """The answer to Which is bigger? as a sentence a screenshot carries on its own: "Verizon’s deal value is 20 times
    bigger." (Kerem, 2026-11-27: the answer should be easy to screenshot and pass on.)"""
    win = right
    gap = times(figs[win], figs[1 - win])
    kind = (kinds[win] if kinds else "") or "figure"
    return f"{e(options[win])}&rsquo;s {e(kind)} is {gap + ' ' if gap else ''}bigger."


def story_quiz(hint, label, options=(), title="Guess the<br>company."):
    """The question side of a quiz pair (Guess the company, Fill the number)."""
    return quiz_pair(title, list(options), 0, label, hint=hint)[0]


def story_whois(photo_uri, label, options, credit=""):
    """The question side of Who is this?: the portrait, no name, four names."""
    return quiz_pair("Who is this?", list(options), 0, label, kind="photo", photo=photo_uri, q_credit=credit)[0]


def story_bigger(kind, a, b, label):
    """The question side of Which is bigger?: two companies and the kind of figure compared. No figure."""
    return quiz_pair("Which is<br>bigger?", [a[0], b[0]], 0, label, kind="bigger", kinds=[kind, kind])[0]


def story_answer(letter, options, label, headline="", mark="", logo_uri="", photo_uri="", credit=""):
    """The answer side alone, for callers that have no question; the desk builds both sides with quiz_pair."""
    texts = [o if isinstance(o, str) else o[0] for o in options]
    figs = [("" if isinstance(o, str) else (tuple(o) + ("", ""))[1]) for o in options]
    subs = [("" if isinstance(o, str) else (tuple(o) + ("", ""))[2]) for o in options]
    kind = "bigger" if any(figs) else "photo" if photo_uri else "text"
    return quiz_pair("", texts, "ABCD".index(letter), label, headline=headline, mark=mark, kind=kind, photo=photo_uri,
                     a_credit=credit, logo_uri=logo_uri, figs=figs, subs=subs)[1]


def story_numbers(rows, label):
    """The week in numbers: up to five figures from the week's posts, each with its headline. A row is
    (figure, headline, unit, qualifier); the type steps down with the row count."""
    n = len(rows)
    # three figures fill the frame at this size; the headlines under them are read, not skimmed (round 2, 2026-11-27)
    fig, txt, gap = (150, 46, 60) if n <= 3 else (120, 40, 44) if n == 4 else (104, 36, 34)
    items = ""
    for i, (f, h, *extra) in enumerate(rows):
        u, q = (list(extra) + ["", ""])[:2]
        items += (f'<div style="margin-top:{gap if i else 0}px"><div style="font-size:{fig}px;font-weight:800;letter-spacing:-0.045em;line-height:.92">'
                  + (f'<span style="font-size:{fig * 4 // 10}px;letter-spacing:-0.02em;color:{DIM}">{e(q)} </span>' if q else "")
                  + e(f) + (f'<span style="font-size:{fig // 2}px;letter-spacing:-0.03em"> {e(u)}</span>' if u else "") + '</div>'
                  f'<div style="margin-top:8px;font-size:{txt}px;font-weight:700;line-height:1.16;color:{DIM}">{t(h)}</div></div>')
    body = f'{_story_head("The week<br>in numbers.", 120)}<div style="flex:1;min-height:40px"></div>{items}'
    return _frame(body, "Week in numbers", label, CTA_ARTICLES)


def story_today(logo_uris, label):
    """In the news today: the logos of the companies in today's headlines."""
    # full rows only: a lone tile on the last row reads as a mistake (2x2, 2x3 or 3x3)
    logo_uris = logo_uris[:9] if len(logo_uris) >= 9 else logo_uris[:6] if len(logo_uris) >= 6 else logo_uris[:4]
    n = len(logo_uris)
    cols = 2 if n <= 4 else 3
    side = (936 - 24 * (cols - 1)) // cols
    tiles = "".join(f'<div style="width:{side}px;height:{side}px;background:#fff;'
                    f'display:flex;align-items:center;justify-content:center"><img src="{u}" style="max-width:72%;max-height:56%;object-fit:contain"></div>'
                    for u in logo_uris)
    body = (f'{_story_head("In the news<br>today.", 140)}<div style="flex:1;min-height:40px"></div>'
            f'<div style="display:flex;flex-wrap:wrap;gap:24px;width:936px">{tiles}</div>')
    return _frame(body, "Today", label, CTA_ARTICLES)


# Market moves are the one place green and red appear (brand rule): the site's dark-theme --up/--down/--soft
# (assets-site/site.css), each above 7:1 on the #121212 story ground. The arrow or the word carries the direction too.
UP, DOWN, FLAT = "#4cc38a", "#ff8a80", "#a0a0a0"


# The same on the white feed slides: the site's light-theme --up/--down/--soft, each above 4.5:1 on white.
PAPER_UP, PAPER_DOWN, PAPER_FLAT = "#0b6e3a", "#b42318", GREY


def _move_color(move, paper=False):  # paper: the white slides that remain (lasttime); the data carousel is dark now
    m = (move or "").lstrip()
    up, down, flat = (PAPER_UP, PAPER_DOWN, PAPER_FLAT) if paper else (UP, DOWN, FLAT)
    return up if m.startswith(("▲", "Up")) else down if m.startswith(("▼", "Down")) else flat


def story_markets(title, rows, label, source, more=False):
    """Markets close: official prints only, one row each. A row is (name, value, move, date); the move is against the
    previous print, set with an arrow, never colour; the date is shown only when the print is not today's."""
    # the rows fill the frame: at 50 px with 24 px between, a fifth of the frame stood empty under the title (gate.py)
    gap = 64 if len(rows) <= 5 else 40
    items = "".join(f'<div style="display:grid;grid-template-columns:minmax(0,1fr) auto;column-gap:32px;align-items:center;margin-top:{gap if i else 0}px">'
                    f'<div><div style="font-size:58px;font-weight:800;letter-spacing:-0.025em;line-height:1.05">{e(n)}</div>'
                    + (f'<div style="margin-top:4px;font-size:34px;font-weight:600;color:{DK_MUTED}">{e(d)}</div>' if d else "")
                    + f'</div><div style="text-align:right;white-space:nowrap"><div style="font-size:72px;font-weight:800;letter-spacing:-0.04em;line-height:1">{e(v)}</div>'
                    f'<div data-move style="margin-top:6px;font-size:38px;font-weight:700;color:{_move_color(c)}">{e(c)}</div></div></div>'
                    for i, (n, v, c, d) in enumerate(rows))
    body = (f'{_story_head(e(title), 104)}<div style="flex:1;min-height:40px"></div>{items}'
            f'<div data-credit style="margin-top:40px;font-size:28px;line-height:1.3;color:{DK_MUTED}">{e(source)}</div>')
    return _frame(body, "Markets close", label, "Rates and energy next" if more else "Every rate: link in bio", dk=True)


def _chart_svg(pts, w=936, h=560, ink=INK, rule=RULE, halo=None):
    """A bare line chart: the series as one line, a hairline at its first value, the last value marked. halo is the
    ground colour, drawn as a ring round the last point so the dot stands off the line on a dark slide."""
    vals = [v for _, v in pts]
    lo, hi = min(vals), max(vals)
    pad = (hi - lo) * 0.08 or 1
    lo, hi = lo - pad, hi + pad
    # the plot is inset by the last point's ring (r 14 + 3) so that neither it nor the line's round cap leaves the chart's box into
    # the slide's 72 px margins: the dot ran to x=1018 of 1080 (audit 2026-12-02)
    inset = 18
    xy = [(round(inset + i * (w - 2 * inset) / (len(pts) - 1), 1), round(h - (v - lo) / (hi - lo) * h, 1)) for i, (_, v) in enumerate(pts)]
    line = " ".join(f"{x},{y}" for x, y in xy)
    y0 = xy[0][1]
    return (f'<svg width="{w}" height="{h}" viewBox="0 0 {w} {h}" style="display:block;overflow:visible">'
            f'<line x1="0" y1="{y0}" x2="{w}" y2="{y0}" stroke="{rule}" stroke-width="3" stroke-dasharray="10 10"/>'
            f'<polyline points="{line}" fill="none" stroke="{ink}" stroke-width="7" stroke-linejoin="round" stroke-linecap="round"/>'
            f'<circle cx="{xy[-1][0]}" cy="{xy[-1][1]}" r="14" fill="{ink}"' + (f' stroke="{halo}" stroke-width="6"' if halo else "") + '/></svg>')


def story_chart(name, pts, first, last, move, span, label, source):
    """One series over its last months, from the official prints: the name, the move in words a reader can check
    against the line, the first and last values with their dates under the ends of the line."""
    body = (f'{_h(e(name), 120, lh=0.92, track=-0.04)}'
            f'{_h(e(move), 64, color=_move_color(move), top=24, lh=1.05, track=-0.03)}'
            f'<div style="flex:1;min-height:40px"></div>{_chart_svg(pts, h=820, ink=ACCENT, rule=RULE, halo=COVER_BG)}'
            f'<div style="margin-top:28px;display:flex;justify-content:space-between;font-size:34px;font-weight:700;color:{DK_MUTED}">'
            f'<span>{e(first)}</span><span style="color:{INK}">{e(last)}</span></div>'
            f'<div data-credit style="margin-top:28px;font-size:28px;line-height:1.3;color:{DK_MUTED}">{e(source)}</div>')
    return _frame(body, f"Chart · {span}", label, "More numbers: link in bio", dk=True)


def _paper(kicker, inner, brand=BRAND):
    """A white 1080x1350 feed slide: kicker row on the 2px rule, the content, the footer. The last Last-time slides use
    it; the data carousel moved to _data_slide."""
    return head() + f"""
<div style="width:1080px;height:1350px;padding:72px;background:{WHITE};color:{BLACK};font-family:'Libre Franklin',sans-serif;display:flex;flex-direction:column">
<div style="min-height:68px;padding-bottom:20px;border-bottom:2px solid {BLACK};font-size:24px;color:{GREY};display:flex;align-items:center">{_meta_html(kicker, BLACK)}</div>
{inner}
<div style="flex:1"></div>
<div style="margin-top:28px;display:flex;justify-content:space-between;align-items:baseline;font-size:24px">
<span style="font-size:34px;font-weight:800;letter-spacing:{TRACK}">{e(brand['name'])}</span><span style="color:{GREY}">{e(domain())}</span></div>
</div></body></html>"""


def _data_slide(label, meta, inner, brand=BRAND):
    """A dark 1080x1350 slide of the data carousel, in the cover system: the brand mark and the accent kicker on top
    (dk_head), the content, the site at the foot. Nothing in the top-right square Instagram's counter covers."""
    return head().replace("<body>", f'<body style="background:{COVER_BG}">') + f"""
<div data-col style="width:1080px;height:1350px;padding:64px 72px 72px;background:{COVER_BG};color:{WHITE};font-family:'Libre Franklin',sans-serif;display:flex;flex-direction:column">
{dk_head(label, meta)}
{inner}
<div style="flex:1"></div>
{_wordmark_row(brand)}
</div></body></html>"""


def feed_chart(name, pts, first, last, move, span, label, source):
    """First slide of the data carousel: the series that moved most over the span, as on the Chart story: the line in the
    accent on the dark ground, the first and last values with their dates under its ends."""
    inner = (f'<h2 style="margin:48px 0 0;font-size:96px;font-weight:800;line-height:0.95;letter-spacing:-0.04em">{e(name)}</h2>'
             f'<div data-move style="margin-top:20px;font-size:44px;font-weight:700;line-height:1.1;letter-spacing:-0.02em;color:{_move_color(move)}">{e(move)}</div>'
             f'<div style="margin-top:72px">{_chart_svg(pts, 936, 600, ink=ACCENT, rule=RULE, halo=COVER_BG)}</div>'
             f'<div class="num" style="margin-top:28px;display:flex;justify-content:space-between;font-size:32px;font-weight:700;color:{DK_MUTED}">'
             f'<span>{e(first)}</span><span style="color:{WHITE}">{e(last)}</span></div>'
             f'<div data-credit style="margin-top:28px;font-size:26px;line-height:1.35;color:{DK_MUTED}">{e(source)}</div>')
    return _data_slide(f"Chart \u00b7 {span}", label, inner)


def feed_close(groups, label, source):
    """Second slide: the close as a table, every row with its own print date. groups is [(heading, rows)], a row
    (name, value, move, date); moves in green, red or grey on the dark ground, the arrow carrying the direction too."""
    # eleven rows (the full close) at 13 + 12 px of padding ran the foot to y=1328 of 1350; with more than nine rows they tighten
    pad = "13px 0 12px" if sum(len(r) for _, r in groups) <= 9 else "9px 0 8px"

    def row(n, v, c, d):
        return (f'<div style="display:grid;grid-template-columns:1fr 150px 260px 156px;column-gap:16px;white-space:nowrap;align-items:baseline;'
                f'padding:{pad};border-bottom:1px solid {DK_LINE}">'
                f'<span style="font-size:32px;font-weight:700;letter-spacing:-0.01em">{e(n)}</span>'
                f'<span class="num" style="text-align:right;font-size:34px;font-weight:800;letter-spacing:-0.02em">{e(v)}</span>'
                f'<span class="num" data-move style="text-align:right;font-size:27px;font-weight:700;color:{_move_color(c)}">{e(c)}</span>'
                f'<span class="num" data-date style="text-align:right;font-size:26px;font-weight:500;color:{DK_MUTED}">{e(d)}</span></div>')
    blocks = "".join(f'<div style="margin-top:{36 if i else 28}px;padding-bottom:8px;border-bottom:2px solid {WHITE};font-size:26px;'
                     f'font-weight:700;letter-spacing:0.14em;text-transform:uppercase;color:{DK_MUTED}">{e(h)}</div>' + "".join(row(*r) for r in rows)
                     for i, (h, rows) in enumerate(groups))
    inner = (f'<h2 style="margin:40px 0 0;font-size:72px;font-weight:800;line-height:1;letter-spacing:-0.035em">Markets close.</h2>'
             f'{blocks}<div data-credit style="margin-top:24px;font-size:26px;line-height:1.35;color:{DK_MUTED}">{e(source)}</div>')
    return _data_slide("Markets close", label, inner)


def story_follow(handle, line, label):
    # centred and set larger: anchored at the foot, the frame was more than half empty (post QA 2026-11-27)
    body = ('<div style="flex:1"></div>' + _h(e(handle), 168, lh=0.9, track=-0.05)
            + _h(e(line), 116, color=DIM, top=72, lh=1.02, track=-0.035)
            + _h("Business, markets, tech and world news from named newsrooms, every day.", 76, color=MUTE, top=88,
                 weight=700, lh=1.12, track=-0.02))
    return _frame(body, "Follow", label, "Tap the name above to follow", align="center")


def story_games(rows, label, link):
    """Today's games: each game's name and puzzle number, then where to play. No hint of any answer."""
    items = "".join(f'<div style="display:flex;justify-content:space-between;align-items:baseline;padding:52px 0;'
                    f'border-top:2px solid {RULE}"><span style="font-size:88px;font-weight:800;letter-spacing:-0.03em">{e(n)}</span>'
                    f'<span class="num" style="font-size:60px;color:{DIM}">{e(no)}</span></div>' for n, no in rows)
    # the title under the kicker and the rows grown to fill the frame (gate.py measured a sixth of it empty)
    body = (_h("Today&rsquo;s<br>games.", 160, lh=0.92, track=-0.045)
            + f'<div style="flex:1;min-height:56px"></div><div>{items}</div>'
            + _h(e(link), 64, color=DIM, top=56, weight=500, track=-0.01))
    return _frame(body, "Play", label, "New puzzles every day", align="space-between")


def feed_card(story, brand=BRAND, tag=None):
    return card(story, brand)


pro_card = feed_card  # LinkedIn takes the same card


def daily_cover(day_label, headlines, brand=BRAND):
    """First slide of the Instagram carousel: the date, the count, and the stories in swipe order."""
    items = "".join(f'<li style="margin-top:22px"><span style="color:{GREY}">{i:02d}</span>&nbsp;&nbsp;{t(h)}</li>'
                    for i, h in enumerate(headlines, 1))
    return head() + f"""
<div style="width:1080px;height:1350px;padding:72px;background:{WHITE};color:{BLACK};font-family:'Libre Franklin',sans-serif;display:flex;flex-direction:column">
<div style="font-size:24px;font-weight:500;color:{GREY}">{e(day_label)}</div>
<h1 style="margin:88px 0 0;font-size:128px;font-weight:800;line-height:0.95;letter-spacing:-3px">Today: {len(headlines)} stories</h1>
<div style="flex:1"></div>
<ol style="list-style:none;margin:0;padding:0;font-size:{30 if len(headlines) <= 5 else 27}px;font-weight:500;line-height:1.25">{items}</ol>
<div style="margin-top:64px;display:flex;justify-content:space-between;align-items:baseline;font-size:24px">
<span style="font-size:34px;font-weight:800;letter-spacing:{TRACK}">{e(brand['name'])}</span><span style="color:{GREY}">Swipe through the news</span></div>
</div></body></html>"""


def carousel(stories, week_label, brand=BRAND):
    """LinkedIn document post: a cover, then one card per story, printed to PDF."""
    cover = f"""<section style="width:1080px;height:1350px;padding:72px;background:{WHITE};color:{BLACK};font-family:'Libre Franklin',sans-serif;display:flex;flex-direction:column;page-break-after:always">
<div style="font-size:24px;font-weight:500;color:{GREY}">{e(week_label)}</div><div style="flex:1"></div>
<h1 style="margin:0;font-size:120px;font-weight:800;line-height:0.95;letter-spacing:-3px">Top {len(stories)} this week</h1>
<div style="margin-top:64px;font-size:34px;font-weight:800">{e(brand['name'])}</div></section>"""
    pages = [cover]
    for s in stories:
        inner = card(s, brand).split("<body>", 1)[1].rsplit("</body>", 1)[0]
        pages.append(f'<section style="page-break-after:always">{inner}</section>')
    return head().replace("</style>", "@page{size:1080px 1350px;margin:0}</style>") + "".join(pages) + "</body></html>"


# The daily recap reel: 1080x1920 frames on the story canvas (near-black ground, light type, Libre Franklin),
# the same dark the stories use. The opening frame is the wordmark and the date, nothing that announces the video.

def _reel_shell(inner):
    return head().replace("<body>", f'<body style="background:{COVER_BG}">') + (f'<div style="width:1080px;height:1920px;background:{COVER_BG};color:{WHITE};'
                     f"font-family:'Libre Franklin',sans-serif;display:flex;flex-direction:column\">{inner}</div></body></html>")


def reel_cover(date_label, brand=BRAND):
    """date_label is the day, "26 Nov"."""
    return _reel_shell(
        f'<div style="flex:1;display:flex;flex-direction:column;justify-content:center;padding:0 72px">'
        f'<div style="font-size:150px;font-weight:800;letter-spacing:-6px;line-height:1">{e(brand["name"].rstrip("."))}<span style="color:{ACCENT}">.</span></div>'
        f'<div style="margin-top:36px;display:flex;align-items:center;gap:24px;font-size:48px;font-weight:700;letter-spacing:0.2em;text-transform:uppercase;'
        f'color:{ACCENT}"><span style="display:inline-block;width:80px;height:10px;background:{ACCENT}"></span>{e(date_label)}</div></div>')


def reel_card(n, total, headline, topic, card_uri=""):
    """One story: the card at full width, centred, under a kicker big enough to read on a phone. Without the card
    image the headline is set large instead."""
    kicker = (f'<div style="padding:150px 72px 0;display:flex;justify-content:space-between;align-items:baseline;'
              f'font-size:46px;font-weight:700;letter-spacing:0.2em;text-transform:uppercase;color:{ACCENT}">'
              f'<span class="num">{n:02d} / {total:02d}</span><span>{e(topic)}</span></div>')
    if card_uri:
        mid = (f'<div style="flex:1;display:flex;align-items:center"><img src="{card_uri}" '
               f'style="width:1080px;height:1350px;display:block"></div>')
    else:
        mid = (f'<div style="flex:1;display:flex;align-items:center;padding:0 72px"><h1 style="margin:0;'
               f'font-size:{_size(headline, 104, 92, 78)}px;font-weight:700;line-height:1.06;letter-spacing:-0.02em">{t(headline)}</h1></div>')
    return _reel_shell(kicker + mid + '<div style="height:150px"></div>')


def reel_end(url=None, line="Sources for every story"):
    url = url or domain()
    return _reel_shell(
        f'<div style="flex:1;display:flex;flex-direction:column;justify-content:center;padding:0 72px">'
        f'<div style="font-size:92px;font-weight:800;letter-spacing:-3px;line-height:1.05">{e(url)}</div>'
        f'<div style="margin-top:36px;font-size:64px;font-weight:600;color:{DK_MUTED};letter-spacing:-1.5px">{e(line)}</div></div>')
