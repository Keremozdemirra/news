"""A one-post story in the cover look the owner approved on 7 Dec 2026 (previews/covers-1207): the photo full bleed, a soft
black fade rising from the bottom, the headline in white on it, "boardread." top-left, no accent colour, the logo of the
person's company set beside them on the picture.

It is the 9:16 counterpart of the feed cover, for a story about one post. Instagram draws over the top 250 px and the
bottom 300 px of a story, so no text and no logo sits there; the picture and the fade run under them.
Not wired into the story slots: the owner decides after seeing samples (scripts/story_cover_samples.py).
"""
import re
from pathlib import Path
from urllib.parse import unquote, urlparse

from . import entities, focus
from . import templates as T

SAFE_TOP, SAFE_BOTTOM, SIDE = 250, 300, 72
WORDMARK_TOP = SAFE_TOP + 12


def _size(headline):
    return T._scale(headline, ((42, 104), (62, 94), (84, 84), (999, 74)))


def _tall(uri):
    """True for a portrait-shaped photo: covering 1080x1920 it would show a face the size of the screen."""
    path = unquote(urlparse(uri).path) if uri.startswith("file:") else ""
    dims = focus.jpeg_size(path) if path and Path(path).exists() else None
    return bool(dims) and dims[1] / dims[0] > 1.15


def scene_crop(uri):
    """(object-position, zoom) for a scene photo covering a 9:16 frame. Height is fitted, so x is the only free axis: the window with the
    most detail (edges) keeps the building or the machine in frame and not the sky beside it. When the upper part is smooth next to the
    lower (a sky over the subject), the photo is also drawn larger from its bottom edge, which drops the empty top."""
    path = unquote(urlparse(uri).path) if uri.startswith("file:") else ""
    dims = focus.jpeg_size(path) if path and Path(path).exists() else None
    if not dims:
        return "50% 50%", 1.0
    w, h = dims
    W = 96
    H = max(8, round(W * h / w))
    raw = focus._decode(path, W, H)
    if raw is None:
        return "50% 50%", 1.0
    y = [[0.299 * raw[(r * W + c) * 3] + 0.587 * raw[(r * W + c) * 3 + 1] + 0.114 * raw[(r * W + c) * 3 + 2] for c in range(W)] for r in range(H)]
    edge = [[abs(y[r][c] - y[r][c - 1]) + abs(y[r][c] - y[r - 1][c]) if r and c else 0.0 for c in range(W)] for r in range(H)]
    frac = min(1.0, (1080 / 1920) / (w / h))  # the share of the photo's width a 9:16 frame shows
    cols = [sum(edge[r][c] for r in range(H)) for c in range(W)]
    win = max(1, round(frac * W))
    best = max(range(W - win + 1), key=lambda i: sum(cols[i:i + win])) if frac < 0.98 else 0
    room = W - win
    x = round(100 * best / room) if room else 50
    rows = [sum(edge[r][best:best + win]) for r in range(H)]
    cut = int(H * 0.45)
    top, bottom = sum(rows[:cut]) / max(cut, 1), sum(rows[cut:]) / max(H - cut, 1)
    return (f"{x}% 100%", 1.55) if top < 0.7 * bottom else (f"{x}% 50%", 1.0)


CHIN_LIMIT = 900  # y the chin of a portrait run full width may reach: the list's kicker and rows start lower
MAX_UPSCALE = 1.15  # a photo is never drawn more than this many times its own pixels: beyond it the frame reads as soft
# a portrait at the frame's width on a list or the person of the day: a little soft reads better than a small framed picture
# (the owner, three times on 9 Dec 2026: "the photo is small"; Kevin Warsh's portrait is 747 px wide)
ROOMY_UPSCALE = 1.5
BAND_UPSCALE = 1.25  # a building or a machine across the top of a story: its lines show softness sooner than a face does
FRAME_W, FRAME_H = 1080, 1920
# the ground under a photo that does not reach every edge. It is the photo's own colour at 10% brightness, so it reads as black
# and no soft enlargement shows (the owner called the old one, at 55%, "very blurry", 8 Dec 2026).
GROUND = ('<img data-ground src="{uri}" style="position:absolute;inset:-60px;width:calc(100% + 120px);height:calc(100% + 120px);'
          'object-fit:cover;object-position:{pos};filter:blur(60px) brightness(.1)">')


def _dims(uri):
    path = unquote(urlparse(uri).path) if uri.startswith("file:") else ""
    return focus.jpeg_size(path) if path and Path(path).exists() else None


def sharp_cover(dims, zoom=1.0):
    """The zoom a photo of `dims` can be drawn at covering the whole 1080 x 1920 frame without enlarging it past MAX_UPSCALE, or
    None when even zoom 1 would. A wanted zoom above what the pixels allow is lowered to it."""
    if not dims:
        return zoom
    w, h = dims
    cover = max(FRAME_W / w, FRAME_H / h)
    if cover > MAX_UPSCALE:
        return None
    return max(1.0, min(zoom, MAX_UPSCALE / cover))


def _floating(uri, kind, pos, left, top, width, feather_sides, feather_top, ground=None):
    """The photo at `width` px across, sharp, with its edges melting into the frame's black: no enlargement of it fills the
    rest, only the dark ground."""
    masks = []
    if feather_top:
        masks.append("linear-gradient(to bottom,transparent 0,#000 220px,#000 calc(100% - 260px),transparent 100%)")
    else:
        masks.append("linear-gradient(to bottom,#000 0,#000 calc(100% - 260px),transparent 100%)")
    if feather_sides:
        masks.append("linear-gradient(to right,transparent 0,#000 110px,#000 calc(100% - 110px),transparent 100%)")
    mask = f"-webkit-mask-image:{','.join(masks)};" + ("-webkit-mask-composite:source-in;" if len(masks) > 1 else "")
    if ground is None:
        ground = feather_sides or feather_top  # edge to edge from the top and tall enough: nothing shows round it
    return ((GROUND.format(uri=uri, pos=pos) if ground else "")
            + f'<img data-bleed data-photo data-kind="{kind}" src="{uri}" style="position:absolute;top:{top}px;left:{left}px;width:{width}px;height:auto;{mask}">')


def _portrait_cover(uri, dims, top, scale, kind, roomy=False):
    """A tall portrait that is set smaller so its face ends above the rows can run full bleed instead, when its pixels cover the
    frame within MAX_UPSCALE and the head, drawn that large, still lies between the wordmark and where the old, smaller setting
    ended its chin. The head is the one the gate measures: the face's centre, 0.65 of its width above and below. None when it does not fit
    (a tight head-and-shoulders portrait, whose head would be larger than the room), and the caller sets it smaller. roomy (a
    list, the person of the day): never set smaller for the head; None only when the pixels allow neither cover nor width."""
    if not dims or not uri.startswith("file:"):
        return None
    w, h = dims
    k = max(FRAME_W / w, FRAME_H / h)
    covers = k <= MAX_UPSCALE
    if not covers and not roomy:
        return None
    if not covers:
        # too few pixels to cover 1920 px: the frame's width instead, its foot melting into black. Set at 0.66 width with black
        # sides, a portrait read as a small framed picture (the owner: "the photo is small", Zelensky, 9 Dec 2026)
        k = FRAME_W / w
        if k > ROOMY_UPSCALE:
            return None
    face = focus.detect_face(unquote(urlparse(uri).path), dims, widest=1.0)
    if not face and not roomy:
        return None
    fx, fy, hw = face or (0.5, 0.3, 0.3)
    half = 0.65 * hw * w  # half the head's height in source pixels
    old = FRAME_W * scale / w
    chin_max = top + (fy * h + half) * old
    if roomy:  # a list: its type starts low, so the head may be drawn larger
        chin_max = max(chin_max, CHIN_LIMIT)
    head_min = min(top + (fy * h - half) * old, WORDMARK_TOP + 80)
    drawn_h = h * k
    if covers:
        oy = max(-(drawn_h - FRAME_H), min(0, head_min - (fy * h - half) * k))
    else:
        oy = head_min - (fy * h - half) * k
    chin, head = oy + (fy * h + half) * k, oy + (fy * h - half) * k
    # a "head" running off the photo's top edge has no measured crown: a skin-coloured wall or frame read as one (a wall portrait
    # behind Leandro Leviste set the Legarda story small, 9 Dec 2026). The chin still decides: a real head cut there is a tight
    # portrait, whose chin falls below the rows.
    crownless = covers and fy * h - half < 0
    # A story whose type starts low (a list, the person of the day) always runs the photo big: the skin detector's head is often
    # the face plus a warm backdrop or the shoulders, so its "chin below the rows" set 35 of 78 recent portraits small, while
    # drawn full bleed none had type over the eyes or mouth (sweep of 9 Dec 2026; the owner: "the photo is small", three times).
    if not roomy and (chin > chin_max or (head < head_min - 0.5 and not crownless)):
        return None
    if roomy and not covers:  # at the frame's width: from the top edge at most down to where its foot meets the frame's
        oy = max(0, min(FRAME_H - drawn_h, oy))
    ox = (FRAME_W - w * k) / 2 if crownless else max(FRAME_W - w * k, min(0, FRAME_W / 2 - fx * w * k))
    img = (f'<img data-bleed data-photo data-kind="{kind}" src="{uri}" style="position:absolute;left:{ox:.1f}px;top:{oy:.1f}px;'
           f'width:{w * k:.1f}px;height:{drawn_h:.1f}px')
    if covers:
        return img + '">'
    fade_top = "transparent 0,#000 220px" if oy > 0 else "#000 0"
    mask = f"linear-gradient(to bottom,{fade_top},#000 calc(100% - 320px),transparent 100%)"
    return GROUND.format(uri=uri, pos="50% 30%") + img + f';-webkit-mask-image:{mask}">'


def band_layer(photo_uri, until, kind="person", top=0):
    """A photo across the frame's width from the top edge, melting into black before `until`, where type starts: for a story
    whose rows fill the lower half (the company file). Set at 0.56 width a portrait read as a small framed picture (the owner, 9 Dec
    2026). A wide photo is cropped evenly at its sides to fill the height, so what the photographer put in the middle stays in the
    frame. top: where the photo starts; below the frame's edge it rises out of black, which keeps a sign high on a building clear of
    the wordmark. None when the photo has too few pixels for it."""
    dims = _dims(photo_uri)
    if not dims:
        return None
    k = max(FRAME_W / dims[0], 0 if kind == "person" else (until - top) / dims[1])
    if k > (ROOMY_UPSCALE if kind == "person" else BAND_UPSCALE):
        return None
    w, h = dims[0] * k, dims[1] * k
    end = min(h, until - top)
    rise = "transparent 0,#000 260px" if top else "#000 0"
    mask = f"linear-gradient(to bottom,{rise},#000 {max(0, end - 360):.0f}px,transparent {end:.0f}px)"
    return (f'<img data-bleed data-photo data-kind="{kind}" src="{photo_uri}" style="position:absolute;left:{(FRAME_W - w) / 2:.0f}px;top:{top}px;width:{w:.0f}px;'
            f'height:{h:.1f}px;-webkit-mask-image:{mask}">')


def photo_layer(photo_uri, pos=None, top=0, zoom=1.0, kind=None, scale=1.0, roomy=False):
    """The photo as the bottom layer of a 1080x1920 story, sharp. A photo with enough pixels covers all 1920 px, cropped (the owner's
    look: a full-bleed photo and a black fade). A portrait that would show a face the size of the screen is set at `scale` of
    the frame's width from `top` down, its sides melting into black. A photo too small to cover the frame within MAX_UPSCALE is
    drawn at the width its pixels allow, never enlarged to fill: the ground behind it is near black, not a blurred copy."""
    kind = kind or "scene"  # "person" only when the caller knows the photo is of a person (the post's photo_kind), never from its shape
    dims = _dims(photo_uri)
    if pos is None and kind != "person":
        pos, auto = scene_crop(photo_uri)
        zoom = zoom if zoom != 1.0 else auto
    pos = pos or T._story_pos(photo_uri, 1080, 1920, True)
    tall = _tall(photo_uri)
    if tall and scale != 1.0:  # a tight portrait: sized so the face ends above the rows
        full = _portrait_cover(photo_uri, dims, top, scale, kind, roomy)
        if full:
            return full
        width = round(FRAME_W * scale)
        if dims:
            width = min(width, round(dims[0] * MAX_UPSCALE))
        return _floating(photo_uri, kind, pos, (FRAME_W - width) // 2, top, width, True, True)
    allowed = sharp_cover(dims, zoom)
    if tall and dims and dims[1] * FRAME_W / dims[0] < FRAME_H:  # a portrait set the frame's width, from the top edge, its foot melting into black
        if FRAME_W / dims[0] <= MAX_UPSCALE:
            return _floating(photo_uri, kind, pos, 0, 0, FRAME_W, False, False)
    elif allowed is not None:
        box = (f"inset:0;width:100%;height:100%;object-fit:cover;object-position:{pos};"
               f"transform:scale({allowed});transform-origin:{pos}")
        return f'<img data-bleed data-photo data-kind="{kind}" src="{photo_uri}" style="position:absolute;{box}">'
    # too few pixels for any of the above
    width = min(FRAME_W, round(dims[0] * MAX_UPSCALE)) if dims else FRAME_W
    return _floating(photo_uri, kind, pos, (FRAME_W - width) // 2, 0, width, width < FRAME_W, False, ground=True)


def hide_free(credit):
    """The inline style that keeps a story's credit off the frame when the licence asks for none (public domain, CC0). A story has no
    caption, so a CC BY photo's or a licensed logo's credit stays on it, small (owner, 10 Dec 2026: credits belong in the caption)."""
    free = re.search(r"(?i)\b(?:CC0|public domain)\b", credit or "") and not re.search(r"(?i)\bCC BY\b|Logo: [^;]*(?:Apache|MIT|BSD|press kit)", credit)
    return "display:none;" if free else ""


def story_cover(photo_uri, headline, topic, credit, logo_uri="", logo_css="", logo_credit="", pos=None, shade="", zoom=1.0,
                white_logo=False, top=0):
    """photo_uri: the licensed photo (file://); credit: its credit line; logo_uri: a licensed logo (a white one is drawn);
    logo_css: where it sits ("right:64px;top:560px;width:300px"), clear of the app's zones; shade: the centre of a soft dark
    pool under the logo ("85% 33%") when the wall behind it is light; pos: the photo's object-position; top: where a portrait set at the frame's width starts; zoom: a scene photo drawn larger from its focal point."""
    pos = pos or T._story_pos(photo_uri, 1080, 1920, True)
    # sharp, full bleed where the photo has the pixels for it; see photo_layer
    under = photo_layer(photo_uri, pos, top, zoom, "person")
    credit = re.sub(r"\s+https?://[^\s,]+", "", credit or "")  # a source address inside a credit is not read aloud on a story
    line = " · ".join(x for x in (entities.edited(entities.clean_credit(credit)), logo_credit) if x)
    logo = (f'<div style="position:absolute;inset:0;background:radial-gradient(ellipse 420px 240px at {shade},rgba(0,0,0,.6),rgba(0,0,0,0) 100%)"></div>'
            if shade and logo_uri else "")
    logo += (f'<img data-logo src="{logo_uri}" style="position:absolute;{logo_css};filter:{"" if white_logo else "brightness(0) invert(1) "}drop-shadow(0 4px 18px rgba(0,0,0,.55))">'
             if logo_uri else "")
    return T.head() + f"""
<div class="story" style="position:relative;width:1080px;height:1920px;overflow:hidden;background:#000;color:#fff;font-family:{T.SANS}">
  {under}
  <div style="position:absolute;left:0;right:0;top:0;height:560px;background:linear-gradient(to bottom,rgba(0,0,0,.55),rgba(0,0,0,0))"></div>
  {logo}
  <div style="position:absolute;left:0;right:0;bottom:0;height:1180px;background:linear-gradient(to top,rgba(0,0,0,.84) 0%,rgba(0,0,0,.88) 26%,rgba(0,0,0,.7) 44%,rgba(0,0,0,.34) 68%,rgba(0,0,0,0) 100%)"></div>
  <div data-text style="position:absolute;left:{SIDE}px;top:{WORDMARK_TOP}px;font-weight:800;font-size:58px;letter-spacing:-0.03em;line-height:1">boardread.</div>
  <div data-text style="position:absolute;left:{SIDE}px;right:{SIDE}px;bottom:{SAFE_BOTTOM}px;display:flex;flex-direction:column">
    <div style="font-weight:500;font-size:30px;letter-spacing:.12em;text-transform:uppercase;color:#f0f0f0;margin-bottom:26px">{T.e(topic)}</div>
    <div style="font-weight:800;font-size:{_size(headline)}px;line-height:1.04;letter-spacing:-0.025em;text-wrap:balance;padding-right:8px">{T.t(headline)}</div>
    <div style="display:flex;justify-content:space-between;gap:40px;align-items:flex-end;margin-top:40px;color:#a8a8a8;font-weight:500">
      <span data-credit style="{hide_free(line)}font-size:22px;line-height:1.3;max-width:680px">{T.e(line)}</span><span style="font-size:24px;color:#d8d8d8;white-space:nowrap;margin-left:auto">boardread.news</span>
    </div>
  </div>
</div></body></html>"""
