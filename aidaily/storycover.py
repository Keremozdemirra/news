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
    """True for a portrait-shaped photo: set to the frame's full height its face would fill the screen, so it is set the
    frame's full width instead and the fade carries it down into the black."""
    path = unquote(urlparse(uri).path) if uri.startswith("file:") else ""
    dims = focus.jpeg_size(path) if path and Path(path).exists() else None
    return bool(dims) and dims[1] / dims[0] > 1.15


def story_cover(photo_uri, headline, topic, credit, logo_uri="", logo_css="", logo_credit="", pos=None, shade="", top=230, zoom=1.0):
    """photo_uri: the licensed photo (file://); credit: its credit line; logo_uri: a licensed logo (a white one is drawn);
    logo_css: where it sits ("right:64px;top:560px;width:300px"), clear of the app's zones; shade: the centre of a soft dark
    pool under the logo ("85% 33%") when the wall behind it is light; pos: the photo's object-position; top: where a portrait photo starts (a tight crop is set lower); zoom: a scene photo drawn larger from its focal point."""
    tall = _tall(photo_uri)
    pos = pos or T._story_pos(photo_uri, 1080, 1920, True)
    # a portrait photo is set the frame's width, 230 px down, under the wordmark: the face stays a face and not a screen of skin, the photo's lower edge
    # lies inside the solid black of the fade, and its top is feathered into the black above the wordmark
    box = (f"top:{top}px;left:0;width:1080px;height:auto" if tall
           else f"inset:0;width:100%;height:100%;object-fit:cover;object-position:{pos};"
           f"transform:scale({zoom});transform-origin:{pos}")
    credit = re.sub(r"\s+https?://[^\s,]+", "", credit or "")  # a source address inside a credit is not read aloud on a story
    line = " · ".join(x for x in (entities.edited(entities.clean_credit(credit)), logo_credit) if x)
    logo = (f'<div style="position:absolute;inset:0;background:radial-gradient(ellipse 420px 240px at {shade},rgba(0,0,0,.6),rgba(0,0,0,0) 100%)"></div>'
            if shade and logo_uri else "")
    logo += (f'<img data-logo src="{logo_uri}" style="position:absolute;{logo_css};filter:brightness(0) invert(1) drop-shadow(0 4px 18px rgba(0,0,0,.55))">'
             if logo_uri else "")
    return T.head() + f"""
<div style="position:relative;width:1080px;height:1920px;overflow:hidden;background:#000;color:#fff;font-family:{T.SANS}">
  <img data-bleed data-photo data-kind="person" src="{photo_uri}" style="position:absolute;{box}">
  <div style="position:absolute;left:0;right:0;top:0;height:560px;background:linear-gradient(to bottom,{f"#000 0,#000 {top}px,rgba(0,0,0,.45) {top + 150}px," if tall else "rgba(0,0,0,.5) 0,"}rgba(0,0,0,0) 560px)"></div>
  {logo}
  <div style="position:absolute;left:0;right:0;bottom:0;height:1180px;background:linear-gradient(to top,#000 0%,#000 34%,rgba(0,0,0,.86) 50%,rgba(0,0,0,.42) 72%,rgba(0,0,0,0) 100%)"></div>
  <div data-text style="position:absolute;left:{SIDE}px;top:{WORDMARK_TOP}px;font-weight:800;font-size:58px;letter-spacing:-0.03em;line-height:1">boardread.</div>
  <div data-text style="position:absolute;left:{SIDE}px;right:{SIDE}px;bottom:{SAFE_BOTTOM}px;display:flex;flex-direction:column">
    <div style="font-weight:500;font-size:30px;letter-spacing:.12em;text-transform:uppercase;color:#d0d0d0;margin-bottom:26px">{T.e(topic)}</div>
    <div style="font-weight:800;font-size:{_size(headline)}px;line-height:1.04;letter-spacing:-0.025em;text-wrap:balance;padding-right:8px">{T.t(headline)}</div>
    <div style="display:flex;justify-content:space-between;gap:40px;align-items:flex-end;margin-top:40px;color:#a8a8a8;font-weight:500">
      <span data-credit style="font-size:22px;line-height:1.3;max-width:680px">{T.e(line)}</span><span style="font-size:24px;color:#d8d8d8;white-space:nowrap">boardread.news</span>
    </div>
  </div>
</div></body></html>"""
