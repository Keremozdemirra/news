"""Subject cut-outs: a PNG with alpha of a photo's subject. Background removal only: nothing is drawn, moved or changed.

Post design v3 (2 Dec 2026) composes a named person over a flat field with the company's logo behind them. That needs a
matte. One provider exists today: Apple's Vision on a Mac, through scripts/cutout.swift, compiled once with the system's
own swiftc into the asset cache. The desk publishes from Linux, where no provider is approved yet (the request, with file
names, sizes and licences, is in the owner's previews folder: design-v3/LEAD-REQUESTS.md), so `make` returns None there
and every layout that can use a cut-out draws the photo in its window instead. Switch: desk.json growth.cutouts, off by
default so a card looks the same wherever it is rendered.
"""
import hashlib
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
    if sys.platform != "darwin" or not SOURCE.exists() or not shutil.which("swiftc"):
        return None
    tool = _cache() / "tools" / f"cutout-{hashlib.sha1(SOURCE.read_bytes()).hexdigest()[:10]}"
    if not tool.exists():
        tool.parent.mkdir(parents=True, exist_ok=True)
        try:
            subprocess.run(["swiftc", "-O", str(SOURCE), "-o", str(tool)], check=True, capture_output=True, timeout=300)
        except (OSError, subprocess.SubprocessError):
            return None
    return tool


def available():
    from . import desk
    return bool(desk.growth("cutouts")) and _tool() is not None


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


def make(photo):
    """Path of the photo's subject as a PNG with alpha (the photo's own pixel size), or None: the switch is off, no
    provider runs here, the tool found no subject, or what it found is a speck or the whole frame."""
    photo = Path(photo)
    if not photo.exists() or not available():
        return None
    out = _cache() / f"cut-{hashlib.sha1(photo.read_bytes()).hexdigest()[:16]}.png"
    if not out.exists():
        try:
            subprocess.run([str(_tool()), str(photo), str(out)], check=True, capture_output=True, timeout=120)
        except (OSError, subprocess.SubprocessError):
            out.unlink(missing_ok=True)
            return None
    return out if out.exists() and MIN_AREA <= coverage(out) <= MAX_AREA else None
