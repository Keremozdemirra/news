"""What the voiced brief shows: a cut for every sentence, each cut a different picture or a drawn figure, never one still held.

Why this module exists: the first pass (voicedbrief.py, 2026-12-01) held one photo behind each story with a slow push and a
small dim panel, and was judged against Reuters, Bloomberg Markets and The Economist Shorts as stock footage with a caption
bar. The fixes, each tied to a way those newsrooms cut:

  - One beat per sentence of the script (the voice's own timings), so the picture changes where the thought does.
  - The beats of a story draw on several licensed images (the story's own photo plus others from the same Commons
    category, each licence read again), a different camera move each, and on the vetted archive footage library (broll.py)
    when a clip fits the headline. The photo sits in a window at its own proportions over a blurred copy of itself, so a
    portrait is never cropped to a nose and a wide shot is never cropped to a face.
  - The story's own figure fills the screen as a drawn reveal: the two-quarter bars, the line, or the number in the
    headline counting up. It is drawn from data the desk holds (ownshort.py) or from the headline's own number.
  - The first frame already carries the headline and its figure; there is no logo card before the news.
  - Captions are plain: two lines, regular weight, no pill, the spoken word one step brighter than the rest.
  - The cheap way to move: ffmpeg's perspective filter on a window 1.5 times the output, which is sub-pixel exact. The first
    pass moved a 2x canvas of the whole 1080 x 1920 frame (26 minutes under load); here only the photo window moves, and
    every beat is encoded once, fast, and the final encode touches each frame once.

Standard library only, plus the desk's own modules, Chrome and ffmpeg.
"""
import math
import os
import re
import shutil
import subprocess
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from . import cardvideo as CV
from . import desk
from . import templates as T
from . import video as V

W, H, FPS = 1080, 1920, 30
BG, INK, DIM, FAINT = "#0a0a0a", "#f4f4f2", "#9c9c97", "rgba(244,244,242,.28)"
MARGIN_X = 72
WIN_Y = 250  # the photo window starts under the wordmark, the progress rail and the topic line
WIN_H_MIN, WIN_H_MAX = 840, 1000
ZM = 1.5  # the window is sampled from a canvas 1.5 times its size; a zoom of 1.5 reads the canvas 1:1
CAP_Y, CAP_H = 1290, 220  # the caption band; its bottom edge stays above the player's own title
CREDIT_Y = 1520
ANIM_FPS = 15  # drawn reveals are shot at 15 frames a second and held; ffmpeg runs them at 30
MIN_BEAT = 2.4  # a sentence shorter than this joins its neighbour
WORKERS = max(2, min(8, os.cpu_count() or 2))

# the intermediate every beat is encoded as: all the same, so the final pass can read them as one stream
BEAT_ENC = ["-c:v", "libx264", "-preset", "ultrafast", "-crf", "15", "-pix_fmt", "yuv420p", "-g", "30", "-an",
            "-r", str(FPS), "-color_range", "tv", "-colorspace", "bt709"]


def run(cmd, timeout=900):
    return subprocess.run(cmd, check=True, capture_output=True, text=True, timeout=timeout)


def pmap(fn, items):
    with ThreadPoolExecutor(WORKERS) as ex:
        return list(ex.map(fn, items))


def shoot(html_text, png, w=W, h=H):
    CV.shoot_layer(html_text, png, w, h)
    return png


# ---- the headline's own figure -------------------------------------------------------------------------------------

STAT = re.compile(r"(?P<cur>[$€£¥])?(?P<num>\d[\d,]*(?:\.\d+)?)\s?(?P<unit>%|percent|billion|million|trillion|bn|m|k)?(?![\w])", re.I)
LABEL_STOP = {"in", "on", "at", "to", "of", "for", "from", "by", "as", "and", "after", "over", "with", "amid", "while", "that", "its"}


def stat_of(headline):
    """(figure as written, label) for the first claim-sized number in the headline, or None. "Ford to end car production in
    Germany, cutting 2,300 jobs" gives ("2,300", "jobs"). Years and one-digit counts are no figure."""
    for m in STAT.finditer(headline or ""):
        raw = m.group("num")
        v = float(raw.replace(",", ""))
        if not m.group("unit") and not m.group("cur") and (v < 10 or 1900 <= v <= 2100):
            continue
        shown = (m.group("cur") or "") + raw + ({"percent": "%", "billion": "B", "million": "M", "trillion": "T", "bn": "B",
                                                  "m": "M", "k": "K"}.get((m.group("unit") or "").lower(), m.group("unit") or ""))
        tail = [w.strip(",.;:") for w in headline[m.end():].split()]
        label = []
        for w in tail:
            if not w or w.lower() in LABEL_STOP or len(label) == 2:
                break
            label.append(w)
            if headline[m.end():].split()[len(label) - 1][-1:] in ",;:":
                break
        return shown, " ".join(label)
    return None


def count_text(text, q):
    """`text` with its first number scaled by q (0..1): "$96.22B" at 0.5 reads "$48.11B"."""
    m = re.search(r"\d[\d,]*(?:\.\d+)?", text)
    if not m:
        return text
    raw = m.group(0)
    val = float(raw.replace(",", ""))
    dec = len(raw.split(".")[1]) if "." in raw else 0
    cur = val * q
    s = f"{cur:,.{dec}f}" if "," in raw else f"{cur:.{dec}f}"
    return text[:m.start()] + s + text[m.end():]


def ease(x):
    x = min(max(x, 0.0), 1.0)
    return 1 - (1 - x) ** 3


def prog(t, t0, d):
    return ease((t - t0) / d) if d else 1.0


# ---- the shared layers ---------------------------------------------------------------------------------------------

def rail_html(i, n):
    return "".join(f'<div class=a style="left:{MARGIN_X + k * 272}px;top:150px;width:260px;height:5px;border-radius:3px;'
                   f'background:{INK if k < i else FAINT}"></div>' for k in range(n))


def top_html(topic, i, n):
    return (f'<div class=a style="left:{MARGIN_X}px;top:62px;font-size:50px;font-weight:800;letter-spacing:-0.035em">boardread.</div>'
            + rail_html(i, n)
            + f'<div class=a style="left:{MARGIN_X}px;top:176px;font-size:26px;font-weight:600;letter-spacing:.14em;'
              f'text-transform:uppercase;color:#cfcfca">{i} of {n} &middot; {T.e(topic)}</div>')


def credit_html(text):
    if not text:
        return ""
    return (f'<div class=a data-credit style="left:{MARGIN_X}px;top:{CREDIT_Y}px;width:{W - 2 * MARGIN_X - 100}px;font-size:24px;font-weight:500;'
            f'color:#aaaaa4;line-height:1.3">{T.e(text)}</div>')


def scrim_html():
    """Darkens the lower third so captions read on any photo, and so the blurred ground deepens under them."""
    return (f'<div class=a style="left:0;top:{CAP_Y - 260}px;width:{W}px;height:{H - CAP_Y + 260}px;'
            f'background:linear-gradient(to bottom,rgba(10,10,10,0) 0,rgba(10,10,10,.72) 36%,rgba(10,10,10,.92) 100%)"></div>')


def fit_px(text, big=False):
    n = len(text)
    if big:
        return 92 if n <= 44 else 80 if n <= 70 else 68 if n <= 100 else 58
    return 76 if n <= 44 else 68 if n <= 70 else 60 if n <= 100 else 52


def overlay_html(topic, i, n, credit, win_bottom):
    """The static layer of a photo beat: scrim, wordmark, progress rail, topic, credit."""
    return V.head_css() + scrim_html() + top_html(topic, i, n) + credit_html(credit) + "</body></html>"


def hook_html(headline, stat, win_bottom):
    """The headline over the foot of the photo and its figure over the head of it: the first frame of a story."""
    size = fit_px(headline, big=True)
    chip = ""
    if stat:
        figure, label = stat
        chip = (f'<div class=a style="left:0;top:{WIN_Y}px;width:{W}px;height:420px;background:linear-gradient(to bottom,'
                f'rgba(10,10,10,.78) 0,rgba(10,10,10,0) 100%)"></div>'
                f'<div class=a style="left:{MARGIN_X}px;top:{WIN_Y + 22}px;font-size:{150 if len(figure) <= 6 else 118}px;font-weight:800;'
                f'letter-spacing:-0.04em;line-height:1">{T.e(figure)}</div>'
                + (f'<div class=a style="left:{MARGIN_X + 4}px;top:{WIN_Y + 22 + (160 if len(figure) <= 6 else 126)}px;font-size:30px;'
                   f'font-weight:600;letter-spacing:.12em;text-transform:uppercase;color:#e6e6e2">{T.e(label)}</div>' if label else ""))
    return (V.head_css() + chip
            + f'<div class=a style="left:0;top:{win_bottom - 520}px;width:{W}px;height:520px;background:linear-gradient(to bottom,'
              f'rgba(10,10,10,0) 0,rgba(10,10,10,.86) 100%)"></div>'
            + f'<div class=a style="left:{MARGIN_X}px;bottom:{H - win_bottom + 34}px;width:{W - 2 * MARGIN_X - 30}px;font-size:{size}px;'
              f'font-weight:800;letter-spacing:-0.035em;line-height:1.06;text-wrap:balance;text-shadow:0 2px 18px rgba(0,0,0,.55)">'
              f'{T.e(headline)}</div></body></html>')


# ---- photos: the window, the blurred ground, the camera -------------------------------------------------------------

def window_height(src_w, src_h):
    """The photo's own proportions at full width, held between WIN_H_MIN and WIN_H_MAX; always even."""
    return int(min(max(W * src_h / src_w, WIN_H_MIN), WIN_H_MAX)) // 2 * 2


def window_width(src_w, src_h):
    """Full width, except for a portrait: its window is as wide as its height allows, centred over the blurred ground, so a
    headshot shows the shoulders and the room around the face instead of filling the screen with it."""
    return W if src_w / src_h >= W / WIN_H_MAX else int(WIN_H_MAX * src_w / src_h) // 2 * 2


def canvas(photo, out_png, wh, ww=W):
    """The photo, uncropped, scaled to cover a window ZM times the output (so any zoom up to ZM reads at least 1:1).
    Returns (canvas width, canvas height)."""
    sw, sh = CV.probe_size(photo)
    k = max(ww * ZM / sw, wh * ZM / sh)
    cw, ch = int(math.ceil(sw * k / 2) * 2), int(math.ceil(sh * k / 2) * 2)
    run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(photo), "-vf", f"scale={cw}:{ch}:flags=lanczos,format=rgb24", str(out_png)])
    return cw, ch


def ground(photo, out_png):
    """A blurred, darkened copy of the photo over the whole frame: the colour of the picture without its detail."""
    run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(photo), "-vf",
         f"scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H},scale=108:192:flags=area,gblur=sigma=4,"
         f"scale={W}:{H}:flags=bicubic,eq=brightness=-0.28:saturation=0.8,format=rgb24", str(out_png)])


# camera moves: (zoom from, zoom to, centre from, centre to) with centres as fractions of the photo
def moves(fx, fy):
    return {
        "push": (1.0, 1.1, (0.5, 0.5), (0.5 * 0.7 + fx * 0.3, 0.5 * 0.7 + fy * 0.3)),
        "detail": (1.3, 1.48, (fx - 0.12, fy), (fx + 0.06, fy)),
        "wide": (1.12, 1.0, (0.62, 0.5), (0.4, 0.5)),
        "pan": (1.22, 1.22, (0.32, 0.5), (0.68, 0.5)),
        "pull": (1.38, 1.1, (fx, fy), (0.5, 0.5)),
    }


def camera(cw, ch, wh, move, seconds, ww0=W):
    """The filter chain that turns the canvas PNG (looped, input 0) into the moving window, and its output label [win].
    perspective samples the quadrilateral with sub-pixel precision; the canvas is ZM times the window so the output is a
    downscale and never a stretch."""
    z0, z1, (ax, ay), (bx, by) = move
    n = max(int(round(seconds * FPS)), 2)
    e = f"(0.3*in/{n - 1}+0.7*(1-pow(1-in/{n - 1},2)))"
    ww = f"({ww0 * ZM}/({z0}+({z1}-{z0})*{e}))"
    wh_ = f"({wh * ZM}/({z0}+({z1}-{z0})*{e}))"
    cx = f"max({ww}/2,min({cw}-{ww}/2,{cw}*({ax}+({bx}-{ax})*{e})))"
    cy = f"max({wh_}/2,min({ch}-{wh_}/2,{ch}*({ay}+({by}-{ay})*{e})))"
    x0, x1, y0, y1 = f"{cx}-{ww}/2", f"{cx}+{ww}/2", f"{cy}-{wh_}/2", f"{cy}+{wh_}/2"
    return (f"[0:v]perspective=x0='{x0}':y0='{y0}':x1='{x1}':y1='{y0}':x2='{x0}':y2='{y1}':x3='{x1}':y3='{y1}'"
            f":interpolation=cubic:eval=frame,scale={ww0}:{wh}:flags=bicubic[win]")


def photo_beat(tmp, name, ph, move, seconds, overlay_png, head_png=None):
    """One photo beat as a silent MP4: the blurred ground, the window with its camera move, the static layer, the hook."""
    out = Path(tmp) / f"{name}.mp4"
    cmd = ["ffmpeg", "-y", "-loglevel", "error",
           "-loop", "1", "-framerate", str(FPS), "-t", f"{seconds:.3f}", "-i", str(ph["canvas"]),
           "-loop", "1", "-framerate", str(FPS), "-t", f"{seconds:.3f}", "-i", str(ph["ground"]),
           "-loop", "1", "-framerate", str(FPS), "-t", f"{seconds:.3f}", "-i", str(overlay_png)]
    chain = [camera(ph["cw"], ph["ch"], ph["wh"], move, seconds, ph["ww"]),
             f"[1:v]format=yuv420p[g];[g][win]overlay=x={(W - ph['ww']) // 2}:y={WIN_Y}:format=auto[a];[a][2:v]overlay=0:0:format=auto[b0]"]
    last = "b0"
    if head_png:
        cmd += ["-loop", "1", "-framerate", str(FPS), "-t", f"{seconds:.3f}", "-i", str(head_png)]
        chain.append(f"[3:v]format=rgba[h];[{last}][h]overlay=0:0:format=auto[b1]")
        last = "b1"
    chain.append(f"[{last}]trim=duration={seconds:.3f},setpts=PTS-STARTPTS,format=yuv420p[v]")
    run(cmd + ["-filter_complex", ";".join(chain), "-map", "[v]", "-t", f"{seconds:.3f}"] + BEAT_ENC + [str(out)])
    return out


def clip_beat(tmp, name, clip_path, seconds, overlay_png):
    """Vetted archive footage in the same window, on a plain ground (the footage moves on its own; no camera move)."""
    out = Path(tmp) / f"{name}.mp4"
    sw, sh = CV.probe_size(clip_path)
    wh = window_height(sw, sh)
    cmd = ["ffmpeg", "-y", "-loglevel", "error", "-t", f"{seconds + 0.3:.3f}", "-i", str(clip_path),
           "-f", "lavfi", "-t", f"{seconds:.3f}", "-i", f"color=c={BG}:s={W}x{H}:r={FPS}",
           "-loop", "1", "-framerate", str(FPS), "-t", f"{seconds:.3f}", "-i", str(overlay_png)]
    chain = [f"[0:v]fps={FPS},scale={W}:{wh}:force_original_aspect_ratio=increase,crop={W}:{wh},setsar=1[c]",
             f"[1:v]format=yuv420p[g];[g][c]overlay=x=0:y={WIN_Y}:format=auto:shortest=0[a];[a][2:v]overlay=0:0:format=auto[b]",
             f"[b]trim=duration={seconds:.3f},setpts=PTS-STARTPTS,format=yuv420p[v]"]
    run(cmd + ["-filter_complex", ";".join(chain), "-map", "[v]", "-t", f"{seconds:.3f}"] + BEAT_ENC + [str(out)])
    return out


# ---- drawn reveals: frames shot by Chrome, held by ffmpeg -----------------------------------------------------------

def shell(topic, i, n, inner):
    return V.head_css() + f'<div class=a style="left:0;top:0;width:{W}px;height:{H}px;background:{BG}"></div>' + top_html(topic, i, n) \
        + inner + "</body></html>"


def kicker(text, y=330):
    return (f'<div class=a style="left:{MARGIN_X}px;top:{y}px;font-size:28px;font-weight:600;letter-spacing:.14em;'
            f'text-transform:uppercase;color:{DIM}">{T.e(text)}</div>')


def fade(q, rise=26):
    return f"opacity:{min(1.0, q * 1.6):.3f};transform:translateY({(1 - q) * rise:.1f}px)"


def compare_frame(rows, fact, t, src=""):
    """Two bars from zero, the figures counting up with them. rows: [(label, shown, value)] newest first."""
    top = max(v for _, _, v in rows)
    base, maxh = 1180, 640
    out = [kicker("Against its own past")]
    for k, (lab, shown, v) in enumerate(rows):
        x = 150 + k * 400
        q = prog(t, k * 0.2, 1.0)
        bh = max(16, maxh * v / top) * max(q, 0.04)
        colour = INK if k == 0 else "#5b6470"
        short = T.short_figure(shown)
        out.append(f'<div class=a style="left:{x}px;top:{base - bh:.1f}px;width:300px;height:{bh:.1f}px;border-radius:10px;background:{colour}"></div>')
        out.append(f'<div class=a style="left:{x - 60}px;top:{base - bh - 112:.1f}px;width:420px;text-align:center;font-size:88px;'
                   f'font-weight:800;letter-spacing:-0.03em;white-space:nowrap;opacity:{min(1.0, 0.25 + q * 3):.3f}">{T.e(count_text(short, q))}</div>')
        out.append(f'<div class=a style="left:{x - 60}px;top:{base + 22}px;width:420px;text-align:center;font-size:32px;font-weight:600;'
                   f'color:{DIM}">{T.e(lab)}</div>')
    out.append(f'<div class=a style="left:{MARGIN_X}px;top:{base}px;width:{W - 2 * MARGIN_X - 90}px;height:3px;background:#2b2b2b"></div>')
    if fact:
        out.append(f'<div class=a style="left:{MARGIN_X}px;top:{base + 96}px;width:{W - 2 * MARGIN_X - 100}px;font-size:34px;line-height:1.3;'
                   f'color:#cfcfca;{fade(prog(t, 1.2, 0.5), 12)}">{T.e(fact)}</div>')
    return out


def history_frame(name, last, lo, hi, pts, t, src=""):
    vals = [v for _, v in pts]
    vmin, vmax = min(vals), max(vals)
    wd, ht = W - 2 * MARGIN_X - 100, 520
    xy = [(i * wd / max(len(vals) - 1, 1), ht - 16 - (v - vmin) / ((vmax - vmin) or 1) * (ht - 40)) for i, v in enumerate(vals)]
    path = "M" + " L".join(f"{x:.1f},{y:.1f}" for x, y in xy)
    q = prog(t, 0.1, 1.5)
    out = [kicker(f"Last {len(pts)} readings"),
           f'<div class=a style="left:{MARGIN_X}px;top:400px;font-size:52px;font-weight:700;color:#cfcfca">{T.e(name)}</div>',
           f'<div class=a style="left:{MARGIN_X}px;top:470px;font-size:150px;font-weight:800;letter-spacing:-0.04em;line-height:1">{T.e(count_text(last, ease(t / 1.5)))}</div>',
           f'<svg class=a width={wd} height={ht} viewBox="0 0 {wd} {ht}" style="left:{MARGIN_X}px;top:700px"><path d="{path}" pathLength="1" '
           f'fill="none" stroke="{INK}" stroke-width="7" stroke-linejoin="round" stroke-linecap="round" stroke-dasharray="1" '
           f'stroke-dashoffset="{1 - q:.4f}"/></svg>',
           f'<div class=a style="left:{MARGIN_X}px;top:1240px;font-size:32px;color:{DIM};{fade(prog(t, 1.3, 0.5), 10)}">'
           f'Low {T.e(lo)} &middot; High {T.e(hi)}{(" &middot; " + T.e(src)) if src else ""}</div>']
    return out


def stat_frame(figure, label, headline, sources, t):
    """The headline's own number, filling the screen and counting up."""
    q = ease(t / 1.2)
    size = 300 if len(figure) <= 4 else 230 if len(figure) <= 6 else 170
    return [kicker("The figure"),
            f'<div class=a style="left:{MARGIN_X}px;top:420px;width:{W - 2 * MARGIN_X - 40}px;font-size:{size}px;font-weight:800;letter-spacing:-0.05em;'
            f'line-height:1">{T.e(count_text(figure, q))}</div>',
            f'<div class=a style="left:{MARGIN_X + 6}px;top:{420 + size + 30}px;width:{W - 2 * MARGIN_X - 100}px;font-size:{fit_px(headline) - 14}px;'
            f'font-weight:700;letter-spacing:-0.02em;line-height:1.14;color:#e6e6e2;{fade(prog(t, 0.7, 0.5), 18)}">{T.e(headline)}</div>',
            f'<div class=a style="left:{MARGIN_X + 6}px;top:1180px;font-size:30px;font-weight:600;letter-spacing:.1em;text-transform:uppercase;'
            f'color:{DIM};{fade(prog(t, 1.1, 0.5), 10)}">{T.e(", ".join(sources[:3]))}</div>']


def timeline_frame(rows, t):
    """The newsrooms that reported it, one after another, with the wait between them. The first is on screen from the first
    frame, the others follow."""
    pitch = 200 if len(rows) <= 3 else 170
    y0 = max(440, 640 - len(rows) * pitch // 2 + 60)
    out = [kicker(f"Reported by {len(rows)} newsrooms" if len(rows) > 1 else "Reported by")]
    out.append(f'<div class=a style="left:{MARGIN_X + 21}px;top:{y0 + 30}px;width:4px;height:{(len(rows) - 1) * pitch * min(1.0, t / (0.35 * len(rows) + 0.3)):.0f}px;background:#3a3a3a"></div>')
    for k, (name, when) in enumerate(rows):
        q = 1.0 if k == 0 else prog(t, 0.2 + k * 0.35, 0.5)
        y = y0 + k * pitch
        out.append(f'<div class=a style="left:{MARGIN_X}px;top:{y + 14}px;width:46px;height:46px;border-radius:23px;'
                   f'background:{INK if k == 0 else "#5b6470"};opacity:{q:.3f}"></div>'
                   f'<div class=a style="left:{MARGIN_X + 90}px;top:{y}px;width:{W - 2 * MARGIN_X - 190}px;white-space:nowrap;overflow:hidden;'
                   f'text-overflow:ellipsis;font-size:78px;font-weight:800;letter-spacing:-0.03em;line-height:1.05;{fade(q)}">{T.e(name)}'
                   f'<div style="font-size:42px;font-weight:600;letter-spacing:0;color:{INK if k == 0 else DIM};margin-top:8px">{T.e(when)}</div></div>')
    return out


def added_frame(rows, t):
    out = [kicker("What each newsroom added")]
    for k, (outlet, line) in enumerate(rows[:2]):
        q = prog(t, 0.2 + k * 0.6, 0.6)
        out.append(f'<div class=a style="left:{MARGIN_X}px;top:{440 + k * 380}px;width:{W - 2 * MARGIN_X - 100}px;{fade(q)}">'
                   f'<div style="font-size:34px;font-weight:700;letter-spacing:.06em;text-transform:uppercase;color:{DIM}">{T.e(outlet)}</div>'
                   f'<div style="font-size:50px;font-weight:600;line-height:1.2;margin-top:12px">{T.e(line[:140])}</div></div>')
    return out


def end_frame(items, day_text, t):
    """The close: the wordmark, the day's stories as a numbered list, then the follow line and the site."""
    out = [f'<div class=a style="left:{MARGIN_X}px;top:230px;font-size:132px;font-weight:800;letter-spacing:-0.045em;line-height:1;{fade(prog(t, 0, 0.5), 10)}">boardread.</div>',
           f'<div class=a style="left:{MARGIN_X + 4}px;top:390px;font-size:28px;font-weight:600;letter-spacing:.14em;text-transform:uppercase;'
           f'color:#cfcfca;{fade(prog(t, 0.1, 0.5), 10)}">The brief &middot; {T.e(day_text)}</div>']
    y = 450
    for k, (headline, outlets) in enumerate(items):
        q = prog(t, 0.35 + k * 0.3, 0.5)
        out.append(f'<div class=a style="left:{MARGIN_X}px;top:{y}px;width:{W - 2 * MARGIN_X - 100}px;height:2px;background:#2b2b2b;opacity:{q:.3f}"></div>'
                   f'<div class=a style="left:{MARGIN_X}px;top:{y + 30}px;width:90px;font-size:50px;font-weight:800;color:#5b6470;{fade(q, 14)}">{k + 1:02d}</div>'
                   f'<div class=a style="left:{MARGIN_X + 100}px;top:{y + 30}px;width:{W - 2 * MARGIN_X - 200}px;{fade(q, 14)}">'
                   f'<div style="font-size:37px;font-weight:700;line-height:1.14">{T.e(headline)}</div>'
                   f'<div style="font-size:27px;font-weight:500;color:{DIM};margin-top:10px">{T.e(outlets)}</div></div>')
        y += 205
    q = prog(t, 1.4, 0.6)
    out.append(f'<div class=a style="left:{MARGIN_X}px;top:1085px;width:{W - 2 * MARGIN_X - 100}px;height:2px;background:#2b2b2b;opacity:{q:.3f}"></div>'
               f'<div class=a style="left:{MARGIN_X}px;top:1112px;font-size:40px;font-weight:700;color:#cfcfca;{fade(q, 12)}">Full stories and sources</div>'
               f'<div class=a style="left:{MARGIN_X}px;top:1172px;font-size:84px;font-weight:800;letter-spacing:-0.035em;{fade(q, 12)}">'
               f'{T.e(desk.brand_domain())}</div>')
    return out


def anim_beat(tmp, name, frame_fn, seconds, anim_secs, topic="", i=1, n=1, full=False):
    """A drawn beat as a silent MP4. frame_fn(t) gives the elements at animation time t. The first anim_secs are shot
    at ANIM_FPS; the last frame is held. full: the frame carries its own wordmark (the end card)."""
    tmp = Path(tmp)
    d = tmp / f"{name}-frames"
    d.mkdir(exist_ok=True)
    k = max(int(round(anim_secs * ANIM_FPS)), 1) + 1
    times = [min(j / ANIM_FPS, anim_secs) for j in range(k)]
    html_of = (lambda t: V.head_css() + f'<div class=a style="left:0;top:0;width:{W}px;height:{H}px;background:{BG}"></div>'
               + "".join(frame_fn(t)) + "</body></html>") if full else (lambda t: shell(topic, i, n, "".join(frame_fn(t))))
    pngs = pmap(lambda j: shoot(html_of(times[j]), d / f"f{j:03d}.png"), range(k))
    lines = []
    for j, p in enumerate(pngs):
        lines += [f"file '{p}'", f"duration {(1 / ANIM_FPS) if j < k - 1 else max(seconds - anim_secs, 0.1):.4f}"]
    lines.append(f"file '{pngs[-1]}'")
    lst = d / "list.txt"
    lst.write_text("\n".join(lines))
    out = tmp / f"{name}.mp4"
    run(["ffmpeg", "-y", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", str(lst), "-vf",
         f"fps={FPS},scale={W}:{H},trim=duration={seconds:.3f},setpts=PTS-STARTPTS,format=yuv420p", "-t", f"{seconds:.3f}"] + BEAT_ENC + [str(out)])
    return out


# ---- the plan: where the cuts fall, what each cut shows --------------------------------------------------------------

def beat_spans(words, seconds, lead=0.15):
    """[(start, end)] of the beats of one scene (seconds from its start): one per sentence of the voice, cut a breath before
    the sentence begins, a sentence shorter than MIN_BEAT joined to the next."""
    starts = [0.0]
    for k, (w, a, b) in enumerate(words[:-1]):
        if w[-1:] in ".!?" and not re.search(r"\b(?:Mr|Mrs|Ms|Dr|St|No)\.$", w):
            starts.append(max(words[k + 1][1] - 0.12, 0.0))
    spans = []
    for k, s in enumerate(starts):
        e = starts[k + 1] if k + 1 < len(starts) else seconds
        spans.append([s, e])
    out = []
    for s, e in spans:
        if out and (e - s < MIN_BEAT or out[-1][1] - out[-1][0] < MIN_BEAT):
            out[-1][1] = e
        else:
            out.append([s, e])
    if len(out) > 1 and out[-1][1] - out[-1][0] < MIN_BEAT:
        out[-2][1] = out[-1][1]
        out.pop()
    return [(round(s, 3), round(e, 3)) for s, e in out]


MOVE_CYCLE = ["detail", "wide", "pan", "pull"]


def plan(n_beats, photos, data, clip):
    """The kind of each beat. The first is the story's photo with its headline. Then, in order of how much each carries
    the story: its drawn figure, the archive clip when one fits, the other photos, and the first photo again from a new
    angle. Never the same picture twice in a row while another is left."""
    kinds = [("photo", 0, "push")]
    queue = []
    if data:
        queue.append(("data", 0, ""))
    if clip:
        queue.append(("clip", 0, ""))
    queue += [("photo", k, "") for k in range(1, len(photos))]
    queue.append(("photo", 0, ""))
    mv = 0
    for _ in range(n_beats - 1):
        pick = None
        for c in queue:
            if not (c[0] == "photo" and kinds[-1][0] == "photo" and kinds[-1][1] == c[1]):
                pick = c
                break
        if pick is None:
            pick = queue[0]
        queue.remove(pick)
        if pick[0] == "photo":
            pick = ("photo", pick[1], MOVE_CYCLE[mv % len(MOVE_CYCLE)])
            mv += 1
        kinds.append(pick)
        if not queue:  # more beats than pictures: start over from the photos
            queue = [("photo", k, "") for k in range(len(photos))]
    return kinds[:n_beats]


# ---- more pictures of the same subject -------------------------------------------------------------------------------

# Commons categories that describe the file's upload, not its subject
CAT_SKIP = re.compile(r"\bCC[- ]|self-published|\b(?:files?|images?|photographs?|photos?|pictures?) (?:by|from|uploaded|taken|of the)\b|"
                      r"uploaded|licen[cs]e|^pages? |taken (?:on|with|in)|wikipedia|wikimedia|featured|quality|valued|"
                      r"needing|^pd[- ]|unknown author|^\d|\d{4}$|\bin \d{4}\b|\bby (?:location|date|year|country)\b|\bcropped\b|"
                      r"\bfiles?\b|\bphotographs\b|\bnews\b", re.I)
EXTRA_MIN_WIDTH = 1600
MAX_INFO_CALLS = 14


def category_names(info):
    raw = ((info.get("extmetadata") or {}).get("Categories") or {}).get("value", "")
    return [c.strip() for c in raw.split("|") if c.strip() and not CAT_SKIP.search(c)]


def subject_words(post):
    """The words that name what the story is about: its person, company and place, and the capitalised names in the headline."""
    from . import entities as E
    out = set()
    for key in ("person", "company", "place"):
        out |= {w.lower() for w in re.findall(r"[A-Za-z][A-Za-z'-]{2,}", post.get(key) or "")}
    out |= {w.lower() for w in re.findall(r"[A-Z][A-Za-z'-]{3,}", post["headlines"][0])}
    return out - {w.lower() for w in E.NOT_NAMES}


def extra_photos(post, tmp, want=2, get_json=None, get_info=None, get_bytes=None):
    """[(path, credit)] for up to `want` more licensed photos of the story's own subject: the other files in the Commons
    categories the story's photo sits in, restricted to categories that name the story's person, company or place. Each
    file's licence is read again (entities.photo_ok: CC0, CC BY or public domain, no agency); logos, maps and the like are
    thrown out by name. Nothing here raises: no network, no extras, and the story keeps its one photo."""
    import urllib.parse
    from . import entities as E
    get_json = get_json or E._get
    get_info = get_info or E._commons_info
    get_bytes = get_bytes or (lambda u: E._get(u, raw=True))
    base = post.get("photo_file")
    if not base:
        return []
    out, calls, seen = [], 0, {base}
    try:
        words = subject_words(post)
        cats = [c for c in category_names(get_info(base)) if words & {w.lower() for w in re.findall(r"[A-Za-z][A-Za-z'-]{2,}", c)}]
        for cat in cats[:3]:
            t = urllib.parse.quote("Category:" + cat)
            members = get_json(f"https://commons.wikimedia.org/w/api.php?action=query&format=json&list=categorymembers&cmtitle={t}"
                               f"&cmtype=file&cmlimit=40")["query"]["categorymembers"]
            for m in members:
                name = m["title"][5:]
                if name in seen or not name.lower().endswith((".jpg", ".jpeg")) or E.NOT_PHOTO.search(name):
                    continue
                seen.add(name)
                if calls >= MAX_INFO_CALLS:
                    break
                calls += 1
                try:
                    info = get_info(name, width=2000)
                    ok, credit = E.photo_ok(info)
                    w, h = info.get("thumbwidth") or info.get("width") or 0, info.get("thumbheight") or info.get("height") or 0
                    if not ok or (info.get("width") or 0) < EXTRA_MIN_WIDTH or not 0.6 <= (w / h if h else 0) <= 2.4:
                        continue
                    dest = Path(tmp) / f"extra{len(out) + 1}-{abs(hash(name)) % 10**6}.jpg"
                    dest.write_bytes(get_bytes(info.get("thumburl") or info["url"]))
                except Exception:  # noqa: BLE001  one file that will not load: the next
                    continue
                out.append((dest, E.clean_credit(credit) + (". Edited" if re.search(r"\bCC BY\b", credit) else ""), name))
                if len(out) >= want:
                    return out
    except Exception:  # noqa: BLE001
        return out
    return out


def photo_assets(tmp, key, path, credit, focus_xy):
    """What a photo beat needs of one photo: the canvas the camera moves over, the blurred ground, the window height."""
    sw, sh = CV.probe_size(path)
    wh, ww = window_height(sw, sh), window_width(sw, sh)
    cv, gr = Path(tmp) / f"{key}-canvas.png", Path(tmp) / f"{key}-ground.png"
    cw, ch = canvas(path, cv, wh, ww)
    ground(path, gr)
    return {"path": path, "credit": credit, "focus": focus_xy, "wh": wh, "ww": ww, "canvas": cv, "ground": gr, "cw": cw, "ch": ch}


# ---- one story, beat by beat -----------------------------------------------------------------------------------------

def data_of(post, el, stat):
    """(kind, frame_fn, anim seconds) for the figure this story can draw, or None. The chart or series the desk holds first,
    then the headline's own number, then who reported it."""
    from . import ownshort as OS
    if el and el["kind"] == "compare":
        rows, fact = el["data"]
        return "compare", lambda t: compare_frame(rows, fact.get("label", "") if isinstance(fact, dict) else "", t), 2.0
    if el and el["kind"] == "history":
        from . import markets as M
        key, pts = el["data"]
        vals = [v for _, v in pts]
        name = OS.NAMES.get(key, M.SERIES[key][0])
        src = M.SRC_OF.get(M.SERIES[key][3], "").replace("Source: ", "Data: ").rstrip(".")
        return "history", lambda t: history_frame(name, M.fmt(key, vals[-1]), M.fmt(key, min(vals)), M.fmt(key, max(vals)), pts, t, src), 2.0
    if stat:
        figure, label = stat
        return "stat", lambda t: stat_frame(figure, label, post["headlines"][0], post.get("sources") or [], t), 1.8
    if el and el["kind"] == "timeline":
        rows = OS.timeline_rows(el["data"])
        return "timeline", lambda t: timeline_frame(rows, t), 0.4 * len(rows) + 0.8
    if el and el["kind"] == "added":
        return "added", lambda t: added_frame(el["data"], t), 1.8
    return None


def merge_repeats(spans, kinds, photos):
    """A story with one picture left is not cut to that picture again: two beats in a row on the same photo become one
    longer beat, unless the photo is a wide shot a punch-in can re-frame (the one case where the cut shows something new)."""
    out_s, out_k = [], []
    for sp, kd in zip(spans, kinds):
        if out_k and kd[0] == "photo" and out_k[-1][0] == "photo" and kd[1] == out_k[-1][1]:
            ph = photos[kd[1]]
            if ph["wh"] >= 900 or out_s[-1][1] - out_s[-1][0] < 5.0:
                out_s[-1] = (out_s[-1][0], sp[1])
                continue
        out_s.append(sp)
        out_k.append(kd)
    return out_s, out_k


def frames_of(t):
    return int(round(t * FPS))


def scene_beats(tmp, k, n, post, topic, photos, el, words, t0, seconds, clip=None, first=False):
    """[(mp4, start, seconds, kind)] for story k of n, whose scene starts t0 seconds into the video and runs `seconds`.
    words: its voice's word timings, seconds from the scene's start."""
    tmp = Path(tmp)
    stat = stat_of(post["headlines"][0])
    data = data_of(post, el, stat)
    spans = beat_spans(words, seconds)
    kinds = plan(len(spans), photos, data, clip)
    spans, kinds = merge_repeats(spans, kinds, photos)
    jobs, edges = [], []
    for j, ((s, e), kind) in enumerate(zip(spans, kinds)):
        a, b = frames_of(t0 + s), frames_of(t0 + e)
        jobs.append((j, kind, (b - a) / FPS))
        edges.append(a / FPS)
    # frames are counted from the start of the whole video, so no beat drifts from the voice by a frame
    last = len(jobs) - 1
    if last >= 0:
        j, kind, d = jobs[last]
        jobs[last] = (j, kind, (frames_of(t0 + seconds) - frames_of(t0 + spans[last][0])) / FPS)

    def make(job):
        j, kind, d = job
        name = f"s{k}b{j}"
        what, idx, mv = kind
        if what == "data":
            dk, fn, anim = data
            return anim_beat(tmp, name, fn, d, min(anim, d), topic, k, n), dk
        if what == "clip":
            ov = shoot(overlay_html(topic, k, n, clip["credit"], WIN_Y + clip["wh"]), tmp / f"{name}-ov.png")
            return clip_beat(tmp, name, clip["path"], d, ov), "clip"
        ph = photos[idx]
        ov = shoot(overlay_html(topic, k, n, ph["credit"], WIN_Y + ph["wh"]), tmp / f"{name}-ov.png")
        head = shoot(hook_html(post["headlines"][0], stat, WIN_Y + ph["wh"]), tmp / f"{name}-head.png") if j == 0 else None
        move = moves(*ph["focus"])[mv]
        return photo_beat(tmp, name, ph, move, d, ov, head), f"photo{idx}:{mv}"

    made = [make(job) for job in jobs]  # the beats of a story one at a time: each shoots its own layers on all cores
    return [(m[0], t, d, m[1]) for m, t, (_, _, d) in zip(made, edges, jobs)]
