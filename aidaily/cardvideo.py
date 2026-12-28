"""Video cards: the post's own photo card with the photo moving full-bleed behind the same text.

The card is templates.card() unchanged in look; only its photo is replaced. The text layers are shot once by
headless Chrome on a transparent ground (templates.card(motion=True)), and ffmpeg does the rest: an authored camera
move on the still photo (a slow push toward the focal point with a slight drift), then the meta line, the headline
and the logo chips settle in over the first second. Five Chrome shots and one ffmpeg pass take seconds, where a
frame-by-frame Chrome render takes minutes.

Two shapes from the same template:
  card  1080x1350, the first child of the carousel (media_type=VIDEO, is_carousel_item); the detail slide follows
  reel  1080x1920, a Reel (media_type=REELS), the text kept clear of the bands Instagram draws its own UI over

No footage, no generated imagery: the only picture is the post's own licensed photo, under CC0, CC BY or public
domain (video.photo_ok). The camera move is ours; nothing is added to the photo.
"""
import json
import re
import shutil
import subprocess
import tempfile
import urllib.parse
from pathlib import Path

from . import render as R
from . import templates as T
from . import video as V

W, FPS, SECONDS = 1080, 30, 8.0
HEIGHT = {"card": 1350, "reel": 1920}
SS = 2  # the camera works on a 2x canvas so a move of a fraction of a pixel per frame does not stair-step
# a push of 7% over 8 s reads as a camera move; 12% and over starts to look like a zoom effect
PUSH = 0.07
ENCODE = ["-c:v", "libx264", "-profile:v", "high", "-preset", "slow", "-crf", "18", "-maxrate", "8M", "-bufsize", "16M",
          "-g", "60", "-keyint_min", "60", "-sc_threshold", "0", "-flags", "+cgop", "-pix_fmt", "yuv420p",
          "-color_range", "tv", "-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709",
          "-c:a", "aac", "-b:a", "128k", "-ar", "48000", "-ac", "2",
          "-movflags", "+faststart", "-use_editlist", "0"]
LAYERS = ("base", "meta", "head", "chips")
# (layer, start s, duration s, rise px): everything readable by 0.8 s, inside the first-three-seconds window
REVEAL = {"meta": (0.0, 0.35, 14), "head": (0.08, 0.50, 30), "chips": (0.35, 0.40, 0)}


def photo_path(story):
    uri = (story.get("_assets") or {}).get("photo", "")
    if not uri.startswith("file://"):
        return None
    p = Path(urllib.parse.unquote(urllib.parse.urlparse(uri).path))
    return p if p.exists() else None


def eligible(story, footage=False):
    """Why this story cannot be a video card, or "" when it can. A video needs the photo layout, a local photo file
    and a licence that allows an adaptation the platform can sublicense. footage: a licensed clip is the picture (broll), so
    the story needs no photo of its own: the clip's licence was read when it was picked (broll.still_ok)."""
    if footage:
        return ""
    if T.layout(story) != "photo":
        return "no photo layout"
    if not photo_path(story):
        return "photo file missing"
    if not V.photo_ok({"credit": (story.get("_assets") or {}).get("credit", "")}):
        return "photo licence does not allow an edited video (share-alike, no-derivatives or non-commercial)"
    return ""


def focus(story):
    """The point the camera moves toward, as fractions of the photo's width and height. The face agent's focal point
    (`focus` on the story or its assets) when present; else the card's own crop point: a person's head sits high."""
    f = story.get("focus") or (story.get("_assets") or {}).get("focus")
    if isinstance(f, dict):
        f = (f.get("x"), f.get("y"))
    try:
        x, y = float(f[0]), float(f[1])
        if 0 <= x <= 1 and 0 <= y <= 1:
            return x, y
    except (TypeError, ValueError, IndexError):
        pass
    return (0.5, 0.25) if story.get("person") else (0.5, 0.5)


def probe_size(path):
    out = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=width,height",
                          "-of", "json", str(path)], capture_output=True, text=True, check=True).stdout
    s = json.loads(out)["streams"][0]
    return int(s["width"]), int(s["height"])


def camera(src_w, src_h, h, fx, fy, seconds=SECONDS, push=PUSH, origin=None):
    """The ffmpeg filter chain that turns the still into the moving background, on input 0.

    The photo is cropped to the canvas aspect around the focal point (as the still card crops it) and scaled to a
    canvas SS times the output. A window then narrows by `push` and its centre travels a third of the way toward the
    focal point. The `perspective` filter samples the window with sub-pixel precision; zoompan rounds its window to
    whole pixels and judders when the move is slower than a pixel a frame, which a calm push always is. The move
    is one straight line at one speed: an eased push rushes and then stalls (owner, 10 Dec 2026)."""
    cw, ch = W * SS, h * SS
    n = int(round(seconds * FPS))
    # the largest canvas-aspect crop of the photo, centred on the focal point as far as the photo allows
    aw = min(src_w, src_h * cw / ch)
    ah = aw * ch / cw
    ax = min(max(fx * src_w - aw / 2, 0), src_w - aw)
    ay = min(max(fy * src_h - ah / 2, 0), src_h - ah)
    if origin:   # the framing of the still cover (object-position shares): the head stands where the words leave room for it
        ax, ay = (src_w - aw) * origin[0], (src_h - ah) * origin[1]
    r = cw / aw
    # the focal point in canvas coordinates, and where the window's centre ends: a third of the way to it
    dx = ((fx * src_w - ax) * r - cw / 2) / 3
    dy = ((fy * src_h - ay) * r - ch / 2) / 3
    ww, wh = cw / (1 + push), ch / (1 + push)   # the last window; the first is the whole canvas
    ex = max(0, min(cw - ww, cw / 2 + dx - ww / 2))
    ey = max(0, min(ch - wh, ch / 2 + dy - wh / 2))
    p = f"in/{n - 1}"
    x0, x1 = f"({ex:.3f}*{p})", f"({cw}-{cw - ex - ww:.3f}*{p})"
    y0, y1 = f"({ey:.3f}*{p})", f"({ch}-{ch - ey - wh:.3f}*{p})"
    return (f"[0:v]crop={int(aw)}:{int(ah)}:{int(ax)}:{int(ay)},scale={cw}:{ch}:flags=lanczos,setsar=1,fps={FPS},"
            f"perspective=x0='{x0}':y0='{y0}':x1='{x1}':y1='{y0}':x2='{x0}':y2='{y1}':x3='{x1}':y3='{y1}'"
            f":interpolation=cubic:eval=frame,scale={W}:{h}:flags=lanczos,format=rgba[bg]")


def layer_html(story, shape, only, room=0):
    """The card's text in one layer: every other part hidden (visibility keeps the layout, so the layers line up).
    room: the px the photo is let down; the base layer then fades the photo in from black below it, as the still's mask does."""
    html_ = T.card(story, motion=True, height=HEIGHT[shape])
    parts = {"base": (".c-meta", ".c-head", ".c-chips"), "meta": (".c-grad", ".c-head", ".c-chips", ".c-foot"),
             "head": (".c-grad", ".c-meta", ".c-chips", ".c-foot"), "chips": (".c-grad", ".c-meta", ".c-head", ".c-foot"),
             "foot": (".c-grad", ".c-meta", ".c-head", ".c-chips")}[only]
    css = ",".join(parts) + "{visibility:hidden}"
    # the credit line is set at 16 px for the still card; on a moving video in a phone feed that does not read (QA,
    # 2026-11-27), so the video layers set it at 22 px
    css += '.c-foot div[style*="font-size:16px"]{font-size:22px!important}'
    top = (f'<div style="position:absolute;left:0;right:0;top:0;height:{room * 1.9:.0f}px;'
           f'background:linear-gradient(to bottom,#000 {room}px,rgba(0,0,0,0))"></div>') if room and only == "base" else ""
    return html_.replace("</body>", f"{top}<style>{css}</style></body>")


def shoot_layer(html_text, png, w, h):
    """render.shoot() on a transparent ground."""
    with tempfile.NamedTemporaryFile("w", suffix=".html", delete=False) as f:
        f.write(html_text)
    try:
        R.chrome(["--hide-scrollbars", f"--window-size={w},{h}", "--default-background-color=00000000",
                  "--virtual-time-budget=6000", f"--screenshot={png}", f"file://{f.name}"], out=png)
    finally:
        Path(f.name).unlink(missing_ok=True)


def reveal(name, idx):
    """Overlay of layer input idx onto the running picture: an alpha fade and a rise, both easing out."""
    t0, d, rise = REVEAL[name]
    p = f"min(max((t-{t0})/{d},0),1)"
    fade = f"format=rgba,fade=t=in:st={t0}:d={d}:alpha=1"
    y = f"{rise}*pow(1-{p},3)" if rise else "0"
    return fade, y


def with_footage(story, clip):
    """The story as the footage card shows it: the clip's label and credit in place of the photo's (the photo is not
    on screen, so its credit would name the wrong work)."""
    from . import broll
    a = dict(story.get("_assets") or {}, credit=broll.credit(clip))
    return dict(story, _assets=a, _footage=True)   # no logo is drawn beside a person who is not in the clip


def reel_focus(story):
    """(fx, fy, is_face, head) for the Reel: a pinned point first, else focus.py on the photo itself (the head it finds
    in a photo of a named person, or the framing prior), so the text can be kept off the face. head: the found head's
    height as a share of the photo's height, or None when no head was measured (pinned, prior or a scene)."""
    pinned = story.get("focus") or (story.get("_assets") or {}).get("focus")
    if pinned:
        fx, fy = focus(story)
        return fx, fy, True, None
    from . import focus as F
    a = story.get("_assets") or {}
    src = photo_path(story)
    post = {"person": story.get("person", ""), "photo_file": a.get("file", "")}
    (fx, fy), face = F.for_post(post, src)
    head = None
    size = probe_size(src)
    # the detector runs on every photo, not only stories that name a person: a model at a company's event is a face
    # too (the Musinsa Reel, 2026-11-27). A false find only removes layouts, it never puts text on a face.
    found = F.detect_face(src, size)
    if found:  # a head is about 1.35 times as tall as it is wide, hair to chin
        head = min(found[2] * size[0] * 1.35 / size[1], 1.0)
        if not face:
            fx, fy, face = found[0], found[1], True
    return fx, fy, face, head


FITTING_KINDS = ("person", "company", "place", "name")


def photo_fits(story):
    """The photo shows what the story is about: the person, the company, the place, or a vetted view of a place the
    story names. A generic archive scene (a factory floor under an election headline) does not, and the Reel then
    goes without it, as the feed cards do (feedlayouts.fits, 2026-11-27)."""
    a = story.get("_assets") or {}
    if a.get("kind") in FITTING_KINDS:
        return True
    from . import feedlayouts as FL
    text = " ".join([story.get("headline") or story.get("title") or "", story.get("dek", ""), story.get("body", "") or ""])
    try:
        return FL._place_scene(a.get("file", ""), text)
    except Exception:  # noqa: BLE001  no scene data: keep the photo rather than fail the render
        return True


def reel_layout(story, seed, footage=False, avoid=None):
    """The Reel's layout (reelcard.LAYOUTS): one whose text stays off the subject, not the last Reel's when another
    fits; "plain" (type on black) when the photo does not fit the story. Archive footage is picked by subject
    (broll.pick), so it always counts as fitting."""
    from . import reelcard as RC
    if footage:
        return RC.pick(seed, RC.allowed(None, None, False), avoid)
    if not photo_fits(story):
        return "plain"
    fx, fy, face, head = reel_focus(story)
    src = photo_path(story)
    return RC.pick(seed, RC.allowed(probe_size(src), (fx, fy), face, src, head), avoid)


def reel_seconds(story):
    from . import reelcard as RC
    return RC.plan(story)[1]


def build(story, out_mp4, shape="card", seconds=SECONDS, footage=None, layout=None, cover_html=None):
    """Render one video card. Returns the output path; raises when ffmpeg or Chrome fail. footage: a local clip file
    (broll.fetch) that replaces the moving photo; the story must already carry its credit (with_footage).
    A reel with a `layout` is the sequenced 9:16 card (build_reel); its length comes from its plan, not `seconds`."""
    why = eligible(story, footage=bool(footage))
    if why:
        raise ValueError(why)
    if not shutil.which("ffmpeg"):
        raise RuntimeError("ffmpeg not found")
    if shape == "reel" and layout:
        return build_reel(story, out_mp4, layout, footage, cover_html)
    h = HEIGHT[shape]
    src = photo_path(story)
    sw, sh = probe_size(src) if src else (None, None)   # a clip is the picture: the story may have no photo
    fx, fy = focus(story)
    origin, room = None, 0
    if not footage:
        if shape == "card":
            from . import cards
            origin, room = cards.video_origin(story), cards.let_down(story)
        else:
            from . import reelcard as RC
            rfx, rfy, rface, _ = reel_focus(story)
            origin = RC.origin_share(sw, sh, rfx, rfy, rface)
    out_mp4 = Path(out_mp4)
    out_mp4.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        pngs = {}
        for name in LAYERS:
            pngs[name] = Path(tmp) / f"{name}.png"
            shoot_layer(layer_html(story, shape, name, room), pngs[name], W, h)
        if footage:
            cmd = ["ffmpeg", "-y", "-loglevel", "error", "-t", f"{seconds}", "-i", str(footage)]
        else:
            cmd = ["ffmpeg", "-y", "-loglevel", "error", "-loop", "1", "-framerate", str(FPS), "-t", f"{seconds}", "-i", str(src)]
        for name in LAYERS:
            cmd += ["-loop", "1", "-framerate", str(FPS), "-t", f"{seconds}", "-i", str(pngs[name])]
        from . import audio
        cmd += ["-i", str(audio.track(Path(tmp) / "sound.wav", seconds, footage))]
        if footage:
            from . import broll
            chain = [broll.background(*probe_size(footage), W, h, seconds, FPS, path=footage)]
        else:
            chain = [camera(sw, sh, h - room, fx, fy, seconds, origin=origin)]
            if room:
                chain[0] = chain[0].removesuffix("[bg]") + f",pad={W}:{h}:0:{room}:black[bg]"
        chain.append("[1:v]format=rgba[l1];[bg][l1]overlay=0:0:format=auto[v1]")
        last = "v1"
        for i, name in enumerate(LAYERS[1:], start=2):
            fade, y = reveal(name, i)
            chain.append(f"[{i}:v]{fade}[l{i}];[{last}][l{i}]overlay=x=0:y='{y}':format=auto:eval=frame[v{i}]")
            last = f"v{i}"
        chain.append(f"[{last}]scale=out_color_matrix=bt709:out_range=tv:flags=lanczos,format=yuv420p[v]")
        cmd += ["-filter_complex", ";".join(chain), "-map", "[v]", "-map", f"{len(LAYERS) + 1}:a",
                "-t", f"{seconds}", "-r", str(FPS)] + ENCODE + [str(out_mp4)]
        subprocess.run(cmd, check=True, capture_output=True, text=True, timeout=600)
    return out_mp4


LOOP_SECONDS = 0.6  # the cover fades back in over the last 0.6 s, so the last frame flows into the first


def with_cover(pages, cover_html, total=None):
    """The pages with the cover laid on top for its first COVER_SECONDS (an opaque frame, faded out to the video), and,
    given the video's length, faded in again for its last LOOP_SECONDS: the last frame is frame 0, so the loop is
    seamless (algorithms-2026-11-30.md action 6)."""
    if not cover_html:
        return pages
    from . import covers as CO
    tail = [(cover_html, round(total - LOOP_SECONDS, 2), None, "end")] if total and total > CO.COVER_SECONDS + 2 * LOOP_SECONDS else []
    return list(pages) + [(cover_html, 0.0, CO.COVER_SECONDS, "cover")] + tail


def build_gated(story, out_mp4, shape="card", seconds=SECONDS, footage=None, layout=None, cover_html=None):
    """build(), and for a Reel whose frames fail the visual gate, the same Reel set on black ("plain"); a Reel that
    fails that too raises GateFail and the post goes out as stills. Returns (path, layout used)."""
    from . import reelcard as RC
    try:
        return build(story, out_mp4, shape, seconds=seconds, footage=footage, layout=layout, cover_html=cover_html), layout
    except GateFail as e:
        if shape != "reel" or not layout or layout == "plain":
            raise
        # the other place for the words first (the fade falls from the top when it rose from the bottom), then no Reel
        other = next((p for p in RC.PLACES if p != RC.LEGACY.get(layout, layout)), None)
        if other:
            print(f"reel gate failed in {layout} ({str(e)[:160]}); words set {other} instead")
            try:
                return build(story, out_mp4, shape, seconds=seconds, footage=footage, layout=other, cover_html=cover_html), other
            except GateFail as e2:
                e = e2
        print(f"reel gate failed in {other or layout} ({str(e)[:160]}); no picture-led layout passes")
        return build(story, out_mp4, shape, seconds=seconds, footage=footage, layout="plain", cover_html=cover_html), "plain"


def build_reel(story, out_mp4, layout, footage=None, cover_html=None):
    """The sequenced Reel (reelcard): the picture fills its layout's band (the rest black), and the layers come and go
    on the plan's clock: headline, fact, who reported it, end frame."""
    from . import reelcard as RC
    parts, total = RC.plan(story)
    fx, fy, face, _ = reel_focus(story) if not footage else (0.5, 0.5, False, None)
    photo = photo_path(story)
    with tempfile.TemporaryDirectory() as tmp:
        framed = None
        if face and photo and not footage and layout != "plain":
            from . import newsshort as N
            framed = N.face_frame(photo, Path(tmp) / "clear.png", fx=fx)
        if framed:
            # the words stand under the chin, so they are set low whatever the layout asked for
            photo, fx, fy, face, layout = framed[0], 0.5, 0.5, False, "lower"
            if framed[1]:
                story = dict(story, credit=N.credit_with_edit(story.get("credit", ""), True))
        if photo and not footage and layout != "plain":
            from . import newsshort as N
            if framed:
                seen = photo
            else:
                seen = N.frame_of({"path": photo, "fx": fx, "fy": fy}, Path(tmp) / "mark.png")
            x, ink, my = N.mark_place(seen, bool(framed), left=RC.LEFT, right=RC.RIGHT - N.MARK_W, y=RC.MARK_Y, below=1436)
            story = dict(story, _face=bool(framed), _mark=(x, ink, my))
        pages = [(RC.layer(story, layout, name), t_in, t_out, "base" if name == "base" else "end" if name == "end" else "text")
                 for name, t_in, t_out in parts]
        return build_sequence(out_mp4, with_cover(pages, cover_html, total), total, RC.GEO[layout]["band"], photo=photo,
                              focus_xy=(fx, fy), footage=footage, face=face)


class GateFail(ValueError):
    """A frame failed the shared visual gate (gate.py): the caller falls back to a plainer layout or no video."""


def gate_pages(pages):
    """The shared visual gate (gate.py, fmt "reel") on every text page laid over the base page, so a headline that
    runs into the wordmark or the credit on the base is caught, as are text outside x 120-880 / y 250-1500, clipped
    text and credits under 22 px. Raises GateFail with the problems; the end frame is checked on its own."""
    from . import gate as G
    base = next((h for h, *_, k in pages if k == "base"), None)
    bm = G.measure(base, "reel") if base else {"text": [], "chips": [], "credits": [], "clipped": []}
    problems = list(G.layout_problems(bm, "reel"))
    for html_, *_, kind in pages:
        if kind == "base":
            continue
        m = G.measure(html_, "reel")
        if kind in ("end", "cover"):  # opaque full frames: checked on their own
            problems += G.layout_problems(m, "reel")
            continue
        off = len(bm["text"])
        merged = {"text": [dict(t) for t in bm["text"]] + [dict(t, nest=[j + off for j in t.get("nest", [])]) for t in m["text"]],
                  "chips": bm["chips"] + m["chips"], "credits": [], "clipped": m["clipped"]}
        problems += [p for p in G.layout_problems(merged, "reel") if p not in problems]
    if problems:
        raise GateFail("; ".join(dict.fromkeys(problems))[:500])


def gate_frame(mp4, at=1.6):
    """Dead space on one composed frame, once the headline is in (gate.dead_space measures y 250-1500 only)."""
    from . import gate as G
    with tempfile.TemporaryDirectory() as tmp:
        png = Path(tmp) / "f.png"
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-ss", str(at), "-i", str(mp4), "-frames:v", "1", str(png)],
                       check=True, capture_output=True, timeout=60)
        d = G.dead_space(png, "reel")
    if d > G.DEAD:
        raise GateFail(f"empty band {d:.0%} of the frame deep")


def build_sequence(out_mp4, pages, total, band, photo=None, focus_xy=(0.5, 0.5), footage=None, voice=None, gate=True, face=False):
    """A 1080x1920 video of transparent pages over a picture: footage (a clip, held on its last frame when short), else
    the photo with the camera move, else plain black. The picture fills `band` (y0, y1), black around it.
    pages: (html, t_in, t_out, kind); kind "base" is on screen throughout, "text" fades in rising and fades out,
    "end" fades in and stays (an opaque end frame). voice: [(t, audio file)] spoken over the quiet bed (voice.mix).
    Used by the Reel and the YouTube Short."""
    from . import audio
    from . import reelcard as RC
    h = HEIGHT["reel"]
    y0, y1 = band
    bh = y1 - y0
    out_mp4 = Path(out_mp4)
    out_mp4.parent.mkdir(parents=True, exist_ok=True)
    if gate:
        gate_pages(pages)
    with tempfile.TemporaryDirectory() as tmp:
        pngs = []
        for i, (html_, *_rest) in enumerate(pages):
            png = Path(tmp) / f"p{i}.png"
            shoot_layer(html_, png, W, h)
            pngs.append(png)
        cmd = ["ffmpeg", "-y", "-loglevel", "error"]
        if footage:
            cmd += ["-t", f"{total}", "-i", str(footage)]
        elif photo and bh > 0:
            cmd += ["-loop", "1", "-framerate", str(FPS), "-t", f"{total}", "-i", str(photo)]
        else:
            cmd += ["-f", "lavfi", "-t", f"{total}", "-i", f"color=c=black:s={W}x{h}:r={FPS}"]
        for png in pngs:
            cmd += ["-loop", "1", "-framerate", str(FPS), "-t", f"{total}", "-i", str(png)]
        bed = audio.track(Path(tmp) / "sound.wav", total, footage)
        if voice:
            from . import voice as VO
            bed = VO.mix(bed, voice, Path(tmp) / "voiced.wav", total)
        cmd += ["-i", str(bed)]
        if footage:
            from . import broll
            # a clip shorter than the video holds its last frame; the end frame covers the tail anyway
            chain = [broll.background(*probe_size(footage), W, bh, total, FPS, out="[clip]", path=footage),
                     f"[clip]tpad=stop_mode=clone:stop_duration={total},trim=duration={total},setpts=PTS-STARTPTS[cam]"]
        elif photo and bh > 0:
            sw_, sh_ = probe_size(photo)
            origin = RC.origin_share(sw_, sh_, *focus_xy, face, band_h=bh) if bh == h else None
            chain = [camera(sw_, sh_, bh, *focus_xy, total, origin=origin).replace("[bg]", "[cam]")]
        else:
            chain, bh = ["[0:v]format=rgba[cam]"], h
            y0 = 0
        chain.append(f"[cam]pad={W}:{h}:0:{y0}:color=black,format=rgba[v0]" if bh != h else "[cam]null[v0]")
        last = "v0"
        for i, (_, t_in, t_out, kind) in enumerate(pages, start=1):
            if kind == "base":
                f, y = "format=rgba", "0"
            elif t_in <= 0.01:
                # the first beat is on screen in the first frame, no fade or rise: the claim lands at once, and the
                # first frame is what the feed shows before the video plays
                f = "format=rgba" + (f",fade=t=out:st={t_out - RC.FADE_OUT:.2f}:d={RC.FADE_OUT}:alpha=1" if t_out is not None else "")
                y = "0"
            else:
                f = f"format=rgba,fade=t=in:st={t_in:.2f}:d={RC.FADE_IN}:alpha=1"
                if t_out is not None:
                    f += f",fade=t=out:st={t_out - RC.FADE_OUT:.2f}:d={RC.FADE_OUT}:alpha=1"
                p = f"min(max((t-{t_in:.2f})/{RC.FADE_IN},0),1)"
                y = f"{RC.RISE}*pow(1-{p},3)" if kind == "text" else "0"
            chain.append(f"[{i}:v]{f}[l{i}];[{last}][l{i}]overlay=x=0:y='{y}':format=auto:eval=frame[v{i}]")
            last = f"v{i}"
        chain.append(f"[{last}]scale=out_color_matrix=bt709:out_range=tv:flags=lanczos,format=yuv420p[v]")
        cmd += ["-filter_complex", ";".join(chain), "-map", "[v]", "-map", f"{len(pages) + 1}:a",
                "-t", f"{total}", "-r", str(FPS)] + ENCODE + [str(out_mp4)]
        subprocess.run(cmd, check=True, capture_output=True, text=True, timeout=900)
    if gate:
        gate_frame(out_mp4)
    return out_mp4


def cover(mp4, out_jpg, at=1.6):
    """A frame once the headline has settled: the Reel's cover_url and the grid thumbnail."""
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-ss", str(at), "-i", str(mp4), "-frames:v", "1", "-q:v", "2",
                    str(out_jpg)], check=True, capture_output=True, timeout=60)
    return out_jpg


def audit_file(path, shape="card"):
    """Instagram's video spec on the file (codec, size, rate, audio, length, moov first, no edit list), for both
    shapes. Returns the problems; empty passes. Carousel videos: 3 to 60 s, 100 MB; Reels: 3 s to 15 min, 300 MB;
    both H.264 or HEVC, closed GOP, 4:2:0, AAC at most 48 kHz, 23 to 60 fps, width at most 1920.
    https://developers.facebook.com/docs/instagram-platform/instagram-graph-api/reference/ig-user/media (read 2026-11-27)"""
    out = []
    try:
        j = json.loads(subprocess.run(["ffprobe", "-v", "error", "-show_streams", "-show_format", "-of", "json", str(path)],
                                      capture_output=True, text=True, timeout=60).stdout or "{}")
    except (OSError, subprocess.TimeoutExpired, json.JSONDecodeError) as e:
        return [f"video unreadable: {e}"]
    streams = j.get("streams") or []
    v = next((s for s in streams if s.get("codec_type") == "video"), {})
    a = next((s for s in streams if s.get("codec_type") == "audio"), {})
    if not v:
        return ["no video stream"]
    if v.get("codec_name") != "h264" or v.get("profile") != "High" or v.get("pix_fmt") != "yuv420p":
        out.append(f"video is {v.get('codec_name')}/{v.get('profile')}/{v.get('pix_fmt')}, not h264/High/yuv420p")
    if (v.get("width"), v.get("height")) != (W, HEIGHT[shape]):
        out.append(f"size {v.get('width')}x{v.get('height')}, not {W}x{HEIGHT[shape]}")
    if v.get("r_frame_rate") != f"{FPS}/1":
        out.append(f"frame rate {v.get('r_frame_rate')}")
    if a.get("codec_name") != "aac" or int(a.get("sample_rate") or 0) > 48000:
        out.append("no AAC audio at 48 kHz or less")
    dur = float((j.get("format") or {}).get("duration") or 0)
    if not 3 <= dur <= 60:
        out.append(f"duration {dur:.1f} s outside 3 to 60 s")
    if int((j.get("format") or {}).get("size") or 0) > 50 * 1024 * 1024:
        out.append("file over 50 MB")
    head = Path(path).read_bytes()[:128 * 1024]
    mdat, moov = head.find(b"mdat"), head.find(b"moov")
    if moov < 0 or (0 <= mdat < moov):
        out.append("moov atom not before the media data (no +faststart)")
    if b"elst" in head[: moov + 4096] if moov >= 0 else False:
        out.append("edit list present")
    return out


def sheet(mp4, out_jpg, per_second=2, cols=8, width=270):
    """Contact sheet for review, phone-sized frames."""
    dur = float(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(mp4)],
                               capture_output=True, text=True).stdout)
    rows = -(-int(dur * per_second) // cols)
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(mp4), "-vf",
                    f"fps={per_second},scale={width}:-2,tile={cols}x{rows}:padding=4:color=0x333333", "-frames:v", "1",
                    "-q:v", "3", str(out_jpg)], check=True, capture_output=True)
    return out_jpg
