"""Post design v3 (owner, 2 Dec 2026): the feed covers and the video overlay, from the tokens in templates.py.

The system is black, white and greys. Colour comes from the photos, the footage and the company logos ("the colours of
the visuals you use and of the company logos are enough"); green and red only mark a market move, beside an arrow.

A cover is a flat grey field with one ink line across it. The picture stands on the line: a photo in a hard-edged
window, in its own colours, with the story's logos or its figure set large above it. The headline hangs from the line in
Newsreader. The wordmark sits on a black tab in the top-left corner and the photo credit in the bottom-left: both never
move. Type is never set on a photo, so it is never on a face or on lettering, and there is no gradient anywhere.

Over moving footage the headline sits on a solid plate with the same tab on its corner (`lockup`): the one place type and
picture share the frame, and a plate stays legible on any frame.

A cover without a picture is not a social post (owner: "no post without a visual"); `visual()` says what a story has.
Three independent judges compared three directions on 22 real stories before this one was built (the study, the rubric
and the verdicts are in the owner's previews folder, design-v3/).

Markup the other modules read: data-photo, data-kind, data-face, data-lettering, data-plate, data-credit, data-art and
data-bleed (gate.py); the classes c-grad (the plate's ground), c-meta (the tab), c-head (the headline), c-foot (the
credit) and c-chips (logos and figure), which cardvideo.py shows one at a time as the layers of a video.
"""
import re

from . import focus
from . import templates as T

INK, PAPER, FIELD, SOFT, HAIR = T.BLACK, T.WHITE, T.FIELD, T.GREY, T.LINE
GRAPHITE = "#1E1E1E"                    # the field of a solemn card
SERIF, SANS = T.SERIF, T.SANS
W, H, TALL = 1080, 1350, 1920
MX, MY = 72, 64                         # the feed card's margins (the profile grid crops about 34 px a side)
TAB_H = 52
LINE_Y, LINE_W = 840, 3                 # the line every picture stands on and every headline hangs from
TOP = MY + TAB_H + 28                   # where the picture zone begins, under the tab
GAP = 12                                # between two windows
ROW_GAP = 56                            # between two logos on one row

CSS = f"""
.card{{position:relative;overflow:hidden;font-family:{SANS};color:{INK}}}
.win{{position:absolute;overflow:hidden;background:{HAIR}}}.win img{{display:block;width:100%;height:100%;object-fit:cover}}
.rule{{position:absolute;left:0;width:100%;height:{LINE_W}px;background:{INK}}}
.col{{position:absolute;display:flex;flex-direction:column}}
.col h1,.pl h1{{margin:0;font-family:{SERIF};font-weight:600;line-height:1.07;letter-spacing:{T.HEAD_TRACK};text-wrap:balance}}
.cr{{font:500 22px/1.32 {SANS};color:{SOFT}}}.cr b{{font-weight:700;color:{INK}}}
.lab{{position:absolute;font:700 26px/1.15 {SANS};letter-spacing:-0.005em;white-space:nowrap}}
.fig{{position:absolute;left:{MX}px;font-family:{SERIF};font-weight:600;line-height:1;letter-spacing:-0.025em;white-space:nowrap}}
.logos{{position:absolute;left:{MX}px;display:flex;flex-direction:column;align-items:flex-start}}.logos img{{display:block}}
.sol{{color:{PAPER}}}.sol .rule{{background:{PAPER}}}.sol .cr{{color:{T.SOFT_ON_INK}}}.sol .cr b{{color:{PAPER}}}
.sol .tab{{background:{PAPER};color:{INK}}}.sol .win img,.sol img[data-cutout]{{filter:grayscale(1) contrast(1.05)}}
.lk{{position:absolute;display:flex;flex-direction:column;align-items:flex-start}}
.pl{{position:relative;width:100%;padding:34px 42px 30px;color:{INK}}}.plbg{{position:absolute;inset:0;background:{PAPER}}}
.pl h1{{position:relative}}.pl .cr{{position:relative;margin-top:22px;padding-top:16px;border-top:1px solid {HAIR}}}
.tall .tab{{height:64px;padding:0 26px;font-size:34px;line-height:64px}}.tall .cr{{font-size:26px}}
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


def soft(text):
    """The text with soft hyphens inside any word of more than 20 letters, in even parts of about eleven: a 37-letter
    compound would otherwise set the whole headline at the size that fits it on one line, and leave half the card empty."""
    def cut(m):
        w = m.group(0)
        n = max(2, round(len(w) / 11))
        step = -(-len(w) // n)
        return "\u00ad".join(w[i:i + step] for i in range(0, len(w), step))
    return re.sub(r"[^\W\d_]{21,}", cut, text or "")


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


def standing(cut, top, kind="person", centre=0.5):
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
    room = LINE_Y - top
    s = room / max((y2 - y1) * nat[1], 1)
    if (x2 - x1) * nat[0] * s > W - 2 * MX:   # a wide subject is held to the card's width
        s = (W - 2 * MX) / ((x2 - x1) * nat[0])
    w, h = nat[0] * s, nat[1] * s
    left = min(W - MX - x2 * w, max(MX - x1 * w, centre * W - (x1 + x2) / 2 * w))
    return (f'<img data-cutout data-kind="{T.e(kind)}" src="{cut.as_uri()}" style="position:absolute;left:{left:.1f}px;'
            f'top:{LINE_Y - y2 * h:.1f}px;width:{w:.1f}px;height:{h:.1f}px">')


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
    for uri, _name in [p for p in pairs if T.logo_on_field(p[0])][:2]:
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
    shown = a.get("file", "") if pictured and a.get("kind") == "company" else ""
    pairs = T.card_logos(story, a, shown)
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
    """A death or a grave story: the photo in greyscale on a graphite field, white type, nothing set large above it."""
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


def lockup(headline, credit="", name="", dark=False, left=MX, bottom=MY, width=W - 2 * MX, extra=""):
    """The video overlay: a black tab with the wordmark on the top-left corner of a white plate, the headline on the
    plate, the credit under a hairline. name: the person in the picture, when the headline does not name them."""
    px, lines = headline_max(headline)
    px = min(px, 96)
    who = f"<b>{T.e(name)}.</b> " if name else ""
    cr = f'<div class="cr c-foot" data-credit>{who}{T.e(credit)}</div>' if credit or name else ""
    return (f'<div class="lk" data-lockup style="left:{left}px;bottom:{bottom}px;width:{width}px">'
            f'<div class="c-meta" data-text style="display:flex"><span class="tab">{T.e(T.BRAND["name"])}</span>{extra}</div>'
            f'<div class="pl" data-plate data-col><div class="plbg c-grad"></div>'
            f'<h1 class="c-head" data-text data-fill data-max="{px}" data-lines="{lines}" style="font-size:{px}px">{T.t(soft(headline))}</h1>{cr}</div></div>')


def _pictures(story, a, layout, top, dark, crowned=False):
    """(html, credit, name) of the picture zone from `top` down to the line, for the layout's photos."""
    from . import feedlayouts as FL
    x = story.get("_extras") or {}
    room = LINE_Y - top
    full = W - 2 * MX
    if layout == "split" and len(x.get("pair") or []) == 2:
        (n1, s1), (n2, s2) = x["pair"]
        half = (full - GAP) // 2
        people = bool(FL.people_named(story))
        kind = "person" if people else "company"
        y = top + (44 if people else 0)
        html = (window(s1["uri"], MX, y, half, LINE_Y - y, kind, s1.get("file", ""), n1 if people else "")
                + window(s2["uri"], MX + half + GAP, y, half, LINE_Y - y, kind, s2.get("file", ""), n2 if people else ""))
        if people:  # each window says who it is
            html += (f'<div class="lab c-chips" data-text style="left:{MX}px;top:{top}px">{T.e(n1)}</div>'
                     f'<div class="lab c-chips" data-text style="left:{MX + half + GAP}px;top:{top}px">{T.e(n2)}</div>')
        return html, FL.compact_credit([(n1, s1), (n2, s2)]), ""
    if layout == "place" and x.get("portrait") and x.get("scene"):
        who = FL.people_named(story)[0][0]
        pw = 330
        html = (window(x["portrait"]["uri"], MX, top + 44, pw, LINE_Y - top - 44, "person", x["portrait"].get("file", ""), who)
                + window(x["scene"]["uri"], MX + pw + GAP, top, full - pw - GAP, room, "place", x["scene"].get("file", ""))
                + f'<div class="lab c-chips" data-text style="left:{MX}px;top:{top}px">{T.e(who)}</div>')
        return html, FL.compact_credit([(who, x["portrait"]), ("Place", x["scene"])]), ""
    name = _named(story, T.cover_title(story)) if a.get("kind") == "person" else ""
    if a.get("kind") == "person":
        # a named person stands on the line as a cut-out when a tool can make one here (cutout.py; off where the desk
        # publishes until one is approved), under the figure or the logos, so the three read as one picture
        from . import cutout
        cut = cutout.make(_path(a["photo"]))
        stand = standing(cut, TOP, centre=0.64 if crowned else 0.5) if cut else None
        if stand:
            return stand, T.credit_line(story), name
    aspect = _aspect(a["photo"])
    from . import gate
    # a photo of lettering is never cropped (its sign is not cut mid-word): its window takes the photo's own shape and
    # stands on the line; so does a photo whose source forbids edits (`untouched` on the record: a press-room picture,
    # owner's decision of 2 Dec 2026), which is shown whole with nothing on it. Every other photo fills the zone,
    # cropped on its subject
    whole = gate.LETTERING.search(a.get("file", "") or "") or a.get("untouched")
    height = min(room, round(full / aspect)) if whole and aspect > full / room else room
    # an untouched photo taller than the zone keeps its shape too: a narrower window at the left margin
    width = round(room * aspect) if a.get("untouched") and aspect < full / room else full
    html = window(a["photo"], MX, LINE_Y - height, width, height, a.get("kind", ""), a.get("file", ""), story.get("person", ""))
    return html, T.credit_line(story), name


def _beside(story, a, figure):
    """A portrait with the story's figure or its logos beside it: the photo in a window of its own shape at the left,
    the figure standing on the line at the right (or the logos, one under the other). Under a figure set across the
    card a tight portrait had a third of the card's height left and lost its forehead and chin (Spain's turnout,
    29 Nov 2026). Returns the markup of the picture zone."""
    room = LINE_Y - TOP
    pw = max(330, min(480, round(room * _aspect(a["photo"]))))
    x0 = MX + pw + 40
    col = W - MX - x0
    html = window(a["photo"], MX, TOP, pw, room, "person", a.get("file", ""), story.get("person", ""))
    if figure:
        px = min(250, int(col / (0.58 * max(len(figure), 1))))
        return html + (f'<div class="fig num c-chips" data-text data-art style="left:{x0}px;bottom:{H - LINE_Y + 12}px;font-size:{px}px;'
                       f'line-height:.82">{T.e(figure)}</div>')
    imgs = _logo_imgs(T.card_logos(story, a), 46000, 110)
    scale = min(1.0, col / max(w for _, _, w in imgs))
    if scale < 1.0:
        imgs = _logo_imgs(T.card_logos(story, a), 46000, 110, scale)
    inner = "".join(f'<div style="margin-top:{26 if i else 0}px">{img}</div>' for i, (img, _, _) in enumerate(imgs))
    return html + f'<div class="logos c-chips" data-art style="left:{x0}px;bottom:{H - LINE_Y + 28}px">{inner}</div>'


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
        left, bottom, width = (120, T.REEL_SAFE_BOTTOM, 760) if tall else (MX, MY, W - 2 * MX)
        # a 9:16 frame is seen smaller: the tab is 64 px and the credit 26 px there (reelcard.CREDIT_PX)
        return page(lockup(title, credit, name, dark, left, bottom, width, T._breaking(story)), height, INK, motion, " tall" if tall else "")
    fig = FL._figure(story) if not dark and (layout == "number" or not pictured) else ""
    head_html, head_h = crown(story, a, fig, pictured) if not dark else ("", 0)
    mark = (f'<div class="c-meta" data-text style="position:absolute;left:{MX}px;top:{MY}px;display:flex"><span class="tab">{T.e(T.BRAND["name"])}</span>'
            f'{T._breaking(story, dark)}</div>')
    credit, name, pics = "", "", ""
    from . import cutout
    if (pictured and head_h and layout in ("photo", "number") and a.get("kind") == "person" and a.get("photo")
            and _aspect(a["photo"]) < 1.1 and not cutout.available()):
        # a portrait and a figure or logos: side by side (a cut-out, where a tool makes one, stands under them instead)
        pics, credit, name, head_html = _beside(story, a, fig), T.credit_line(story), _named(story, title), ""
    elif pictured:
        pics, credit, name = _pictures(story, a, layout, TOP + (head_h + 30 if head_h else 0), dark, bool(head_h))
    who = f"<b>{T.e(name)}.</b> " if name else ""
    cr = f'<div class="cr c-foot" data-credit>{who}{T.e(credit)}</div>' if credit or name else ""
    rule = f'<div class="rule" data-bleed style="top:{LINE_Y}px"></div>'
    below = f'left:{MX}px;right:{MX}px;top:{LINE_Y + LINE_W + 26}px;bottom:{MY}px'
    if pictured:
        px, lines = headline_max(title)
        body = (mark + head_html + pics + rule + f'<div class="col" data-col style="{below}">'
                f'<h1 class="c-head" data-text data-fill data-max="{px}" data-lines="{lines}" style="font-size:{px}px">{T.t(soft(title))}</h1>'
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
                    f'<h1 class="c-head" data-text data-fill data-max="{big}" data-lines="6" style="font-size:{big}px">{T.t(soft(title))}</h1></div>'
                    + rule + f'<div class="col" data-col style="{below}"><div class="serif" data-text data-fill '
                    f'data-max="{150 if len(dek) <= 50 else 112 if len(dek) <= 90 else 84}" data-lines="6" '
                    f'style="font-size:60px;font-weight:500;line-height:1.2;letter-spacing:-0.008em">{T.t(dek)}</div></div>')
        else:
            body = (mark + head_html + f'<div class="col" data-col style="left:{MX}px;right:{MX}px;top:{top}px;bottom:{MY}px">'
                    f'<h1 class="c-head" data-text data-fill data-max="{max(big, 190)}" data-lines="8" style="font-size:{big}px">{T.t(soft(title))}</h1></div>')
    return page(body, height, GRAPHITE if dark else FIELD, cls=" sol" if dark else "")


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
