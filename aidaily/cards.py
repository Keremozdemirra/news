"""Post design v3 (owner, 2 Dec 2026): the feed covers and the video overlay, from the tokens in templates.py.

The system is black, white and greys. Colour comes from the photos, the footage and the company logos ("the colours of
the visuals you use and of the company logos are enough"); green and red only mark a market move, beside an arrow.

Two kinds of cover, one voice:
  - picture (`plate_cover`): the photo fills the card in its own colours; the headline stands in white Newsreader on a
    solid ink plate in the lower third, the wordmark on an ink tab on the plate's corner, the credit inside the plate.
    The plate is one depth, so its top edge is one height across a grid, and it never touches a head (`plate_room`).
    There is no gradient: a plate's edge can be measured against a face, a wash cannot;
  - paper (`cover` with `framing` "window"): white paper, the tab top-left, the photo whole in a hard-edged window
    standing on one ink line, the headline hanging from the line. It is kept for a photo that may not be covered or
    cropped (a sign, a source that forbids edits), a head no plate can stay under and a photo too small to fill the
    card; a story with no picture at all is drawn the same way as type.
Three judges set the two against each other on twelve real stories in the owner's grid and each put the picture cover
first (the study, the rubric, every element's reason and the verdicts are in the owner's previews folder, design-v3/).

Over moving footage the headline sits on the same plate with the same tab on its corner (`lockup`).

A cover without a picture is not a social post (owner: "no post without a visual"); `visual()` says what a story has.

Markup the other modules read: data-photo, data-kind, data-face, data-lettering, data-plate, data-credit, data-art and
data-bleed (gate.py); data-fill, data-col, data-steps, data-grow and data-even (the headline fit, feedlayouts.FIT); the
classes c-grad (the plate's ground), c-meta (the tab), c-head (the headline), c-foot (the credit) and c-chips (logos
and figure), which cardvideo.py shows one at a time as the layers of a video.
"""
import re

from . import focus
from . import templates as T

INK, PAPER, FIELD, SOFT, HAIR = T.BLACK, T.WHITE, T.FIELD, T.GREY, T.LINE
SERIF, SANS = T.SERIF, T.SANS
W, H, TALL = 1080, 1350, 1920
MX, MY = 72, 64                         # the feed card's side and top margins (the profile grid crops about 34 px a side)
MB = 72                                 # its bottom margin: nothing of ours within gate.EDGE of the bottom (the tag button)
TAB_H = 52
LINE_Y, LINE_W = 840, 3                 # the line every picture stands on and every headline hangs from
TOP = MY + TAB_H + 28                   # where the picture zone begins, under the tab
GAP = 12                                # between two windows
ROW_GAP = 56                            # between two logos on one row

KEYLINE = "#D9D9D9"                     # the edge of a paper label: on a pale sky the label's shape was lost (Tencent, 2 Dec 2026)

CSS = f"""
.card{{position:relative;overflow:hidden;font-family:{SANS};color:{INK}}}
.win{{position:absolute;overflow:hidden;background:{HAIR}}}.win img{{display:block;width:100%;height:100%;object-fit:cover}}
.rule{{position:absolute;left:{MX}px;right:{MX}px;height:{LINE_W}px;background:{INK}}}
.col{{position:absolute;display:flex;flex-direction:column}}
.col h1,.pl h1{{margin:0;font-family:{SERIF};font-weight:600;line-height:1.07;letter-spacing:{T.HEAD_TRACK};text-wrap:balance}}
h1[data-even]{{text-wrap:pretty}}
.cr{{font:500 22px/1.32 {SANS};color:{SOFT}}}.cr b{{font-weight:700;color:{INK}}}
.lab{{position:absolute;font:700 26px/1.15 {SANS};letter-spacing:-0.005em;white-space:nowrap}}
.fig{{position:absolute;left:{MX}px;font-family:{SERIF};font-weight:600;line-height:1;letter-spacing:-0.025em;white-space:nowrap}}
.logos{{position:absolute;left:{MX}px;display:flex;flex-direction:column;align-items:flex-start}}.logos img{{display:block}}
.sol .win img,.sol img[data-cutout],.sol .fill img{{filter:grayscale(1) contrast(1.05)}}
.lk{{position:absolute;display:flex;flex-direction:column;align-items:flex-start}}
.pl{{position:relative;width:100%;padding:34px 42px 30px;color:{PAPER}}}.pl.fix{{display:flex;flex-direction:column}}.plbg{{position:absolute;inset:0;background:{INK}}}
.pl h1{{position:relative}}.pl .cr{{position:relative;margin-top:22px;padding-top:16px;border-top:1px solid {T.LINE_ON_INK};color:{T.SOFT_ON_INK}}}
.lk .tab[data-breaking]{{margin-left:2px}}
.tall .tab{{height:64px;padding:0 26px;font-size:34px;line-height:64px}}.tall .cr{{font-size:26px}}
.fill{{position:absolute;overflow:hidden;background:{HAIR}}}.fill img{{display:block;width:100%;height:100%;object-fit:cover}}
.who{{position:absolute;height:{TAB_H}px;padding:0 18px;display:flex;align-items:center;background:{INK};color:{PAPER};font:700 26px/1 {SANS};
letter-spacing:-0.005em;white-space:nowrap}}.who[data-art]{{background:{PAPER};outline:1px solid {KEYLINE};outline-offset:-1px}}.who img{{display:block}}
"""


def page(body, height=H, ground=FIELD, motion=False, cls=""):
    """The document around one card: both families, the shared rules and the headline fit."""
    from . import feedlayouts as FL
    head = T.head().replace("</style>", CSS + "</style>", 1)
    if motion:  # a layer of a video: nothing but the lockup's own parts is painted
        head = head.replace("<body>", '<body style="background:transparent">')
        ground = "transparent"
    return (head + f'<div class="card{cls}" data-card style="width:{W}px;height:{height}px;background:{ground}">{body}</div>'
            + FL.FIT + "</body></html>")


def headline_max(text):
    """The largest size a headline of this length is tried at and how many lines it may take; the fit (feedlayouts.FIT)
    steps down from there until its column holds, so the headline is always as large as its room allows. Cap height runs
    from about 6 percent of the card's width (a short cover line) to just under 4 (the full news sentence), the range the
    reference publishers set (design-v3/STUDY.md)."""
    n = len(text)
    # the tops are generous on purpose: the fit holds the line count and the column, so a short cover line fills two
    # full lines (about 124 px for 31 characters) where a lower top left a third of its column empty
    return ((220 if n <= 10 else 180 if n <= 14 else 150 if n <= 24 else 132 if n <= 40 else 112 if n <= 60 else 96),
            (2 if n <= 24 else 3 if n <= 40 else 4 if n <= 84 else 5))


MONTH = r"(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sept?|Oct|Nov|Dec)[a-z]*\.?"


def glue(text):
    """The headline with a figure tied to the word it counts ("15 votes", "$4.2 billion") and a month to its day or year
    ("Nov. 13"), so no line ends on a number whose unit opens the next: the third panel of 2 Dec 2026 read "more than 15 /
    votes" as a slip. A year is not tied to the word after it, nor a number inside a name ("COVID-19")."""
    text = re.sub(rf"\b({MONTH}) (?=\d)", "\\1\u00a0", text or "")
    return re.sub(r"(?<![\u00a0\w.,/-])(?!(?:19|20)\d\d\b)([$€£]?\d[\d.,]*%?) (?=[A-Za-z])", "\\1\u00a0", text)


def _path(uri):
    from urllib.parse import unquote, urlparse
    return unquote(urlparse(uri).path) if (uri or "").startswith("file:") else ""


def window(uri, left, top, width, height, kind="", file_="", person=""):
    """One photo in a hard-edged window, cropped on its subject (the face of a portrait). data-face marks the face for the
    gate when the finder has one; data-lettering a photo of a sign."""
    from . import gate
    path = _path(uri)
    about = {"person": person or "portrait"} if kind == "person" else {"scene": True}
    try:
        pos = T._pos(uri, width, height, about)
    except Exception:  # noqa: BLE001  an unreadable file: a portrait is held at its upper third, a scene at its centre
        pos = "50% 28%" if kind == "person" else "50% 45%"
    face = focus.detect_face(path) if kind == "person" and path else None
    attrs = (f'data-photo data-kind="{T.e(kind)}"'
             + (f' data-face="{face[0]:.3f},{face[1]:.3f},{face[2]:.3f}"' if face else "")
             + (" data-lettering" if gate.LETTERING.search(file_ or "") else ""))
    return (f'<div class="win" style="left:{left}px;top:{top}px;width:{width}px;height:{height}px">'
            f'<img {attrs} src="{uri}" style="object-position:{pos}"></div>')


def standing(cut, top, kind="person", centre=0.5, line=LINE_Y):
    """A cut-out subject standing on the line (cutout.py): scaled so the subject fills the zone from `top` to the line,
    centred, or with a figure or logos on the card right of centre so they stay open at the left (it may overlap them). The photo
    behind the subject is gone; nothing is drawn in and the subject keeps their own colours. None when the cut-out cannot
    be measured or would not fit."""
    from . import cutout
    box = cutout.bbox(cut)
    nat = _png_size(cut)
    if not box or not nat:
        return None
    x1, y1, x2, y2 = box
    if x1 < 0.02 or x2 > 0.98:   # the photo's frame cut the subject at a shoulder: on the field that edge is a straight cut
        return None
    room = line - top
    s = room / max((y2 - y1) * nat[1], 1)
    if (x2 - x1) * nat[0] * s > W - 2 * MX:   # a wide subject is held to the card's width
        s = (W - 2 * MX) / ((x2 - x1) * nat[0])
    w, h = nat[0] * s, nat[1] * s
    left = min(W - MX - x2 * w, max(MX - x1 * w, centre * W - (x1 + x2) / 2 * w))
    return (f'<img data-cutout data-kind="{T.e(kind)}" src="{cut.as_uri()}" style="position:absolute;left:{left:.1f}px;'
            f'top:{line - y2 * h:.1f}px;width:{w:.1f}px;height:{h:.1f}px">')


def _png_size(path):
    try:
        with open(path, "rb") as f:
            head = f.read(24)
        return (int.from_bytes(head[16:20], "big"), int.from_bytes(head[20:24], "big")) if head[:8] == b"\x89PNG\r\n\x1a\n" else None
    except OSError:
        return None


def _aspect(uri):
    from . import feedlayouts as FL
    return FL._aspect_of(uri)


def _logo_imgs(pairs, area=62000, most=130, scale=1.0):
    """The story's logos at poster size: about the same inked area each, never wider than 560 px or taller than `most`.
    Each entry is (markup, height, width)."""
    out = []
    for uri, _name in [p for p in pairs if logo_ok(p[0])][:2]:
        aspect = max(T._aspect(uri) if uri.endswith(".svg") else T._raster_aspect(uri), 0.2)
        w = min(560, (area * aspect) ** 0.5)
        h = min(most, w / aspect) * scale
        out.append((f'<img data-logo src="{uri}" style="width:{round(h * aspect)}px;height:{round(h)}px">', round(h), round(h * aspect)))
    return out


def crown(story, a, figure="", pictured=True):
    """What stands above the picture, set large on the field: the story's figure in Newsreader, else the logos the story
    may show (templates.card_logos), one under the other. A logo is placed, never recoloured or reshaped, and has no box
    around it. Returns (html, height)."""
    if figure:
        n = max(len(figure), 1)
        px = min(250 if n <= 4 else 220 if n == 5 else 190 if n == 6 else 160, int((W - 2 * MX) / (0.58 * n)))
        # the box is one em tall and the capitals start a little under its top: it is lifted by that, so the figure's
        # capitals start where the picture zone does and a currency sign's head stays clear of the tab
        return f'<div class="fig num c-chips" data-text data-art style="top:{TOP - round(px * 0.04)}px;font-size:{px}px">{T.e(figure)}</div>', round(px * 0.80)
    from . import gate
    shown = a.get("file", "") if pictured and a.get("kind") == "company" and gate.LETTERING.search(a.get("file", "") or "") else ""
    pairs = T.card_logos(story, a, shown)   # a building is no one's until its logo says so; a photo of the sign already does
    imgs = _logo_imgs(pairs)
    if not imgs:
        return "", 0
    if len(imgs) == 2:
        # two parties stand side by side on one row, a step smaller, when the row holds them: stacked at full size they
        # outweighed the headline and took a third of the picture's room
        row = _logo_imgs(pairs, 46000, 104)
        wide = sum(w for _, _, w in row) + ROW_GAP
        if wide > W - 2 * MX:   # two long wordmarks: the row is scaled to the card's width while they stay a readable size
            row = _logo_imgs(pairs, 46000, 104, (W - 2 * MX - ROW_GAP) / (wide - ROW_GAP))
        if min(h for _, h, _ in row) >= TAB_H:   # never smaller than the wordmark's own tab
            inner = "".join(f'<div style="margin-left:{ROW_GAP if i else 0}px">{img}</div>' for i, (img, _, _) in enumerate(row))
            return (f'<div class="logos c-chips" data-art style="top:{TOP + 6}px;flex-direction:row;align-items:center">{inner}</div>',
                    max(h for _, h, _ in row) + 6)
    inner = "".join(f'<div style="margin-top:{26 if i else 0}px">{img}</div>' for i, (img, _, _) in enumerate(imgs))
    return f'<div class="logos c-chips" data-art style="top:{TOP + 6}px">{inner}</div>', sum(h for _, h, _ in imgs) + 26 * (len(imgs) - 1) + 6


def solemn(story):
    """A death or a grave story: the same cover with its photo in greyscale and nothing set large above it. (It was a
    graphite card with a white tab until the third panel of 2 Dec 2026: a death needs no look of its own, and the white
    tab was the one tab of twelve that was not ink.)"""
    from . import desk
    head_ = story.get("headline") or story.get("title") or ""
    return bool(desk.grave(head_) or desk.obituary(head_, story.get("dek", "")))


def _named(story, title):
    """"" when the cover's headline names the person in the photo, else their name for the credit line: a face is read as
    the person the words name. Only a name the story's own text carries is printed."""
    from . import entities
    who = ((story.get("_leader") or {}).get("name") or story.get("person") or "").strip()
    last = re.sub(r"\b(Jr|Sr)\.?$", "", who).split()[-1] if who.split() else ""
    if not who or (last and entities.phrase_in(last, title)):
        return ""
    text = " ".join(str(story.get(k) or "") for k in ("headline", "title", "dek", "summary", "body", "linkedin_post"))
    return who if story.get("_leader") or entities.phrase_in(last, text) else ""


def _repeats(dek, title):
    """True when the dek adds nothing to the headline: more than six in ten of its words are the headline's."""
    words = lambda x: set(re.findall(r"[a-z0-9]+", (x or "").lower()))  # noqa: E731
    d = words(dek)
    return bool(d) and len(d & words(title)) / len(d) > 0.6


def lockup(headline, credit="", name="", dark=False, left=MX, bottom=MB, width=W - 2 * MX, extra=""):
    """The video overlay: a black tab with the wordmark on the top-left corner of a white plate, the headline on the
    plate, the credit under a hairline. name: the person in the picture, when the headline does not name them."""
    px, lines = headline_max(headline)
    px = min(px, 96)
    who = f"<b>{T.e(name)}.</b> " if name else ""
    cr = f'<div class="cr c-foot" data-credit>{who}{T.e(credit)}</div>' if credit or name else ""
    return (f'<div class="lk" data-lockup style="left:{left}px;bottom:{bottom}px;width:{width}px">'
            f'<div class="c-meta" data-text style="display:flex"><span class="tab">{T.e(T.BRAND["name"])}</span>{extra}</div>'
            f'<div class="pl" data-plate data-col><div class="plbg c-grad"></div>'
            f'<h1 class="c-head" data-text data-fill data-max="{px}" data-lines="{lines}" style="font-size:{px}px">{T.t(glue(headline))}</h1>{cr}</div></div>')


def _whole_height(a, room):
    """The height of the card's photo when it is shown whole across the column and is clearly less deep than `room` (a
    wide photo of lettering, one whose source forbids edits, a wide photo of a person), else 0."""
    from . import gate
    if not a.get("photo") or not (gate.LETTERING.search(a.get("file", "") or "") or a.get("untouched") or a.get("kind") == "person"):
        return 0
    height = round((W - 2 * MX) / max(_aspect(a["photo"]), 0.1))
    return height if height < room - 40 else 0


def _pictures(story, a, layout, top, crowned=False, line=LINE_Y):
    """(html, credit, name) of the picture zone from `top` down to the line at `line`, for the layout's photos."""
    from . import feedlayouts as FL
    x = story.get("_extras") or {}
    room = line - top
    full = W - 2 * MX
    if layout == "split" and len(x.get("pair") or []) == 2:
        (n1, s1), (n2, s2) = x["pair"]
        half = (full - GAP) // 2
        people = bool(FL.people_named(story))
        kind = "person" if people else "company"
        y = top + 44
        # each window says who or what it is: two unnamed buildings read as one picture cut in two
        html = (window(s1["uri"], MX, y, half, line - y, kind, s1.get("file", ""), n1 if people else "")
                + window(s2["uri"], MX + half + GAP, y, half, line - y, kind, s2.get("file", ""), n2 if people else "")
                + f'<div class="lab c-chips" data-text style="left:{MX}px;top:{top}px">{T.e(n1)}</div>'
                f'<div class="lab c-chips" data-text style="left:{MX + half + GAP}px;top:{top}px">{T.e(n2)}</div>')
        return html, FL.compact_credit([(n1, s1), (n2, s2)]), ""
    if layout == "place" and x.get("portrait") and x.get("scene"):
        who = (FL.people_named(story) or [(story.get("person") or "", "")])[0][0]
        pw = 330
        html = (window(x["portrait"]["uri"], MX, top + 44, pw, line - top - 44, "person", x["portrait"].get("file", ""), who)
                + window(x["scene"]["uri"], MX + pw + GAP, top, full - pw - GAP, room, "place", x["scene"].get("file", ""))
                + f'<div class="lab c-chips" data-text style="left:{MX}px;top:{top}px">{T.e(who)}</div>')
        return html, FL.compact_credit([(who, x["portrait"]), ("Place", x["scene"])]), ""
    name = _named(story, T.cover_title(story)) if a.get("kind") == "person" else ""
    if a.get("kind") == "person":
        # a named person stands on the line as a cut-out when a tool can make one here (cutout.py; off where the desk
        # publishes until one is approved), under the figure or the logos, so the three read as one picture
        from . import cutout
        cut = cutout.make(_path(a["photo"]))
        stand = standing(cut, TOP, centre=0.64 if crowned else 0.5, line=line) if cut else None
        if stand:
            return stand, T.credit_line(story), name
    aspect = _aspect(a["photo"])
    from . import gate
    # a photo of lettering is never cropped (its sign is not cut mid-word): its window takes the photo's own shape and
    # stands on the line; so does a photo whose source forbids edits (`untouched` on the record: a press-room picture,
    # owner's decision of 2 Dec 2026), which is shown whole with nothing on it. Every other photo fills the zone,
    # cropped on its subject
    person = a.get("kind") == "person"
    # a person reaches the window only when no plate could stay clear of the head (a close portrait): the photo is then
    # shown whole, so the window's edge cuts no forehead and no chin
    whole = gate.LETTERING.search(a.get("file", "") or "") or a.get("untouched") or person
    height = min(room, round(full / aspect)) if whole and aspect > full / room else room
    # a whole photo taller than the zone keeps its shape too: a narrower window at the left margin
    width = round(room * aspect) if (a.get("untouched") or person) and aspect < full / room else full
    html = window(a["photo"], MX, line - height, width, height, a.get("kind", ""), a.get("file", ""), story.get("person", ""))
    who = (story.get("person") or "").strip()
    if person and who and full - width >= 300:
        # beside a narrow portrait its name stands on the line in the headline's face, a step under the headline's
        # smallest size: at the headline's own size it read as a second headline (the third panel, 2 Dec 2026)
        col = full - width - 40
        px = min(NAME_PX, int(col / (0.5 * max(len(w) for w in who.split()))))
        html += (f'<div class="serif c-chips" data-text style="position:absolute;left:{MX + width + 40}px;bottom:{H - line + 10}px;width:{col}px;'
                 f'font-size:{px}px;font-weight:600;line-height:1.04;letter-spacing:{T.HEAD_TRACK}">{T.e(who)}</div>')
        name = ""
    return html, T.credit_line(story), name


def _beside(story, a, figure, line=LINE_Y):
    """A portrait with the story's figure or its logos beside it: the photo in a window of its own shape at the left,
    the figure standing on the line at the right (or the logos, one under the other). Under a figure set across the
    card a tight portrait had a third of the card's height left and lost its forehead and chin (Spain's turnout,
    29 Nov 2026). Returns the markup of the picture zone."""
    room = line - TOP
    pw = max(330, min(480, round(room * _aspect(a["photo"]))))
    x0 = MX + pw + 40
    col = W - MX - x0
    html = window(a["photo"], MX, TOP, pw, room, "person", a.get("file", ""), story.get("person", ""))
    if figure:
        px = min(250, int(col / (0.58 * max(len(figure), 1))))
        return html + (f'<div class="fig num c-chips" data-text data-art style="left:{x0}px;bottom:{H - line + 12}px;font-size:{px}px;'
                       f'line-height:.82">{T.e(figure)}</div>')
    imgs = _logo_imgs(T.card_logos(story, a), 46000, 110)
    scale = min(1.0, col / max(w for _, _, w in imgs))
    if scale < 1.0:
        imgs = _logo_imgs(T.card_logos(story, a), 46000, 110, scale)
    inner = "".join(f'<div style="margin-top:{26 if i else 0}px">{img}</div>' for i, (img, _, _) in enumerate(imgs))
    return html + f'<div class="logos c-chips" data-art style="left:{x0}px;bottom:{H - line + 28}px">{inner}</div>'


PLATE_STD = 386          # a plate's depth: three lines at 72 px over a two-line credit, to the pixel (the fit counts a column's
# content box, so at 382 the same lines were four pixels into the plate's bottom padding). No plate on a standard cover is
# shallower, so its top edge is one height on every tile of a grid (the third panel of 2 Dec 2026 counted four in twelve)
PLATE_TIGHT = 351        # the smaller plate over a close portrait, at its deepest: three lines at 60 px
PLATE_MAX = 470          # a headline that needs a fourth line makes the plate this deep at most: about a third of the card
STEPS = "96:2,84:2,72:3,64:3"    # the headline's sizes on a plate, each with the lines it may take: the first that fits is set.
# The last is the reserve of a headline a few letters too long for three lines at 72 px: one size down keeps the plate's depth,
# where a fourth line made it deeper and left four short lines in it (SpaceX, 28 Nov 2026)
TIGHT_STEPS = "84:2,72:2,60:3"   # the same on the smaller plate
CLOSE = 0.5              # a head half the card's height or more is a close portrait: it takes the smaller plate
FINDER_SLACK = 0.12      # the share of a head's height the face finder's chin has been off by (Warren Buffett's portrait,
# 2 Dec 2026: the plate's edge sat on his chin): a photo with room to move is placed that much higher
FULL_BLEED_SCALE = 1.6   # a photo enlarged more than this to fill the card shows its pixels: it keeps the window
LABEL_H = TAB_H          # a name's or a logo's label is the tab's own height: one label spec on a cover
CHIN_ROOM = 40           # px between a chin and the tab above the plate: at 12 the tab read as sitting on the jaw
MEASURE = W - 2 * MX - 84        # the headline's measure on a plate (42 px of padding a side) and on the paper cover beside it
LINE_PIC = H - MB - PLATE_STD    # the line of a paper cover with a photo: the height of the plate's top edge on the tiles beside it
NAME_PX = 60             # a name set beside a narrow portrait: a step under the headline's smallest size


def low_subject(uri):
    """True for a picture whose subject lies low (a skyline under a wide sky, a palace behind its lawn): its lower two
    fifths hold more than 1.6 times the detail of its upper two fifths, measured as the mean step between neighbouring
    pixels of a 36 x 45 grey decode of the 4:5 crop. On such a cover the lockup stands at the top, over the sky."""
    path = _path(uri)
    if not path:
        return False
    import subprocess
    w, h = 36, 45
    try:
        raw = subprocess.run(["ffmpeg", "-loglevel", "error", "-i", path, "-vf",
                              f"scale={w}:{h}:force_original_aspect_ratio=increase,crop={w}:{h},format=gray", "-frames:v", "1",
                              "-f", "rawvideo", "-"], capture_output=True, timeout=30).stdout
    except (OSError, subprocess.SubprocessError):
        return False
    if len(raw) != w * h:
        return False

    def detail(y0, y1):
        steps = [abs(raw[y * w + x] - raw[y * w + x + 1]) + abs(raw[y * w + x] - raw[(y + 1) * w + x])
                 for y in range(y0, y1) for x in range(w - 1)]
        return sum(steps) / max(len(steps), 1)
    return detail(27, 44) > 1.6 * max(detail(0, 18), 0.5)


def _head(uri):
    """(face, head height, drawn height, drawn width) of the person in a photo that fills the card, in card px: the
    finder's (centre x, centre y, width, as shares of the photo) and the head from its top to the chin as the gate
    measures it (gate.MEASURE). None without a readable photo or a face."""
    path = _path(uri)
    dims = focus.jpeg_size(path) if path else None
    face = focus.detect_face(path) if dims else None
    if not face:
        return None
    scale = max(W / dims[0], H / dims[1])
    return face, face[2] * dims[0] * scale * 1.3, dims[1] * scale, dims[0] * scale


def plate_room(story, a, title):
    """(least, most, steps, clear) of the plate a one-photo cover takes, or None when no plate stays clear of the head
    (the cover then keeps the photo in a window). least and most: the plate's depth in px (least 0: it hugs its
    lines); steps: the headline's sizes; clear: the height the lockup may begin at, which the photo is placed for.
      - every plate is PLATE_STD deep; a headline that needs a fourth line at its smallest size makes it deeper, as far
        as PLATE_MAX and the head allow (where they do not, the browser steps the type down instead);
      - a close portrait (CLOSE), and a head the standard plate cannot stay under, take the smaller plate when the
        headline fits three lines at 60 px;
      - a face the finder misses takes the standard plate: the gate measures skin under it on the rendered card."""
    from . import feedlayouts as FL
    lines = FL._wrap_lines(title, 64, MEASURE * 0.97, 0.47)      # at the smallest of its sizes
    want = min(PLATE_MAX, PLATE_STD + max(0, lines - 3) * 69)
    clear = H - MB - TAB_H - want
    head = _head(a.get("photo", "")) if a.get("kind") == "person" else None
    if not head:
        return PLATE_STD, PLATE_MAX, STEPS, clear

    def room(at):   # how deep a plate may be under the chin once the photo is placed for a lockup that begins at `at`
        return H - MB - TAB_H - CHIN_ROOM - _fill_pos(a["photo"], "person", story.get("person", ""), at)[3]
    if head[1] < CLOSE * H and room(clear) >= PLATE_STD:
        return PLATE_STD, int(min(PLATE_MAX, room(clear))), STEPS, clear
    clear = H - MB - TAB_H - PLATE_TIGHT
    if room(clear) >= PLATE_TIGHT and FL._wrap_lines(title, 60, MEASURE * 0.97, 0.47) <= 3:
        return 0, PLATE_TIGHT, TIGHT_STEPS, clear
    return None


def _fill_pos(uri, kind, person, clear):
    """(object-position, face or None, ok, chin) for a photo that fills a 4:5 card: a portrait's face is put a third of
    the way down, or as high as it must be for the chin to end above `clear` (where the lockup begins) with the finder's
    slack to spare. ok is False when the head cannot stay above it; chin is where the finder puts the chin, in card px
    (0 without a face). A face the finder misses is left to the gate, which measures skin under the plate on the
    rendered card."""
    head = _head(uri) if kind == "person" else None
    if not head:
        try:
            return T._pos(uri, W, H, {"person": person or "portrait"} if kind == "person" else {"scene": True}), None, True, 0
        except Exception:  # noqa: BLE001  an unreadable file: a portrait is held high, a scene at its centre
            return ("50% 22%" if kind == "person" else "50% 45%"), None, True, 0
    face, fh, hs, ws = head
    cx, cy, _ = face
    py, fy = 0.5, cy * hs + (H - hs) / 2
    if hs > H + 1:
        want = min(0.34 * H, clear - CHIN_ROOM - 12 - (0.5 + FINDER_SLACK) * fh)
        py = min(max((want - cy * hs) / (H - hs), 0.0), 1.0)
        fy = cy * hs + (H - hs) * py
    px = min(max((W / 2 - cx * ws) / (W - ws), 0.0), 1.0) if ws > W + 1 else 0.5
    chin = fy + fh / 2
    return f"{px * 100:.1f}% {py * 100:.1f}%", face, chin + CHIN_ROOM <= clear, chin


def framing(story, layout):
    """How the cover in this layout shows its picture: "plate" (the photo fills the card and the words sit on a plate:
    the photo carries the post, as in the owner's grid and the reference publishers; three judges set it against the
    window on 2 Dec 2026 and it won with each) or "window" (the photo in a window on paper with nothing on it). The
    window is kept for a photo that may not be covered or cropped (a photo of a sign, a source that forbids edits), for
    a head the plate cannot stay under, and for a photo too small to fill the card. `_frame` on the story forces one
    (the desk's retry after a gate failure)."""
    from . import gate
    a = T.assets(story)
    if story.get("_frame") in ("plate", "window"):
        return story["_frame"]
    if layout in ("split", "place"):
        return "plate"
    if not a.get("photo") or a.get("untouched") or gate.LETTERING.search(a.get("file", "") or ""):
        return "window"
    dims = focus.jpeg_size(_path(a["photo"])) if _path(a["photo"]) else None
    if dims and max(W / dims[0], H / dims[1]) > FULL_BLEED_SCALE:
        return "window"
    return "plate" if plate_room(story, a, T.cover_title(story)) else "window"


def _filled(uri, left, width, kind, file_="", person="", clear=H):
    """A photo that fills the card from top to bottom between `left` and `left + width`."""
    from . import gate
    pos, face = _fill_pos(uri, kind, person, clear)[:2] if width >= W - 1 else (None, None)
    if pos is None:   # a half: cropped on its subject like a window
        try:
            pos = T._pos(uri, width, H, {"person": person or "portrait"} if kind == "person" else {"scene": True})
        except Exception:  # noqa: BLE001
            pos = "50% 25%" if kind == "person" else "50% 45%"
        face = focus.detect_face(_path(uri)) if kind == "person" and _path(uri) else None
    attrs = (f'data-photo data-bleed data-kind="{T.e(kind)}"'
             + (f' data-face="{face[0]:.3f},{face[1]:.3f},{face[2]:.3f}"' if face else "")
             + (" data-lettering" if gate.LETTERING.search(file_ or "") else ""))
    return (f'<div class="fill" style="left:{left}px;top:0;width:{width}px;height:{H}px">'
            f'<img {attrs} src="{uri}" style="object-position:{pos}"></div>')


def _plate_logo(story, a):
    """The one logo a plate cover may carry, as markup, or "": the logo of the story's subject, and only when the picture
    is its own: a person of the story, or premises whose file name carries the company's name. Two logos over one
    building said the building was both companies' (Tencent's towers under Tencent and Alibaba, 2 Dec 2026); a photo
    of the company's sign needs none."""
    from . import entities, gate
    file_ = a.get("file", "") or ""
    if gate.LETTERING.search(file_):
        return ""
    pairs = [p for p in T.card_logos(story, a) if logo_ok(p[0])][:1]
    if not pairs:
        return ""
    uri, name = pairs[0]
    if a.get("kind") != "person" and not (name and entities.phrase_in(name, file_)):
        return ""
    # a logo that is the name in dark letters says nothing the headline has not said: over a tower with the firm's sign,
    # under a headline that opens with its name, it was the name a third time (Morgan Stanley, the third panel of
    # 2 Dec 2026). A logo with a colour of its own is the company's picture and stays
    if name and T.logo_look(uri) == "plain" and entities.phrase_in(name, T.cover_title(story)):
        return ""
    return _logo_imgs(pairs, 9000, LABEL_H - 22)[0][0]


def logo_ok(uri):
    """A logo a paper label or the paper field can carry: no pale box of its own round it, and not a pale mark (a white
    logo does not show on paper, and a logo is never recoloured)."""
    return T.logo_on_field(uri) and T.logo_look(uri) != "light"


def plate_cover(story, layout, a, title, dark):
    """The cover whose photo fills the card: in the lower third an ink plate with the headline in white Newsreader, the
    wordmark's tab on the plate's corner, the credit inside the plate under a hairline. Two parties fill a half each.
    A name the headline lacks and the subject's logo stand on labels of the tab's own height at the top left. A picture
    whose subject lies low takes the lockup at the top instead. A solemn story's photo is set in greyscale."""
    from . import feedlayouts as FL
    x = story.get("_extras") or {}
    single = layout not in ("split", "place")
    top = single and a.get("kind") not in ("person", "company") and low_subject(a.get("photo", ""))
    least, most, steps, clear = (plate_room(story, a, title) if single else None) or (PLATE_STD, PLATE_MAX, STEPS, H)
    if top:
        clear = H
    label = lambda text, left: f'<div class="who c-chips" data-text style="left:{left}px;top:{MY}px">{T.e(text)}</div>'  # noqa: E731
    labels = ""
    if layout == "split" and len(x.get("pair") or []) == 2:
        (n1, s1), (n2, s2) = x["pair"]
        half = (W - GAP) // 2
        kind = "person" if FL.people_named(story) else "company"
        pics = (_filled(s1["uri"], 0, half, kind, s1.get("file", ""), n1) + _filled(s2["uri"], half + GAP, W - half - GAP, kind, s2.get("file", ""), n2))
        from . import entities
        missing = lambda n: not entities.phrase_in(n.split()[-1] if kind == "person" else n, title)  # noqa: E731
        labels = (label(n1, MX) if missing(n1) else "") + (label(n2, half + GAP + 24) if missing(n2) else "")   # only a name the headline lacks
        credit = FL.compact_credit([(n1, s1), (n2, s2)])
    elif layout == "place" and x.get("portrait") and x.get("scene"):
        who = (FL.people_named(story) or [(story.get("person") or "", "")])[0][0]
        half = (W - GAP) // 2
        pics = (_filled(x["portrait"]["uri"], 0, half, "person", x["portrait"].get("file", ""), who)
                + _filled(x["scene"]["uri"], half + GAP, W - half - GAP, "place", x["scene"].get("file", "")))
        from . import entities
        labels = "" if not who or entities.phrase_in(who.split()[-1], title) else label(who, MX)
        credit = FL.compact_credit([(who, x["portrait"]), ("Place", x["scene"])])
    else:
        pics = _filled(a["photo"], 0, W, a.get("kind", ""), a.get("file", ""), story.get("person", ""), clear)
        credit = T.credit_line(story)
        name = _named(story, title) if a.get("kind") == "person" else ""
        logo = "" if dark or top else _plate_logo(story, a)   # the top is the lockup's on a low-subject scene
        labels = (f'<div style="position:absolute;left:{MX}px;top:{MY}px;display:flex;gap:2px">'
                  + (f'<div class="who c-chips" data-text style="position:static">{T.e(name)}</div>' if name else "")
                  + (f'<div class="who c-chips" data-art style="position:static">{logo}</div>' if logo else "") + '</div>') if name or logo else ""
    cr = f'<div class="cr c-foot" data-credit>{T.e(credit)}</div>' if credit else ""
    where = f"top:{MY}px" if top else f"bottom:{MB}px"
    # the plate keeps its depth while the headline steps down through its sizes (feedlayouts.FIT); only a headline that
    # fits none of them lets it grow, as far as data-grow. A headline of two lines stands at the plate's foot, on the
    # credit's hairline, with the spare room above it: under it the room read as an empty band (the fourth look, 2 Dec 2026)
    depth = f"min-height:{least}px;max-height:{least}px" if least else f"max-height:{most}px"
    grow = f' data-grow="{most}"' if least and most > least else ""
    first, last = steps.split(",")[0].split(":")[0], steps.split(",")[-1].split(":")[0]
    lock = (f'<div class="lk" data-lockup style="left:{MX}px;{where};width:{W - 2 * MX}px">'
            f'<div class="c-meta" data-text style="display:flex"><span class="tab">{T.e(T.BRAND["name"])}</span>{T._breaking(story)}</div>'
            f'<div class="pl fix" data-plate data-col style="{depth}"{grow}><div class="plbg c-grad"></div><div style="flex:1"></div>'
            f'<h1 class="c-head" data-text data-fill data-even data-steps="{steps}" data-max="{last}" data-lines="5" style="font-size:{first}px">{T.t(glue(title))}</h1>'
            f'{cr}</div></div>')
    return page(pics + labels + lock, H, INK, cls=" sol" if dark else "")


def cover(story, layout="photo", height=H, motion=False):
    """The feed cover in the named layout (feedlayouts.NAMES), or with motion its overlay for a video."""
    from . import feedlayouts as FL
    a = T.assets(story)
    title = T.cover_title(story)
    dark = solemn(story)
    pictured = visual(story, layout) == "photo"
    if motion or height > H:
        credit = T.credit_line(story) if a.get("photo") else ""
        name = _named(story, title) if a.get("kind") == "person" and a.get("photo") else ""
        tall = height > H
        left, bottom, width = (120, T.REEL_SAFE_BOTTOM, 760) if tall else (MX, MB, W - 2 * MX)
        # a 9:16 frame is seen smaller: the tab is 64 px and the credit 26 px there (reelcard.CREDIT_PX)
        return page(lockup(title, credit, name, dark, left, bottom, width, T._breaking(story)), height, INK, motion, " tall" if tall else "")
    if pictured and framing(story, layout) == "plate":
        return plate_cover(story, layout, a, title, dark)
    fig = FL._figure(story) if not dark and (layout == "number" or not pictured) else ""
    head_html, head_h = crown(story, a, fig, pictured) if not dark else ("", 0)
    # with a photo the line runs where the plate's top edge is on the covers beside it, and the headline takes the
    # plate's sizes on the plate's measure: in a grid the paper cover is one of the series (the third panel, 2 Dec 2026)
    line = LINE_PIC if pictured else LINE_Y
    top = TOP + (head_h + 30 if head_h else 0)
    # a wide photo shown whole (a flyer, a press-room picture that may not be cropped) is less deep than its zone: it
    # hangs under the tab, the line runs under it and the headline fills the room below as large as it goes. Standing on
    # the plates' line it left a fifth of the card empty above it (Taipei's mayoral flyer, 28 Nov 2026)
    low = pictured and layout not in ("split", "place") and _whole_height(a, line - top)
    if low:
        line = top + low
    mark = (f'<div class="c-meta" data-text style="position:absolute;left:{MX}px;top:{MY}px;display:flex"><span class="tab">{T.e(T.BRAND["name"])}</span>'
            f'{T._breaking(story)}</div>')
    credit, name, pics = "", "", ""
    from . import cutout
    if (pictured and head_h and layout in ("photo", "number") and a.get("kind") == "person" and a.get("photo")
            and _aspect(a["photo"]) < 1.1 and not cutout.available()):
        # a portrait and a figure or logos: side by side (a cut-out, where a tool makes one, stands under them instead)
        pics, credit, name, head_html = _beside(story, a, fig, line), T.credit_line(story), _named(story, title), ""
    elif pictured:
        pics, credit, name = _pictures(story, a, layout, top, bool(head_h), line)
    if name:   # a person the headline does not name: their name beside the tab, where the reader looks first
        mark = mark.replace("</div>", f'<span data-text style="align-self:center;margin-left:18px;font:700 26px/1 {SANS};letter-spacing:-0.005em">{T.e(name)}</span></div>', 1)
    cr = f'<div class="cr c-foot" data-credit>{T.e(credit)}</div>' if credit else ""
    rule = f'<div class="rule" data-bleed style="top:{line}px"></div>'
    below = f'left:{MX}px;right:{MX}px;top:{line + LINE_W + 26}px;bottom:{MB}px'
    if pictured:
        px, lines = headline_max(title)
        fit = (f'data-max="{px}" data-lines="{lines}" style="font-size:{px}px"' if low else
               f'data-even data-steps="{STEPS}" data-max="{STEPS.split(",")[-1].split(":")[0]}" data-lines="5" style="font-size:96px;max-width:{MEASURE}px"')
        body = (mark + head_html + pics + rule + f'<div class="col" data-col style="{below}">'
                f'<h1 class="c-head" data-text data-fill {fit}>{T.t(glue(title))}</h1>'
                f'<div style="flex:1;min-height:14px"></div>{cr}</div>')
    else:
        # no picture of the story (never a social post): the headline takes the picture's zone, under the figure or the
        # logos when the story has them, and the dek hangs from the line; both grow until their zones are full
        dek = (story.get("dek") or "").strip()
        if _repeats(dek, title):   # a dek that only says the headline again is not set under it
            dek = ""
        top = TOP + (head_h + 34 if head_h else 8)
        n = len(title)
        big = 280 if n <= 12 else 220 if n <= 24 else 190 if n <= 40 else 150
        if dek:
            # the headline stands on the line (the spacer above it gives way as it grows, so the fit still sees an
            # overflow); the dek hangs from the line and grows the same way
            body = (mark + head_html + f'<div class="col" data-col style="left:{MX}px;right:{MX}px;top:{top}px;height:{LINE_Y - top - 22}px">'
                    f'<div style="flex:1;min-height:0"></div>'
                    f'<h1 class="c-head" data-text data-fill data-max="{big}" data-lines="6" style="font-size:{big}px">{T.t(glue(title))}</h1></div>'
                    + rule + f'<div class="col" data-col style="{below}"><div class="serif" data-text data-fill '
                    f'data-max="{150 if len(dek) <= 50 else 112 if len(dek) <= 90 else 84}" data-lines="6" '
                    f'style="font-size:60px;font-weight:500;line-height:1.2;letter-spacing:-0.008em">{T.t(dek)}</div></div>')
        else:
            body = (mark + head_html + f'<div class="col" data-col style="left:{MX}px;right:{MX}px;top:{top}px;bottom:{MB}px">'
                    f'<h1 class="c-head" data-text data-fill data-max="{max(big, 190)}" data-lines="8" style="font-size:{big}px">{T.t(glue(title))}</h1></div>')
    return page(body, height, FIELD, cls=" sol" if dark else "")


def visual(story, layout):
    """What the cover in this layout shows beyond type: "photo", "figure" (a figure or logos on the field, no picture) or
    "" (nothing). Only a photo makes a cover a social post."""
    from . import feedlayouts as FL
    a = T.assets(story)
    x = story.get("_extras") or {}
    if layout == "split" and len(x.get("pair") or []) == 2 or layout == "place" and x.get("portrait") and x.get("scene"):
        return "photo"
    if a.get("photo") and layout in ("photo", "number", "type") and FL.photo_fit(story) == "high":
        return "photo"
    return "figure" if FL._figure(story) or T.card_logos(story, a) else ""
