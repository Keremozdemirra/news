"""Post-publish live verifier: what a reader is shown on each platform, read back from the platform and checked.

8 Dec 2026: old-design covers went live on Instagram, Threads, Bluesky and YouTube while the code, the record
(render_version 5) and the desk's own gates were all fine; nobody looked at the media the platforms actually serve.
This module does. After a post is sent, for every platform copy it fetches the published media from the platform's own
API or public URL (Instagram media_url, the Facebook post's picture, Threads media, the Bluesky embed image or link-card
thumbnail, the Telegram embed page, the YouTube thumbnail and frames, the article's og:image) and checks it against what
the desk rendered:

  - perceptual hash (256-bit difference hash) distance to the rendered card: a different picture is a mismatch
  - the old-design detector: a photo cover stamped render 5 must be full-bleed under a black fade; a paper field, a boxed
    plate or the black "tab" wordmark chip on it is the v4 look (pixel heuristic below, validated on the 32 photo covers of 7 and 8 Dec; the hash thresholds on 93 renders)
  - when aidaily.qa (the pre-publish gate's judge, branch qa/gate) is present, its deterministic pixel checks, and
    gate.edge_ink / gate.dead_space on the live image: a finding counts only when the rendered source does not show the same
    one, so a legitimate paper cover is never blamed for being paper

A flaw is acted on, never a failure to read: an unreadable answer is retried and then named "unverified", and it deletes
nothing. On a flaw (and only once the 24 h report-only period has run) the copy is deleted where the platform allows it and
the post is sent again once with the rendered media; where it does not allow it, the owner gets the step in the health issue.

  Telegram, Threads, Bluesky, Facebook   deleted through withdraw._delete, sent again through desk.cross_post
  Instagram story                        DELETE works (2026-11-26)
  Instagram feed media                   Meta refuses DELETE ("Unsupported delete request", run 46839456984, 2026-12-02):
                                         withdraw.instagram_takedown marks it manual and the health issue carries the step
  YouTube                                videos.delete needs a wider scope than the upload-only token (withdraw.py): off unless
                                         desk.json live_verify.youtube_delete is true, else the owner step
  og:image                               reported; the article page is not a copy to delete

Switch: desk.json growth.live_verify. The first run stamps state/liveverify.json "started"; for live_verify.report_hours (24)
after it nothing is deleted or sent again, flaws only reach the report and the health issue. Brakes: live_verify.max_actions
deletions in 24 hours (more means the reader is wrong, not the posts), one re-send per copy, and no Meta read while the app
block of reliab/1208 (metaguard) is on. Never reads more than live_verify.max_per_run copies per run.
"""
import io
import json
import os
import re
import shutil
import tempfile
import urllib.error
import urllib.parse
import urllib.request
from datetime import timedelta
from html.parser import HTMLParser
from pathlib import Path

from . import desk
from . import platforms as P
from .feeds import CTX

STATE_FILE = "liveverify.json"
UA = "Mozilla/5.0 (compatible; boardread-desk-liveverify)"
DEFAULTS = {
    "report_hours": 24,          # no deletion or re-send for this long after the first run
    "act": True,                 # false: report only, whatever the age
    "window_hours": 8,           # copies sent longer ago than this are not looked at
    "settle_minutes": 3,         # a platform needs this long to serve what it was sent
    "max_per_run": 12,
    "tries": 4,                  # unreadable answers are retried this many runs, then named unverified
    "phash_max": 32,             # of 256 bits: the same card scaled to 320 px and saved at quality 40 stayed at 27
    "phash_mismatch": 48,        # the closest two different cards of 93 real renders were 57 apart
    "new_design_from": "2026-12-08T00:00:00+00:00",   # render 5 photo covers: owner's direction of 7 Dec 2026, in the desk from 8 Dec
    "max_actions": 4,
    "youtube_delete": False,
    "keep_days": 4,
}
FINAL = ("ok", "flaw", "skipped", "unverified", "gone")
FEED_ASPECT, STORY_ASPECT, LINK_ASPECT = 0.8, 0.5625, 1.91
DEAD = 0.15   # gate.DEAD
MIN_WIDTH = 300


def cfg():
    return {**DEFAULTS, **(desk.CONFIG.get("live_verify") or {})}


def enabled():
    return desk.growth("live_verify")


class Unreadable(RuntimeError):
    """The platform or the page gave no usable answer: retried, never a verdict on the post."""


class Gone(RuntimeError):
    """The platform says the copy no longer exists."""


# ------------------------------------------------------------------ pixels (Pillow, imported on use)

def _pil():
    try:
        from PIL import Image
        return Image
    except ImportError:
        return None


def decode(raw):
    Image = _pil()
    if Image is None:
        raise Unreadable("Pillow is not installed: no decoder, no verdict")
    try:
        im = Image.open(io.BytesIO(raw))
        im.load()
        return im.convert("RGB")
    except Exception as e:  # noqa: BLE001  a CDN error page, a truncated file
        raise Unreadable(f"not an image ({type(e).__name__}: {str(e)[:60]})") from None


def dhash(img, n=16):
    """The n x n difference hash as an int: bit set when a pixel is brighter than its right-hand neighbour."""
    Image = _pil()
    g = img.convert("L").resize((n + 1, n), Image.LANCZOS)
    px = list(g.tobytes())
    bits = 0
    for y in range(n):
        for x in range(n):
            bits = (bits << 1) | (px[y * (n + 1) + x] > px[y * (n + 1) + x + 1])
    return bits


def distance(a, b):
    return bin(a ^ b).count("1")


def signals(img):
    """{white, bottom, plate, chip} on a 216 px wide grey copy, the numbers the old-design detector reads.
    white: share of pixels above 235 (a paper field); bottom: mean grey of the lowest quarter (a black fade is dark);
    plate: share of the height below 35% where the middle is near-black and the sides are not (a boxed plate);
    chip: a solid dark box with a white surround in the top left, the v4 "tab" wordmark (white text inside it, so 45% fill)."""
    Image = _pil()
    g = img.convert("L")
    w0, h0 = g.size
    g = g.resize((216, max(int(216 * h0 / w0), 1)), Image.LANCZOS)
    w, h = g.size
    raw = g.tobytes()
    above = lambda n: bytes(int(v > n) for v in range(256))   # noqa: E731
    below = lambda n: bytes(int(v < n) for v in range(256))   # noqa: E731
    white = raw.translate(above(235)).count(1) / len(raw)
    low = raw[int(h * .75) * w:]
    bottom = sum(low) / len(low)
    dark40, plate = below(40), 0
    for y in range(int(h * .35), h):
        row = raw[y * w:(y + 1) * w]
        mid, side = row[int(w * .15):int(w * .85)], row[:int(w * .04)] + row[int(w * .96):]
        if mid.translate(dark40).count(1) / len(mid) >= .7 and side.translate(dark40).count(1) / len(side) < .3:
            plate += 1
    px = g.load()
    dark = [(x, y) for y in range(int(h * .12)) for x in range(int(w * .4)) if px[x, y] < 60]
    chip = False
    if len(dark) > 80:
        xs, ys = [p[0] for p in dark], [p[1] for p in dark]
        x0, x1, y0, y1 = min(xs), max(xs), min(ys), max(ys)
        bw, bh = x1 - x0 + 1, y1 - y0 + 1
        ring = [px[x, y] for y in range(max(y0 - 4, 0), min(y1 + 5, h)) for x in range(max(x0 - 4, 0), min(x1 + 5, w))
                if not (x0 - 1 <= x <= x1 + 1 and y0 - 1 <= y <= y1 + 1)]
        chip = (len(dark) / (bw * bh) > .45 and sum(v > 225 for v in ring) / max(len(ring), 1) > .6
                and 20 <= bw <= 80 and 5 <= bh <= 20)
    return {"white": round(white, 3), "bottom": round(bottom, 1), "plate": round(plate / h, 3), "chip": chip}


# Validation (8 Dec 2026, the 93 cards of 2026-12-07/08 in the media branch with their records): the three render-5 photo
# covers that are full-bleed read plate 0.0, chip no, paper no; the three stamped render 5 but drawn as the old paper cover
# (2026-12-08-1105-1, -1400-1, -1551-2: the incident) all read chip yes and paper yes; of 26 render-4 photo covers 18 are
# caught (plate 0.04 or more, paper or chip; the other 6 are dark covers without a plate). Only 3 clean render-5 photo covers
# existed to test against, so the threshold is a judgement with a margin (clean read 0.0, the nearest old cover 0.02). Type, brief and number covers
# share one design in 4 and 5, so no pixel rule applies to them (chip on 26 of 30 of them is the normal wordmark box).
PLATE_MIN, PAPER_WHITE, PAPER_BOTTOM = 0.04, 0.30, 200


def old_traits(sig):
    """The v4 traits a photo cover shows: [] for the full-bleed render-5 look."""
    out = []
    if sig["plate"] >= PLATE_MIN:
        out.append(f"a boxed plate holds the headline ({sig['plate']:.0%} of the height)")
    if sig["chip"]:
        out.append("the black tab box around the wordmark")
    if sig["white"] >= PAPER_WHITE and sig["bottom"] >= PAPER_BOTTOM:
        out.append(f"a paper field ({sig['white']:.0%} white, light foot)")
    return out


def _normalised(img, fmt):
    Image = _pil()
    size = (1080, 1350) if fmt == "feed" else (1080, 1920)
    return img if img.size == size else img.resize(size, Image.LANCZOS)


def gate_problems(img, fmt):
    """The deterministic gate checks that read a finished image: gate.edge_ink and gate.dead_space (they need ffmpeg and
    never raise; without it they say nothing). Returns {"edge": [...], "dead": float}."""
    if fmt not in ("feed", "story") or not shutil.which("ffmpeg"):
        return {"edge": [], "dead": 0.0}
    from . import gate
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "live.png"
        _normalised(img, fmt).save(path)
        return {"edge": [str(x) for x in gate.edge_ink(path, fmt)], "dead": float(gate.dead_space(path, fmt))}


def qa_problems(img):
    """The pre-publish QA gate's deterministic pixel checks (qa/gate, aidaily/qa.py) when that branch has landed; its judge
    (a vision model) is not called from here: a model call per copy per platform is a cost the owner has not agreed to."""
    try:
        from . import qa
        fn, sig = qa.pixel_problems, qa.pixel_signals
    except (ImportError, AttributeError):
        return []
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "live.jpg"
        img.save(path, "JPEG", quality=92)
        return [f"{p.get('code')}: {p.get('detail')}" for p in fn(sig(path))]


def _shape(text):
    """A gate message without its numbers: a recompressed copy moves a coordinate by a pixel."""
    return re.sub(r"[\d.]+", "#", text)


def judge_image(raw, ref_raw, fmt, layout="", stamped=0, published="", label="", c=None, designed=True):
    """(findings, info) for one live image. fmt: feed, story, link or frame. ref_raw: the rendered card it must be.
    Every finding is {"code", "detail", "severity"}: "flaw" is acted on, "note" is only reported."""
    c = c or cfg()
    img = decode(raw)
    w, h = img.size
    info = {"label": label, "size": f"{w}x{h}", "bytes": len(raw)}
    out = []

    def add(code, detail, severity="flaw"):
        out.append({"code": code, "detail": detail, "severity": severity})
    if w < MIN_WIDTH:
        raise Unreadable(f"{label}: only {w} px wide: a thumbnail, not the media")
    want = {"feed": FEED_ASPECT, "story": STORY_ASPECT, "link": LINK_ASPECT}.get(fmt)
    if want and abs(w / h - want) / want > 0.06:
        add("aspect", f"{w}x{h} is not {want:.2f}:1", "note")
    ref = decode(ref_raw) if ref_raw else None
    if ref is not None:
        d = distance(dhash(img), dhash(ref))
        info["phash_distance"] = d
        if d >= c["phash_mismatch"]:
            add("mismatch", f"differs from the rendered {label or 'card'} (hash distance {d} of 256)")
        elif d > c["phash_max"]:
            add("drift", f"hash distance {d} of 256 to the rendered {label or 'card'}: between a match and a different picture", "note")
    sig = signals(img)
    info["signals"] = sig
    ref_sig = signals(ref) if ref is not None else None
    # the old design: validated for the photo cover only (see PLATE_MIN); a post that went out before the new look is exempt
    live_old = old_traits(sig)
    source_old = old_traits(ref_sig) if ref_sig else []
    if fmt == "feed" and layout == "photo" and stamped >= 5 and (published or "") >= c["new_design_from"] and live_old:
        trait = "; ".join(live_old)
        if source_old:
            add("old_design", f"the old design is live: {trait}; the rendered file has it too (the render, not the platform, is stale)")
        else:
            add("old_design", f"the old design is live: {trait}; " + ("the rendered file does not have it" if ref is not None else "no rendered file to compare"))
    elif live_old and not source_old and fmt in ("feed", "story"):
        add("old_design_hint", "; ".join(live_old) + " (no rule for this layout)", "note")
    # the gate's checks, differential against the rendered file so a legitimate trait is never blamed
    if fmt in ("feed", "story"):
        sev = "flaw" if ref is not None else "note"
        have = set(qa_problems(ref)) if ref is not None else set()
        for text in qa_problems(img):
            if text not in have:
                add("qa", text, sev)
        g_live = gate_problems(img, fmt)
        g_ref = gate_problems(ref, fmt) if ref is not None else {"edge": [], "dead": 0.0}
        seen = {_shape(x) for x in g_ref["edge"]}
        for text in g_live["edge"]:
            if _shape(text) not in seen:
                add("edge_ink", text + (" (the rendered file does not have it)" if ref is not None else ""), sev)
        if g_live["dead"] > DEAD and g_ref["dead"] <= DEAD:
            add("dead_space", f"an empty band {g_live['dead']:.0%} of the height", sev)
    return out, info


# ------------------------------------------------------------------ network

class Net:
    """GET with a timeout and a size cap. `opener` is injectable: the tests answer from recorded responses."""

    def __init__(self, opener=None):
        self.opener = opener or urllib.request.urlopen

    def get(self, url, limit=15_000_000):
        req = urllib.request.Request(url, headers={"User-Agent": UA})
        try:
            with self.opener(req, timeout=40, context=CTX) as r:
                data = r.read(limit + 1)
        except urllib.error.HTTPError as e:
            if e.code in (404, 410):
                raise Gone(f"HTTP {e.code} for {urllib.parse.urlsplit(url).netloc}") from None
            raise Unreadable(f"HTTP {e.code} for {urllib.parse.urlsplit(url).netloc}") from None
        except (urllib.error.URLError, OSError, ValueError) as e:
            raise Unreadable(f"{urllib.parse.urlsplit(url).netloc}: {str(getattr(e, 'reason', e))[:80]}") from None
        if len(data) > limit:
            raise Unreadable("answer larger than the cap")
        return data

    def json(self, url):
        try:
            return json.loads(self.get(url))
        except ValueError:
            raise Unreadable("answer is not JSON") from None


class Asset:
    """One live image to check: where it came from, its bytes, the rendered file it must match (by name, or None)."""

    def __init__(self, label, url, raw, fmt="feed", ref_names=(), compare=True):
        self.label, self.url, self.raw, self.fmt, self.ref_names, self.compare = label, url, raw, fmt, tuple(ref_names), compare


def meta_paused():
    """True while the app-level Meta block of reliab/1208 (metaguard, subcode 5258005) pauses every Meta call. The module
    exists only on that branch: without it nothing is paused."""
    try:
        from . import metaguard
        return bool(metaguard.blocked_until())
    except (ImportError, AttributeError):
        return False


def note_meta(error):
    try:
        from . import metaguard
        metaguard.note(error)
    except (ImportError, AttributeError):
        pass


USAGE = re.compile(r'"code"\s*:\s*(?:4|17|32|613)\b|rate limit|too many calls|request limit', re.I)
GONE = re.compile(r"does not exist|has been deleted|Unsupported get request|\"code\"\s*:\s*(?:803|100)\b.*(?:object|node)", re.I)


def _meta_error(e):
    """Raise Gone or Unreadable from a Meta client's error text, telling the block and a rate limit apart."""
    text = str(e)
    note_meta(text)
    if GONE.search(text):
        raise Gone(text[:160]) from None
    raise Unreadable(text[:160]) from None


# ------------------------------------------------------------------ the platform readers: each returns [Asset]

def read_instagram(post, mid, net, factories):
    from . import instagram
    client = (factories or {}).get("instagram", instagram.Client)()
    fields = "media_type,media_url,thumbnail_url,permalink,children{media_type,media_url,thumbnail_url}"
    try:
        got = client.call("GET", mid, {"fields": fields})
    except Exception as e:  # noqa: BLE001
        _meta_error(e)
    story = post.get("kind") == "story"
    cards = [post["story"]] if story and post.get("story") else list(post.get("cards") or [])
    items = (got.get("children") or {}).get("data") or [got]
    out = []
    for i, it in enumerate(items):
        video = (it.get("media_type") or "").upper() == "VIDEO"
        url = it.get("thumbnail_url") if video else it.get("media_url")
        if not url:
            raise Unreadable(f"instagram item {i + 1} has no {'thumbnail_url' if video else 'media_url'}")
        out.append(Asset(f"instagram slide {i + 1}", url, net.get(url), "story" if story else "feed",
                         cards if not video else (), compare=not video))
    return out


def read_threads(post, slot, net, factories):
    client = (factories or {}).get("threads", P.Threads)()
    try:
        got = client.call("GET", str(slot["id"]), {"fields": "media_type,media_url,thumbnail_url,permalink,children{media_type,media_url,thumbnail_url}"})
    except Exception as e:  # noqa: BLE001
        _meta_error(e)
    kind = (got.get("media_type") or "").upper()
    if kind == "TEXT_POST":
        return []  # a text post carries no media: nothing to read back
    items = (got.get("children") or {}).get("data") or [got]
    out = []
    for i, it in enumerate(items):
        video = (it.get("media_type") or "").upper() == "VIDEO"
        url = it.get("thumbnail_url") if video else it.get("media_url")
        if not url:
            raise Unreadable(f"threads item {i + 1} has no {'thumbnail_url' if video else 'media_url'}")
        out.append(Asset(f"threads image {i + 1}", url, net.get(url), "feed", () if video else (post.get("cards") or []), compare=not video))
    return out


def read_facebook(post, slot, net, factories):
    client = (factories or {}).get("facebook", P.Facebook)()
    try:
        tok = client.page_token()
        got = client.form("GET", f"{client.host}/{client.version}/{slot['id']}",
                          {"fields": "full_picture,attachments{media_type,media{image{src}},subattachments{media{image{src}}}}",
                           "access_token": tok}, "facebook GET post")
    except Exception as e:  # noqa: BLE001
        _meta_error(e)
    urls = []
    for att in (got.get("attachments") or {}).get("data") or []:
        subs = (att.get("subattachments") or {}).get("data") or []
        for it in (subs or [att]):
            src = (((it.get("media") or {}).get("image")) or {}).get("src")
            if src:
                urls.append(src)
    if not urls and got.get("full_picture"):
        urls = [got["full_picture"]]
    if not urls:
        if slot.get("format") == "link":
            return []  # a link post's preview is Facebook's own scrape of the page: the og:image check covers it
        raise Unreadable("facebook post has no picture")
    link = slot.get("format") == "link"
    return [Asset(f"facebook image {i + 1}", u, net.get(u), "link" if link else "feed", () if link else (post.get("cards") or []))
            for i, u in enumerate(urls)]


def read_bluesky(post, slot, net, factories=None):
    host = os.environ.get("BSKY_APPVIEW", "https://public.api.bsky.app")
    got = net.json(f"{host}/xrpc/app.bsky.feed.getPosts?" + urllib.parse.urlencode({"uris": slot["id"]}))
    posts = got.get("posts") or []
    if not posts:
        raise Gone("the AppView lists no post")
    emb = posts[0].get("embed") or {}
    if "media" in emb:                       # recordWithMedia
        emb = emb["media"]
    typ = emb.get("$type", "")
    if typ.startswith("app.bsky.embed.images"):
        # an image post carries the article's 1200x630 share image (platforms.post_image), not the 4:5 card: judged like the link card's
        # thumb, which is the same image. Compared with the card it differed by design, and the copy of a good post was deleted
        # (2026-12-11-0455-1, 11 Dec 2026)
        def share(im):
            r = im.get("aspectRatio") or {}
            return bool(r.get("width") and r.get("height") and r["width"] / r["height"] > 1.3)
        return [Asset(f"bluesky image {i + 1}", im.get("fullsize") or im.get("thumb"),
                      net.get(im.get("fullsize") or im.get("thumb")), *(("link", ()) if share(im) else ("feed", post.get("cards") or [])))
                for i, im in enumerate(emb.get("images") or [])]
    if typ.startswith("app.bsky.embed.external"):
        thumb = (emb.get("external") or {}).get("thumb")
        if not thumb:
            return []  # a link card without a thumbnail is by design for a card with no photo
        return [Asset("bluesky link card", thumb, net.get(thumb), "link", ())]
    if typ.startswith("app.bsky.embed.video"):
        thumb = emb.get("thumbnail")
        return [Asset("bluesky video thumbnail", thumb, net.get(thumb), "frame", (), compare=False)] if thumb else []
    return []


TG_BG = re.compile(r"background-image:\s*url\(['\"]?([^'\")]+)['\"]?\)")


def parse_telegram(html):
    """{"error": bool, "photo": url, "video": url, "link": url} from the embed page of one channel message."""
    out = {"error": "tgme_widget_message_error" in html or "Post not found" in html, "photo": "", "video": "", "link": ""}
    for key, cls in (("photo", "tgme_widget_message_photo_wrap"), ("video", "tgme_widget_message_video_thumb"),
                     ("link", "link_preview_image")):
        m = re.search(r'class="[^"]*' + cls + r'[^"]*"[^>]*style="([^"]*)"', html)
        b = TG_BG.search(m.group(1)) if m else None
        out[key] = b.group(1) if b else ""
    return out


def read_telegram(post, slot, net, factories=None):
    url = slot.get("url") or ""
    if not url:
        raise Unreadable("no permalink recorded")
    page = parse_telegram(net.get(url + ("&" if "?" in url else "?") + "embed=1&mode=tme").decode("utf-8", "replace"))
    if page["error"]:
        raise Gone("Telegram: post not found")
    if page["photo"]:
        return [Asset("telegram photo", page["photo"], net.get(page["photo"]), "feed", post.get("cards") or [])]
    if page["video"]:
        return [Asset("telegram video thumbnail", page["video"], net.get(page["video"]), "frame", (), compare=False)]
    if page["link"]:
        return [Asset("telegram link preview", page["link"], net.get(page["link"]), "link", ())]
    return []  # a text-only message by design (photo_less_text)


def short_crop(img):
    """The 9:16 picture inside a landscape thumbnail: YouTube pillarboxes a vertical video in its 16:9 thumbnails."""
    w, h = img.size
    if w / h <= 1.2:
        return img
    cw = round(h * 9 / 16)
    return img.crop(((w - cw) // 2, 0, (w + cw) // 2, h))


def read_youtube(post, rec, net, factories=None):
    vid = rec.get("video_id") or ""
    if not vid:
        raise Unreadable("no video id recorded")
    try:
        net.get("https://www.youtube.com/oembed?" + urllib.parse.urlencode({"url": f"https://www.youtube.com/watch?v={vid}", "format": "json"}))
    except Gone:
        raise Gone("YouTube: oEmbed says the video is gone or private") from None
    out = []
    for label, name in (("thumbnail", "maxresdefault"), ("frame 25%", "1"), ("frame 50%", "2"), ("frame 75%", "3")):
        try:
            raw = net.get(f"https://i.ytimg.com/vi/{vid}/{name}.jpg")
        except Gone:
            if name != "maxresdefault":
                continue
            raw = net.get(f"https://i.ytimg.com/vi/{vid}/hqdefault.jpg")
        out.append(Asset(f"youtube {label}", f"https://i.ytimg.com/vi/{vid}/{name}.jpg", raw, "frame", (), compare=False))
    return out


class _Meta(HTMLParser):
    def __init__(self):
        super().__init__()
        self.og = {}

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "meta" and (a.get("property") or "").startswith("og:") and a.get("content"):
            self.og.setdefault(a["property"], a["content"])


def read_og(post, net, factories=None):
    try:
        page = net.get(desk.story_url(post["id"])).decode("utf-8", "replace")
    except Gone:
        raise Unreadable("the article page is not on the site yet") from None  # the site build trails the post: retried, not gone
    p = _Meta()
    p.feed(page)
    url = p.og.get("og:image")
    if not url:
        raise Unreadable("the article page has no og:image")
    try:
        raw = net.get(url)
    except Gone:
        raise Unreadable("the og:image file is not served yet") from None
    return [Asset("og:image", url, raw, "link", (), compare=False)]


# ------------------------------------------------------------------ what each copy must be

class Refs:
    """The rendered files of a post: media/<id>/<name> in a checkout, else the media branch over HTTP. None when gone (the media
    branch is pruned by age)."""

    def __init__(self, net):
        self.net, self.cache = net, {}

    def get(self, post, name):
        key = (post["id"], name)
        if key not in self.cache:
            local = desk.MEDIA / post["id"] / name
            try:
                self.cache[key] = local.read_bytes() if local.exists() else self.net.get(desk.media_url(post["id"], name))
            except (Gone, Unreadable, OSError):
                self.cache[key] = None
        return self.cache[key]

    def best(self, post, names, raw):
        """The rendered file nearest to this live image (slide order is not assumed): (name, bytes) or (None, None)."""
        img, best = decode(raw), (None, None, 999)
        h = dhash(img)
        for n in names:
            ref = self.get(post, n)
            if ref:
                try:
                    d = distance(h, dhash(decode(ref)))
                except Unreadable:
                    continue
                if d < best[2]:
                    best = (n, ref, d)
        return best[0], best[1]


def check_copy(post, platform, slot, net, refs, factories, c, published):
    """(status, findings, infos, detail) for one platform copy. status: ok, flaw, unreadable, gone."""
    layout, stamped = post.get("layout") or "", int(post.get("render_version") or 0)
    try:
        if platform == "instagram":
            assets = read_instagram(post, slot["id"], net, factories)
        elif platform == "threads":
            assets = read_threads(post, slot, net, factories)
        elif platform == "facebook":
            assets = read_facebook(post, slot, net, factories)
        elif platform == "bluesky":
            assets = read_bluesky(post, slot, net, factories)
        elif platform == "telegram":
            assets = read_telegram(post, slot, net, factories)
        elif platform == "youtube":
            assets = read_youtube(post, slot, net, factories)
        elif platform == "og":
            assets = read_og(post, net, factories)
        else:
            return "skipped", [], [], f"no reader for {platform}"
    except Gone as e:
        return "gone", [], [], str(e)
    except Unreadable as e:
        return "unreadable", [], [], str(e)
    findings, infos = [], []
    for a in assets:
        try:
            ref_raw = None
            if a.compare and a.ref_names:
                _, ref_raw = refs.best(post, a.ref_names, a.raw)
            raw = a.raw
            if a.fmt == "frame" and a.label.startswith("youtube"):
                im = short_crop(decode(raw))
                buf = io.BytesIO()
                im.save(buf, "JPEG", quality=92)
                raw = buf.getvalue()
            got, info = judge_image(raw, ref_raw, a.fmt, layout, stamped, published, a.label, c)
        except Unreadable as e:
            return "unreadable", [], infos, str(e)
        infos.append({**info, "had_reference": bool(ref_raw)})
        findings += [{**f, "asset": a.label} for f in got]
    if not assets:
        return "ok", [], [], "no media to read back (text post or link preview)"
    flaws = [f for f in findings if f["severity"] == "flaw"]
    return ("flaw" if flaws else "ok"), findings, infos, ""


# ------------------------------------------------------------------ state

def _state():
    st = desk._load(desk.STATE / STATE_FILE, {})
    for k, v in (("checked", {}), ("open", {}), ("actions", []), ("runs", [])):
        st.setdefault(k, v)
    return st


def _stamp(text):
    return desk._stamp(text or "")


def acting(st, t, c=None):
    """Whether this run may delete and send again: switched on, `act`, and past the report-only period."""
    c = c or cfg()
    started = _stamp(st.get("started"))
    return bool(c["act"] and started and t - started >= timedelta(hours=c["report_hours"]))


def actions_24h(st, t):
    cut = (t - timedelta(hours=24)).isoformat()
    return [a for a in st.get("actions") or [] if (a.get("at") or "") > cut]


def candidates(rows, t, st, c=None):
    """[(post, path, platform, slot, sent_at, key)]: copies sent inside the window that no run has settled, oldest first."""
    c = c or cfg()
    lo, hi = t - timedelta(hours=c["window_hours"]), t - timedelta(minutes=c["settle_minutes"])
    shorts = (desk._load(desk.STATE / "shorts.json", {}).get("attempted") or {})
    out = []
    for post, path in rows:
        pid = post.get("id")
        if not pid or post.get("status") not in ("published", "web"):
            continue
        sent = []

        def add(name, slot, at):
            at = _stamp(at)
            if at and lo <= at <= hi:
                key = f"{pid}|{name}|{slot.get('id')}"
                sent.append((name, slot, at, key))
        for name, slot in (post.get("platforms") or {}).items():
            if isinstance(slot, dict) and slot.get("id") and not slot.get("removed"):
                add(name, slot, slot.get("at"))
        if post.get("media_id") and post.get("status") == "published" and not (post.get("takedown") or {}).get("state") == "done":
            add("instagram", {"id": post["media_id"], "url": post.get("permalink", "")}, post.get("published"))
        rec = shorts.get(pid) or {}
        if rec.get("video_id"):
            add("youtube", rec, rec.get("at"))
        if sent:  # the article page's og:image, once a platform has carried the post
            first = min(s[2] for s in sent)
            add("og", {"id": pid}, first.isoformat())
        out += [(post, path, n, s, a, k) for n, s, a, k in sent]
    out = [x for x in out if (st["checked"].get(x[5]) or {}).get("status") not in FINAL]
    return sorted(out, key=lambda x: x[4])


# ------------------------------------------------------------------ taking a copy down and sending it again

def youtube_delete(video_id, http=None):
    """videos.delete (developers.google.com/youtube/v3/docs/videos/delete): needs a scope the upload-only token does not have."""
    from . import shorts
    http = http or shorts._http
    token = shorts.access_token(http)
    code, _, body = http("DELETE", "https://www.googleapis.com/youtube/v3/videos?" + urllib.parse.urlencode({"id": video_id}),
                         {"Authorization": f"Bearer {token}"})
    if code != 204:
        raise P.PlatformError(f"videos.delete refused ({code}): {body[:120]!r}")
    return True


def take_down(post, path, platform, slot, st, c, factories, net, t):
    """Deletes one live copy. Returns (state, line); state: deleted, manual or failed. The post record is written."""
    from . import withdraw
    now = t.isoformat(timespec="seconds")
    pid = post["id"]
    if platform == "instagram":
        from . import instagram
        client = (factories or {}).get("instagram", instagram.Client)()
        state, lines = withdraw.instagram_takedown(post, client, now=t)
        desk._save(path, post)
        return ("deleted" if state == "done" else "manual"), "; ".join(lines)[:300]
    if platform == "youtube":
        if c["youtube_delete"]:
            try:
                youtube_delete(slot["video_id"])
                return "deleted", f"YouTube video {slot['video_id']} deleted"
            except Exception as e:  # noqa: BLE001
                return "manual", f"videos.delete failed ({str(e)[:100]}); delete it in YouTube Studio: {slot.get('url', '')}"
        return "manual", f"delete the Short in YouTube Studio ({slot.get('url', '')}); the token is upload-only by design"
    if platform == "og":
        return "manual", "the article page's og:image cannot be taken down; the site build must redraw it"
    try:
        client = (factories or P.CLIENTS)[platform]()
        if not withdraw._delete(platform, str(slot["id"]), client):
            raise P.PlatformError("the platform did not confirm the delete")
        verdict, detail = withdraw.verify_gone(platform, str(slot["id"]), slot.get("url", ""))
        if verdict == "up":
            return "failed", f"delete confirmed but the copy is still readable: {detail}"
        reply = (slot.get("reply") or {}).get("id")
        if reply and platform == "threads":
            try:
                withdraw._delete("threads", str(reply), client)
            except Exception:  # noqa: BLE001  the reply is orphaned, the post is down
                pass
    except Exception as e:  # noqa: BLE001
        return "failed", str(e)[:200]
    lv = post.setdefault("live_verify", {})
    lv.setdefault("replaced", {}).setdefault(platform, []).append({**slot, "removed": now, "removal": verdict})
    (post.get("platforms") or {}).pop(platform, None)
    desk._save(path, post)
    return "deleted", f"deleted ({verdict}: {detail})"


def resend(post, path, platform, factories, t):
    """Sends the post again once, through the same path as the first send (desk.cross_post), from the rendered media. Returns a line."""
    lv = post.setdefault("live_verify", {})
    if platform not in P.NAMES:
        return "no re-send for this platform"
    if int((lv.get("resent") or {}).get(platform, 0)) >= 1:
        return "already re-sent once: not again"
    lv.setdefault("resent", {})[platform] = 1  # counted before the send: a send that fails is not retried by the next run
    desk._save(path, post)
    desk.cross_post(post, path, factories, names=[platform])
    new = (post.get("platforms") or {}).get(platform) or {}
    return f"sent again: {new.get('url') or 'not sent now (the desk held it: ' + str(new.get('skipped') or 'spacing') + ')'}"


def act(post, path, platform, slot, res, st, c, factories, net, t):
    """Delete and send again, or hand the owner the step. Records the action. Returns the open-record state."""
    status, line = take_down(post, path, platform, slot, st, c, factories, net, t)
    rec = {"at": t.isoformat(timespec="seconds"), "post": post["id"], "platform": platform, "delete": status, "detail": line[:300]}
    resent = ""
    if status == "deleted" and platform in P.NAMES:
        source_bad = any(f["code"] == "old_design" and "rendered file has it too" in f["detail"] for f in res["findings"])
        if source_bad:
            resent = "not sent again: the rendered file is flawed too"
        else:
            try:
                resent = resend(post, path, platform, factories, t)
            except Exception as e:  # noqa: BLE001
                resent = f"re-send failed: {str(e)[:160]}"
    rec["resend"] = resent
    st["actions"] = (st.get("actions") or [])[-40:] + [rec]
    print(f"live verify: {post['id']} {platform}: {status}: {line}" + (f"; {resent}" if resent else ""))
    return {"deleted": "deleted", "manual": "manual", "failed": "failed"}[status], rec


# ------------------------------------------------------------------ the run

def codes(findings):
    return sorted({f["code"] for f in findings if f["severity"] == "flaw"})


def run(dry=False, factories=None, net=None, t=None, rows=None, only=None):
    """One pass over the copies sent in the window. Returns a summary dict, or None when the switch is off."""
    if not enabled():
        return None
    c = cfg()
    t = t or desk.now()
    st = _state()
    st.setdefault("started", t.isoformat(timespec="seconds"))
    net = net or Net()
    refs = Refs(net)
    allowed = acting(st, t, c) and not dry
    rows = rows if rows is not None else desk.posts()
    todo = [x for x in candidates(rows, t, st, c) if not only or x[0]["id"] == only][:c["max_per_run"]]
    summary = {"looked": 0, "ok": 0, "flaw": 0, "unreadable": 0, "gone": 0, "acted": 0, "mode": "act" if allowed else "report"}
    meta_off = meta_paused()
    for post, path, platform, slot, sent, key in todo:
        if platform in ("instagram", "threads", "facebook") and meta_off:
            continue  # the Meta pause: nothing is read or deleted, and the copy is looked at when it lifts
        prev = st["checked"].get(key) or {}
        status, findings, infos, detail = check_copy(post, platform, slot, net, refs, factories, c, sent.isoformat())
        if status == "unreadable" and platform in ("instagram", "threads", "facebook") and USAGE.search(detail):
            meta_off = True  # a rate limit answer: no more Meta reads this run
        summary["looked"] += 1
        rec = {"post": post["id"], "platform": platform, "at": t.isoformat(timespec="seconds"), "sent": sent.isoformat(timespec="seconds"),
               "findings": [{k: f[k] for k in ("code", "detail", "severity", "asset")} for f in findings][:12],
               "assets": infos[:6]}
        if status == "unreadable":
            tries = int(prev.get("tries", 0)) + 1
            rec.update(status="unverified" if tries >= c["tries"] else "retry", tries=tries, detail=detail[:200])
            summary["unreadable"] += 1
        elif status == "gone":
            rec.update(status="gone", detail=detail[:200])
            summary["gone"] += 1
        elif status == "flaw":
            summary["flaw"] += 1
            rec.update(status="flaw", detail="; ".join(f"{f['asset']}: {f['detail']}" for f in findings if f["severity"] == "flaw")[:400])
            open_key = f"{post['id']}|{platform}"
            st["open"][open_key] = {"post": post["id"], "platform": platform, "since": (st["open"].get(open_key) or {}).get("since") or rec["at"],
                                    "codes": codes(findings), "detail": rec["detail"], "state": "flawed", "url": slot.get("url", "")}
            if allowed and len(actions_24h(st, t)) >= c["max_actions"]:
                st["open"][open_key]["state"] = "breaker"
                rec["action"] = f"not acted: {c['max_actions']} actions already in 24 h"
            elif allowed:
                state, arec = act(post, path, platform, slot, {"findings": findings}, st, c, factories, net, t)
                st["open"][open_key]["state"] = state
                st["open"][open_key]["action"] = arec["detail"]
                rec["action"] = f"{state}: {arec['detail']}"
                summary["acted"] += 1
            else:
                rec["action"] = "report only"
        else:
            rec.update(status="ok", detail=detail[:200])
            summary["ok"] += 1
            st["open"].pop(f"{post['id']}|{platform}", None)
        st["checked"][key] = rec
        if status == "flaw":
            print(f"live verify: FLAW {post['id']} {platform}: {rec['detail'][:220]} [{rec['action']}]")
    settle_failed(st, t, rows)
    _prune(st, t, c)
    st["runs"] = (st.get("runs") or [])[-19:] + [{"at": t.isoformat(timespec="seconds"), **{k: summary[k] for k in ("looked", "ok", "flaw", "unreadable", "acted")},
                                                   "mode": summary["mode"]}]
    st["last_run"] = t.isoformat(timespec="seconds")
    desk._save(desk.STATE / STATE_FILE, st)
    print(f"live verify ({summary['mode']}): {summary['looked']} copies read, {summary['ok']} ok, {summary['flaw']} flawed, "
          f"{summary['unreadable']} unreadable, {summary['acted']} acted on")
    return summary


def settle_failed(st, t, rows, gone=None):
    """Close a failed delete that has since gone through. A platform can confirm a delete while its read side still
    serves the copy for a while (Bluesky's AppView, 11 Dec 2026: 2026-12-11-0455-1 stayed "failed" and on the health
    page for a day and a half after the record was gone). Each run asks again; only an answer of "gone" closes it."""
    from . import withdraw
    gone = gone or withdraw.verify_gone
    by_id = {p.get("id"): p for p, *_ in ((r if isinstance(r, tuple) else (r,)) for r in rows)}
    for key, v in list(st.get("open", {}).items()):
        if v.get("state") != "failed" or "still readable" not in (v.get("action") or ""):
            continue
        slot = ((by_id.get(v["post"]) or {}).get("platforms") or {}).get(v["platform"]) or {}
        pid = str(slot.get("id") or "")
        if not pid:
            continue
        try:
            verdict, detail = gone(v["platform"], pid, slot.get("url", ""))
        except Exception:  # noqa: BLE001  asked again next run
            continue
        if verdict == "gone":
            st["open"].pop(key)
            st.setdefault("actions", []).append({"at": t.isoformat(timespec="seconds"), "post": v["post"], "platform": v["platform"],
                                                 "delete": "settled", "detail": detail[:200]})
            print(f"live verify: {v['post']} {v['platform']}: the earlier delete went through ({detail[:80]})")


def _prune(st, t, c):
    cut = (t - timedelta(days=c["keep_days"])).isoformat()
    st["checked"] = {k: v for k, v in st["checked"].items() if (v.get("sent") or v.get("at") or "") > cut}
    st["open"] = {k: v for k, v in st["open"].items() if v.get("state") in ("manual", "flawed", "breaker", "failed") and (v.get("since") or "") > cut}
    st["actions"] = [a for a in st.get("actions") or [] if (a.get("at") or "") > cut]


# ------------------------------------------------------------------ the health issue

def alarms(rows, t):
    """[(key, message)] for liveness.problems: a flaw still live (or a takedown that waits for the owner), the 24 h brake, and a
    verifier that stopped running."""
    if not enabled():
        return []
    st = _state()
    c = cfg()
    out = []
    by_id = {p.get("id"): p for p in rows}

    def down(v):
        """The owner did the manual step (withdraw --confirmed marks the takedown done) or the post was withdrawn."""
        p = by_id.get(v["post"]) or {}
        return p.get("status") == "deleted" or (p.get("takedown") or {}).get("state") == "done"
    flawed = [v for v in st.get("open", {}).values() if v.get("state") in ("flawed", "manual", "failed", "breaker") and not down(v)]
    if flawed:
        mode = "report only" if not acting(st, t, c) else "enforcing"
        out.append(("live-verify-flaw", f"The live check found {len(flawed)} copy{'ies' if len(flawed) != 1 else ''} on a platform that does not match what "
                    f"the desk rendered or shows the old design ({mode}): " + "; ".join(
                        f"{v['post']} on {v['platform']} ({', '.join(v.get('codes') or [])}, {v.get('state')}): {(v.get('action') or v.get('detail') or '')[:120]}"
                        for v in flawed[:3]) + (f"; and {len(flawed) - 3} more" if len(flawed) > 3 else "") + ". Trace: state/liveverify.json."))
    if len(actions_24h(st, t)) >= c["max_actions"]:
        out.append(("live-verify-brake", f"The live check has taken {c['max_actions']} copies down in 24 hours and stopped acting: a fault in the check is likelier "
                    "than that many bad posts. Read state/liveverify.json before it is let to continue."))
    last = _stamp(st.get("last_run"))
    started = _stamp(st.get("started"))
    if started and (not last or t - last > timedelta(hours=3)) and t - started > timedelta(hours=3) and 8 <= t.hour < 22:
        out.append(("live-verify-stale", f"The live check has not run since {last:%Y-%m-%d %H:%M} UTC." if last else "The live check never ran."))
    unverified = [k for k, v in st.get("checked", {}).items() if v.get("status") == "unverified"]
    if len(unverified) >= 3:
        out.append(("live-verify-unreadable", f"{len(unverified)} platform copies could not be read back in {c['tries']} tries (e.g. {unverified[0]}); "
                    "nothing was verified or deleted for them."))
    return out
