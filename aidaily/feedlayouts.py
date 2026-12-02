"""A family of 4:5 feed layouts, chosen per story from what its photos support, never twice in a row.

Kerem, 2026-11-27: every card looked the same. A reference post he showed fitted a place photo, a round portrait
and the headline into one frame. Variety is allowed as long as the brand holds: black and white, Newsreader and
Libre Franklin, flat and square, no gradients on the new layouts, green and red only for market moves.

Layouts, in the order they are preferred when the story supports them:

- split: two named parties side by side (two people, or two companies), each with its own licensed photo
- place: the place or scene photo with a round portrait of the person the headline names
- number: the key figure the headline or dek states, set huge; under a strip of the photo when it fits
- photo: the full-photo card (templates.card), its text on the top or the bottom, whichever is quieter
- type: the headline sized to fill the card in Newsreader; under the photo when it fits, pure type when not
- brief: ink, the topic as a large kicker, the headline and the dek; photo-free

A photo is shown only when it is of the story (photo_fit "high"): a generic archive scene picked by topic is left
off the card, and the card is type, brief or number instead. Kerem, 2026-11-27: a small factory-floor photo on a
court ruling, and half the card empty.

choose() returns the first layout that fits and differs from the previous post's. Every photo on a card is
credited on it. Text keeps FEED_SAFE px from the sides and FEED_SAFE_Y from the top and FEED_SAFE_B from the bottom: the profile grid crops a 4:5
post to 3:4 (about 34 px a side) and Instagram draws its tag button in the bottom left. The 9:16 numbers are templates.REEL_SAFE_*, shared
with the Reels (reelcard.py).
"""
import re
import unicodedata
import zlib
from pathlib import Path

from . import entities, focus, people, scenes
from . import templates as T

FEED_SAFE = 72  # left and right: the 3:4 grid crop takes about 34 px a side
FEED_SAFE_Y = 64  # top: the feed shows a 4:5 post whole; the full-photo card has always sat at 64
FEED_SAFE_B = 72  # bottom: Instagram's tag button sits low left, and the scorecard rule is 72 on every edge but the top (gate.EDGE)
W, H = 1080, 1350
NAMES = ("split", "place", "number", "photo", "type", "brief")
FONT_DIR = Path(__file__).resolve().parent.parent / "assets-site" / "fonts"

# people often in the news whom the quiz lists (people.GROUPS) leave out on purpose: no peer group would be fair
FACES = {
    "heads of government": ["Vladimir Putin", "Benjamin Netanyahu", "Kim Jong Un", "Javier Milei", "Rodrigo Duterte",
                            "Sara Duterte", "Ferdinand Marcos Jr.", "Lai Ching-te", "Lee Jae-myung", "Anthony Albanese",
                            "Christopher Luxon", "Prabowo Subianto", "Cyril Ramaphosa", "Masoud Pezeshkian"],
}
ROLE = {"US governors": "politician governor", "central bankers": "economist central banker",
        "heads of government": "politician president prime minister", "US administration": "politician",
        "tech leaders": "businessperson executive", "finance leaders": "businessperson banker executive",
        "industry chiefs": "businessperson executive"}


def _fold(s):
    return unicodedata.normalize("NFKD", s or "").encode("ascii", "ignore").decode().lower()


def _known():
    """[(full name, role words)] of every listed person; a surname shared by two of them never matches alone."""
    out = []
    for group, sides in people.GROUPS.items():
        for names in sides.values():
            out += [(n, ROLE[group]) for n in names]
    for group, names in FACES.items():
        out += [(n, ROLE[group]) for n in names]
    return out


def _surname(name):
    """The folded last name, trailing y's dropped: "Zelenskyy" and "Zelensky" are one person."""
    parts = [p for p in re.sub(r"\b(Jr|Sr)\.?$", "", name).split() if p]
    return re.sub(r"y+$", "", _fold(parts[-1])) if parts else ""


def _at(name, headline, own=False):
    """Where in the headline the person is named, or -1. A surname followed by a capitalised word is a thing named
    after them ("Trump Tower", "Trump Media"), not the person."""
    full = re.search(rf"(?<![A-Za-z]){re.escape(_fold(name))}(?![a-z])", _fold(headline))
    if full:
        return full.start()
    last = _surname(name)
    # the story's own person was resolved from the article, so a surname two listed people share still counts
    if len(last) < 4 or (not own and sum(1 for n, _ in _known() if _surname(n) == last) > 1):
        return -1
    flat = unicodedata.normalize("NFKD", headline or "").encode("ascii", "ignore").decode()
    for m in re.finditer(rf"(?<![A-Za-z]){re.escape(last)}y*(?:'s|\u2019s)?(?![a-z])", flat, re.I):
        if not re.match(r"\s+[A-Z][a-z]", flat[m.end():]):
            return m.start()
    return -1


def named(name, headline):
    """The person's full name, or a surname no other listed person has, as a word in the headline."""
    return _at(name, headline) >= 0


def people_named(story):
    """[(name, role)] of the people the headline names: the story's own person first, then listed people."""
    head_ = story.get("headline") or story.get("title") or ""
    out = []
    p = story.get("person", "")
    if p and _at(p, head_, own=True) >= 0:
        out.append((p, story.get("person_role") or None))  # "" finds nobody in entities.candidates; None does
    for n, role in _known():
        if named(n, head_) and not any(_surname(n) == _surname(x) for x, _ in out):
            out.append((n, role))
    # the story's own person leads; the rest in headline order, so a split reads left to right like the headline
    return out[:1] + sorted(out[1:], key=lambda r: _at(r[0], head_)) if out and out[0][0] == p else out


def _sport(story):
    return story.get("lane") == "sport" or story.get("topic") == "Sport"


def _shot(subject, story, fetch):
    """{"uri", "credit", "file"} of a fresh licensed photo of one subject, or None. Files go on T.USED at once."""
    head_ = story.get("headline") or story.get("title") or ""
    ph, credit, file_ = entities.fresh_photo([subject], T.USED, fetch=fetch, allow=head_ + " " + (story.get("company") or ""))
    if not file_ or not credit or re.search(r"\bBY-SA\b", credit) or entities.AI_MADE.search(file_):
        return None
    T.USED.add(file_)
    T.BATCH.add(file_)
    return {"uri": ph.as_uri(), "credit": credit, "file": file_}


def extras(story, fetch=True):
    """The second photos the person and two-party layouts need, looked up once and kept on the story.

    portrait: the person the headline names, when the card's own photo is not already them.
    scene: a place or scene photo, when the card's own photo is the person.
    pair: two named parties, each with their own photo: two people, else the company and another organisation."""
    if "_extras" in story:
        return story["_extras"]
    a = T.assets(story, fetch=fetch)
    out = {"portrait": None, "scene": None, "pair": []}
    story["_extras"] = out
    if _sport(story) or not fetch or not a.get("photo"):
        return out
    head_ = story.get("headline") or story.get("title") or ""
    own = {"uri": a["photo"], "credit": a["credit"], "file": a["file"]}
    who = people_named(story)
    if who:
        name, role = who[0]
        if a.get("kind") == "person" and name == story.get("person"):
            out["portrait"] = own
            text = head_ + " " + story.get("summary", "") + " " + story.get("dek", "")
            ph, credit, file_, _alt = scenes.photo(text, story.get("topic", ""), T.USED, T.LAST, fetch=fetch, title=head_,
                                                   batch=T.BATCH, data=_places_only(head_))
            if file_ and credit and not re.search(r"\bBY-SA\b", credit):
                T.USED.add(file_)
                T.BATCH.add(file_)
                out["scene"] = {"uri": ph.as_uri(), "credit": credit, "file": file_}
        else:
            # the card's own photo stands as the place only when it is one: a named ground, the company's premises,
            # or a scene vetted for a place the article names; a generic factory floor says nothing about the person
            placed = a.get("kind") in ("place", "company") or _place_scene(a.get("file", ""), " ".join(
                [head_, story.get("dek", ""), story.get("summary", ""), story.get("body", "")]))
            out["portrait"] = _shot((name, True, role), story, fetch) if placed else None
            out["scene"] = own if out["portrait"] else None
    # exactly two parties: a third named one (Putin beside Zelenskyy and Trump, Kohl's beside Target and Best Buy)
    # would be left off a two-photo card
    if len(who) == 2:
        pair = []
        for name, role in who[:2]:
            shot = out["portrait"] if out["portrait"] and name == who[0][0] else _shot((name, True, role), story, fetch)
            if shot:
                pair.append((name, shot))
        out["pair"] = pair if len(pair) == 2 else []
    if not out["pair"]:
        names = [n for n in a.get("logo_names") or [] if n]
        # "Target, Best Buy and Kohl's": a listed third party may have no logo, so a comma list never splits
        if len(names) == 2 and len(who) < 2 and not re.search(r",[^,]+\band\b", head_):
            names.sort(key=lambda n: _fold(head_).find(_fold(n).split()[0]))  # left to right as the headline reads
            pair = []
            for n in names[:2]:
                shot = own if a.get("kind") == "company" and n == story.get("company") else _shot((n, False), story, fetch)
                if shot:
                    pair.append((n, shot))
            out["pair"] = pair if len(pair) == 2 else []
    return out


# a scene tagged with a place is not always a view of it: euro banknotes are tagged "eurozone", a ballot box "Poland"
PLACE_VIEW = re.compile(r"skyline|building|chamber|harbour|district|towers|bridge|steps|parliament|palace", re.I)


def _is_view(item, text):
    """A vetted scene that shows a place, and the text names that place."""
    return bool(item.get("place")) and PLACE_VIEW.search(item.get("alt", "")) is not None and scenes.fits(item, text)


def _places_only(headline):
    """scenes.json with only the views of a place the headline names: the place layout shows where the story is."""
    data = scenes.load()
    keep = lambda items: [i for i in items if _is_view(i, headline)]  # noqa: E731
    return {**data, "rules": [{**r, "files": keep(r["files"])} for r in data["rules"]],
            "topics": {t: keep(items) for t, items in data["topics"].items()}}


def _place_scene(file_, text):
    """The card's own scene is a view of a place the article (already vetted against it) names."""
    data = scenes.load()
    items = [i for r in data["rules"] for i in r["files"]] + [i for t in data["topics"].values() for i in t]
    return any(i["file"] == file_ and _is_view(i, text) for i in items)


def _figure(story):
    """The key figure, only when the headline or the dek states it: a number the reader can check in the text.
    The copy step's deks add to the headline and seldom repeat its figure (none of 13 on 2026-11-27 did), so the
    dek alone would leave this layout unused."""
    fig = T.short_figure(story["figure"]) if story.get("figure") else T._headline_figure(story)
    core = re.search(r"\d[\d,.]*\d|\d", fig or "")
    text = (story.get("headline") or story.get("title") or "") + " \n " + story.get("dek", "")
    # "$387M" on the card, "$387 million" in the text: the number itself must be there, not inside a longer one
    if not (fig and core and re.search(rf"(?<![\d.,]){re.escape(core.group())}(?![\d]|[.,]\d)", text)):
        return ""
    from . import copy
    # a money amount or a share; a bare count or a year ("2029", "92") says nothing at 300 px
    ok = copy.figure_ok(fig, text) and re.search(r"[$€£%]|bn\b|[BMK]$|trillion|billion|million", fig)
    return fig if ok and len(fig) <= 9 else ""


def _aspect_of(uri):
    """Width over height of a local JPEG photo, or 1.0."""
    from urllib.parse import unquote, urlparse
    path = unquote(urlparse(uri).path) if uri.startswith("file:") else ""
    size = focus.jpeg_size(path) if path else None
    return size[0] / size[1] if size and size[1] else 1.0


def _face(uri):
    """A portrait-like face: a large head (a third of the width or more) in the upper half. The skin-tone finder
    also fires on warm facades and on shoppers far off (Google's Hyderabad office, a Target store), which sit lower
    or smaller; on the 7 company photos of 26-27 Nov this split the model from every building. A miss only costs
    the photo: the card falls back to type."""
    from urllib.parse import unquote, urlparse
    path = unquote(urlparse(uri).path) if uri.startswith("file:") else ""
    found = focus.detect_face(path) if path and Path(path).exists() else None
    return bool(found) and found[2] >= 0.3 and found[1] < 0.45


def _tight_unnamed(story, a):
    """A portrait whose face fills the frame (a third of the photo's width or more) for a headline that does not name the
    person: the reader sees a stranger's face as the story."""
    from urllib.parse import unquote, urlparse
    person = (story.get("person") or "").strip()
    head_ = _fold(story.get("headline") or story.get("title") or "").lower()
    if person and _fold(person.split()[-1]).lower() in head_:
        return False
    path = unquote(urlparse(a.get("photo", "")).path) if a.get("photo", "").startswith("file:") else ""
    if not (path and Path(path).exists()):
        return False
    found = focus.detect_face(path)
    if found:
        return found[2] >= 0.33
    # the head finder misses half the portraits: skin over a quarter of the whole frame is a face that fills it
    dims = focus.jpeg_size(path)
    raw = focus._decode(path, 48, 48) if dims else None
    if raw is None:
        return False
    mask = focus.skin_mask(raw, 48, 48)
    return sum(map(sum, mask)) / (48 * 48) >= 0.25


def photo_fit(story):
    """"high" when the card's photo is of the story: the person, the company's own premises, the named place, or a
    vetted scene the article's own subject or place matched (its scene rule, or a place or subject the text names).
    "low" for a generic archive scene picked by topic: a factory floor ran small on a post about Quebec's religious
    symbols ban (2026-11-27). "none" without a photo. A low photo is not shown on the card."""
    a = story.get("_assets") or {}
    file_ = a.get("file") or story.get("photo_file") or ""
    if not (a.get("photo") or file_):
        return "none"
    if story.get("_safe") or story.get("_no_photo"):  # the gate's fallback, or a photo that ran in the last 48 h
        return "low"
    kind = a.get("kind") or story.get("photo_kind") or ""
    if kind == "company" and not story.get("person") and _face(a.get("photo", "")):
        # a company's photo with a face in it shows someone the story does not name (a model on the Musinsa card,
        # 2026-11-27); the company's premises or its own products are what the company photo is for
        return "low"
    if kind == "person" and _tight_unnamed(story, a):
        # a face that fills the card for a story that is not about that person: Estonia's border closure under the prime
        # minister's eyes and mouth (content audit 2026-12-01). The cover is type, or the leader's photo, instead.
        return "low"
    if kind in ("person", "company", "place"):
        return "high"
    title = story.get("headline") or story.get("title") or (story.get("headlines") or [""])[0]
    text = " ".join([title, story.get("dek", ""), story.get("summary", ""), story.get("body", "")])
    from . import photopool
    pooled = next((i for i in photopool.load()["photos"] if i["file"] == file_), None)
    if pooled:  # a pool photo is generic by nature: high only when its beat is what the article is about
        return "high" if photopool.fits(pooled, title, text) else "low"
    data = scenes.load()
    items = [i for r in data["rules"] for i in r["files"]] + [i for t in data["topics"].values() for i in t]
    # a generic scene only ever comes from the vetted list: a file not on it (an older post without photo_kind, a
    # person or company photo) came from the subject's own lookup
    if not any(i["file"] == file_ for i in items) and file_ not in data.get("retired", []):
        return "high"
    rule = scenes.best_rule(data["rules"], title, text)
    if rule and any(i["file"] == file_ and not i.get("generic") for i in rule["files"]):
        return "high"
    if any(i["file"] == file_ and (i.get("place") or i.get("needs")) and scenes.fits(i, text) for i in items):
        return "high"
    return "low"


def fits(story, fetch=True):
    """The layouts this story supports, most fitting first. Photo-led layouts only with a photo that fits the story;
    without one, the card is type (type, brief, or number when the text states a figure)."""
    a = T.assets(story, fetch=fetch)
    x = extras(story, fetch)
    out = []
    # two real photos, one for each side: a logo is no photo, and a logo set panel-sized left half the cover empty
    # white (Amazon and Microsoft, 2026-11-30; Kerem: "logolar neden böyle")
    if len(x["pair"]) == 2 and all(s.get("file") and not s.get("logo") for _, s in x["pair"]):
        out.append("split")
    if x["portrait"] and x["scene"] and x["portrait"]["file"] != x["scene"]["file"]:
        out.append("place")
    if photo_fit(story) == "high":
        # a story with its photo always shows it: the type and number cards are for stories without one, which
        # stay on the site (Kerem, 2026-11-30: no social post without a visual)
        # a wide photo of the company's premises loses its sides on a 4:5 cover, and its sign with them ("rizon" for
        # Verizon, 2026-11-30): the type card shows it full width in its photo band, still a visual, so it goes first
        wide = a.get("kind") == "company" and _aspect_of(a.get("photo", "")) > 1.25
        out += ["type", "photo"] if wide else ["photo"]
    else:
        out += (["number"] if _figure(story) else []) + ["type", "brief"]
    return out


def choose(story, prev="", fetch=True):
    """The first fitting layout that is not the previous post's."""
    options = fits(story, fetch)
    return next((o for o in options if o != prev), options[0])


def quiet_side(uri, person=False):
    """"top" when the upper part of the photo, as the 4:5 card crops it, is calmer than the lower part and holds no
    face; else "bottom". Detail is measured as the mean step between neighbouring pixels of a 36 x 45 grey decode."""
    from urllib.parse import unquote, urlparse
    path = unquote(urlparse(uri).path) if uri.startswith("file:") else ""
    if not path:
        return "bottom"
    import subprocess
    try:
        raw = subprocess.run(["ffmpeg", "-loglevel", "error", "-i", path, "-vf",
                              "scale=36:45:force_original_aspect_ratio=increase,crop=36:45", "-f", "rawvideo",
                              "-pix_fmt", "gray", "-"], capture_output=True, timeout=60, check=True).stdout
    except (OSError, subprocess.SubprocessError):
        return "bottom"
    if len(raw) < 36 * 45:
        return "bottom"

    def busy(r0, r1):
        steps = [abs(raw[y * 36 + x] - raw[y * 36 + x + 1]) + abs(raw[y * 36 + x] - raw[(y + 1) * 36 + x])
                 for y in range(r0, r1) for x in range(35)]
        return sum(steps) / len(steps)
    # the skin-tone finder is only trusted on a photo of a person: a face low in the frame wants the text on top
    face = focus.detect_face(path) if person else None
    if face:
        return "top" if face[1] > 0.58 else "bottom"
    return "top" if busy(1, 18) < 0.75 * busy(27, 44) else "bottom"


# ---- rendering -------------------------------------------------------------------------------------------------

# The site's Newsreader file is a Latin-1 subset: it has no ć, č, š, ğ, ł or ő. Chrome drew "Đoković" from it as a c
# with a loose accent after it (it holds the combining acute, so the letter was decomposed). The local face is limited to
# the characters it holds; the rest of a name comes from Google's full Newsreader, which Franklin is loaded from already.
NEWSREADER_RANGE = ("U+0000-00FF,U+0131,U+0152-0153,U+02BC,U+02C6,U+02DA,U+02DC,U+2013-2014,U+2018-201A,U+201C-201E,"
                    "U+2022,U+2026,U+2032-2033,U+2039-203A,U+2044,U+20AC,U+2122,U+2212,U+2215")
NEWSREADER_FULL = "https://fonts.googleapis.com/css2?family=Newsreader:opsz,wght@6..72,400..700&display=swap"


def _head():
    font = (FONT_DIR / "Newsreader-var.woff2").resolve().as_uri()
    return T.head().replace("<style>", f'<link href="{NEWSREADER_FULL}" rel="stylesheet">'
                            "<style>@font-face{font-family:'Newsreader';font-weight:400 700;"
                            f"src:url('{font}') format('woff2');unicode-range:{NEWSREADER_RANGE}}}", 1)


SERIF = "'Newsreader','Source Serif 4',Georgia,serif"


def _credits(shots, dark):
    """One line naming every photo's author and licence: both photos on a two-photo card."""
    parts = []
    for label, s in shots:
        c = entities.clean_credit(s["credit"]).removeprefix("Photo: ")
        parts.append(f"{label}: {c}" if label else c)
    # as on every card: Commons holds no picture of today's event, so the reader is told the photos are archive ones
    text = ("Archive photos, not from this event. Photos: " if len(parts) > 1 else
            entities.archive_label("", "") + " Photo: ") + "; ".join(parts)
    # each CC BY photo is cropped under the type, so the line says so (audit 2026-12-01: no feed layout ever did)
    text = entities.edited(text)
    grey = T.GREY_DARK if dark else T.GREY
    return f'<div data-credit style="margin-top:10px;font-size:22px;line-height:1.3;color:{grey}">{T.e(text)}</div>'


def _foot(brand, dark, shots):
    grey = T.GREY_DARK if dark else T.GREY
    return (f'<div><div style="display:flex;justify-content:space-between;align-items:baseline;font-size:24px">'
            f'<span style="font-size:34px;font-weight:800;letter-spacing:{T.TRACK}">{T.e(brand["name"])}</span>'
            f'<span style="color:{grey}">{T.e(T.domain())}</span></div>{_credits(shots, dark) if shots else ""}</div>')


def _meta(story, dark):
    ink = T.WHITE if dark else T.BLACK
    grey = "#D6D6D6" if dark else T.GREY
    return (f'<div data-text style="font-size:24px;color:{grey}">{T._breaking(story, dark)}'
            f'{T._meta_html(T._meta_card(story), ink)}</div>')


def _serif(title, sizes, color):
    big, mid, small = sizes
    return (f'<h1 data-text style="margin:0;font-family:{SERIF};font-weight:600;font-size:{T._size(title, big, mid, small)}px;'
            f'line-height:1.06;letter-spacing:-0.015em;color:{color}">{T.t(title)}</h1>')


def _img(uri, w, h, about=None, extra=""):
    return (f'<img src="{uri}" style="display:block;width:{w}px;height:{h}px;object-fit:cover;'
            f'object-position:{T._pos(uri, w, h, about)};{extra}">')


# The headline grows until its column is full, measured in the browser on the real font: the size estimate in
# fill_size is only the starting point (it left a fifth of some cards empty). A column that would overflow steps back,
# and so does a headline whose longest word would run past the margin ("Johannesburg" did, caught by gate.py).
# A word too long for the column even at the floor (a German compound, a 13-digit figure) breaks inside itself instead,
# at a size that splits it over two lines at most: it shrank the whole headline to 40 px and still ran off the card.
# The floor never exceeds data-max (a 38 px report was set at 39).
# A figure (data-figure, set on one line) steps down until it fits its column: the character-count estimate put "$400M"
# at 275 px, 943 px wide in a 936 px column, and the M wrapped under the $400 (render of 2 Dec 2026).
# A column with bottom padding (the detail and sources slides: 72 px) counts only its content box: scrollHeight
# includes the padding, so the report ran into the bottom margin and the end slide's button ended at y=1339 of 1350
# (audit 2026-12-02, 0318-1) while "fitting".
FIT = """<script>document.fonts.ready.then(()=>{document.querySelectorAll('[data-figure]').forEach(f=>{let s=parseFloat(getComputedStyle(f).fontSize);
while(f.scrollWidth>f.clientWidth+1&&s>80){s-=4;f.style.fontSize=s+'px'}});document.querySelectorAll('[data-fill]').forEach(h=>{
const col=h.closest('[data-col]');if(!col)return;const most=+(h.dataset.lines||99);
const lines=()=>Math.round(h.getBoundingClientRect().height/parseFloat(getComputedStyle(h).lineHeight));
const room=()=>col.getBoundingClientRect().bottom-(parseFloat(getComputedStyle(col).paddingBottom)||0)+1;
const fits=()=>col.scrollHeight<=col.clientHeight+1&&[...col.children].every(c=>c.getBoundingClientRect().bottom<=room())&&h.scrollWidth<=h.clientWidth+1&&(!h.dataset.lines||lines()<=most);
const search=()=>{let lo=Math.min(40,+h.dataset.max),hi=+h.dataset.max;while(hi-lo>1){const m=(lo+hi)>>1;h.style.fontSize=m+'px';fits()?lo=m:hi=m}return lo};
let lo=search();h.style.fontSize=lo+'px';
if(!fits()){const w=h.textContent.split(/\\s+/).reduce((a,b)=>b.length>a.length?b:a,''),s=document.createElement('span');
s.textContent=w;s.style.cssText='position:absolute;visibility:hidden;white-space:nowrap;font-size:100px';h.appendChild(s);
const per=s.getBoundingClientRect().width/100;s.remove();h.style.overflowWrap='anywhere';
h.dataset.max=Math.max(40,Math.min(+h.dataset.max,Math.floor(2*h.clientWidth/per)));lo=search()}
h.style.fontSize=Math.floor(lo*0.985)+'px'});document.body.setAttribute('data-fitted','1')})</script>"""


def _page(body, bg, fg):
    return _head() + (f'<div style="position:relative;width:{W}px;height:{H}px;overflow:hidden;background:{bg};color:{fg};'
                      f"font-family:'Libre Franklin',sans-serif\">{body}</div>{FIT}</body></html>")


def place_card(story, brand=T.BRAND):
    """The scene full width on top, a round portrait on a white ring over its lower edge, then the kicker and the headline,
    in the dark system of the photo cover."""
    x = extras(story)
    title = T.cover_title(story)
    who = people_named(story)[0][0]
    top = 760
    body = (f'<div style="position:absolute;left:0;top:0;width:{W}px;height:{top}px;overflow:hidden">{_img(x["scene"]["uri"], W, top, {"person": ""})}</div>'
            f'<div style="position:absolute;left:0;top:0;width:{W}px;height:{top + 2}px;'
            f'background:linear-gradient(180deg,rgba(13,13,13,.7) 0%,rgba(13,13,13,0) 18%,rgba(13,13,13,0) 56%,{BG} 100%)"></div>'
            + _mark()
            + f'<div data-portrait style="position:absolute;right:{FEED_SAFE}px;top:{top - 196}px;width:260px;height:260px;'
            f'border-radius:50%;overflow:hidden;border:6px solid {T.WHITE};background:{BG}">{_img(x["portrait"]["uri"], 248, 248, None)}</div>'
            f'<div data-col style="position:absolute;left:{FEED_SAFE}px;right:{FEED_SAFE}px;top:{top + 30}px;bottom:{FEED_SAFE_B}px;'
            f'display:flex;flex-direction:column">{_kicker(story)}<div style="height:22px"></div>'
            f'{_headline_sans(title, 92, lines=4)}{_dk_foot(story, [("Place", x["scene"]), (who, x["portrait"])])}</div>')
    return _dark_page(body)


def split_card(story, brand=T.BRAND):
    """Two parties side by side with a thin ink rule between them, each named on a label, then the kicker and the headline,
    in the dark system of the photo cover."""
    (n1, s1), (n2, s2) = extras(story)["pair"]
    title = T.cover_title(story)
    ph = 760
    is_person = bool(people_named(story))

    def half(name, shot, left):
        about = None if is_person else {"person": ""}
        art = (f'<div style="position:absolute;left:{left}px;top:0;width:537px;height:{ph}px;overflow:hidden">'
               f'{_img(shot["uri"], 537, ph, about)}</div>')
        label = (f'<div data-text style="position:absolute;left:{left + (FEED_SAFE if left == 0 else 30)}px;top:{ph - 82}px;padding:10px 18px 9px;'
                 f'background:{T.WHITE};color:{T.BLACK};font-size:26px;font-weight:700;border-radius:10px">{T.e(name)}</div>')
        return art, label
    (a1, l1), (a2, l2) = half(n1, s1, 0), half(n2, s2, 543)
    body = (a1 + a2
            + f'<div style="position:absolute;left:0;top:0;width:{W}px;height:{ph + 2}px;'
            f'background:linear-gradient(180deg,rgba(13,13,13,.7) 0%,rgba(13,13,13,0) 18%,rgba(13,13,13,0) 62%,{BG} 100%)"></div>'
            + f'<div style="position:absolute;left:537px;top:0;width:6px;height:{ph}px;background:{BG}"></div>'
            + l1 + l2 + _mark()
            + f'<div data-col style="position:absolute;left:{FEED_SAFE}px;right:{FEED_SAFE}px;top:{ph + 30}px;bottom:{FEED_SAFE_B}px;'
            f'display:flex;flex-direction:column">{_kicker(story)}<div style="height:22px"></div>'
            f'{_headline_sans(title, 92, lines=4)}{_dk_foot(story, [(n1, s1), (n2, s2)])}</div>')
    return _dark_page(body)


def _wrap_lines(text, size, width, em):
    """How many lines `text` takes at `size` px in a column `width` px wide, by greedy word wrap with an average
    glyph width of `em` x size. An estimate: the fill below leaves a margin for it."""
    lines, used = 1, 0.0
    for w in text.split():
        need = (len(w) + (1 if used else 0)) * em * size
        if used and used + need > width:
            lines, used = lines + 1, len(w) * em * size
        else:
            used += need
    return lines


def fill_size(text, width, height, lh=1.06, em=0.47, top=150, floor=56):
    """The largest headline size that fills `height` without spilling: type-led cards had half the card empty."""
    for size in range(top, floor - 1, -2):
        if _wrap_lines(text, size, width * 0.97, em) * size * lh <= height:
            return size
    return floor


def _dek_html(story, color, size=38):
    if not T.dek_adds(story):
        return ""
    story["_card_dek"] = True  # the detail slide then leaves the dek out (templates.hook_shown)
    return (f'<div data-text style="margin-top:36px;font-size:{size}px;font-weight:500;line-height:1.3;color:{color};'
            f'max-width:880px">{T.t(story["dek"].strip())}</div>')


def _headline_fill(title, height, color, top=150, lines=None):
    """A headline grown in the browser to fill its column (FIT); `lines` caps how many lines it may take, so a large
    size does not break a short headline into ragged stubs ("Reported / by 3 / newsrooms")."""
    size = fill_size(title, W - 2 * FEED_SAFE, height, top=top)
    cap = f' data-lines="{lines}"' if lines else ""
    # an accent on a capital rises above the tight line: the caron of "Šefčovič" touched the meta line 30 px above it
    # (2026-11-30-1609-1); such a headline gets room for it
    lift = "padding-top:0.14em;" if any(c.isupper() and unicodedata.decomposition(c) for c in title) else ""
    return (f'<h1 data-text data-fill data-max="{top}"{cap} style="margin:0;{lift}text-wrap:balance;font-family:{SERIF};font-weight:600;font-size:{size}px;line-height:1.06;'
            f'letter-spacing:-0.015em;color:{color}">{T.t(title)}</h1>')


# ---- the dark cover system -------------------------------------------------------------------------------------
# Grid study 2026-12-01 (the Rundown AI, The Next Web): dark and photo-led, a face with a round logo badge, a small
# spaced kicker in one accent colour, a white sentence-case headline in medium-bold sans, a tiny brand mark. The same
# system carries the photo-free cover, so one tile in the grid is recognisably ours. At most one word is ever lit.

PHOTO_H = 770  # the photo's share of the 4:5 card, about 57%
BG = T.COVER_BG


def _mark():
    """The tiny brand mark, top left: the wordmark with its full stop in the accent."""
    return (f'<div data-text style="position:absolute;left:{FEED_SAFE}px;top:{FEED_SAFE_Y}px;font-size:32px;font-weight:800;text-shadow:0 1px 14px rgba(0,0,0,.5);'
            f'letter-spacing:{T.TRACK};color:{T.WHITE}">{T.e(T.BRAND["name"].rstrip("."))}<span style="color:{T.ACCENT}">.</span></div>')


def _kicker(story):
    """The category as a small spaced uppercase line in the accent, after a short accent bar."""
    topic = story.get("topic") if story.get("topic") in T.TOPICS else T.LABEL.get(story.get("category"), "News")
    return (f'<div data-text style="display:flex;align-items:center;gap:16px;font-size:26px;font-weight:700;letter-spacing:0.2em;'
            f'text-transform:uppercase;color:{T.ACCENT}"><span style="display:inline-block;width:44px;height:6px;background:{T.ACCENT}"></span>'
            f'{T.e(topic)}</div>')


def compact_credit(shots):
    """The credit in the one line the cover has room for. Every licence part stays: the archive wording as it is, the
    author, the licence, Wikimedia Commons and "Edited"; only the "Photo:" label and "via" go."""
    parts = []
    for label, s in shots:
        c = entities.clean_credit(s["credit"]).removeprefix("Photo: ")
        c = re.sub(r",?\s+via Wikimedia Commons", ", Wikimedia Commons", c)
        parts.append(f"{label}: {c}" if label else c)
    head_ = "Archive photos, not from this event." if len(parts) > 1 else entities.archive_label("", "")
    return entities.edited(f"{head_} " + "; ".join(parts))


def _dk_foot(story, shots):
    """Who reported it and when, the domain, and the photo credit in a line of its own (22 px, the gate's floor)."""
    meta = T._meta_card(story).partition(" · ")[2]
    credit = (f'<div data-credit style="margin-top:12px;font-size:22px;line-height:1.3;letter-spacing:-0.01em;color:#8E8E8E">'
              f'{T.e(compact_credit(shots))}</div>') if shots else ""
    return (f'<div style="margin-top:auto;padding-top:30px"><div data-text style="display:flex;justify-content:space-between;align-items:baseline;'
            f'font-size:24px;color:#B8B8B8"><span>{T.e(meta)}</span><span>{T.e(T.domain())}</span></div>{credit}</div>')


def _badge(story, a, size=132, shown=""):
    """The subject company's round logo badge from the story's own licensed logo chips (templates.card_logos): a white
    circle, or a pill for a long wordmark. Empty when the story has none."""
    pairs, seen = [], set()
    for uri, name in T.card_logos(story, a, shown):
        # one badge per company: "Hyundai Motor" and "Hyundai", or two files of "Samsung", would read as two companies
        key = (name or uri).lower().split()[0]
        h = T.logo_hash(uri)
        if key not in seen and h not in seen:
            seen.update((key, h))
            pairs.append((uri, name))
    pairs = pairs[:2]
    out = []
    for uri, _ in pairs:
        aspect = T._aspect(uri) if uri.endswith(".svg") else T._raster_aspect(uri)
        pad = round(size * 0.2)
        box = size - 2 * pad
        w, h = T.logo_size(aspect, box)
        wide = aspect > 1.35
        width = min(round(w + 2 * pad), 400) if wide else size
        out.append(f'<div data-badge style="box-sizing:border-box;width:{width}px;height:{size}px;border-radius:{size // 2}px;background:#fff;'
                   f'display:flex;align-items:center;justify-content:center;border:6px solid {BG};flex:none;margin-right:-6px">'
                   f'<img src="{uri}" style="width:{min(w, width - 2 * pad)}px;height:{h}px;object-fit:contain;display:block"></div>')
    return "".join(out)


def _headline_sans(title, size_max, lines=4, floor=52):
    """The cover headline: white, sentence case, Franklin 700, grown in the browser to the largest size that fits its
    column in at most `lines` lines (FIT)."""
    size = fill_size(title, W - 2 * FEED_SAFE, size_max * 1.06 * lines, lh=1.06, em=0.52, top=size_max, floor=floor)
    return (f'<h1 data-text data-fill data-max="{size_max}" data-lines="{lines}" style="margin:0;text-wrap:balance;font-weight:700;'
            f'font-size:{size}px;line-height:1.06;letter-spacing:-0.02em;color:{T.WHITE}">{T.t(title)}</h1>')


def empty_top(uri):
    """The share of the photo's height, from the top, that is empty: a flat band (sky, a blank wall) with hardly any detail.
    Measured on a 36 x 45 grey decode, each row empty when its pixels barely differ (the Morgan Stanley card, 2026-11-30,
    was a third empty blue sky). 0 when the photo cannot be read."""
    from urllib.parse import unquote, urlparse
    path = unquote(urlparse(uri).path) if uri.startswith("file:") else ""
    if not path:
        return 0.0
    import subprocess
    try:
        raw = subprocess.run(["ffmpeg", "-loglevel", "error", "-i", path, "-vf", "scale=36:45", "-f", "rawvideo", "-pix_fmt", "gray", "-"],
                             capture_output=True, timeout=60, check=True).stdout
    except (OSError, subprocess.SubprocessError):
        return 0.0
    if len(raw) < 36 * 45:
        return 0.0
    rows = 0
    for y in range(45):
        row = raw[y * 36:(y + 1) * 36]
        if max(row) - min(row) < 28:
            rows += 1
        else:
            break
    return rows / 45


def _below_the_sky(uri, aspect, pos):
    """The object-position that moves the crop window down past an empty top band, when the photo is taller than the box (a
    wide photo has no vertical room to give). The band is left a sliver, so the photo does not start on a hard edge."""
    if aspect >= W / PHOTO_H:
        return pos
    empty = empty_top(uri)
    if empty < 0.15:
        return pos
    scaled_h = W / aspect
    room = scaled_h - PHOTO_H
    if room <= 0:
        return pos
    x = pos.split()[0] if pos.split() else "50%"
    return f"{x} {min(100, round(100 * max(empty - 0.04, 0) * scaled_h / room))}%"


def photo_box(story, a):
    """(height, position) of the photo on the cover. A wide photo of a company's premises or a place (its sign, its
    lettering) is shown whole, uncropped, in a box of its own aspect: the sign is never cut mid-word (the Verizon,
    Nvidia and Amazon cards, 2026-11-30 and 12-01). Any other photo fills the box, centred on its focal point."""
    aspect = _aspect_of(a.get("photo", ""))
    if a.get("kind") in ("company", "place") and aspect >= 1.2:
        return max(560, min(PHOTO_H, round(W / aspect))), "center"
    pos = T._pos(a["photo"], W, PHOTO_H, {"person": story.get("person"), "photo_file": story.get("photo_file")})
    if a.get("kind") != "person":
        pos = _below_the_sky(a["photo"], aspect, pos)
    return PHOTO_H, pos


def _dark_page(body):
    return _page(body, BG, T.WHITE)


def cover_card(story, brand=T.BRAND, band=None):
    """The photo cover: the photo across the top, fading into ink; the logo badge on the photo's lower edge; the kicker,
    the cover headline and the credit under it."""
    a = T.assets(story)
    title = T.cover_title(story)
    ph, pos = photo_box(story, a)
    if band:
        ph = min(ph, band)
    # the badge stays on a photo of the company's own premises too: on a cover it is the round "who" mark, and the old rule
    # (a sign in the photo already says it) left the Amazon and Morgan Stanley covers without one; card_logos still
    # drops a bystander's logo and any organisation the subject is not
    badge = _badge(story, a)
    credit = [("", {"credit": a["credit"]})] if a.get("credit") else []
    # the badge sits on the photo's lower edge, in the fade into ink, so the text column starts just under the photo; a photo
    # shown whole and short (a wide building) hands its spare height to a larger headline instead of leaving a band
    top = ph + 30
    big, lines = (92, 4) if ph >= 700 else (92 + (700 - ph) // 6, 5)
    if len(title) < 50:
        big = max(big, 112)  # a short headline takes the room a long one would
    body = (f'<div style="position:absolute;left:0;top:0;width:{W}px;height:{ph}px;overflow:hidden">'
            f'<img src="{a["photo"]}" style="display:block;width:{W}px;height:{ph}px;object-fit:cover;object-position:{pos}"></div>'
            f'<div style="position:absolute;left:0;top:0;width:{W}px;height:{ph + 2}px;'
            f'background:linear-gradient(180deg,rgba(13,13,13,.7) 0%,rgba(13,13,13,0) 18%,rgba(13,13,13,0) 52%,{BG} 100%)"></div>'
            + _mark()
            + (f'<div style="position:absolute;left:{FEED_SAFE - 6}px;top:{ph - 142}px;display:flex">{badge}</div>' if badge else "")
            + f'<div data-col style="position:absolute;left:{FEED_SAFE}px;right:{FEED_SAFE}px;top:{top}px;bottom:{FEED_SAFE_B}px;'
            f'display:flex;flex-direction:column">{_kicker(story)}<div style="height:22px"></div>'
            f'{_headline_sans(title, big, lines=lines)}{_dk_foot(story, credit)}</div>')
    return _dark_page(body)


def text_cover(story, brand=T.BRAND, figure=""):
    """The photo-free cover in the same system: ink, the brand mark, the licensed logo badge large (or the figure set huge)
    as the visual, the kicker, the headline grown to fill what is left and the dek under it."""
    a = T.assets(story)
    title = T.cover_title(story)
    badge = _badge(story, a, size=260) if not figure else ""
    dek = _dek_html(story, "#BDBDBD", 40)
    visual = ""
    if figure:
        size = min(380 if len(figure) <= 3 else 340 if len(figure) == 4 else 290 if len(figure) == 5 else 230, int((W - 2 * FEED_SAFE) / (0.68 * max(len(figure), 1))))
        visual = (f'<div data-text data-figure class="num" style="margin-top:10px;white-space:nowrap;font-size:{size}px;font-weight:800;line-height:0.86;'
                  f'letter-spacing:-0.04em;color:{T.WHITE}">{T.e(figure)}</div>')
    elif badge:
        visual = f'<div style="display:flex;margin-top:6px">{badge}</div>'
    # with no visual the headline takes the room itself: larger, and up to six lines
    big, lines = (108 if figure else 96, 4) if visual else (150, 6)
    body = (_mark() + f'<div data-col style="position:absolute;left:{FEED_SAFE}px;right:{FEED_SAFE}px;top:{FEED_SAFE_Y + 78}px;bottom:{FEED_SAFE_B}px;'
            f'display:flex;flex-direction:column">{visual}<div style="flex:1;min-height:24px"></div>{_kicker(story)}'
            f'<div style="height:22px"></div>{_headline_sans(title, big, lines=lines, floor=60)}{dek}'
            f'<div style="flex:1;min-height:24px"></div>{_dk_foot(story, [])}</div>')
    return _dark_page(body)


def number_card(story, brand=T.BRAND):
    """The figure huge, then the headline: the photo cover with the figure over the foot of the photo when the photo fits
    the story, the photo-free cover with the figure as its visual when it does not."""
    fig = _figure(story)
    if photo_fit(story) == "high":
        return cover_card(story, brand, band=560)
    return text_cover(story, brand, figure=fig)


def type_card(story, brand=T.BRAND):
    """Type-led, in the dark system: with a photo that fits the story, the photo cover; without one, the photo-free cover."""
    if photo_fit(story) == "high":
        return cover_card(story, brand)
    return text_cover(story, brand)


def brief_card(story, brand=T.BRAND):
    """The other photo-free cover: the same dark system, the dek set under the headline."""
    return text_cover(story, brand)


def html(story, name, brand=T.BRAND):
    """The card in the named layout."""
    if name == "split":
        return split_card(story, brand)
    if name == "place":
        return place_card(story, brand)
    if name == "number":
        return number_card(story, brand)
    if name == "type":
        return type_card(story, brand)
    if name == "brief":
        return brief_card(story, brand)
    a = T.assets(story)
    if a.get("photo"):
        return cover_card(story, brand)
    return T.card(story, brand, place="bottom")


def credits(story, name):
    """[{"file", "credit"}] of every photo the card in this layout shows, for the post record and the audit."""
    a = T.assets(story)
    x = story.get("_extras") or {}
    if name == "split":
        return [{"file": s["file"], "credit": s["credit"], "name": n} for n, s in x["pair"]]
    if name == "place":
        return [{"file": x["scene"]["file"], "credit": x["scene"]["credit"], "name": "Place"},
                {"file": x["portrait"]["file"], "credit": x["portrait"]["credit"], "name": people_named(story)[0][0]}]
    if name == "brief" or (name in ("type", "number") and photo_fit(story) != "high"):
        return []  # a photo-free card: the photo that did not fit the story is not on it
    return [{"file": a["file"], "credit": a["credit"], "name": ""}] if a.get("file") else []
