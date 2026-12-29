"""The feed covers and the video overlay, in the one look the owner approved on 7 Dec 2026 and ordered everywhere on 8 Dec.

The system is black, white and greys: the photo full bleed in its own colours, a soft black fade rising from the bottom, the
headline in white Libre Franklin 800 on it under a small grey label, "boardread." in plain type top left, boardread.news
bottom right, the credit small at the foot. No tab, no serif, no plate, no paper, no accent colour. Colour comes from the
photos, the footage and the company logos; green and red only mark a market move, beside an arrow.

Four ways to put one picture under that headline (`framing`, which `cover` follows):
  - "plate" (`plate_cover`; the name is kept): the photo fills the card. The photo is placed so the head ends above the label
    (`fade_room`), and a company's logo stands beside its person (`_scene_logo`);
  - "window" (`sharp_cover`): a photo too small to fill the card, or a head that no placement keeps above the words, is
    drawn sharp and smaller (never past MAX_UPSCALE times its own pixels) on black, its edges melting into the black, the same
    headline, label and marks under it;
  - "whole" (`sharp_cover`): a photo of lettering, or one whose source forbids edits, is shown whole on black, uncropped and
    with nothing laid over it, the words below it;
  - "" (`type_cover`): a story with no picture is set as type on black, its figure large when it has one. Not a social post
    (owner: "no post without a visual"); `visual()` says what a story has.
Before 8 Dec 2026 the last three were the paper cover of post design v3 (a grey field, a black tab with the wordmark, the
photo in a hard-edged window, the headline in Newsreader hanging from an ink line), and most of a day's covers took it.

Over moving footage the same words stand on the same fade (`overlay`).

Markup the other modules read: data-photo, data-kind, data-face, data-lettering, data-credit, data-art and data-bleed (gate.py);
data-fill, data-col, data-steps, data-grow and data-even (the headline fit, feedlayouts.FIT); the classes c-grad (the fade),
c-meta (the label and the wordmark), c-head (the headline), c-foot (the credit) and c-chips (logos and figure), which
cardvideo.py shows one at a time as the layers of a video.
"""
import functools
import re
import urllib.parse
from pathlib import Path

from . import focus
from . import templates as T

GROUND, TEXT, SOFT, HAIR = T.FIELD, T.TEXT, T.GREY, T.LINE
SANS = T.SANS
W, H, TALL = 1080, 1350, 1920
MX, MY = 72, 64                         # the feed card's side and top margins (the profile grid crops about 34 px a side)
MB = 72                                 # its bottom margin: nothing of ours within gate.EDGE of the bottom (the tag button)
GAP = 12                                # between the two halves of a split cover
MAX_UPSCALE = 1.15                      # a photo drawn on black is never enlarged past this: beyond it the card reads as soft

CSS = f"""
.card{{position:relative;overflow:hidden;font-family:{SANS};color:{TEXT}}}
.col{{position:absolute;display:flex;flex-direction:column}}
.cr{{font:500 22px/1.32 {SANS};color:{SOFT}}}
.fig{{position:absolute;left:{MX}px;font-family:{SANS};font-weight:800;line-height:.82;letter-spacing:-0.035em;white-space:nowrap}}
.logos{{position:absolute;left:{MX}px;display:flex;flex-direction:column;align-items:flex-start}}.logos img{{display:block}}
.fill{{position:absolute;overflow:hidden;background:{GROUND}}}.fill img{{display:block;width:100%;height:100%;object-fit:cover}}
.fd{{justify-content:flex-start}}.fdtop{{font:500 26px/1.15 {SANS};letter-spacing:.12em;text-transform:uppercase;color:#d2d2d2;margin-bottom:20px}}
.fd .fdh{{margin:0;font-family:{SANS};font-weight:800;line-height:1.04;letter-spacing:-0.025em;color:{TEXT};text-wrap:balance}}
h1[data-even]{{text-wrap:pretty}}
/* the foot row (credit and site) is not drawn: a cover is its photo, its headline and the wordmark (owner, 10 Dec 2026). The row keeps
   16 px, because the headline's descenders under its last line count as overflow when nothing follows it, and the fit then set it at 40 px */
.fdrow{{height:16px;flex:none;margin:0!important}}.fdrow>*{{display:none!important}}
.fdrow.fdkeep{{height:auto;margin-top:24px!important}}.fdrow.fdkeep>*{{display:block!important}}
.fdrow .cr.fdcr{{flex:1;color:#a8a8a8;font:500 22px/1.32 {SANS}}}.fdsite{{flex:none;color:#d6d6d6;font:500 22px/1.32 {SANS};white-space:nowrap}}
.fdmarked{{display:flex;justify-content:space-between;align-items:flex-end;gap:32px;margin-bottom:20px}}.fdmarked .fdtop{{margin:0}}
.fdmark{{position:absolute;color:{TEXT};font:800 52px/1 {SANS};letter-spacing:-0.03em;text-shadow:0 2px 14px rgba(0,0,0,.45)}}
"""


def page(body, height=H, ground=GROUND, motion=False, cls=""):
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
    text = re.sub(r"(?<=[A-Za-z])-(?=[A-Za-z])", "-\u2060", text or "")  # "pro-Netanyahu" never breaks after its hyphen
    text = re.sub(rf"\b({MONTH}) (?=\d)", "\\1\u00a0", text)
    return re.sub(r"(?<![\u00a0\w.,/-])(?!(?:19|20)\d\d\b)([$€£]?\d[\d.,]*%?) (?=[A-Za-z])", "\\1\u00a0", text)


def _path(uri):
    from urllib.parse import unquote, urlparse
    return unquote(urlparse(uri).path) if (uri or "").startswith("file:") else ""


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
        shown, css = logo_on_black(uri)
        out.append((f'<img data-logo src="{shown}" style="width:{round(h * aspect)}px;height:{round(h)}px{css}">', round(h), round(h * aspect)))
    return out


def solemn(story):
    """A death or a grave story: the same cover with nothing set large above it. (It was a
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
    # the photo may be of another person the story names (Zelenskyy's portrait on a story filed under Marco Rubio, 10 Dec 2026)
    file_ = (story.get("_assets") or {}).get("file") or ""
    if not story.get("_leader") and file_ and not entities.file_names(who, file_) and any(
            len(w) >= 5 and entities.file_names(w, file_) for w in re.findall(r"\b[A-Z][a-z]+\b", title)):
        return ""
    return who if story.get("_leader") or entities.phrase_in(last, text) else ""


def _repeats(dek, title):
    """True when the dek adds nothing to the headline: more than six in ten of its words are the headline's."""
    words = lambda x: set(re.findall(r"[a-z0-9]+", (x or "").lower()))  # noqa: E731
    d = words(dek)
    return bool(d) and len(d & words(title)) / len(d) > 0.6


FINDER_SLACK = 0.12      # the share of a head's height the face finder's chin has been off by (Warren Buffett's portrait,
# 2 Dec 2026: the plate's edge sat on his chin): a photo with room to move is placed that much higher
FULL_BLEED_SCALE = 1.6   # a photo enlarged more than this to fill the card shows its pixels: it is drawn smaller, sharp, on black
CHIN_ROOM = 40           # px between a chin and the label above the headline: at 12 the label read as sitting on the jaw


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
            if x == x_ and (best is None or worst < best[0]):   # sideways only when it clears the words; else it just cuts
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
    """How the cover in this layout shows its picture: "plate" (the photo fills the card and the words stand on a fade over
    it), "window" (a photo too small to fill the card, or a head the fade cannot stay under: drawn sharp and smaller on black,
    its edges melting into it), "whole" (a photo of lettering, or one whose source forbids edits: shown whole on black, nothing
    over it) or "" (no picture: type). Every one is in the same system; none is held back (the owner's order of 8 Dec 2026:
    a card is only drawn, never stopped for how). `_frame` on the story forces one (the desk's retry after a gate failure)."""
    from . import gate
    a = T.assets(story)
    if story.get("_frame") in ("plate", "window", "whole"):
        return story["_frame"] if a.get("photo") or layout in ("split", "place") else ""
    if layout in ("split", "place"):
        return "plate"
    if not a.get("photo"):
        return ""
    if a.get("untouched") or gate.LETTERING.search(a.get("file", "") or ""):
        return "whole"
    dims = focus.jpeg_size(_path(a["photo"])) if _path(a["photo"]) else None
    if dims and max(W / dims[0], H / dims[1]) > FULL_BLEED_SCALE:
        return "window"
    return "plate" if fade_room(story, a, T.cover_title(story))[1] else "window"


TOP_WASH = "top:0;height:240px;background:radial-gradient(ellipse 380px 150px at 180px 66px,rgba(0,0,0,.6),rgba(0,0,0,.35) 55%,rgba(0,0,0,0) 100%)"   # behind the wordmark only
# the deeper wash a bright sky or a white building takes under "boardread.": 4 of 6 photo cards that fell to pure type over
# 10-12 Dec 2026 failed only on the wordmark's contrast (the Supreme Court's pale sky, 2.4:1), and the photo was lost for it
TOP_WASH_DEEP = "top:0;height:300px;background:radial-gradient(ellipse 460px 200px at 180px 66px,rgba(0,0,0,.85),rgba(0,0,0,.6) 55%,rgba(0,0,0,0) 100%)"


def deepen_top(page):
    """The page with the deeper top wash, or None when it has no top wash to deepen."""
    return page.replace(TOP_WASH, TOP_WASH_DEEP) if TOP_WASH in page else None


def mark_only(problems):
    """True when every problem is the wordmark's contrast: the one the deeper top wash cures."""
    from . import templates as T
    return bool(problems) and all(p.startswith("low contrast") and p.endswith(repr(T.BRAND["name"])) for p in problems)


WORDMARK = (MX, MY, MX + 262, MY + 52)   # where "boardread." stands (52 px, weight 800)
EVEN_TOP = 9                             # how far any part of a top edge may differ from its median and still be one plain ground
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
    if _wordmark_clear(uri, kind, pos, 0) or not _even_top(_path(uri)):
        return 0  # no even edge to extend: the crop stays and the wordmark sits on the picture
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
    # the room made under the wordmark is the plain ground of the picture's own top edge; _headroom gives room only where that edge is even
    ground = _even_top(_path(uri)) if top else ""
    return ((f'<div style="position:absolute;left:{left}px;top:0;width:{width}px;height:{top + 2}px;background:{ground}"></div>' if ground else "")
            + f'<div class="fill" style="left:{left}px;top:{f"{top}px" if top else 0};width:{width}px;height:{H - top}px{";background:none" if top else ""}">'
            f'<img {attrs} src="{uri}" style="object-position:{pos}"></div>')


def _even_top(path):
    """The colour of the picture's top edge as #rrggbb when that edge is one even tone (a studio wall, a black backdrop), else ""."""
    import subprocess
    if not path:
        return ""
    r = subprocess.run(["ffmpeg", "-loglevel", "error", "-i", path, "-vf", "crop=iw:max(4\\,ih/25):0:0,scale=64:4:flags=area,format=rgb24",
                        "-frames:v", "1", "-f", "rawvideo", "-"], capture_output=True, timeout=60)
    px = [r.stdout[i:i + 3] for i in range(0, len(r.stdout), 3)]
    if len(px) != 256:
        return ""
    mid = [sorted(p[c] for p in px)[128] for c in range(3)]
    if max(abs(p[c] - mid[c]) for p in px for c in range(3)) > EVEN_TOP:
        return ""
    return "#{:02x}{:02x}{:02x}".format(*mid)


MARK_TAG = '<div class="fdmark c-meta" data-text style="'
LABEL_TAG = '<div class="fdtop c-meta" data-text>'


@functools.lru_cache(maxsize=32)
def inked(html_text, height):
    """The page with its wordmark in near-black or white, whichever reads on what lies under it: the page is drawn once without
    the mark and that corner measured. No shade is laid under it. A corner with lettering or strong contrast in it takes no
    wordmark: it goes to the right of the label line, on the shade the words already stand on."""
    import re, tempfile
    from . import newsshort as N, render
    if MARK_TAG not in html_text:
        return html_text
    with tempfile.TemporaryDirectory() as tmp:
        png = Path(tmp) / "ground.png"
        try:
            render.shoot(html_text.replace(MARK_TAG, MARK_TAG + "visibility:hidden;"), png, W, height)
            x0, y0, x1, y1 = WORDMARK
            at = re.search(re.escape(MARK_TAG) + r"left:(\d+)px;top:(\d+)px", html_text)   # the reel cover's sits lower than a card's
            if at:
                x0, y0, x1, y1 = int(at[1]), int(at[2]), int(at[1]) + x1 - x0, int(at[2]) + y1 - y0
            ink, calm = N.corner(png, (x0 / W, y0 / height, x1 / W, y1 / height))
        except Exception:  # noqa: BLE001  no browser or no picture: the mark stays white, and the gate still judges the card
            return html_text
    label = re.search(re.escape(LABEL_TAG) + r"[^<]*</div>", html_text)
    mark = re.search(re.escape(MARK_TAG) + r'[^<]*?">([^<]*)</div>', html_text)
    if not calm and label and mark:
        row = ('<div class="fdmarked">' + label.group(0)
               + f'<div class="fdmark c-meta" data-text style="position:static;flex:none">{mark.group(1)}</div></div>')
        return html_text.replace(mark.group(0), "").replace(label.group(0), row)
    return html_text.replace(MARK_TAG, MARK_TAG + f"color:{TEXT if ink == '#fff' else N.NEAR_BLACK};text-shadow:none;")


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
    if lum < 0.4:
        shown, css = logo_on_black(uri)
        edited = shown != uri or bool(css)
    elif lum > 0.45 and tone > 0.6:
        shown = _dark_variant(uri)
        css, edited = ("" if shown != uri else ";filter:brightness(0)"), True
    img = (f'<img data-logo src="{shown}" style="position:absolute;left:{x1:.0f}px;top:{y1:.0f}px;width:{w:.0f}px;height:{h:.0f}px{css}">')
    return img, cut_html, _logo_credit(a, name, edited), base


_FILL = re.compile(r"((?<![\\w-])fill\s*[:=]\s*[\"']?\s*)(#[0-9a-fA-F]{6}(?![0-9a-fA-F])|#[0-9a-fA-F]{3}(?![0-9a-fA-F])"
                   r"|rgb\(\s*\d+\s*,\s*\d+\s*,\s*\d+\s*\)|(?:black|navy|midnightblue|darkblue|white)\b)", re.I)
_NAMED = {"black": (0, 0, 0), "navy": (0, 0, 128), "midnightblue": (25, 25, 112), "darkblue": (0, 0, 139), "white": (255, 255, 255)}


def _rgb(colour):
    """The (r, g, b) of a colour as _FILL finds it."""
    c = colour.lower()
    if c in _NAMED:
        return _NAMED[c]
    if c.startswith("rgb"):
        return tuple(min(int(v), 255) for v in re.findall(r"\d+", c))
    h = c[1:]
    h = "".join(x * 2 for x in h) if len(h) == 3 else h
    return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))


def _contrast_on_black(rgb):
    """The WCAG contrast of a colour against black, 1 to 21."""
    lin = [v / 12.92 if v <= 0.04045 else ((v + 0.055) / 1.055) ** 2.4 for v in (c / 255 for c in rgb)]
    return (0.2126 * lin[0] + 0.7152 * lin[1] + 0.0722 * lin[2] + 0.05) / 0.05


def _light_fills(text):
    """An svg's text with the fills that cannot be read on black (under 3:1) set to white. Amazon's letters are #171d27, Meta's
    #192830, Samsung's #1428a0: only pure black was turned before, and "amazon" was an orange arrow on an empty field (11 Dec 2026).
    Two marks need care: in one of many colours (Altria's mosaic) a strong dark colour is a part of the picture and stays; white
    details cut into a dark shape (1Password's keyhole) go black with the turn, unless the white is the mark itself on a dark plate
    (CRH, the European Central Bank's yellow on blue), which reads on black as it is."""
    fills = [_rgb(m.group(2)) for m in _FILL.finditer(text)]
    many = len(set(fills)) > 4
    dark = lambda c: _contrast_on_black(c) < 3 and not (many and max(c) - min(c) > 90)  # noqa: E731
    darks, pale = sum(map(dark, fills)), sum(_contrast_on_black(c) > 13 for c in fills)   # white and bright yellow
    if not darks or pale >= darks:
        return text
    swap = "<mask" not in text

    def turn(m):
        c = _rgb(m.group(2))
        return m.group(1) + ("#ffffff" if dark(c) else "#000000" if swap and min(c) > 240 else m.group(2))
    return _FILL.sub(turn, text)


def _variant_path(path, name):
    """Where a logo's variant is kept: beside the logo in the cache, in the cache for a logo that is a post's own file."""
    from . import entities
    folder = Path(path).parent
    if folder.name == "media" or folder.parent.name == "media":
        folder = entities.CACHE
        folder.mkdir(parents=True, exist_ok=True)
    return folder / name


def _raster_shares(path):
    """(opaque, pale, dark) shares of a raster logo: opaque of its whole frame, pale and dark of its opaque pixels. None when unreadable."""
    import subprocess
    try:
        raw = subprocess.run(["ffmpeg", "-loglevel", "error", "-i", path, "-vf", "scale=48:48:flags=neighbor,format=rgba",
                              "-frames:v", "1", "-f", "rawvideo", "-"], capture_output=True, timeout=30).stdout
    except (OSError, subprocess.SubprocessError):
        return None
    cols = [tuple(raw[i:i + 3]) for i in range(0, len(raw) - 3, 4) if raw[i + 3] > 128] if len(raw) == 48 * 48 * 4 else []
    if not cols:
        return None
    return (len(cols) / (48 * 48), sum(_contrast_on_black(c) > 13 for c in cols) / len(cols),
            sum(_contrast_on_black(c) < 3 for c in cols) / len(cols))


def _white_raster(path):
    """A raster logo for a black ground, cached beside it: one that brings its own plate (nearly every pixel opaque: the Home Office's
    crown on blue) is kept as it is, in any other the pixels that cannot be read on black go white and white details in them go
    black. The flat white filter made a blank white square of the first kind. None when it cannot be read or written."""
    import hashlib
    import subprocess
    shares = _raster_shares(path)
    if not shares:
        return None
    src = Path(path)
    out = _variant_path(path, f"{src.stem}-white-{hashlib.sha1(src.read_bytes()).hexdigest()[:8]}.png")
    if out.exists():
        return out
    lum = "(0.2126*pow(r(X,Y)/255,2.2)+0.7152*pow(g(X,Y)/255,2.2)+0.0722*pow(b(X,Y)/255,2.2))"
    turn = lambda ch: f"if(lt({lum},0.1),255,if(gt({lum},0.8)*{int(shares[2] > shares[1])},0,{ch}(X,Y)))"  # noqa: E731
    vf = "format=rgba" + ("" if shares[0] >= 0.8 else f",geq=r='{turn('r')}':g='{turn('g')}':b='{turn('b')}':a='alpha(X,Y)'")
    tmp = out.with_suffix(".tmp.png")
    try:
        done = subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", path, "-vf", vf, "-frames:v", "1", str(tmp)],
                              capture_output=True, timeout=60).returncode == 0 and tmp.exists()
        if not done:
            return None
        tmp.replace(out)
        return out
    except (OSError, subprocess.SubprocessError):
        return None


def _white_variant(uri):
    """The uri of the logo for a black or dark ground: the fill of its svg root is white, so every part that names no colour of
    its own turns white, the named colours that cannot be read on black go white too (_light_fills) and the rest (TikTok's cyan
    and red, Nvidia's green) stay; the file is cached beside the logo. A raster is turned pixel by pixel (_white_raster). The uri
    itself for a file that cannot be read (the caller then whitens it with a filter)."""
    import hashlib
    path = _path(uri)
    if not path.lower().endswith(".svg"):
        out = _white_raster(path) if path else None
        return out.as_uri() if out else uri
    try:
        text = _light_fills(open(path, encoding="utf-8", errors="replace").read())
        root = re.search(r"<svg\b[^>]*>", text)
        if not root:
            return uri
        tag = re.sub(r"\sfill=(?:\"[^\"]*\"|'[^']*')", "", root.group(0))
        tag = tag.replace("<svg", '<svg fill="#ffffff"', 1)
        out = _variant_path(path, f"{Path(path).stem}-white-{hashlib.sha1(text.encode()).hexdigest()[:8]}.svg")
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


def _label(story, who="", dark=False):
    """The small grey line over a headline: "Breaking" first for a story at the desk's bar, then the topic (or the name a weekly
    format gives itself, cover_label), then the person's name when the headline lacks it."""
    return " · ".join(t for t in ("Breaking" if T.breaking(story) and not dark else "",
                                  story.get("cover_label") or (story.get("topic") if story.get("topic") in T.TOPICS else T.LABEL.get(story.get("category"), "News")), who) if t)


def _words(story, title, credit, who, dark, top=False, wash=True):
    """The wordmark, the text block and the washes of a cover: the grey label (the topic, "Breaking" first, the person's name
    when the headline lacks it), the white Franklin 800 headline the browser sizes to its room, the credit at the foot with
    the domain beside it. `top`: the words stand at the top of the card, on a fade falling from it, for a subject that lies
    low. `wash` False leaves the fade out (a photo shown whole on black has nothing to be read over)."""
    # "Breaking" (a story at the desk's bar) leads the grey label, in the same type: the second tab beside the wordmark is gone
    # a weekly format names itself in the label ("Ranking", "Quote"): cover_label, set by formats/fullbleed.py
    label = _label(story, who, dark)
    cr = f'<div class="cr c-foot fdcr" data-credit>{T.e(credit)}</div>' if credit else ""
    steps = FADE_STEPS
    last = steps.split(",")[-1].split(":")[0]
    first = steps.split(",")[0].split(":")[0]
    where = f"top:{MY + 84}px" if top else f"bottom:{MB}px"
    edge = f"top:0;height:{FADE_BOX + MY + 300}px;background:linear-gradient(to bottom,rgba(0,0,0,.92) 0%,rgba(0,0,0,.86) 32%,rgba(0,0,0,.74) 52%,rgba(0,0,0,.46) 76%,rgba(0,0,0,0) 100%)" if top else \
        f"bottom:0;height:{FADE_BOX + MB + 330}px;background:linear-gradient(to top,rgba(0,0,0,.92) 0%,rgba(0,0,0,.86) 34%,rgba(0,0,0,.74) 54%,rgba(0,0,0,.46) 76%,rgba(0,0,0,0) 100%)"
    block = (f'<div class="col fd c-head-wrap" data-lockup data-col style="left:{MX}px;right:{MX}px;{where};height:{FADE_BOX}px">'
             + ('' if top else '<div style="flex:1;min-height:0"></div>')
             + f'<div class="fdtop c-meta" data-text>{T.e(label)}</div>'
             f'<h1 class="c-head fdh" data-text data-fill data-even data-steps="{steps}" data-max="{last}" data-lines="5" style="font-size:{first}px">{T.t(glue(title))}</h1>'
             + ('<div style="flex:1;min-height:0"></div>' if top else '')
             + f'<div class="fdrow">{cr}<span class="fdsite c-foot" data-text>{T.e(T.domain())}</span></div></div>')
    mark = f'<div class="fdmark c-meta" data-text style="left:{MX}px;top:{MY}px">{T.e(T.BRAND["name"])}</div>'
    washes = (f'<div class="c-grad" style="position:absolute;left:0;right:0;{edge}"></div>'
              "")
    return mark, block, (washes if wash else "")


def plate_cover(story, layout, a, title, dark, motion=False):
    """The cover whose photo fills the card (the owner's direction of 7 Dec 2026, from the Barron's grid and the first posts
    of 30 Nov to 1 Dec): the photo full bleed in its own colours, a soft black fade rising from the bottom that carries the
    headline in white Libre Franklin 800, a small grey label (the topic, and the person's name when the headline lacks it)
    above it, "boardread." top left, the credit small at the foot with the domain beside it. No accent colour, no plate, no
    box. When the subject is a person of a company, its logo stands beside them as part of the scene (_scene_logo): between
    the photo and a cut-out of the person where a cut-out exists. Two parties fill a half each. A picture whose subject lies
    low takes the text at the top instead. A solemn story keeps the photo's own colours, as its video does."""
    from . import entities
    from . import feedlayouts as FL
    x = story.get("_extras") or {}
    single = layout not in ("split", "place")
    top = (single and a.get("kind") not in ("person", "company") and not story.get("_text_low") and not motion
           and low_subject(a.get("photo", "")))
    clear = fade_room(story, a, title)[0] if single and not top else H
    who = ""
    lowered, base, head_pos = 0, "", ""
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
        lowered = 0 if top else _headroom(a["photo"], a.get("kind", ""), head_pos)   # a video's photo is let down as far (let_down)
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
    mark, block, washes = _words(story, title, credit, who, dark, top)
    if motion:   # a video's overlay: the picture is the video, the logo stands in the scene (no cut-out over it), nothing else of the photo
        return page(f'<div class="c-chips">{scene}</div>' + washes + mark + block, H, GROUND, motion=True)
    return page(pics + scene + cut + washes + mark + block, H, GROUND, cls=" sol" if dark else "")


def logo_on_black(uri):
    """(uri, extra css) of a company logo shown on the black field or a dark wash: a mark of dark letters is drawn white (the svg's
    own fill where it can be set, else a filter), a pale or coloured mark as it is. The same rule the covers' logo beside a person
    follows (`_scene_logo`)."""
    if T.logo_look(uri) == "light":
        return uri, ""
    white = _white_variant(uri)
    if white != uri:   # whatever the mark's mean tone is: dark letters beside a pale symbol are still dark letters
        return white, ""
    return uri, "" if _logo_tone(uri) >= 0.6 else ";filter:brightness(0) invert(1)"


def flat_white(uri):
    """(uri, css filters) of a logo drawn all in white on a story. Only a mark that survives as a silhouette is flattened: one with white
    or bright details, many colours, a gradient or a plate of its own (HSBC, SAP, Altria, the Home Office) turned into a blank
    white shape, so it keeps its colours in the variant for black."""
    path = _path(uri)
    if path.lower().endswith(".svg"):
        try:
            text = open(path, encoding="utf-8", errors="replace").read()
        except OSError:
            text = ""
        fills = {_rgb(m.group(2)) for m in _FILL.finditer(text)}
        whole = len(fills) <= 4 and not any(_contrast_on_black(c) > 13 for c in fills) and not re.search(r"<(?:linearGradient|radialGradient|image)\b", text)
    else:
        shares = _raster_shares(path) if path else None
        whole = not shares or shares[0] < 0.8 and shares[1] < 0.03 and not 0.05 < shares[2] < 0.95
    if whole:
        return uri, "brightness(0) invert(1) "
    shown, css = logo_on_black(uri)
    return shown, css.replace(";filter:", "") + (" " if css else "")


def _dims(uri):
    path = _path(uri)
    return focus.jpeg_size(path) if path and Path(path).exists() else None


def _floating(uri, kind, left, top, width, feather_sides, feather_top, face=None, lettering=False):
    """The photo `width` px across, sharp (never past MAX_UPSCALE), its edges melting into the card's black: no enlargement of it
    fills the rest, only a near-black ground made of its own colours (10 percent brightness). The same drawing as a story's
    (storycover._floating), on the feed card."""
    masks = ["linear-gradient(to bottom,transparent 0,#000 220px,#000 calc(100% - 260px),transparent 100%)" if feather_top else
             "linear-gradient(to bottom,#000 0,#000 calc(100% - 260px),transparent 100%)"]
    if feather_sides:
        masks.append("linear-gradient(to right,transparent 0,#000 110px,#000 calc(100% - 110px),transparent 100%)")
    mask = f"-webkit-mask-image:{','.join(masks)};" + ("-webkit-mask-composite:source-in;" if len(masks) > 1 else "")
    ground = (f'<img data-ground src="{uri}" style="position:absolute;inset:-60px;width:calc(100% + 120px);height:calc(100% + 120px);'
              f'object-fit:cover;filter:blur(60px) brightness(.08)">')
    attrs = (f'data-photo data-bleed data-kind="{T.e(kind)}"' + (f' data-face="{face[0]:.3f},{face[1]:.3f},{face[2]:.3f}"' if face else "")
             + (" data-lettering" if lettering else ""))
    return ground + f'<img {attrs} src="{uri}" style="position:absolute;top:{top}px;left:{left}px;width:{width}px;height:auto;{mask}">'


def _whole(uri, kind, left, top, width, height, lettering=False):
    """The photo whole: every pixel of it inside its box, nothing laid over it, no fade, no crop."""
    return (f'<img data-photo data-bleed data-kind="{T.e(kind)}"' + (" data-lettering" if lettering else "")
            + f' src="{uri}" style="position:absolute;left:{left}px;top:{top}px;width:{width}px;height:{height}px">')


def sharp_cover(story, a, title, dark, mode):
    """A photo that the card cannot fill (too few pixels for the width, or a head no placement keeps above the words) or that may
    not be cropped or covered (a sign, a source that forbids edits), in the full-bleed system. "window": drawn sharp and smaller on
    black from the top edge, never past MAX_UPSCALE times its pixels, its sides and foot melting into the black, the words on
    the fade under it. "whole": shown whole on black between the wordmark and the words, uncropped, with no fade over it."""
    uri, kind = a["photo"], a.get("kind", "")
    dims = _dims(uri) or (W, H)
    dw, dh = dims
    from . import gate
    lettering = bool(gate.LETTERING.search(a.get("file", "") or ""))
    credit = T.credit_line(story, edited=mode != "whole")   # a photo shown whole is not edited, only set at its own size or smaller
    who = _named(story, title) if kind == "person" else ""
    clear = fade_room(story, a, title)[0]
    face = focus.detect_face(_path(uri)) if kind == "person" and _path(uri) else None
    if mode == "whole":
        top0 = MY + 84
        room_h = max(clear - 24 - top0, 200)
        k = min(MAX_UPSCALE, W / dw, room_h / dh)
        width, height = round(dw * k), round(dh * k)
        left, top = (W - width) // 2, top0 + max(0, (room_h - height) // 2)
        pics = _whole(uri, kind, left, top, width, height, lettering)
        changed = False
    else:
        width = min(W, round(dw * MAX_UPSCALE))
        top = 0
        pos_x = 0.5
        if not lettering and (kind != "person" or face):
            # a wide picture set at the card's width is a strip over a black field (a 1400 x 630 Knesset photo, 10 Dec 2026; a 3:2
            # portrait of Goolsbee, 11 Dec): it is drawn as tall as its pixels allow, down to the words, and its sides are cropped on
            # its subject, a person's on the face, so the face stands mid-card rather than at the edge
            tall = min(round(dw * MAX_UPSCALE), round((clear + 120) * dw / dh))
            if tall > width:
                width = tall
                if kind == "person":
                    pos_x = min(max((face[0] * width - W / 2) / max(width - W, 1), 0.0), 1.0)
                else:
                    pos_x = float(_fill_pos(uri, kind, "", clear)[0].split()[0].rstrip("%")) / 100
        if face:
            fx, fy, fw = face
            half = 0.65 * fw * width            # half the head's height, as the gate measures it
            chin = fy * width * dh / dw + half
            if chin + CHIN_ROOM > clear:        # the head would reach the label: the photo is drawn smaller, down to 55 percent of the card
                width = max(round(W * 0.55), round(width * (clear - CHIN_ROOM) / chin))
            hx = round((W - width) * pos_x) + fx * width
            hy = fy * width * dh / dw
            hw = fw * width
            under = hx - hw / 2 < MX + 262 and hx + hw / 2 > MX and hy - hw * 0.65 < MY + 52   # the wordmark lies on the face
            top = 112 if under else 0
        elif kind == "person":
            # no face box to measure (a half-length portrait the finder misses): the photo ends where the words begin, so
            # they never lie on the skin of hands or neck (JD Vance, arms crossed, under "boardread.", 28 December)
            width = max(round(W * 0.55), min(width, round(clear * dw / dh)))
        left = round((W - width) * pos_x)
        pics = _floating(uri, kind, left, top, width, width < W - 1, bool(top), face, lettering)
        changed = True
    if changed and credit and not re.search(r"\bedited\b", credit, re.I):
        credit = credit.rstrip(".") + ", edited"
    credit = re.sub(r"\.\s*Edited\b", ", edited", credit)
    mark, block, washes = _words(story, title, credit, who, dark, wash=mode != "whole")
    if mode == "whole":   # the picture is not dimmed: only the wordmark's own shadow lies on the black
        washes = ""
    return page(pics + washes + mark + block, H, GROUND, cls=" sol" if dark else "")


def _may_break(text):
    """A compound of 15 characters or more may break at its hyphen on the type card: "secretary-general" kept whole held the
    headline small and left half the black card empty (2026-12-23-2257-1)."""
    return re.sub(r"\S{15,}", lambda m: m.group().replace("\u2060", ""), text)


def type_cover(story, layout, a, title, dark):
    """A story with no picture: the headline in white Franklin 800 on black as large as the card takes it, the figure of the
    story set large above it when it has one (or the logos it may show, in white), the wordmark and the domain as on every
    cover. Never a social post on its own; it is the card of the site and the safe card of a gate failure."""
    from . import feedlayouts as FL
    fig = FL._figure(story) if not dark else ""
    top = MY + 104
    crown = ""
    if fig:
        n = max(len(fig), 1)
        px = min(300 if n <= 4 else 260 if n == 5 else 220 if n == 6 else 190, int((W - 2 * MX) / (0.66 * n)))
        crown = f'<div class="fig num c-chips" data-text data-art data-figure style="top:{top}px;font-size:{px}px">{T.e(fig)}</div>'
        top += round(px * 0.84) + 30
    else:
        pairs = [] if dark else T.card_logos(story, a)
        imgs = _logo_imgs(pairs, 46000, 110)
        if imgs:
            inner = "".join(f'<div style="margin-left:{56 if i else 0}px">{img}</div>' for i, (img, _, _) in enumerate(imgs))
            crown = f'<div class="logos c-chips" data-art style="top:{top}px;flex-direction:row;align-items:center">{inner}</div>'
            top += max(h for _, h, _ in imgs) + 40
    px, _ = headline_max(title)
    biggest = 360 if len(title) <= 10 else 300 if len(title) <= 14 else 260 if len(title) <= 24 else 220 if len(title) <= 40 else 200   # the fit takes the largest the column holds
    mark = f'<div class="fdmark c-meta" data-text style="left:{MX}px;top:{MY}px">{T.e(T.BRAND["name"])}</div>'
    block = (f'<div class="col fd" data-lockup data-col style="left:{MX}px;right:{MX}px;top:{top}px;bottom:{MB}px">'
             f'<div class="fdtop c-meta" data-text>{T.e(_label(story, "", dark))}</div>'
             f'<h1 class="c-head fdh" data-text data-fill data-max="{biggest}" data-lines="8" style="font-size:{px}px">{_may_break(T.t(glue(title)))}</h1>'
             f'<div style="flex:1;min-height:0"></div>'
             f'<div class="fdrow fdkeep"><span></span><span class="fdsite c-foot" data-text>{T.e(T.domain())}</span></div></div>')
    return page(crown + mark + block, H, GROUND, cls=" sol" if dark else "")


def _cover(story, layout="photo", height=H, motion=False):
    """The feed cover in the named layout (feedlayouts.NAMES), or with motion its overlay for a video."""
    a = T.assets(story)
    title = T.cover_title(story)
    dark = solemn(story)
    pictured = visual(story, layout) == "photo"
    if height > H:   # the 9:16 frame of a Reel: the full-bleed overlay of reelcard (the safe band x 120-880, y 250-1500)
        from . import reelcard as RC
        return RC.overlay(story)
    if motion and not a.get("photo") and story.get("_footage") and not solemn(story):
        return footage_overlay(story, title)   # a clip is the picture: the same fade, no photo under it
    mode = framing(story, layout) if pictured else ""
    if motion:
        if dark or not a.get("photo") or mode != "plate":   # no photo to lay the words over: they stand on the fade alone
            credit = T.credit_line(story) if a.get("photo") else ""
            who = _named(story, title) if a.get("kind") == "person" and a.get("photo") else ""
            mark, block, washes = _words(story, title, credit, who, dark)
            return page(washes + mark + block, H, GROUND, motion=True)
        return plate_cover(story, layout, a, title, dark, motion=True)
    if mode == "plate":
        return plate_cover(story, layout, a, title, dark)
    if mode in ("window", "whole"):
        return sharp_cover(story, a, title, dark, mode)
    return type_cover(story, layout, a, title, dark)


def cover(story, layout="photo", height=H, motion=False):
    """The feed cover (_cover); a still one is marked to have its wordmark inked when drawn, a video's overlay keeps it white."""
    html_text = _cover(story, layout, height, motion)
    from . import render
    return html_text if motion or not html_text else html_text + render.INK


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


def let_down(story):
    """How far (px) the still cover lets this story's photo down so the wordmark stands clear of the head, 0 when it need not. The video
    card takes the same room: at full height Carney's hair touched "boardread." (10 Dec 2026)."""
    a = T.assets(story)
    if not a.get("photo"):
        return 0
    clear = fade_room(story, a, T.cover_title(story))[0]
    return _headroom(a["photo"], a.get("kind", ""), _fill_pos(a["photo"], a.get("kind", ""), story.get("person", ""), clear)[0])


def footage_overlay(story, title):
    """The overlay of a video card whose picture is a licensed clip and whose story has no photo: the covers' fade rising from the
    bottom, the headline in white Libre Franklin 800 on it under the topic label, "boardread." top left, the clip's credit at
    the foot with the domain beside it. The same markup classes as plate_cover(motion=True), so cardvideo hides the parts by class."""
    steps, last, first = FADE_STEPS, FADE_STEPS.split(",")[-1].split(":")[0], FADE_STEPS.split(",")[0].split(":")[0]
    credit = re.sub(r"\.\s*Edited\b", ", edited", T.credit_line(story))
    label = " \u00b7 ".join(t for t in ("Breaking" if T.breaking(story) else "",
                                       story.get("topic") if story.get("topic") in T.TOPICS else T.LABEL.get(story.get("category"), "News")) if t)
    cr = f'<div class="cr c-foot fdcr" data-credit>{T.e(credit)}</div>' if credit else ""
    edge = f"bottom:0;height:{FADE_BOX + MB + 330}px;background:linear-gradient(to top,rgba(0,0,0,.92) 0%,rgba(0,0,0,.86) 34%,rgba(0,0,0,.74) 54%,rgba(0,0,0,.46) 76%,rgba(0,0,0,0) 100%)"
    washes = (f'<div class="c-grad" style="position:absolute;left:0;right:0;{edge}"></div>'
              "")
    block = (f'<div class="col fd c-head-wrap" data-lockup data-col style="left:{MX}px;right:{MX}px;bottom:{MB}px;height:{FADE_BOX}px">'
             f'<div style="flex:1;min-height:0"></div><div class="fdtop c-meta" data-text>{T.e(label)}</div>'
             f'<h1 class="c-head fdh" data-text data-fill data-even data-steps="{steps}" data-max="{last}" data-lines="5" style="font-size:{first}px">{T.t(glue(title))}</h1>'
             f'<div class="fdrow">{cr}<span class="fdsite c-foot" data-text>{T.e(T.domain())}</span></div></div>')
    mark = f'<div class="fdmark c-meta" data-text style="left:{MX}px;top:{MY}px">{T.e(T.BRAND["name"])}</div>'
    return page(washes + mark + block, H, GROUND, motion=True)
