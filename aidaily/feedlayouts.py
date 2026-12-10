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
    """A portrait-like face: a large head (a third of the width or more) in the upper half, most of it skin. The
    skin-tone finder also fires on warm facades and on shoppers far off (Google's Hyderabad office, a Target store),
    which sit lower or smaller; on the 7 company photos of 26-27 Nov this split the model from every building. It also
    put a head 59 percent of the frame wide on Tencent's towers at dusk (2 Dec), and since a post with no picture now
    stays off every social feed, that cost the post: so the head's own box must be skin. Measured on the photos of
    19 posts (28 Nov to 2 Dec): the five real faces 0.60 to 0.68 skin inside the box, the eight false finds 0.11 to
    0.54, the towers 0.34."""
    from urllib.parse import unquote, urlparse
    path = unquote(urlparse(uri).path) if uri.startswith("file:") else ""
    found = focus.detect_face(path) if path and Path(path).exists() else None
    if not (found and found[2] >= 0.3 and found[1] < 0.45):
        return False
    return _box_skin(path, found) >= FACE_SKIN


FACE_SKIN = 0.55


def _box_skin(path, found, n=64):
    """The share of skin-toned pixels inside the head box the finder returned (centre x, centre y, width, as shares of
    the photo), on an n x n decode. 1.0 when the photo cannot be read: the caller then keeps the finder's answer."""
    dims = focus.jpeg_size(path)
    raw = focus._decode(path, n, n) if dims else None
    if raw is None:
        return 1.0
    mask = focus.skin_mask(raw, n, n)
    cx, cy, w = found
    hw, hh = w / 2, min(0.5, w * dims[0] * 1.25 / dims[1] / 2)   # a head is about a quarter taller than wide
    x0, x1 = max(0, int((cx - hw) * n)), min(n, int((cx + hw) * n) + 1)
    y0, y1 = max(0, int((cy - hh) * n)), min(n, int((cy + hh) * n) + 1)
    cells = [mask[y][x] for y in range(y0, y1) for x in range(x0, x1)]
    return sum(cells) / len(cells) if cells else 1.0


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
    # a face the headline does not name was held back while covers set type across it (Estonia's border closure under the
    # prime minister's eyes and mouth, content audit 2026-12-01). Post design v3 keeps type off every face and prints the
    # person's name with the credit (cards.lockup), so the portrait is shown; the gate holds a face the card does not name
    if kind in ("person", "company", "place", "object"):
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


def _head():
    """The page head: both families are loaded by templates.head since post design v3."""
    return T.head()


# The headline grows until its column is full, measured in the browser on the real font: the size estimate in
# fill_size is only the starting point (it left a fifth of some cards empty). A column that would overflow steps back,
# and so does a headline whose longest word would run past the margin ("Johannesburg" did, caught by gate.py).
# A word too long for the column even at the floor (a German compound, a 13-digit figure) breaks inside itself instead,
# at a size that splits it over two lines at most: it shrank the whole headline to 40 px and still ran off the card.
# The floor never exceeds data-max (a 38 px report was set at 39).
# data-floor: the smallest size the search may end on (40 unless a slide with fixed blocks around its report sets lower: the detail
# slide's report, so its foot keeps the 72 px margin whatever the blocks around it add up to).
# A headline with data-steps ("96:2,84:2,72:3") is set at the first of those sizes at which it takes no more than that
# size's lines and its column holds, so the covers of a grid share three sizes instead of one fitted size each. When none
# fits, a column with data-grow may become that deep at the last size; after that the search below steps down from it.
# Every size is set a hair under its number (0.985), the slack the search has always left against rounding.
# A headline with data-even fills its measure line by line (text-wrap: pretty); when that leaves a last line shorter than
# four tenths of the measure (one word under two full lines), its lines are evened out instead (text-wrap: balance).
# A figure (data-figure, set on one line) steps down until it fits its column: the character-count estimate put "$400M"
# at 275 px, 943 px wide in a 936 px column, and the M wrapped under the $400 (render of 2 Dec 2026).
# A column with bottom padding (the detail and sources slides, a cover's plate) counts only its content box: scrollHeight
# includes the padding, so the report ran into the bottom margin and the end slide's button ended at y=1339 of 1350
# (audit 2026-12-02, 0318-1) while "fitting". A child laid over the column (the plate's ground) is no content of it.
FIT = """<script>document.fonts.ready.then(()=>{document.querySelectorAll('[data-figure]').forEach(f=>{let s=parseFloat(getComputedStyle(f).fontSize);
while(f.scrollWidth>f.clientWidth+1&&s>80){s-=4;f.style.fontSize=s+'px'}});document.querySelectorAll('[data-fill]').forEach(h=>{
const col=h.closest('[data-col]');if(!col)return;let most=+(h.dataset.lines||99);
const lines=()=>Math.round(h.getBoundingClientRect().height/parseFloat(getComputedStyle(h).lineHeight));
const room=()=>col.getBoundingClientRect().bottom-(parseFloat(getComputedStyle(col).paddingBottom)||0)+1;
const fits=()=>col.scrollHeight<=col.clientHeight+1&&[...col.children].every(c=>getComputedStyle(c).position==='absolute'||c.getBoundingClientRect().bottom<=room())&&h.scrollWidth<=h.clientWidth+1&&(most>=99||lines()<=most);
const even=()=>{if(!('even' in h.dataset)||lines()<2)return;const r=document.createRange();r.selectNodeContents(h);
const rs=[...r.getClientRects()].filter(q=>q.width>0);if(!rs.length)return;const y=Math.max(...rs.map(q=>q.top));
if(rs.filter(q=>Math.abs(q.top-y)<4).reduce((a,q)=>a+q.width,0)<0.4*h.clientWidth)h.style.textWrap='balance'};
if(h.dataset.steps){const steps=h.dataset.steps.split(',').map(x=>x.split(':').map(Number));let ok=false;
for(const[s,n]of steps){most=n;h.style.fontSize=Math.floor(s*0.985)+'px';if(fits()){ok=true;break}}
most=+(h.dataset.lines||99);
if(!ok&&col.dataset.grow){col.style.maxHeight=col.dataset.grow+'px';ok=fits()}
if(ok){even();return}}
const search=()=>{let lo=Math.min(+(h.dataset.floor||40),+h.dataset.max),hi=+h.dataset.max;while(hi-lo>1){const m=(lo+hi)>>1;h.style.fontSize=m+'px';fits()?lo=m:hi=m}return lo};
let lo=search();h.style.fontSize=lo+'px';
if(!fits()){const w=h.textContent.split(/\\s+/).reduce((a,b)=>b.length>a.length?b:a,''),s=document.createElement('span');
s.textContent=w;s.style.cssText='position:absolute;visibility:hidden;white-space:nowrap;font-size:100px';h.appendChild(s);
const per=s.getBoundingClientRect().width/100;s.remove();h.style.overflowWrap='anywhere';
h.dataset.max=Math.max(+(h.dataset.floor||40),Math.min(+h.dataset.max,Math.floor(2*h.clientWidth/per)));lo=search()}
h.style.fontSize=Math.floor(lo*0.985)+'px';even()});document.body.setAttribute('data-fitted','1')})</script>"""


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


def compact_credit(shots):
    """The credit of a cover in one line. Every licence part stays: the archive wording as it is, the author, the
    licence, Wikimedia Commons and "Edited"; only the "Photo:" label and "via" go."""
    parts = []
    for label, s in shots:
        c = entities.clean_credit(s["credit"]).removeprefix("Photo: ")
        c = re.sub(r",?\s+via Wikimedia Commons", ", Wikimedia Commons", c)
        parts.append(f"{label}: {c}" if label else c)
    head_ = "Archive photos from before this event." if len(parts) > 1 else entities.archive_label("", "")
    return entities.edited(f"{head_} " + "; ".join(parts))


def html(story, name, brand=T.BRAND):
    """The cover in the named layout."""
    from . import cards
    return cards.cover(story, name)


def credits(story, name):
    """[{"file", "credit"}] of every photo the card in this layout shows, for the post record and the audit."""
    from . import cards
    a = T.assets(story)
    x = story.get("_extras") or {}
    if name == "split" and len(x.get("pair") or []) == 2:
        return [{"file": s["file"], "credit": s["credit"], "name": n} for n, s in x["pair"]]
    if name == "place" and x.get("portrait") and x.get("scene"):
        return [{"file": x["scene"]["file"], "credit": x["scene"]["credit"], "name": "Place"},
                {"file": x["portrait"]["file"], "credit": x["portrait"]["credit"], "name": people_named(story)[0][0]}]
    if cards.visual(story, name) != "photo":
        return []  # a card without a picture: the photo that did not fit the story is not on it
    return [{"file": a["file"], "credit": a["credit"], "name": ""}] if a.get("file") else []
