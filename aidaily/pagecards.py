"""Share cards for the pages that are not articles: the og:image a link preview shows for them.

Until 12 Dec 2026 every page but an article, the front page and /play/ used og-default.png: 14 of 14 other page types
sampled the day before showed the same image in a share, and Google advises against a generic image such as a logo
(social research of 11 Dec 2026, item T27). Each of these pages now has a card of its own, in the cover system
(templates.py):

  - a company's or a person's page: a photo of that subject when one of its articles carries one whose own file title
    names it, in the article card's look (site.card_html) with the name where the headline stands; else the name on
    the field, beside the company's logo when the page shows one;
  - a ranking: its title and its first three rows;
  - an explainer: its question and what the number is;
  - every other page: its own title and the sentence that describes it, the two the page already hands to site.page.
    A set of pages that grows by the day (an archive day, a dated brief or paper, an older number of the day, a later
    page of a listing) shares the card of its set, so the number of cards does not grow with the calendar.

A card carries the page's own words and nothing else: no credit, no source line (owner, 10 Dec 2026). The page whose card
shows a photo prints that photo's credit (credit()).

site.page asks plan() for a page's image while the pages are written; finish() makes the cards at the end of the build.
The build job in CI has ten minutes, and 6 of the 21 builds it ran between 18:45 and 23:45 UTC on 11 Dec 2026 were
cancelled at that limit (most of a build is one Chrome start per article card). So these cards must cost a build next
to nothing, and a bounded time at worst:
  - a card's file name ends in a hash of everything it shows (its words, the stylesheet, the bytes of its photo and
    logo), so a file the live site already serves under that name is the same card: finish() copies it from there and
    draws only the cards that are new or changed (og/page-cards.json lists the names that hold a real drawing);
  - the cards that must be drawn go twelve to a sheet in one Chrome start and are cut apart;
  - copying stops after FETCH_SECONDS and drawing after DRAW_SECONDS. A card not made by then shows the default image
    under its own name in this build, and the next build draws it.
The hash also gives a changed card a new address, so a share shows it (Facebook keeps an image by its URL). When Chrome
is missing nothing is planned and every page keeps the default image, as before.
"""
import functools
import hashlib
import http.client
import json
import os
import re
import shutil
import subprocess
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from html import escape as E
from pathlib import Path

W, H = 1200, 630
PER_SHEET = 12          # 7,560 px of page: well inside what one Chrome screenshot holds
ROWS = 3                # a ranking's rows on its card: three read at the size a preview is shown
LOOK = 1                # part of every card's name: raise it when a card changes in a way its name cannot see (a font file)
MANIFEST = "page-cards.json"   # in og/: the names that hold a real drawing, which the next build may copy
# The three limits add up to the most these cards can cost a build, 40 s: of the nine builds between 22:35 and 00:25 UTC
# on 11 and 12 Dec 2026, seven took 8.2 to 9.0 of the job's 10 minutes and two were cancelled at the limit. A build that
# copies its cards spends about 2 s here.
FETCH_SECONDS = 10      # all the time a build spends asking the live site for its cards; what is left then is drawn
DRAW_SECONDS = 15       # no sheet is started after this long: the first build with these cards may need a second one to finish them
SHEET_SECONDS = 15      # one Chrome start at most; a sheet of twelve took 3 to 5 s on the desk's Mac


def _workers(cores):
    """Sheets drawn at once: half the cores, six at most (the article cards' pool in site.build). The site job's runner
    has four, and six sheets at once would share them: a sheet that outruns SHEET_SECONDS draws nothing. On the desk's
    Mac a sheet took 1.3 s with three at once and 2.8 s with six, and all 147 cards 6 to 7 s either way (12 Dec 2026)."""
    return max(1, min(6, (cores or 2) // 2))


WORKERS = _workers(os.cpu_count())

_STATE = {"out": None, "jobs": {}, "specs": {}}


def active():
    return _STATE["out"] is not None


def start(out):
    """Begin planning cards for a build into `out`. Nothing is planned when no browser can draw them."""
    from . import render
    ok = bool(render.CHROME) and (Path(render.CHROME).exists() if str(render.CHROME).startswith("/") else shutil.which(render.CHROME))
    stop()
    _STATE["out"] = Path(out) if ok else None
    return active()


def stop():
    _STATE.update(out=None, jobs={}, specs={})
    _STATE.pop("look", None)
    _STATE.pop("failed", None)
    tmp = _STATE.pop("tmp", None)
    if tmp:
        shutil.rmtree(tmp, ignore_errors=True)


def _tmp():
    """A folder of this build's own for the logos the cards show: the white variant of a logo is written beside the file
    it is made from (cards._white_variant), and that must be neither the site nor the repo."""
    if "tmp" not in _STATE:
        _STATE["tmp"] = Path(tempfile.mkdtemp(prefix="pagecards-"))
    return _STATE["tmp"]


def _extra(fn):
    """A card is an extra to its page: whatever goes wrong in planning one, the page keeps the image it would have had
    without this module and the build goes on. The site is rebuilt every few minutes and carries every article, so
    nothing here may stop it (owner, 8 Dec 2026); sitepages.build wraps the revision pages the same way."""
    @functools.wraps(fn)
    def guarded(*a, **kw):
        try:
            return fn(*a, **kw)
        except Exception as e:  # noqa: BLE001
            _STATE["failed"] = _STATE.get("failed", 0) + 1
            if _STATE["failed"] <= 3:   # a fault in every card must not bury the build's log
                print(f"::warning::site: a page card was not planned ({fn.__name__}: {type(e).__name__}: {e})")
            return None
    return guarded


# ---------------------------------------------------------------- which card a page gets

# sets of pages that grow by the day: (the set's own path, the card's title, its line), in the words the set's first page uses
SETS = (
    ("/archive/", "Archive", "Every day of BoardRead."),
    ("/brief/", "The brief", "The day’s top articles, one block each."),
    ("/paper/", "The paper", "One day’s news as a paper."),
    ("/card/", "The number of the day", "The most unusual move of the day among the official series."),
    ("/play/archive/", "Past puzzles", "Answers and sources of BoardRead’s past daily puzzles."),
)
# never given a card: a tombstone and an article's own sub-pages keep what they had, and nobody shares a missing page
SKIP = re.compile(r"^/(?:s/|404\.html$)")
PAGE_N = re.compile(r"page/\d+/$")
BRAND = re.compile(r"\s*·\s*BoardRead$|^BoardRead:\s*")
PAGE_OF = re.compile(r"\s*·\s*page \d+$")
PAGE_SENTENCE = re.compile(r"\s*Page \d+ of \d+\.$")
STORY = re.compile(r"\b(an?\s+)?stor(y|ies)\b", re.I)


def _key(path):
    return re.sub(r"[^a-z0-9]+", "-", path.lower()).strip("-") or "home"


def said(text):
    """A card never calls an article a story (the owner's rule for every picture): a page's description may."""
    def swap(m):
        lead = m.group(1) or ""
        if lead:   # "a story" is "an article"
            lead = ("An" if lead[0] == "A" else "an") + lead[len(lead.rstrip()):]
        return lead + ("article" if m.group(2).lower() == "y" else "articles")
    return STORY.sub(swap, text or "")


def first_sentence(text):
    """The first sentence of a paragraph, for a card's line."""
    m = re.match(r"\s*(.+?[.!?])(?=\s+[A-Z0-9“\"]|\s*$)", text or "", re.S)
    return " ".join((m.group(1) if m else text or "").split())


def spec_for(path, title, desc):
    """(key, title, line, the path its address shows) of the card a page gets from its own title and description, or None.
    The front page comes here only on a day without a number of the day, whose card is its image."""
    if SKIP.match(path):
        return None
    for root, t, line in SETS:
        if path.startswith(root):
            return _key(root), t, line, root
    own = PAGE_N.sub("", path)                       # a later page of a listing shares the first page's card
    if len([p for p in own.split("/") if p]) > 2:
        return None                                   # a deeper page of a kind this module does not know
    title = PAGE_OF.sub("", BRAND.sub("", title or "")).strip()
    if not title:
        return None
    return _key(own), title[0].upper() + title[1:], PAGE_SENTENCE.sub("", desc or "").strip(), own


def _digest(path):
    """The bytes of a file a card shows, as part of the card's name: a new photo under an old file name is a new card."""
    try:
        return hashlib.sha1(Path(path).read_bytes()).hexdigest()[:12]
    except OSError:
        return "-"


@_extra
def register(path, title, line="", rows=(), logo="", photo=None, shot=None):
    """A page that knows more than its title: a ranking's rows, an explainer's line, an entity's logo or photo. shot says
    how the photo is framed: its "size" (width, height), its "focus" point, whether it is a "face", the width of the
    "head" the finder saw in it (0 when it saw none) and the share of its height that is open "sky" (sky_band)."""
    if active():
        mark = urllib.parse.unquote(urllib.parse.urlparse(logo).path) if logo else ""
        _STATE["specs"][path] = {"title": title, "line": line, "rows": list(rows)[:ROWS], "logo": logo, "photo": photo, "shot": shot,
                                 "files": (_digest(photo) if photo else "") + (_digest(mark) if mark else "")}


@_extra
def plan(path, title="", desc=""):
    """The site path of the page's card, drawn later by finish(); None when the page gets none (it keeps the default)."""
    if not active():
        return None
    from . import desk
    from . import site as S
    out = _STATE["out"]
    own = PAGE_N.sub("", path)
    spec = _STATE["specs"].get(own)
    if spec and spec["photo"]:
        key, html = _key(own), photo_html(spec["title"], spec["photo"], spec["shot"])
    elif spec:
        key, html = _key(own), text_html(said(spec["title"]), said(spec["line"]), spec["rows"], spec["logo"], address(own))
    else:
        got = spec_for(path, title, desc)
        if not got:
            return None
        key, t, line, shown = got
        html = text_html(said(t), said(line), address=address(shown))
    # the hash names everything the card shows, wherever it is built: the folders differ from machine to machine
    if "look" not in _STATE:
        _STATE["look"] = f"{LOOK}|{_style()}|{_fit()}"
    same = "|".join((_STATE["look"], html, spec["files"] if spec else ""))
    for folder, token in ((_STATE.get("tmp"), "{TMP}"), (out, "{OUT}"), (S.ASSETS, "{ASSETS}"), (desk.HERE, "{HERE}")):
        # every spelling of the folder in the card: as given and resolved (on a Mac /tmp/x is also /private/tmp/x), and each
        # as a file address writes it (Path.as_uri makes a space %20). The longest first: one must not be replaced inside another
        forms = {str(folder), str(Path(folder).resolve())} if folder else set()
        for form in sorted(forms | {urllib.parse.quote(f) for f in forms}, key=len, reverse=True):
            same = same.replace(form, token)
    name = f"page-{key}-{hashlib.sha1(same.encode()).hexdigest()[:8]}.jpg"
    _STATE["jobs"].setdefault(name, html)
    return f"{S.BASE}/og/{name}"


def address(path):
    """The page's address as the card prints it: short enough to read, else the site alone."""
    from . import site as S
    host = S.SITE.split("//", 1)[-1].rstrip("/")
    tail = path.rstrip("/")
    return host + tail if len(tail) <= 34 else host


# ---------------------------------------------------------------- an entity's own picture

def names(name, file_, person=False):
    """Whether a photo's own file title names this company or person. The article's subject is not enough: "Tesla ends
    merger talks with SpaceX" carried "The SpaceX Factory.jpg" under company Tesla, and an article on Marco Rubio carried
    "Volodymyr Zelensky Official portrait (cropped).jpg" (both on 11 Dec 2026). A title that names nobody gives no photo
    card: a face under the wrong name is the worst error a card can make (owner, 2 Dec 2026)."""
    from . import entities
    if not name or not file_:
        return False
    if entities.phrase_in(name, file_):
        return True
    # "Donald J. Trump official portrait": a person's names in their order, with one word at most between two of them (an
    # initial, a middle name). Every word wherever it stood took "Sam Smith and Sarah Altman" for Sam Altman.
    words = entities._flat(name).split()
    if not person or len(words) < 2:
        return False
    return re.search(r"(?<![a-z0-9])" + "(?: [a-z0-9]+)? ".join(map(re.escape, words)) + r"(?![a-z0-9])", entities._flat(file_)) is not None


def own_photo(name, rows, base, out):
    """(post, photo file) of the newest article whose picture is of this company or this person, or (None, None)."""
    from . import site as S
    field, kind = ("company", "company") if base == "c" else ("person", "person")
    want = (name or "").strip().lower()
    for p in rows:
        if (p.get(field) or "").strip().lower() != want or p.get("photo_kind") != kind or S.generic_photo(p):
            continue
        if not names(name, p.get("photo_file") or "", person=base == "p"):
            continue
        if not _credited(p):   # the page prints the photo's credit (credit, below): none to print, no photo card
            continue
        photo = Path(out) / "img" / f"{p['id']}.jpg"
        if p.get("_hires") and photo.exists():
            return p, photo
    return None, None


def sky_band(path, size):
    """The share of a photo's height, from its top, that is open sky: rows that are blue or pale cloud from edge to edge.
    0.0 for a photo that cannot be read. A glass front that mirrors the sky fills part of a row, so it ends the band."""
    from . import focus
    w = 48
    h = max(8, round(w * size[1] / size[0]))
    raw = focus._decode(path, w, h)
    if raw is None:
        return 0.0
    for y in range(h):
        sky = 0
        for x in range(w):
            r, g, b = raw[(y * w + x) * 3:(y * w + x) * 3 + 3]
            lum = 0.299 * r + 0.587 * g + 0.114 * b
            sky += (b > r + 12 and b >= g - 6 and lum > 70) or (lum > 150 and max(r, g, b) - min(r, g, b) < 40)
        if sky < SKY_ROW * w:
            return y / h
    return 1.0


@_extra
def entity(out, base, slug, name, rows, logo=""):
    """Register the card of a company's (base "c") or a person's ("p") page. Returns the line the page prints for the
    photo on its card (credit, below), "" when the card shows none. A photo whose line cannot be made is not shown."""
    if not active():
        return ""
    from . import focus
    from . import site as S
    path = f"/{base}/{slug}/"
    post, photo = own_photo(name, rows, base, out)
    try:
        shown = credit(post) if photo else ""
    except Exception:  # noqa: BLE001  a credit the page cannot print: the card goes without the photo, the company keeps its logo
        shown = ""
    if not shown:
        photo = None
    line = f"Every BoardRead article {'about' if base == 'c' else 'that names'} {name}, newest first."
    mark, shot = "", None
    if photo:
        m = S.PHOTOS.get(post["id"], {})
        dims = m.get("dim") or focus.jpeg_size(photo) or (960, 640)
        found = focus.detect_face(str(photo), dims) if m.get("face") else None
        shot = {"size": dims, "focus": m.get("focus") or focus.PRIOR_SCENE, "face": bool(m.get("face")), "head": found[2] if found else 0.0,
                "sky": 0.0 if m.get("face") else sky_band(photo, dims)}
    elif logo:   # the logo the page itself shows, from the copy the build made of it
        f = Path(out) / "img" / Path(logo).name
        if f.exists():
            mark = shutil.copy(f, _tmp() / f.name).resolve().as_uri()
    register(path, name, line, logo=mark, photo=photo, shot=shot)
    return shown if (_STATE["specs"].get(path) or {}).get("photo") else ""


def credit(post):
    """The line a page prints for the photo on its card, "" without one. A card carries no credit (owner, 10 Dec 2026)
    and the pages of a company or a person showed no photo before their cards did, so nothing on them named the
    photographer: CC BY asks for the author, the licence and the source wherever the picture is used. A card that could
    not be drawn leaves the line on its page for one build."""
    from . import site as S
    line = _credited(post)
    if not line:
        return ""
    return f'<p class="meta">{S.credit_html({**post, "credit": "Photo in the link preview: " + line})}</p>'


def _credited(post):
    """A photo's credit without its label, "" when the article carries none: "Photo: " alone is none."""
    from . import entities
    return re.sub(r"^(?:Photo|Video|Footage):\s*", "", entities.clean_credit(((post or {}).get("credit") or "").strip())).strip()


# ---------------------------------------------------------------- the cards

# a logo's area in px, and the widest and tallest it is drawn. At 104 px tall a mark taller than wide (Tesla's, Tata's) had
# two thirds of the area of a wordmark, and its letters were 10 px in a 500 px preview (12 Dec 2026).
LOGO_AREA, LOGO_W, LOGO_H = 13000, 340, 136
SKY_ROW = 0.85     # a row of a photo is open sky when this share of it is
WORDMARK = 0.18    # the top of the card, where the wordmark stands: sky is kept there, and the subject starts under it
HEAD_FITS = 0.62   # a head taller than this share of the card cannot stand above the name: the photo is then set whole at the right
UPRIGHT = 1.34     # a portrait narrower than 4:3 loses over 30% of its height to a 1200x630 window: the head or the chin goes
SHARP = 1.15       # a photo is never drawn past this many times its pixels (site.card_html's rule for a small photo)


def _title_size(title, rows=False):
    n = len(title)
    if rows:
        return 64 if n <= 60 else 54
    return 190 if n <= 8 else 160 if n <= 12 else 128 if n <= 20 else 110 if n <= 34 else 95 if n <= 60 else 80 if n <= 85 else 68


def _logo(uri):
    """(markup, height) of the company's logo for the black field: left off when the file brings a pale box of its own,
    drawn white when its letters are dark, and about the same area whatever its shape (the covers' rules for a logo on
    black, cards.logo_on_black and cards._logo_imgs). The size is set here: an svg that states a small size of its own
    was drawn at that size (Palantir's mark was 60 px wide on 12 Dec 2026). An svg fills that box, as on the covers:
    under object-fit: contain it is fitted by its stated size first, and Flipkart's (1200x800 stated around a mark
    3.3 times as wide as tall) came out a third of its size."""
    from . import cards
    from . import templates as T
    if not uri or not T.logo_on_field(uri):
        return "", 0
    svg = uri.lower().endswith(".svg")
    aspect = max(T._aspect(uri) if svg else T._raster_aspect(uri), 0.2)
    w = min(LOGO_W, (LOGO_AREA * aspect) ** 0.5)
    h = round(min(LOGO_H, w / aspect))
    shown, css = cards.logo_on_black(uri)
    # a raster's pixels are its shape: one whose size could not be read (a WebP) is fitted into the box, never stretched
    fit = "" if svg else ";object-fit:contain"
    return f'<img class="lg" data-logo src="{shown}" style="width:{round(h * aspect)}px;height:{h}px{fit}{css}">', h


def text_html(title, line="", rows=(), logo="", address=""):
    """One card of words, as a fragment of a sheet. Without rows it has the article card's anatomy (site.card_html without a
    photo): the wordmark top left, the title at the foot as large as its room allows, the page's line under it, the address
    bottom right. A ranking is a table, like the /play/ card: the title under the wordmark, its first rows, the address."""
    from . import templates as T
    rows = list(rows)[:ROWS]
    size = _title_size(title, bool(rows))
    h1 = f'<h1 data-fill data-max="{size}" style="font-size:{size}px">{T.t(title)}</h1>'
    ln = f'<p class="ln">{T.t(line)}</p>' if line else ""
    mark, tall = _logo(logo)
    # the band is as tall as the logo in it, so the title's room ends under the logo
    top = f'<div class="top" style="height:{max(64, tall)}px"><div class="mark">boardread.</div>{mark}</div>'
    if rows:
        table = "".join(f'<div class="g"><span class="n"><b>{i}</b>{E(n)}</span><span class="f">{E(f)}</span></div>'
                        for i, (n, f) in enumerate(rows, 1))
        return (f'<section class="pc rk">{top}<div class="mid" data-col>{h1}{ln}</div>'
                f'<div class="rows">{table}</div><div class="u">{E(address)}</div></section>')
    # the spacer above the title gives way as the title grows, so the fit sees a title that is too large for its room;
    # the column's foot holds the last line's descenders, which the fit would else read as a title that never fits
    return (f'<section class="pc">{top}<div class="mid" data-col><div class="sp"></div>{h1}{ln}</div>'
            f'<div class="u">{E(address)}</div></section>')


def photo_html(name, photo, shot):
    """An entity's card with its own photo, as a fragment of a sheet: the article card's look (the photo under a soft black
    fade, the wordmark top left, the name where the headline stands, the site bottom right). The fade has the article
    card's steps over less height, since a name is one line. A scene is framed by its focus point, and lower when open
    sky fills its top. A face is never cut by the card's shape: an upright portrait
    (the finder missed the face in two of four on 12 Dec 2026, so the photo's shape decides), a head that would stand
    taller than HEAD_FITS of the card, and a photo too small to fill the card sharp are set whole at the right on their
    own blurred dark copy, and the name stays left of it."""
    from . import site as S
    from . import templates as T
    (w, h), (fx, fy), head = shot["size"], shot["focus"], shot["head"]
    src = Path(photo).resolve().as_uri()
    k = max(W / w, H / h)
    size = 104 if len(name) <= 14 else 88 if len(name) <= 22 else 72 if len(name) <= 32 else 60
    host = S.SITE.split("//", 1)[-1].rstrip("/")
    if k > SHARP * 1.4 or (shot["face"] and (w / h < UPRIGHT or head * w * k * 1.3 > HEAD_FITS * H)):
        s_ = min(H / h, SHARP)
        pw, ph = round(w * s_), round(h * s_)
        img = (f'<img class="gr" src="{src}"><img class="side" src="{src}" style="width:{pw}px;height:{ph}px;top:{(H - ph) // 2}px">')
        room = f"max-width:{max(360, W - pw - 56 + 60)}px"
    else:
        # the subject a little above the middle, clear of the fade: the photo moves as far as its own edges allow
        px = min(max((0.5 * W - fx * w * k) / (W - w * k), 0.0), 1.0) if w * k > W + 1 else 0.5
        py = min(max((0.38 * H - fy * h * k) / (H - h * k), 0.0), 1.0) if h * k > H + 1 else 0.5
        if h * k > H + 1 and not shot["face"]:
            # a building under a tall sky: the fade covers the foot of the card, so a window set by the middle of the photo
            # showed Meta's and Blue Origin's sky and hid their buildings (12 Dec 2026). The window starts where the sky ends.
            seen = H / (h * k)
            py = min(max(py, ((shot.get("sky") or 0.0) - WORDMARK * seen) / (1 - seen)), 1.0)
        img = f'<img class="bg" src="{src}" style="object-position:{px * 100:.1f}% {py * 100:.1f}%">'
        room = ""
    return (f'<section class="pc ph">{img}<div class="fade"></div><div class="topf"></div><div class="mark">boardread.</div>'
            f'<div class="nm" style="font-size:{size}px;{room}">{T.t(name)}</div><div class="u">{E(host)}</div></section>')


def _fit():
    from . import feedlayouts as FL
    return FL.FIT


def _style():
    """The cards' stylesheet. It is part of every card's name (plan), so a restyled card is a new file."""
    from . import site as S
    from . import templates as T
    fonts = S.ASSETS / "fonts"
    face = "".join(f"@font-face{{font-family:'Libre Franklin';font-weight:{w};src:url('file://{fonts / f'LibreFranklin-{w}.woff2'}') format('woff2')}}"
                   for w in (400, 500, 600, 800))
    return f"""<style>{face}
*{{box-sizing:border-box;margin:0}}body{{width:{W}px;background:{T.FIELD};color:{T.TEXT};font-family:{T.SANS}}}
.pc{{position:relative;width:{W}px;height:{H}px;overflow:hidden;padding:40px 56px 26px;display:flex;flex-direction:column;background:{T.FIELD}}}
.top{{display:flex;justify-content:space-between;align-items:flex-start;flex:none}}
.mark{{font:800 40px/1 {T.SANS};letter-spacing:{T.TRACK}}}
.lg{{display:block}}
.mid{{flex:1;min-height:0;display:flex;flex-direction:column;overflow:hidden;padding-bottom:16px}}.sp{{flex:1 1 0;min-height:0}}
h1{{flex:none;font-weight:800;line-height:1.04;letter-spacing:{T.HEAD_TRACK};text-wrap:balance;overflow-wrap:break-word}}
.ln{{flex:none;margin-top:18px;font:500 30px/1.3 {T.SANS};color:{T.GREY};max-width:980px;text-wrap:pretty}}
.u{{flex:none;align-self:flex-end;margin-top:8px;font:500 22px/1 {T.SANS};color:#d6d6d6}}
.rk .mid{{padding:22px 0 0}}.rk .ln{{margin-top:12px;font-size:26px}}
.rows{{flex:none;margin:0 -56px;padding:0 56px;border-top:2px solid {T.HAIR_STRONG}}}
.g{{display:flex;justify-content:space-between;align-items:baseline;gap:32px;border-bottom:1px solid {T.LINE};padding:13px 0 10px;
font:800 36px/1.1 {T.SANS};letter-spacing:{T.HEAD_TRACK};white-space:nowrap}}
.g:last-child{{border-bottom:0}}.n{{min-width:0;overflow:hidden;text-overflow:ellipsis}}.n b{{display:inline-block;width:44px;color:{T.GREY};font-weight:600}}
.f{{flex:none;font-variant-numeric:tabular-nums lining-nums}}
.rk .u{{margin-top:16px}}
.ph{{padding:0;display:block}}
.bg{{position:absolute;inset:0;width:100%;height:100%;object-fit:cover}}
.gr{{position:absolute;inset:-40px;width:calc(100% + 80px);height:calc(100% + 80px);object-fit:cover;filter:blur(40px) brightness(.1)}}
.side{{position:absolute;right:0;-webkit-mask-image:linear-gradient(to right,transparent 0,#000 140px)}}
.fade{{position:absolute;left:0;right:0;bottom:0;height:{H * 0.66:.0f}px;background:linear-gradient(to top,#000 0%,#000 28%,rgba(0,0,0,.82) 50%,rgba(0,0,0,.4) 74%,rgba(0,0,0,0) 100%)}}
.topf{{position:absolute;left:0;right:0;top:0;height:170px;background:linear-gradient(to bottom,rgba(0,0,0,.6),rgba(0,0,0,0))}}
.ph .mark{{position:absolute;left:56px;top:40px;text-shadow:0 2px 12px rgba(0,0,0,.45)}}
.nm{{position:absolute;left:56px;right:56px;bottom:72px;font-weight:800;line-height:1.04;letter-spacing:{T.HEAD_TRACK};text-wrap:balance}}
.ph .u{{position:absolute;right:56px;bottom:26px;margin:0}}</style>"""


def sheet_html(fragments):
    """The cards of one sheet, one under the other, each W x H."""
    return f"""<!doctype html><meta charset="utf-8">{_style()}
<body>{"".join(fragments)}{_fit()}</body>"""


# ---------------------------------------------------------------- drawing

def _cut(png, dests):
    """The sheet's cards, top to bottom, as JPEGs. Pillow when it is there (the build has it), else one ffmpeg per card.
    A sheet of another size than its cards is an error: cut all the same, a short one gave black cards under real names,
    and the next builds would copy them from the live site for good."""
    with open(png, "rb") as f:
        head = f.read(24)
    if head[:8] != b"\x89PNG\r\n\x1a\n" or (int.from_bytes(head[16:20], "big"), int.from_bytes(head[20:24], "big")) != (W, H * len(dests)):
        raise ValueError("the sheet is not the size of its cards")
    try:
        from PIL import Image
        with Image.open(png) as im:
            im = im.convert("RGB")
            for i, dest in enumerate(dests):
                im.crop((0, i * H, W, (i + 1) * H)).save(dest, "JPEG", quality=88, optimize=True)
        return
    except ImportError:
        pass
    for i, dest in enumerate(dests):
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(png), "-vf", f"crop={W}:{H}:0:{i * H}", "-q:v", "3", str(dest)],
                       check=True, capture_output=True, timeout=60)


def _sheet(names, fragments, og):
    """Draw one sheet and cut it into its cards; a sheet Chrome could not draw leaves no file."""
    from . import render
    png = og / f"sheet-{hashlib.sha1(''.join(names).encode()).hexdigest()[:8]}.png"
    page = None
    try:
        with tempfile.NamedTemporaryFile("w", suffix=".html", delete=False, encoding="utf-8") as f:
            page = Path(f.name)
            f.write(sheet_html(fragments))
        # render.shoot's call with a time limit of this module's own: one hung Chrome must not cost the build its ten minutes
        render.chrome(["--hide-scrollbars", f"--window-size={W},{H * len(names)}", "--virtual-time-budget=6000", f"--screenshot={png}",
                       f"file://{page}"], out=png, timeout=SHEET_SECONDS, tries=1)
        _cut(png, [og / n for n in names])
    except Exception:  # noqa: BLE001  whatever the browser or the cut did (Pillow answers a broken file with errors of many kinds)
        for n in names:   # a cut that stopped half way: none of this sheet counts
            (og / n).unlink(missing_ok=True)
    finally:
        png.unlink(missing_ok=True)
        if page:
            page.unlink(missing_ok=True)


def _default(dest):
    """The default image under a planned card's name: the page's og:image already points there, so it must answer."""
    from . import site as S
    src = S.ASSETS / "og-default.png"
    try:
        from PIL import Image
        with Image.open(src) as im:
            im.convert("RGB").save(dest, "JPEG", quality=88)
        return
    except Exception:  # noqa: BLE001  no Pillow, or one that cannot write here
        pass
    try:
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(src), "-q:v", "3", str(dest)], check=True, capture_output=True, timeout=60)
    except (OSError, subprocess.SubprocessError):
        try:
            shutil.copy(src, dest)   # the PNG under the card's name: readers of a preview go by the bytes, and a missing file is a broken one
        except OSError:
            pass


def _fetch(url, timeout=8, until=None):
    """The bytes at an address of the live site, or None. `until` is the moment (time.monotonic) the reading gives up:
    the time limit of a socket is for one answer of the server, and a body that trickles in never runs into it."""
    from . import markets
    try:
        if until is not None:
            timeout = max(0.5, min(timeout, until - time.monotonic()))
        with urllib.request.urlopen(urllib.request.Request(url, headers=markets.UA), timeout=timeout, context=markets.CTX) as r:  # noqa: S310 (the site's own address)
            if until is None:
                return r.read()
            parts = []
            while time.monotonic() < until:
                part = r.read1(1 << 16)   # what has arrived: read() waits for the whole amount
                if not part:
                    return b"".join(parts)
                parts.append(part)
            return None
    except urllib.error.HTTPError as e:   # a card the live site does not have
        e.close()
        return None
    except (OSError, ValueError, http.client.HTTPException):
        return None


def reuse(names, og):
    """Copy from the live site the cards it already serves under these names; returns the names copied. A name is a hash
    of all the card shows, so the live file is the card. Only names the live build listed as drawn are asked for (a card
    it could not draw holds the default image), and only a 1200x630 JPEG is kept. Never when the build is offline, and
    for FETCH_SECONDS at most: whatever is not copied is drawn."""
    from . import focus
    from . import site as S
    if os.environ.get("DESK_SITE_OFFLINE") == "1" or not names:
        return set()
    base = f"{S.ORIGIN}{S.BASE}/og/"
    until = time.monotonic() + FETCH_SECONDS
    try:
        listed = json.loads(_fetch(base + MANIFEST, until=until) or b"{}")
    except ValueError:
        return set()
    live = listed.get("drawn") if isinstance(listed, dict) else None
    live = {n for n in live if isinstance(n, str)} if isinstance(live, list) else set()

    def copy(name):
        data = _fetch(base + name, until=until) if time.monotonic() < until else None
        if not data or data[:2] != b"\xff\xd8":
            return None
        dest = og / name
        try:
            dest.write_bytes(data)
            if tuple(focus.jpeg_size(dest) or ()) == (W, H):
                return name
        except OSError:   # a full disk: half a file is no card
            pass
        dest.unlink(missing_ok=True)
        return None

    with ThreadPoolExecutor(max_workers=8) as pool:
        return {n for n in pool.map(copy, [n for n in names if n in live]) if n}


def finish():
    """Make every planned card in og/: copied from the live site where it already serves the same card, else drawn.
    Returns (made, on the default image, copied): a card Chrome could not draw twice, or not within DRAW_SECONDS, gets
    the default image under its own name, and the build says how many."""
    if not active():
        return 0, 0, 0
    og, names = _STATE["out"] / "og", list(_STATE["jobs"])
    try:
        return _finish()
    except Exception as e:  # noqa: BLE001  as _extra: the cards never end a build
        print(f"::warning::site: the page cards were not finished ({type(e).__name__}: {e})")
        return 0, len(names), 0
    finally:
        _fill(og, names)   # the pages already name these files: each answers, whatever went wrong above
        stop()


def _fill(og, names):
    """The default image under every name that holds no card."""
    for n in names:
        try:
            if not (og / n).exists() or (og / n).stat().st_size == 0:
                og.mkdir(parents=True, exist_ok=True)
                _default(og / n)
        except Exception:  # noqa: BLE001
            pass


def _finish():
    og = _STATE["out"] / "og"
    og.mkdir(parents=True, exist_ok=True)
    jobs = _STATE["jobs"]
    copied = set()

    def missing():
        return [n for n in jobs if not (og / n).exists() or (og / n).stat().st_size == 0]

    # the pages already name these files: a fault in copying still lets the cards be drawn, and a fault in drawing
    # still lets every name get the default image below
    try:
        copied = reuse(list(jobs), og)
    except Exception as e:  # noqa: BLE001
        print(f"::warning::site: no page card was copied from the live site ({type(e).__name__}: {e})")
    until = time.monotonic() + DRAW_SECONDS

    def draw(names):
        if time.monotonic() < until:
            _sheet(names, [jobs[n] for n in names], og)
    try:
        for attempt in (1, 2):
            todo = missing()
            if not todo:
                break
            per = PER_SHEET if attempt == 1 else 1   # a sheet that failed is drawn again card by card: one bad card must not cost twelve
            with ThreadPoolExecutor(max_workers=WORKERS) as pool:
                list(pool.map(draw, [todo[i:i + per] for i in range(0, len(todo), per)]))
    except Exception as e:  # noqa: BLE001
        print(f"::warning::site: the page cards were not all drawn ({type(e).__name__}: {e})")
    lost = missing()
    _fill(og, lost)
    # only a real drawing is listed: the next build copies what is listed and draws the rest
    (og / MANIFEST).write_text(json.dumps({"drawn": sorted(n for n in jobs if n not in lost)}), encoding="utf-8")
    if lost:
        print(f"::warning::site: {len(lost)} of {len(jobs)} page cards were not drawn and show the default image until the next build: "
              f"{', '.join(sorted(lost)[:5])}")
    return len(jobs) - len(lost), len(lost), len(copied)
