"""Post design v3 (owner, 2 Dec 2026): the feed covers and the video overlay, from the tokens in templates.py.

The system is black, white and greys. Colour comes from the photos, the footage and the company logos ("the colours of
the visuals you use and of the company logos are enough"); green and red only mark a market move, beside an arrow.

Two kinds of cover, one voice:
  - picture (`plate_cover`, name kept; render version 5, 7 Dec 2026): the photo fills the card in its own colours; a soft
    black fade rises from the bottom and carries the headline in white Libre Franklin 800 under a small grey label, the
    wordmark top left, the credit at the foot. No plate, no tab, no accent colour. The photo is placed so the head ends above
    the label (`fade_room`), and a company's logo stands beside its person (`_scene_logo`). The v3 plate (386 px of solid ink,
    Newsreader) was replaced by the owner's direction after the 7 Dec samples;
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
import urllib.parse
from pathlib import Path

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
.fd{{justify-content:flex-start}}.fdtop{{font:500 26px/1.15 {SANS};letter-spacing:.12em;text-transform:uppercase;color:#d2d2d2;margin-bottom:20px}}
.fd .fdh{{font-family:{SANS};font-weight:800;line-height:1.04;letter-spacing:-0.025em;color:{PAPER};text-wrap:balance}}
.fdrow{{display:flex;justify-content:space-between;align-items:flex-end;gap:36px;margin-top:24px}}
.fdrow .cr.fdcr{{flex:1;color:#a8a8a8;font:500 22px/1.32 {SANS}}}.fdsite{{flex:none;color:#d6d6d6;font:500 22px/1.32 {SANS};white-space:nowrap}}
.fdmark{{position:absolute;color:{PAPER};font:800 52px/1 {SANS};letter-spacing:-0.03em;text-shadow:0 2px 14px rgba(0,0,0,.45)}}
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
STEPS = "96:2,84:2,72:3,64:3"    # the headline's sizes on a plate, each with the lines it may take: the first that fits is set.
# The last is the reserve of a headline a few letters too long for three lines at 72 px: one size down keeps the plate's depth,
# where a fourth line made it deeper and left four short lines in it (SpaceX, 28 Nov 2026)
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


def _sane_face(face, dims):
    """The finder's face, or None when it is a miss. A skin blob far to one side or low in the frame is not a head (a helmeted
    player's arm and jersey: "face" at 85 percent across and 55 percent down put the helmet's top out of the card, 7 Dec 2026), and
    nor is one a third of a wide photo's width (several people merged into one blob)."""
    if not face or not 0.2 <= face[0] <= 0.8 or face[1] > 0.5:
        return None
    if dims[0] > 1.2 * dims[1] and face[2] > 0.3:
        return None
    return face


def _gate_face(path, dims):
    """The face a cover hands the gate (data-face): the finder's own when it is sane, and in a portrait photo whatever it found
    (as the gate always had it; a helmeted player's blob keeps the skin test off his forearm); none in a wide photo, where the gate
    measures the skin under the text instead."""
    raw = focus.detect_face(path)
    if _sane_face(raw, dims) or (raw and dims[1] >= dims[0]):
        return raw
    return None


def _head(uri):
    """(face, head height, drawn height, drawn width) of the person in a photo that fills the card, in card px: the
    finder's (centre x, centre y, width, as shares of the photo) and the head from its top to the chin as the gate
    measures it (gate.MEASURE). None without a readable photo or a face."""
    path = _path(uri)
    dims = focus.jpeg_size(path) if path else None
    face = _sane_face(focus.detect_face(path), dims) if dims else None
    if not face:
        return None
    scale = max(W / dims[0], H / dims[1])
    return face, face[2] * dims[0] * scale * 1.3, dims[1] * scale, dims[0] * scale


TEXT_BOXES = ((MX, 900, 330, 950), (MX, 950, W - MX, 1190), (MX, 1215, W - MX, 1290))   # the label, the headline and the credit row


def _held_high(uri, pos):
    """The crop of a person's photo the finder found no usable head in: held at 22 percent down or higher (a helmet's top, a forehead
    stay in the card) and, in a photo wider than the card, slid sideways, to the first position that leaves no skin-toned part of the
    photo under the label, the headline or the credit row, which the gate would refuse (a player's forearm under "boardread.news",
    the orange wood of a table in a Situation Room photo). The finder's own side comes first."""
    from . import gate
    path = _path(uri)
    dims = focus.jpeg_size(path) if path else None
    x_, y_ = (float(v) for v in pos.replace("%", "").split())
    if not dims:
        return f"{x_:.1f}% {min(y_, 22.0):.1f}%"
    scale = max(W / dims[0], H / dims[1])
    ws, hs = dims[0] * scale, dims[1] * scale
    xs = [x_] + ([100.0, 85.0, 70.0, 50.0, 30.0, 0.0] if ws > W + 1 else [])
    ys = [min(y_, 22.0), 12.0, 30.0, 6.0] if hs > H + 1 else [y_]
    best = None
    for y in ys:
        for x in xs:
            drawn = ((W - ws) * x / 100, (H - hs) * y / 100, ws, hs)
            worst = max(gate.skin_share(uri, drawn, box) for box in TEXT_BOXES)
            if worst <= gate.SKIN_UNDER_TEXT:
                return f"{x:.1f}% {y:.1f}%"
            if best is None or worst < best[0]:
                best = (worst, x, y)
    return f"{best[1]:.1f}% {best[2]:.1f}%"


def _fill_pos(uri, kind, person, clear):
    """(object-position, face or None, ok, chin) for a photo that fills a 4:5 card: a portrait's face is put a third of
    the way down, or as high as it must be for the chin to end above `clear` (where the lockup begins) with the finder's
    slack to spare. ok is False when the head cannot stay above it; chin is where the finder puts the chin, in card px
    (0 without a face). A face the finder misses is left to the gate, which measures skin under the plate on the
    rendered card."""
    head = _head(uri) if kind == "person" else None
    if not head:
        try:
            pos = T._pos(uri, W, H, {"person": person or "portrait"} if kind == "person" else {"scene": True})
            if kind == "person":   # no usable head: the crop is held high, the way the approved samples frame a portrait
                pos = _held_high(uri, pos)
            return pos, None, True, 0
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
    return "plate" if fade_room(story, a, T.cover_title(story))[1] else "window"


WORDMARK = (MX, MY, MX + 262, MY + 52)   # where "boardread." stands (52 px, weight 800)
HEADROOMS = (112, 150)                   # how far a photo is let down when its head would lie under the wordmark


def _wordmark_clear(uri, kind, pos, top):
    """True when the wordmark does not lie on the face or the skin of a person's photo drawn from `top` down in the card at `pos`:
    the gate's own test (face box when the finder has one, else the skin under the box)."""
    from . import gate
    path = _path(uri)
    dims = focus.jpeg_size(path) if path else None
    if kind != "person" or not dims:
        return True
    px_, py_ = (float(v) / 100 for v in pos.replace("%", "").split())
    hh = H - top
    scale = max(W / dims[0], hh / dims[1])
    ws, hs = dims[0] * scale, dims[1] * scale
    ox, oy = (W - ws) * px_, top + (hh - hs) * py_
    face = _gate_face(path, dims)
    if face:
        fx, fy, fw = face[0] * ws + ox, face[1] * hs + oy, face[2] * ws
        fh = fw * 1.3
        return not (fx - fw / 2 < WORDMARK[2] and WORDMARK[0] < fx + fw / 2 and fy - fh / 2 < WORDMARK[3] and WORDMARK[1] < fy + fh / 2)
    return gate.skin_share(uri, (ox, oy, ws, hs), WORDMARK) <= gate.SKIN_UNDER_TEXT


def _headroom(uri, kind, pos):
    """0, or how far the photo is let down so the wordmark stands clear of the head (a tight crop whose forehead reaches the top of
    the card: Schumer's "ad." lay on his hair). The photo fades in from the card's ink; nothing is drawn over the face."""
    if _wordmark_clear(uri, kind, pos, 0):
        return 0
    return next((t for t in HEADROOMS if _wordmark_clear(uri, kind, pos, t)), HEADROOMS[-1])


def _filled(uri, left, width, kind, file_="", person="", clear=H, top=0):
    """A photo that fills the card from `top` (0, or the headroom under the wordmark) to the bottom between `left` and `left + width`."""
    from . import gate
    pos, face = _fill_pos(uri, kind, person, clear)[:2] if width >= W - 1 else (None, None)
    if pos is None:   # a half: cropped on its subject like a window
        try:
            pos = T._pos(uri, width, H, {"person": person or "portrait"} if kind == "person" else {"scene": True})
        except Exception:  # noqa: BLE001
            pos = "50% 25%" if kind == "person" else "50% 45%"
        face = focus.detect_face(_path(uri)) if kind == "person" and _path(uri) else None
    dims_ = focus.jpeg_size(_path(uri)) if _path(uri) else None
    if kind == "person" and face is None and width >= W - 1 and dims_:
        face = _gate_face(_path(uri), dims_)   # placement no longer trusts a finder miss; the gate keeps what it always had
    attrs = (f'data-photo data-bleed data-kind="{T.e(kind)}"'
             + (f' data-face="{face[0]:.3f},{face[1]:.3f},{face[2]:.3f}"' if face else "")
             + (" data-lettering" if gate.LETTERING.search(file_ or "") else ""))
    top_css = f"{top}px" if top else "0"
    fade = (f";-webkit-mask-image:linear-gradient(to bottom,transparent 0,#000 {top * 0.9:.0f}px);mask-image:linear-gradient(to bottom,transparent 0,#000 {top * 0.9:.0f}px)"
            if top else "")
    return (f'<div class="fill" style="left:{left}px;top:{top_css};width:{width}px;height:{H - top}px{fade}">'
            f'<img {attrs} src="{uri}" style="object-position:{pos}"></div>')


def _subject_logo(story, a, title):
    """(uri, name) of the one logo a photo cover may carry, or None: the logo of the story's subject, and only when the
    picture is its own: a person of the story, or premises whose file name carries the company's name. Two logos over one
    building said the building was both companies' (Tencent's towers under Tencent and Alibaba, 2 Dec 2026); a photo of the
    company's sign needs none. A logo that brings its own pale box is left off; a pale or dark mark is kept, since the
    scene's variant of the mark (_scene_logo) makes it readable on the photo."""
    from . import entities, gate
    file_ = a.get("file", "") or ""
    if gate.LETTERING.search(file_):
        return None
    pairs = [p for p in T.card_logos(story, a) if T.logo_on_field(p[0])][:1]
    if not pairs:
        return None
    uri, name = pairs[0]
    if a.get("kind") != "person" and not (name and entities.phrase_in(name, file_)):
        return None
    # a logo that is the name in dark letters says nothing the headline has not said: over a tower with the firm's sign,
    # under a headline that opens with its name, it was the name a third time (Morgan Stanley, the third panel of
    # 2 Dec 2026). A logo with a colour of its own is the company's picture and stays
    if name and T.logo_look(uri) == "plain" and entities.phrase_in(name, T.cover_title(story)):
        return None
    return uri, name


def _logo_credit(a, name, edited=False):
    """The logo's credit, always: "Logo: TikTok, public domain", "Logo: Nvidia, Apache 2.0", "Logo: Acme, press kit"; "Edited" after
    it ("edited" after a comma, never a capital mid-line) when the mark was recoloured for its wall."""
    from . import entities
    metas = {m.get("name"): m for m in a.get("logo_meta") or [] if isinstance(m, dict)}
    m = metas.get(name) or {}
    lic = (m.get("licence") or "").strip()
    if not lic:
        return ""
    if entities.PD_LICENCE.match(lic):
        lic = "public domain"
    elif lic == "press kit":
        lic = "press kit"
    else:
        lic = re.sub(r"(?i)^Apache(?:[- ]License)?[- ]2\.0$", "Apache 2.0", lic)
    return f"Logo: {name}, {lic}" + (", edited" if edited else "")


def logo_ok(uri):
    """A logo the paper field can carry: no pale box of its own round it, and not a pale mark (a white logo does not show
    on paper, and a logo is never recoloured)."""
    return T.logo_on_field(uri) and T.logo_look(uri) != "light"


def _luma_under(path, box, scale, py, px, dims, top=0):
    """Mean luminance 0..1 of the photo under a card-px box (x1, y1, x2, y2); 0.5 when it cannot be read. `top`: the photo is let
    down that far (the headroom under the wordmark) and fills the card below it."""
    import subprocess
    hs, ws = dims[1] * scale, dims[0] * scale
    ox, oy = (W - ws) * px, top + (H - top - hs) * py
    x1, y1 = max(0, int((box[0] - ox) / scale)), max(0, int((box[1] - oy) / scale))
    w, h = max(1, int((box[2] - box[0]) / scale)), max(1, int((box[3] - box[1]) / scale))
    try:
        raw = subprocess.run(["ffmpeg", "-loglevel", "error", "-i", path, "-vf", f"crop={w}:{h}:{x1}:{y1},scale=1:1:flags=area,format=gray",
                              "-frames:v", "1", "-f", "rawvideo", "-"], capture_output=True, timeout=30, check=True).stdout
        return raw[0] / 255 if raw else 0.5
    except (OSError, subprocess.SubprocessError, IndexError):
        return 0.5


HAIR_ALPHA, HAIR_GAP = 6, 28   # a stray hair is a few percent of a 192 px cell: any alpha above this counts; the logo stands this far from it
LOGO_W_MAX, LOGO_H_MAX, LOGO_W_MIN = 330, 150, 220   # a scene logo: as large as the room beside the head allows (the approved samples: 285 and 330 px)
STAGE_SCALE, STAGE_SHIFT_Y = 0.82, 40   # a subject too wide for any room beside it stands this much smaller on a dark field
# the stage's dark ground is an image (an svg in a data uri), so the gate counts it as running to the card's edge like a photo
_STAGE_SVG = ("<svg xmlns='http://www.w3.org/2000/svg' width='1080' height='1350'><defs><radialGradient id='g' cx='55%' cy='30%' r='75%'>"
              "<stop offset='0' stop-color='#2a2420'/><stop offset='1' stop-color='#0a0908'/></radialGradient></defs>"
              "<rect width='1080' height='1350' fill='url(#g)'/></svg>")
STAGE_FIELD = "url(data:image/svg+xml;utf8," + urllib.parse.quote(_STAGE_SVG, safe="") + ")"


def _edges_dark(a, pos, top=0):
    """True when the photo's left, right and top edges are near black: a studio portrait on a dark ground, whose subject may
    stand smaller on a field of the same dark without a seam."""
    path = _path(a["photo"])
    dims = focus.jpeg_size(path)
    if not dims:
        return False
    px_, py_ = (float(v) / 100 for v in pos.replace("%", "").split())
    scale = max(W / dims[0], (H - top) / dims[1])
    return all(_luma_under(path, box, scale, py_, px_, dims, top) < 0.2 for box in ((0, top, 60, H), (W - 60, top, W, H), (0, top, W, top + 60)))


def _scene_logo(story, a, title, pos, cutting, xf=None, top=0):
    """The logo as part of the scene: (markup under the subject, markup of the subject's cut-out or "", credit text, markup of
    the stage's field or ""). The room is read from the photo, never fixed: with a cut-out the subject's own silhouette across
    the rows of the head, else the face finder's head box. The logo, 220 to 330 px wide, goes on the side with more room,
    level with the upper head and never over the face; with a cut-out it stands right against the silhouette, under it in
    the layers, so it reads as part of the picture. xf = (scale, x, y) stages the cut-out smaller on a dark field to make
    that room (a studio portrait that fills the card). No room of 220 px: no logo, and the post goes on."""
    none = ("", "", "", "")
    pair = _subject_logo(story, a, title)
    if not pair:
        return none
    uri, name = pair
    person = a.get("kind") == "person"
    px_, py_ = (float(v) / 100 for v in pos.replace("%", "").split())
    path = _path(a["photo"])
    dims = focus.jpeg_size(path)
    if not dims and person:   # a head cannot be placed in a photo that cannot be read
        return none
    hh = H - top   # the photo fills the card from `top` (the headroom under the wordmark) down
    scale = max(W / dims[0], hh / dims[1]) if dims else 1.0
    hs, ws = (dims[1] * scale, dims[0] * scale) if dims else (hh, W)
    ox, oy = (W - ws) * px_, top + (hh - hs) * py_
    k, tx, ty = xf or (1.0, 0.0, 0.0)
    to_x = lambda share: tx + k * (share * ws + ox)   # noqa: E731  a share of the photo's width -> card x
    to_y = lambda share: ty + k * (share * hs + oy)   # noqa: E731
    src_row = lambda y: ((y - ty) / k - oy) / hs       # noqa: E731  card y -> a share of the photo's height
    cut_html, base = "", ""
    aspect = max(T._aspect(uri) if uri.endswith(".svg") else T._raster_aspect(uri), 0.2)
    if person:
        tucked, box = False, None
        if cutting is not None:
            from . import cutout
            box = cutout.head_box(cutting)
        if box:   # the silhouette's own head: its top, the shoulders' row and its extent
            top_s, shoulder_s, l_s, r_s = box
            head_top, head_bot, head_l, head_r = to_y(top_s), to_y(shoulder_s), to_x(l_s), to_x(r_s)
            tucked = True
            # on the stage the cut-out's own frame edge would stand as a hard vertical seam through the shoulder: it fades out into the field
            side_fade = "to right" if tx > 0 else "to left"
            move = (f";transform-origin:0 0;transform:translate({tx:.0f}px,{ty:.0f}px) scale({k})"
                    f";-webkit-mask-image:linear-gradient({side_fade},transparent 0,#000 170px);mask-image:linear-gradient({side_fade},transparent 0,#000 170px)") if xf else ""
            fade = (f";-webkit-mask-image:linear-gradient(to bottom,transparent 0,#000 {top * 0.9:.0f}px);mask-image:linear-gradient(to bottom,transparent 0,#000 {top * 0.9:.0f}px)"
                    if top and not xf else "")
            cut_html = (f'<div class="fill" style="left:0;top:{top}px;width:{W}px;height:{hh}px;background:none{fade}{move}"><img data-cutout data-kind="person" '
                        f'src="{cutting.as_uri()}" style="object-position:{pos}"></div>')
            if xf:
                base = f'<div style="position:absolute;inset:0;background:{STAGE_FIELD} 0 0/100% 100%"></div>'
        elif xf:
            return none
        else:     # no cut-out: the face finder's head box, when it found one
            head = _head(a.get("photo", ""))
            if not head:
                return none
            face, fh, _, _ = head
            fx, fy, fw = face[0] * ws + ox, face[1] * hs + oy, face[2] * ws
            if abs(fx - W / 2) > 0.2 * W:   # the cover centres a found face; one that stays far off centre is a finder miss (a tan wall)
                return none
            # the finder's box is skin only: hair and ears stand outside it, so the logo keeps clear of a box grown by a third of the
            # face on each side and over the top (the fallback must not touch hair: 24 px clear or no logo)
            head_top, head_bot = fy - fh / 2 - 0.35 * fh, fy + fh / 2
            head_l, head_r = fx - fw / 2 - 0.33 * fw, fx + fw / 2 + 0.33 * fw
        cy = head_top + 0.17 * H * k + LOGO_H_MAX * 0.2   # at the upper head and eyes, as in the approved samples (a logo 290 to 300 px down)
        gap = HAIR_GAP if tucked else 24               # clear of the silhouette, hairs included (the cut-out's faint alpha counts)
        edge = MX if xf else MX * 0.4                  # on the stage the logo is no photo's ink: it keeps the gate's 72 px margin

        def room(y1, y2):
            """(left free, right free) over the card rows y1..y2: the silhouette's own edge there, else the head's box."""
            l_edge, r_edge = head_l, head_r
            if tucked:
                from . import cutout
                ext = cutout.row_extent(cutting, max(0.0, src_row(y1)), min(1.0, src_row(y2)), thresh=HAIR_ALPHA)
                if ext:
                    l_edge, r_edge = to_x(ext[0]), to_x(ext[1])
            return (l_edge - gap - edge, W - edge - (r_edge + gap)), l_edge, r_edge

        h = LOGO_H_MAX
        for _ in range(4):   # the logo's height sets its rows, its rows set the room, the room sets its size
            y1 = max(MY + 100, min(cy - h / 2, H * 0.55 - h))
            (rl, rr), l_edge, r_edge = room(y1 - 12, y1 + h + 12)
            side = "right" if rr >= rl else "left"
            w = min(LOGO_W_MAX, max(rl, rr), LOGO_H_MAX * aspect)
            h = w / aspect
        y1 = max(MY + 100, min(cy - h / 2, H * 0.55 - h))
        (rl, rr), l_edge, r_edge = room(y1 - 12, y1 + h + 12)   # the final rows decide the final edge
        room_side = rr if side == "right" else rl
        if w < LOGO_W_MIN or h < 36 or room_side < w:
            return none
        free = room_side - w
        x1 = r_edge + gap + min(36, free / 2) if side == "right" else l_edge - gap - w - min(36, free / 2)
    else:     # premises or a place: the logo stands top right under the slide counter's zone, where the photo has room
        w = min(300, 110 * aspect)
        h = w / aspect
        x1, y1 = W - MX - w, 150
    box = (x1, y1, x1 + w, y1 + h)
    lum = _luma_under(path, (box[0] - 30, box[1] - 30, box[2] + 30, box[3] + 30), scale, py_, px_, dims, top) if dims and not xf else (0.05 if xf else 0.5)
    tone = _logo_tone(uri)
    # a dark mark on a light wall (Nvidia on grey) needs nothing; a dark mark on a dark wall is not readable: its dark parts go white (the
    # owner's samples of 7 Dec show the marks white, with the colours the mark names kept), and the credit says it was edited
    # No pools, boxes or shadows: the variant of the mark is chosen from the wall's brightness behind it (owner, 7 Dec 2026). On a
    # dark wall the dark parts of the mark go white (the colours it names stay); on a light wall a pale mark goes dark; a mark that
    # already contrasts with its wall is left as it is. A mark that cannot be made to contrast at this spot is not shown.
    shown, css, edited = uri, "", False
    if lum < 0.4 and tone < 0.6:
        shown = _white_variant(uri)
        css, edited = ("" if shown != uri else ";filter:brightness(0) invert(1)"), True
    elif lum > 0.45 and tone > 0.6:
        shown = _dark_variant(uri)
        css, edited = ("" if shown != uri else ";filter:brightness(0)"), True
    img = (f'<img data-logo src="{shown}" style="position:absolute;left:{x1:.0f}px;top:{y1:.0f}px;width:{w:.0f}px;height:{h:.0f}px{css}">')
    return img, cut_html, _logo_credit(a, name, edited), base


def _white_variant(uri):
    """The uri of the logo with the fill of its svg root set to white, so every part that names no colour of its own turns
    white and the ones that do (TikTok's cyan and red, Nvidia's green) stay; the file is cached beside the logo. The uri
    itself for a raster or an svg that cannot be read (the caller then whitens it with a filter)."""
    import hashlib
    path = _path(uri)
    if not path.lower().endswith(".svg"):
        return uri
    try:
        text = open(path, encoding="utf-8", errors="replace").read()
        root = re.search(r"<svg\b[^>]*>", text)
        if not root:
            return uri
        tag = re.sub(r"\sfill=(?:\"[^\"]*\"|'[^']*')", "", root.group(0))
        tag = tag.replace("<svg", '<svg fill="#ffffff"', 1)
        # parts that name black themselves (Nvidia's lettering is style="fill:black") go white too; the colours stay
        black = r"(?:black|#000(?:000)?|rgb\(\s*0\s*,\s*0\s*,\s*0\s*\))(?![0-9a-fA-F])"
        text = re.sub(rf"(fill\s*:\s*){black}", r"\1#ffffff", text)
        text = re.sub(rf"(fill\s*=\s*[\"']){black}", r"\1#ffffff", text)
        root = re.search(r"<svg\b[^>]*>", text)
        out = Path(path).with_name(f"{Path(path).stem}-white-{hashlib.sha1(text.encode()).hexdigest()[:8]}.svg")
        if not out.exists():
            out.write_text(text.replace(root.group(0), tag, 1), encoding="utf-8")
        return out.as_uri()
    except OSError:
        return uri


def _dark_variant(uri):
    """The mirror of _white_variant for a pale mark on a light wall: the svg root's fill goes black and the parts that name
    white go black, the colours stay. The uri itself for a raster or an unreadable svg (the caller then darkens it with a filter)."""
    import hashlib
    path = _path(uri)
    if not path.lower().endswith(".svg"):
        return uri
    try:
        text = open(path, encoding="utf-8", errors="replace").read()
        root = re.search(r"<svg\b[^>]*>", text)
        if not root:
            return uri
        white = r"(?:white|#fff(?:fff)?|rgb\(\s*255\s*,\s*255\s*,\s*255\s*\))(?![0-9a-fA-F])"
        body = re.sub(rf"(fill\s*:\s*){white}", r"\1#000000", text, flags=re.I)
        body = re.sub(rf"(fill\s*=\s*[\"']){white}", r"\1#000000", body, flags=re.I)
        root = re.search(r"<svg\b[^>]*>", body)
        tag = re.sub(r"\sfill=(?:\"[^\"]*\"|'[^']*')", "", root.group(0)).replace("<svg", '<svg fill="#000000"', 1)
        out = Path(path).with_name(f"{Path(path).stem}-dark-{hashlib.sha1(text.encode()).hexdigest()[:8]}.svg")
        if not out.exists():
            out.write_text(body.replace(root.group(0), tag, 1), encoding="utf-8")
        return out.as_uri()
    except OSError:
        return uri


def _logo_tone(uri):
    """Mean luminance 0..1 of a logo's own colours: a vector logo by the colours it names (none named: black), a raster
    by a 24 x 24 sample of its opaque pixels. 0.5 when unreadable."""
    import subprocess
    path = _path(uri)
    if not path:
        return 0.5
    lum = lambda c: (0.299 * c[0] + 0.587 * c[1] + 0.114 * c[2]) / 255  # noqa: E731
    if path.lower().endswith(".svg"):
        try:
            text = open(path, encoding="utf-8", errors="replace").read()
        except OSError:
            return 0.5
        cols = [tuple(int(("".join(c * 2 for c in h) if len(h) == 3 else h)[i:i + 2], 16) for i in (0, 2, 4))
                for h in re.findall(r"#([0-9a-fA-F]{6}|[0-9a-fA-F]{3})\b", text)]
        cols += [(255, 255, 255)] * len(re.findall(r"(?:fill|stop-color)\s*[:=]\s*[\"']?white", text))
        cols += [(0, 0, 0)] * len(re.findall(r"(?:fill|stop-color)\s*[:=]\s*[\"']?black", text))
        return sum(map(lum, cols)) / len(cols) if cols else 0.0
    try:
        raw = subprocess.run(["ffmpeg", "-loglevel", "error", "-i", path, "-vf", "scale=24:24:flags=neighbor,format=rgba",
                              "-frames:v", "1", "-f", "rawvideo", "-"], capture_output=True, timeout=30).stdout
    except (OSError, subprocess.SubprocessError):
        return 0.5
    cols = [tuple(raw[i:i + 3]) for i in range(0, len(raw) - 3, 4) if raw[i + 3] > 128] if len(raw) == 24 * 24 * 4 else []
    return sum(map(lum, cols)) / len(cols) if cols else 0.5


FADE_STEPS = "88:2,80:3,72:3,64:4,56:4"   # the headline's sizes over the fade (Libre Franklin 800), each with the lines it may take
FADE_BOX = 430           # the text block's depth: topic label, up to four lines at 64 px, credit row
FADE_MEASURE = W - 2 * MX
FADE_CREDIT = 82         # the credit row (two lines at 22 px) and its gap above it


def fade_room(story, a, title):
    """The photo cover's room: (clear, ok). clear is where the topic label above the headline begins (card px), which the
    photo is placed for; ok is False when the head cannot stay above it. The headline's lines are counted at the size the
    fit will pick (the first of FADE_STEPS whose lines it can take)."""
    from . import feedlayouts as FL
    size, lines = 56, 4
    for step in FADE_STEPS.split(","):
        sz, n = (int(v) for v in step.split(":"))
        if FL._wrap_lines(title, sz, FADE_MEASURE * 0.97, 0.56) <= n:
            size, lines = sz, FL._wrap_lines(title, sz, FADE_MEASURE * 0.97, 0.56)
            break
    clear = H - MB - FADE_CREDIT - lines * size * 1.04 - 52
    if a.get("kind") != "person":
        return clear, True
    return clear, _fill_pos(a.get("photo", ""), "person", story.get("person", ""), clear)[2]


def _E_is_crop(file_):
    from . import entities
    return entities.is_crop(file_)


def _former_office():
    from . import entities
    return entities.FORMER_OFFICE


def plate_cover(story, layout, a, title, dark, motion=False):
    """The cover whose photo fills the card (the owner's direction of 7 Dec 2026, from the Barron's grid and the first posts
    of 30 Nov to 1 Dec): the photo full bleed in its own colours, a soft black fade rising from the bottom that carries the
    headline in white Libre Franklin 800, a small grey label (the topic, and the person's name when the headline lacks it)
    above it, "boardread." top left, the credit small at the foot with the domain beside it. No accent colour, no plate, no
    box. When the subject is a person of a company, its logo stands beside them as part of the scene (_scene_logo): between
    the photo and a cut-out of the person where a cut-out exists. Two parties fill a half each. A picture whose subject lies
    low takes the text at the top instead. A solemn story's photo is set in greyscale."""
    from . import entities
    from . import feedlayouts as FL
    x = story.get("_extras") or {}
    single = layout not in ("split", "place")
    top = (single and a.get("kind") not in ("person", "company") and not story.get("_text_low") and not motion
           and low_subject(a.get("photo", "")))
    clear = fade_room(story, a, title)[0] if single and not top else H
    who = ""
    lowered, base = 0, ""
    scene, cut, logo_credit = "", "", ""
    if layout == "split" and len(x.get("pair") or []) == 2:
        (n1, s1), (n2, s2) = x["pair"]
        half = (W - GAP) // 2
        kind = "person" if FL.people_named(story) else "company"
        pics = (_filled(s1["uri"], 0, half, kind, s1.get("file", ""), n1) + _filled(s2["uri"], half + GAP, W - half - GAP, kind, s2.get("file", ""), n2))
        missing = lambda n: not entities.phrase_in(n.split()[-1] if kind == "person" else n, title)  # noqa: E731
        who = " and ".join(n for n in (n1, n2) if missing(n))   # only a name the headline lacks
        credit = FL.compact_credit([(n1, s1), (n2, s2)])
    elif layout == "place" and x.get("portrait") and x.get("scene"):
        person = (FL.people_named(story) or [(story.get("person") or "", "")])[0][0]
        half = (W - GAP) // 2
        pics = (_filled(x["portrait"]["uri"], 0, half, "person", x["portrait"].get("file", ""), person)
                + _filled(x["scene"]["uri"], half + GAP, W - half - GAP, "place", x["scene"].get("file", "")))
        who = "" if not person or entities.phrase_in(person.split()[-1], title) else person
        credit = FL.compact_credit([(person, x["portrait"]), ("Place", x["scene"])])
    else:
        head_pos = _fill_pos(a["photo"], a.get("kind", ""), story.get("person", ""), clear)[0]
        lowered = 0 if (top or motion) else _headroom(a["photo"], a.get("kind", ""), head_pos)   # a video's photo fills the frame: no let-down
        pics = _filled(a["photo"], 0, W, a.get("kind", ""), a.get("file", ""), story.get("person", ""), clear, lowered)
        from . import entities as _E
        if a.get("file") in _E.FORMER_OFFICE and a.get("kind") == "person" and not motion:
            # a portrait of an earlier office stands alone on a dark field: its seal and flag are cut away with the background
            from . import cutout as _C
            iso = _C.make(_path(a["photo"]), stage=True)
            if iso is not None and not _C.touches_edge(iso):
                pics = (f'<div style="position:absolute;inset:0;background:{STAGE_FIELD} 0 0/100% 100%"></div>'
                        f'<div class="fill" style="left:0;top:0;width:{W}px;height:{H}px;background:none"><img data-cutout data-kind="person" '
                        f'src="{iso.as_uri()}" style="object-position:{head_pos}"></div>')
                lowered = 0
        credit = T.credit_line(story)
        who = _named(story, title) if a.get("kind") == "person" else ""
        if not dark and not top:
            person = a.get("kind") == "person"
            pos = _fill_pos(a["photo"], a.get("kind", ""), story.get("person", ""), clear)[0]
            cutting = None
            if person:
                from . import cutout
                cutting = cutout.make(_path(a["photo"])) if _subject_logo(story, a, title) else None
                if cutting is not None and cutout.touches_edge(cutting):
                    cutting = None   # cropped through the head: no staging on a dark field, the plain full-bleed photo instead
            stages = [None]
            if cutting is not None and not motion and _edges_dark(a, pos, lowered) and not _E_is_crop(a.get("file", "")):   # no room beside a head that fills the card: stand it smaller on its dark ground
                stages += [(STAGE_SCALE, W * (1 - STAGE_SCALE) + 60, STAGE_SHIFT_Y), (STAGE_SCALE, -60.0, STAGE_SHIFT_Y)]
            on_stage = cutout.make(_path(a["photo"]), stage=True) if cutting is not None and len(stages) > 1 else None
            if on_stage is None:
                stages = stages[:1]   # no stage matte (none made yet where this runs): the subject is not set on a dark field
            for xf in stages:
                # over its own photo the matte is Vision's soft edge; on the dark field it is the eroded, decontaminated one
                scene, cut, logo_credit, base = _scene_logo(story, a, title, pos, on_stage if xf else cutting, xf, lowered)
                if scene:
                    break
            if scene and base:
                pics = base
    # a photo set on a dark field with its subject cut out, scaled, or let down under the wordmark is edited: the credit says so, once
    credit = re.sub(r"\.\s*Edited\b", ", edited", credit)   # one form everywhere on a cover: ", edited" after the licence
    changed = bool(lowered) or bool(cut and base) or (bool(single and a.get("file") in _former_office() and "data-cutout" in pics))
    if changed and credit and not re.search(r"\bedited\b", credit, re.I):
        credit = credit.rstrip(".") + ", edited"
    if logo_credit:
        credit = f"{credit} · {logo_credit}"
    # "Breaking" (a story at the desk's bar) leads the grey label, in the same type: the second tab beside the wordmark is gone
    # a weekly format names itself in the label ("Ranking", "Quote"): cover_label, set by formats/fullbleed.py
    label = " · ".join(t for t in ("Breaking" if T.breaking(story) and not dark else "",
                                   story.get("cover_label") or (story.get("topic") if story.get("topic") in T.TOPICS else T.LABEL.get(story.get("category"), "News")), who) if t)
    cr = f'<div class="cr c-foot fdcr" data-credit>{T.e(credit)}</div>' if credit else ""
    steps = FADE_STEPS
    last = steps.split(",")[-1].split(":")[0]
    first = steps.split(",")[0].split(":")[0]
    where = f"top:{MY + 84}px" if top else f"bottom:{MB}px"
    edge = f"top:0;height:{FADE_BOX + MY + 300}px;background:linear-gradient(to bottom,#000 0%,#000 28%,rgba(0,0,0,.82) 50%,rgba(0,0,0,.4) 74%,rgba(0,0,0,0) 100%)" if top else \
        f"bottom:0;height:{FADE_BOX + MB + 330}px;background:linear-gradient(to top,#000 0%,#000 30%,rgba(0,0,0,.82) 52%,rgba(0,0,0,.4) 74%,rgba(0,0,0,0) 100%)"
    block = (f'<div class="col fd c-head-wrap" data-lockup data-col style="left:{MX}px;right:{MX}px;{where};height:{FADE_BOX}px">'
             + ('' if top else '<div style="flex:1;min-height:0"></div>')
             + f'<div class="fdtop c-meta" data-text>{T.e(label)}</div>'
             f'<h1 class="c-head fdh" data-text data-fill data-even data-steps="{steps}" data-max="{last}" data-lines="5" style="font-size:{first}px">{T.t(glue(title))}</h1>'
             + ('<div style="flex:1;min-height:0"></div>' if top else '')
             + f'<div class="fdrow">{cr}<span class="fdsite c-foot" data-text>{T.e(T.domain())}</span></div></div>')
    mark = f'<div class="fdmark c-meta" data-text style="left:{MX}px;top:{MY}px">{T.e(T.BRAND["name"])}</div>'
    washes = (f'<div class="c-grad" style="position:absolute;left:0;right:0;{edge}"></div>'
              f'<div class="c-grad" style="position:absolute;left:0;right:0;top:0;height:280px;background:linear-gradient(to bottom,rgba(0,0,0,.68),rgba(0,0,0,.34) 40%,rgba(0,0,0,0))"></div>')
    if motion:   # a video's overlay: the picture is the video, the logo stands in the scene (no cut-out over it), nothing else of the photo
        return page(f'<div class="c-chips">{scene}</div>' + washes + mark + block, H, INK, motion=True)
    return page(pics + scene + cut + washes + mark + block, H, INK, cls=" sol" if dark else "")


def cover(story, layout="photo", height=H, motion=False):
    """The feed cover in the named layout (feedlayouts.NAMES), or with motion its overlay for a video."""
    from . import feedlayouts as FL
    a = T.assets(story)
    title = T.cover_title(story)
    dark = solemn(story)
    pictured = visual(story, layout) == "photo"
    if height > H:   # the 9:16 frame of a Reel: the full-bleed overlay of reelcard (the safe band x 120-880, y 250-1500)
        from . import reelcard as RC
        return RC.overlay(story)
    if motion and not a.get("photo") and story.get("_footage") and not solemn(story):
        return footage_overlay(story, title)   # a clip is the picture: the same fade, no photo under it
    if motion:
        if solemn(story) or not a.get("photo") or framing(story, layout) != "plate":   # no plate to lay over a moving photo
            credit = T.credit_line(story) if a.get("photo") else ""
            name = _named(story, title) if a.get("kind") == "person" and a.get("photo") else ""
            return page(lockup(title, credit, name, dark, MX, MB, W - 2 * MX, T._breaking(story)), height, INK, motion, "")
        return plate_cover(story, layout, a, title, dark, motion=True)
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
            and _aspect(a["photo"]) < 1.1 and not cutout.available(_path(a["photo"]))):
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


def video_origin(story, layout="photo"):
    """(x, y) shares of the free room the photo is cropped at in the card's frame (the object-position the still cover uses),
    so a video card's camera starts on the same framing as the still: the head above the words. None without a photo."""
    a = T.assets(story)
    if not a.get("photo"):
        return None
    title = T.cover_title(story)
    clear = fade_room(story, a, title)[0]
    pos = _fill_pos(a["photo"], a.get("kind", ""), story.get("person", ""), clear)[0]
    try:
        x, y = (float(v) / 100 for v in pos.replace("%", "").split())
    except ValueError:
        return None
    return x, y


def footage_overlay(story, title):
    """The overlay of a video card whose picture is a licensed clip and whose story has no photo: the covers' fade rising from the
    bottom, the headline in white Libre Franklin 800 on it under the topic label, "boardread." top left, the clip's credit at
    the foot with the domain beside it. The same markup classes as plate_cover(motion=True), so cardvideo hides the parts by class."""
    steps, last, first = FADE_STEPS, FADE_STEPS.split(",")[-1].split(":")[0], FADE_STEPS.split(",")[0].split(":")[0]
    credit = re.sub(r"\.\s*Edited\b", ", edited", T.credit_line(story))
    label = " \u00b7 ".join(t for t in ("Breaking" if T.breaking(story) else "",
                                       story.get("topic") if story.get("topic") in T.TOPICS else T.LABEL.get(story.get("category"), "News")) if t)
    cr = f'<div class="cr c-foot fdcr" data-credit>{T.e(credit)}</div>' if credit else ""
    edge = f"bottom:0;height:{FADE_BOX + MB + 330}px;background:linear-gradient(to top,#000 0%,#000 30%,rgba(0,0,0,.82) 52%,rgba(0,0,0,.4) 74%,rgba(0,0,0,0) 100%)"
    washes = (f'<div class="c-grad" style="position:absolute;left:0;right:0;{edge}"></div>'
              f'<div class="c-grad" style="position:absolute;left:0;right:0;top:0;height:280px;background:linear-gradient(to bottom,rgba(0,0,0,.68),rgba(0,0,0,.34) 40%,rgba(0,0,0,0))"></div>')
    block = (f'<div class="col fd c-head-wrap" data-lockup data-col style="left:{MX}px;right:{MX}px;bottom:{MB}px;height:{FADE_BOX}px">'
             f'<div style="flex:1;min-height:0"></div><div class="fdtop c-meta" data-text>{T.e(label)}</div>'
             f'<h1 class="c-head fdh" data-text data-fill data-even data-steps="{steps}" data-max="{last}" data-lines="5" style="font-size:{first}px">{T.t(glue(title))}</h1>'
             f'<div class="fdrow">{cr}<span class="fdsite c-foot" data-text>{T.e(T.domain())}</span></div></div>')
    mark = f'<div class="fdmark c-meta" data-text style="left:{MX}px;top:{MY}px">{T.e(T.BRAND["name"])}</div>'
    return page(washes + mark + block, H, INK, motion=True)
