"""Subject cut-outs: a PNG with alpha of a photo's subject. Background removal only: nothing is drawn, moved or changed.

Post design v3 (2 Dec 2026) composes a named person over a flat field with the company's logo behind them. That needs a
matte. Two providers, tried in this order:
  - Apple's Vision on a Mac, through scripts/cutout.swift, compiled once with the system's own swiftc into the asset cache;
  - rembg (the U2-Net family, Apache 2.0) on Linux, where the desk publishes: used only when the `rembg` package is
    importable AND the model file is already in CACHE/models (u2net_human_seg.onnx, 176 MB, from the rembg project's
    GitHub release; a provisioning step downloads it once and checks its hash). Nothing is downloaded by a render.
With neither, `make` returns None and the cover keeps the photo whole and puts a logo in the free space beside the head.
Switch: desk.json growth.cutouts, off by default so a card looks the same wherever it is rendered.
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


REMBG_MODEL = "u2net_human_seg"


def _rembg_session():
    """A rembg session over the model file already in the cache, or None (no package, no model: never a download)."""
    try:
        import os
        model = _cache() / "models" / f"{REMBG_MODEL}.onnx"
        if not model.exists():
            return None
        os.environ.setdefault("U2NET_HOME", str(model.parent))
        from rembg import new_session
        return new_session(REMBG_MODEL)
    except Exception:  # noqa: BLE001  a missing package or a broken runtime is "no provider", not a failed post
        return None


def available():
    from . import desk
    return bool(desk.growth("cutouts")) and (_tool() is not None or _rembg_session() is not None)


def _run_rembg(photo, out):
    session = _rembg_session()
    if session is None:
        return False
    try:
        from rembg import remove
        out.write_bytes(remove(Path(photo).read_bytes(), session=session))
        return True
    except Exception:  # noqa: BLE001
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


def row_extent(png, y1, y2, n=96):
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
    xs = [x for y in rows for x in range(n) if raw[y * n + x] > 127]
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


def make(photo):
    """Path of the photo's subject as a PNG with alpha (the photo's own pixel size), or None: the switch is off, no
    provider runs here, the tool found no subject, or what it found is a speck or the whole frame."""
    photo = Path(photo)
    if not photo.exists() or not available():
        return None
    out = _cache() / f"cut-{hashlib.sha1(photo.read_bytes()).hexdigest()[:16]}.png"
    if not out.exists():
        done = False
        if _tool() is not None:
            try:
                subprocess.run([str(_tool()), str(photo), str(out)], check=True, capture_output=True, timeout=120)
                done = True
            except (OSError, subprocess.SubprocessError):
                out.unlink(missing_ok=True)
        if not done and not _run_rembg(photo, out):
            out.unlink(missing_ok=True)
            return None
    return out if out.exists() and MIN_AREA <= coverage(out) <= MAX_AREA else None
