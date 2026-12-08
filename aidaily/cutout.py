"""Subject cut-outs: a PNG with alpha of a photo's subject. Background removal only: nothing is drawn, moved or changed.

Post design v3 (2 Dec 2026) composes a named person over a flat field with the company's logo behind them. That needs a
matte. One provider: Apple's Vision on a Mac, through scripts/cutout.swift, compiled once with the system's own swiftc into the asset
cache. The desk publishes from Linux, where no cut-out model is available (the one open model found, u2net_human_seg, was
trained on a dataset with non-commercial terms and nothing establishes its own licence: what cannot be established is not
used). The cut-outs are made on a macOS runner (scripts/make_cutouts.py, the `cutouts` job of publish.yml) and handed to the
Linux job as an artifact; a cut-out already in the cache is used wherever the cover is drawn, and `make` returns None for a
photo that has none and no tool to make one, so the cover puts its logo in the free space beside the head instead.
Switch: desk.json growth.cutouts, off by default so a card looks the same wherever it is rendered.
"""
import hashlib
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SOURCE = ROOT / "scripts" / "cutout.swift"
MIN_AREA, MAX_AREA = 0.08, 0.92  # the subject's share of the frame: less is a speck, more is no cut-out at all


def _cache():
    from . import entities
    return entities.CACHE


def _tool():
    """The compiled Vision tool, built on first use; None off macOS or without swiftc."""
    if sys.platform != "darwin" or not SOURCE.exists() or not shutil.which("swiftc") or os.environ.get("BR_CUTOUT_PROVIDER") == "none":
        return None
    tool = _cache() / "tools" / f"cutout-{hashlib.sha1(SOURCE.read_bytes()).hexdigest()[:10]}"
    if not tool.exists():
        tool.parent.mkdir(parents=True, exist_ok=True)
        try:
            subprocess.run(["swiftc", "-O", str(SOURCE), "-o", str(tool)], check=True, capture_output=True, timeout=300)
        except (OSError, subprocess.SubprocessError):
            return None
    return tool


# bumped when the matte's edge treatment changes, so a cut-out made with the old one is not found and is made again
MATTE = "edge-3"


def name_for(photo, primary=False, stage=False):
    """The cache file a photo's cut-out lives in: named by the photo's own bytes, so a runner that holds the same file finds it.
    `primary`: the one person nearest the camera, not everyone in the frame. `stage`: the matte for a subject set on a different
    background (eroded and decontaminated); without it, the matte over the subject's own photo (Vision's soft edge, unchanged)."""
    key = Path(photo).read_bytes() + MATTE.encode()
    return _cache() / f"cut-{hashlib.sha1(key).hexdigest()[:16]}{'p' if primary else ''}{'s' if stage else ''}.png"


PORTRAIT_TITLE = re.compile(r"\b(official|portrait|headshot)\b", re.I)


def is_crowd(file_name, dims):
    """True for a wide photo that is not a portrait by its title: a meeting, an event, several people in the frame. Its subject can
    only stand alone on a dark field (cut out as the primary person); nothing else keeps the others' faces out of the cover."""
    return bool(dims) and dims[0] > 1.2 * dims[1] and not PORTRAIT_TITLE.search(file_name or "")


def available(photo=None, primary=False, stage=False):
    """The switch is on and a cut-out can be had for THIS photo: it is in the cache (a runner far from a Mac was handed it), or a
    tool here makes it. With no photo: the switch is on and a tool runs here."""
    from . import desk
    if not desk.growth("cutouts"):
        return False
    if photo is None:
        return _tool() is not None
    try:
        return name_for(photo, primary, stage).exists() or _tool() is not None
    except OSError:
        return False


def coverage(png):
    """The share of the frame the cut-out covers (its opaque pixels), read from a 48x48 decode of its alpha; 0 on failure."""
    try:
        raw = subprocess.run(["ffmpeg", "-loglevel", "error", "-i", str(png), "-vf", "alphaextract,scale=48:48:flags=area",
                              "-f", "rawvideo", "-pix_fmt", "gray", "-"], capture_output=True, timeout=60, check=True).stdout
    except (OSError, subprocess.SubprocessError):
        return 0.0
    return sum(1 for v in raw if v > 127) / len(raw) if raw else 0.0


def bbox(png):
    """(x1, y1, x2, y2) of the cut-out's opaque pixels as shares of its frame, read from a 96x96 decode of its alpha, or
    None. The cover scales the subject by it, so the subject stands on the line whatever room the photo left around them."""
    n = 96
    try:
        raw = subprocess.run(["ffmpeg", "-loglevel", "error", "-i", str(png), "-vf", f"alphaextract,scale={n}:{n}:flags=area",
                              "-f", "rawvideo", "-pix_fmt", "gray", "-"], capture_output=True, timeout=60, check=True).stdout
    except (OSError, subprocess.SubprocessError):
        return None
    if len(raw) < n * n:
        return None
    xs = [x for y in range(n) for x in range(n) if raw[y * n + x] > 127]
    ys = [y for y in range(n) for x in range(n) if raw[y * n + x] > 127]
    return (min(xs) / n, min(ys) / n, (max(xs) + 1) / n, (max(ys) + 1) / n) if xs else None


def row_extent(png, y1, y2, n=96, thresh=127):
    """(left, right) of the opaque pixels in the rows y1 to y2 (shares of the frame's height) as shares of its width, or
    None when the rows hold none. The cover reads the room left and right of a head from the rows the head covers."""
    try:
        raw = subprocess.run(["ffmpeg", "-loglevel", "error", "-i", str(png), "-vf", f"alphaextract,scale={n}:{n}:flags=area",
                              "-f", "rawvideo", "-pix_fmt", "gray", "-"], capture_output=True, timeout=60, check=True).stdout
    except (OSError, subprocess.SubprocessError):
        return None
    if len(raw) < n * n:
        return None
    rows = range(max(0, int(y1 * n)), min(n, int(y2 * n) + 1))
    xs = [x for y in rows for x in range(n) if raw[y * n + x] > thresh]
    return (min(xs) / n, (max(xs) + 1) / n) if xs else None


def head_box(png, n=96):
    """(top, shoulder, left, right) of the subject's head in the cut-out, as shares of its frame, or None: the silhouette's
    top, the row where it jumps to the shoulders (more than 1.4 times the widest row four rows above, never lower than 60
    percent of the subject's height), and the head's extent in x over those rows. Read from the alpha alone, so it does not
    depend on the skin finder, which misses grey hair and light backgrounds."""
    try:
        raw = subprocess.run(["ffmpeg", "-loglevel", "error", "-i", str(png), "-vf", f"alphaextract,scale={n}:{n}:flags=area",
                              "-f", "rawvideo", "-pix_fmt", "gray", "-"], capture_output=True, timeout=60, check=True).stdout
    except (OSError, subprocess.SubprocessError):
        return None
    if len(raw) < n * n:
        return None
    spans = []
    for y in range(n):
        xs = [x for x in range(n) if raw[y * n + x] > 127]
        spans.append((min(xs), max(xs) + 1) if xs else None)
    rows = [y for y, sp in enumerate(spans) if sp]
    if not rows:
        return None
    top, bottom = rows[0], rows[-1] + 1
    limit = top + int(0.6 * (bottom - top))
    widest, shoulder = 0, limit
    for y in range(top, limit):
        sp = spans[y]
        w = (sp[1] - sp[0]) if sp else 0
        if y - top > 4 and widest and w > 1.4 * widest:
            shoulder = y
            break
        widest = max(widest, spans[y - 3][1] - spans[y - 3][0] if y - 3 >= top and spans[y - 3] else w)
    head = [spans[y] for y in range(top, shoulder) if spans[y]]
    if not head:
        return None
    return top / n, shoulder / n, min(h[0] for h in head) / n, max(h[1] for h in head) / n


def touches_edge(png, n=96, run=2):
    """True when the subject of a cut-out meets the top of its source or a side of it above the shoulders: the photo was cropped
    through the head ("(2025) (3x4).jpg" removes Trump's crown), and on a dark field that edge shows as a flat cut. Read from the
    alpha at n x n. The shoulders may reach the sides; the head may not."""
    try:
        raw = subprocess.run(["ffmpeg", "-loglevel", "error", "-i", str(png), "-vf", f"alphaextract,scale={n}:{n}:flags=area",
                              "-f", "rawvideo", "-pix_fmt", "gray", "-"], capture_output=True, timeout=60, check=True).stdout
    except (OSError, subprocess.SubprocessError):
        return False
    if len(raw) < n * n:
        return False
    on = lambda x, y: raw[y * n + x] > 127   # noqa: E731
    if sum(on(x, 0) for x in range(n)) >= run:
        return True
    box = head_box(png)
    rows = range(int(box[0] * n), max(int(box[1] * n), int(box[0] * n) + 1)) if box else range(0, n // 3)
    return sum(on(0, y) for y in rows) >= run or sum(on(n - 1, y) for y in rows) >= run


def make(photo, primary=False, stage=False):
    """Path of the photo's subject as a PNG with alpha (the photo's own pixel size), or None: the switch is off, this photo's
    cut-out is not in the cache and no tool runs here, the tool found no subject, or what it found is a speck or the whole frame."""
    photo = Path(photo)
    if not photo.exists() or not available(photo, primary, stage):
        return None
    out = name_for(photo, primary, stage)
    share = None
    if not out.exists():
        tool = _tool()
        if tool is None:
            return None
        try:
            done = subprocess.run([str(tool), str(photo), str(out)] + (["primary"] if primary else []) + (["stage"] if stage else []), check=True, capture_output=True, timeout=120, text=True)
        except (OSError, subprocess.SubprocessError):
            out.unlink(missing_ok=True)
            return None
        got = re.search(r"coverage=([0-9.]+)", done.stdout or "")
        share = float(got.group(1)) if got else None   # the tool says it: no ffmpeg needed on the Mac that makes cut-outs
    if not out.exists():
        return None
    share = coverage(out) if share is None else share
    return out if MIN_AREA <= share <= MAX_AREA else None
