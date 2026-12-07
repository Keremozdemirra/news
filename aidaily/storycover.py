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


def photo_layer(photo_uri, pos=None, top=0, zoom=1.0, kind=None, scale=1.0):
    """The photo as the bottom layer of a 1080x1920 story. A landscape or square photo covers all 1920 px, scaled up and
    cropped. A portrait would show a face the size of the screen, so it is set the frame's width from `top` down, and its own
    blurred, darkened enlargement fills the rest: the picture still runs edge to edge, with no band of black."""
    kind = kind or "scene"  # "person" only when the caller knows the photo is of a person (the post's photo_kind), never from its shape
    if pos is None and kind != "person":
        pos, auto = scene_crop(photo_uri)
        zoom = zoom if zoom != 1.0 else auto
    pos = pos or T._story_pos(photo_uri, 1080, 1920, True)
    box = (f"inset:0;width:100%;height:100%;object-fit:cover;object-position:{pos};"
           f"transform:scale({zoom});transform-origin:{pos}")
    mask = "-webkit-mask-image:linear-gradient(to bottom,transparent 0,#000 220px,#000 calc(100% - 260px),transparent 100%);"
    if _tall(photo_uri) and scale != 1.0:  # a tight crop drawn smaller: its sides are feathered into the enlargement behind it
        w = round(1080 * scale)
        mask = ("-webkit-mask-image:linear-gradient(to bottom,transparent 0,#000 220px,#000 calc(100% - 260px),transparent 100%),"
                "linear-gradient(to right,transparent 0,#000 110px,#000 calc(100% - 110px),transparent 100%);-webkit-mask-composite:source-in;")
        return (f'<img src="{photo_uri}" style="position:absolute;inset:-60px;width:calc(100% + 120px);height:calc(100% + 120px);'
                f'object-fit:cover;object-position:{pos};filter:blur(46px) brightness(.55) saturate(1.1)">'
                f'<img data-bleed data-photo data-kind="{kind}" src="{photo_uri}" style="position:absolute;top:{top}px;left:{(1080 - w) // 2}px;width:{w}px;height:auto;{mask}">')
    if _tall(photo_uri):
        return (f'<img src="{photo_uri}" style="position:absolute;inset:-60px;width:calc(100% + 120px);height:calc(100% + 120px);'
                f'object-fit:cover;object-position:{pos};filter:blur(46px) brightness(.55) saturate(1.1)">'
                f'<img data-bleed data-photo data-kind="{kind}" src="{photo_uri}" style="position:absolute;top:{top}px;left:0;width:1080px;height:auto;{mask}">')
    return f'<img data-bleed data-photo data-kind="{kind}" src="{photo_uri}" style="position:absolute;{box}">'


def story_cover(photo_uri, headline, topic, credit, logo_uri="", logo_css="", logo_credit="", pos=None, shade="", zoom=1.0,
                white_logo=False, top=0):
    """photo_uri: the licensed photo (file://); credit: its credit line; logo_uri: a licensed logo (a white one is drawn);
    logo_css: where it sits ("right:64px;top:560px;width:300px"), clear of the app's zones; shade: the centre of a soft dark
    pool under the logo ("85% 33%") when the wall behind it is light; pos: the photo's object-position; top: where a portrait set at the frame's width starts; zoom: a scene photo drawn larger from its focal point."""
    pos = pos or T._story_pos(photo_uri, 1080, 1920, True)
    # a landscape or square photo covers all 1920 px, scaled up and cropped. A portrait would show a face the size of the screen,
    # so it is set the frame's width from `top` down, and its own blurred, darkened enlargement fills the rest: the picture
    # still runs edge to edge, with no band of black, and the fade carries the lower part into the type
    under = photo_layer(photo_uri, pos, top, zoom, "person")
    credit = re.sub(r"\s+https?://[^\s,]+", "", credit or "")  # a source address inside a credit is not read aloud on a story
    line = " · ".join(x for x in (entities.edited(entities.clean_credit(credit)), logo_credit) if x)
    logo = (f'<div style="position:absolute;inset:0;background:radial-gradient(ellipse 420px 240px at {shade},rgba(0,0,0,.6),rgba(0,0,0,0) 100%)"></div>'
            if shade and logo_uri else "")
    logo += (f'<img data-logo src="{logo_uri}" style="position:absolute;{logo_css};filter:{"" if white_logo else "brightness(0) invert(1) "}drop-shadow(0 4px 18px rgba(0,0,0,.55))">'
             if logo_uri else "")
    return T.head() + f"""
<div style="position:relative;width:1080px;height:1920px;overflow:hidden;background:#000;color:#fff;font-family:{T.SANS}">
  {under}
  <div style="position:absolute;left:0;right:0;top:0;height:560px;background:linear-gradient(to bottom,rgba(0,0,0,.55),rgba(0,0,0,0))"></div>
  {logo}
  <div style="position:absolute;left:0;right:0;bottom:0;height:1180px;background:linear-gradient(to top,rgba(0,0,0,.84) 0%,rgba(0,0,0,.88) 26%,rgba(0,0,0,.7) 44%,rgba(0,0,0,.34) 68%,rgba(0,0,0,0) 100%)"></div>
  <div data-text style="position:absolute;left:{SIDE}px;top:{WORDMARK_TOP}px;font-weight:800;font-size:58px;letter-spacing:-0.03em;line-height:1">boardread.</div>
  <div data-text style="position:absolute;left:{SIDE}px;right:{SIDE}px;bottom:{SAFE_BOTTOM}px;display:flex;flex-direction:column">
    <div style="font-weight:500;font-size:30px;letter-spacing:.12em;text-transform:uppercase;color:#f0f0f0;margin-bottom:26px">{T.e(topic)}</div>
    <div style="font-weight:800;font-size:{_size(headline)}px;line-height:1.04;letter-spacing:-0.025em;text-wrap:balance;padding-right:8px">{T.t(headline)}</div>
    <div style="display:flex;justify-content:space-between;gap:40px;align-items:flex-end;margin-top:40px;color:#a8a8a8;font-weight:500">
      <span data-credit style="font-size:22px;line-height:1.3;max-width:680px">{T.e(line)}</span><span style="font-size:24px;color:#d8d8d8;white-space:nowrap">boardread.news</span>
    </div>
  </div>
</div></body></html>"""
