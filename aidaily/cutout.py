"""Subject cut-outs: a PNG with alpha of a photo's subject. Background removal only: nothing is drawn, moved or changed.

Post design v3 (2 Dec 2026) composes a named person over a flat field with the company's logo behind them. That needs a
matte. Two providers, tried in this order:
  - Apple's Vision on a Mac, through scripts/cutout.swift, compiled once with the system's own swiftc into the asset cache;
  - u2net_human_seg on Linux, where the desk publishes, run with onnxruntime (cutout_onnx below). The model file is
    u2net_human_seg.onnx from the rembg project's release v0.0.0 (https://github.com/danielgatis/rembg/releases/download/v0.0.0/
    u2net_human_seg.onnx, 175,997,641 bytes, sha256 01eb6a29a5c4d8edb30b56adad9bb3a2a0535338e480724a213e0acfd2d1c73c);
    weights of Xuebin Qin's U-2-Net, Apache 2.0 (github.com/xuebinqin/U-2-Net), run by rembg (MIT). scripts/ensure-tools.sh
    cutout fetches it once, checks the hash and keeps it where the workflow caches it (CACHE/models); a render never
    downloads anything: without the file or the packages the provider is simply absent.
With neither, `make` returns None and the cover keeps the photo whole and puts a logo in the free space beside the head.
Switch: desk.json growth.cutouts, off by default so a card looks the same wherever it is rendered.
"""
import hashlib
import os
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
    if sys.platform != "darwin" or not SOURCE.exists() or not shutil.which("swiftc") or os.environ.get("BR_CUTOUT_PROVIDER") == "onnx":
        return None
    tool = _cache() / "tools" / f"cutout-{hashlib.sha1(SOURCE.read_bytes()).hexdigest()[:10]}"
    if not tool.exists():
        tool.parent.mkdir(parents=True, exist_ok=True)
        try:
            subprocess.run(["swiftc", "-O", str(SOURCE), "-o", str(tool)], check=True, capture_output=True, timeout=300)
        except (OSError, subprocess.SubprocessError):
            return None
    return tool


MODEL = "u2net_human_seg.onnx"
MODEL_SHA256 = "01eb6a29a5c4d8edb30b56adad9bb3a2a0535338e480724a213e0acfd2d1c73c"


def _model():
    """Path of the cached model, or None: absent, or not the file whose hash is pinned here."""
    path = _cache() / "models" / MODEL
    try:
        if not path.exists():
            return None
        key = (str(path), path.stat().st_size, path.stat().st_mtime_ns)
        if key not in _VERIFIED:
            _VERIFIED[key] = hashlib.sha256(path.read_bytes()).hexdigest() == MODEL_SHA256
        return path if _VERIFIED[key] else None
    except OSError:
        return None


_VERIFIED = {}
_SESSION = []


def _onnx_session():
    """An onnxruntime session over the pinned model, or None (no package, no model, a broken runtime)."""
    if os.environ.get("BR_CUTOUT_PROVIDER") == "vision":   # a preview pins one provider to compare them
        return None
    if _SESSION:
        return _SESSION[0]
    session = None
    model = _model()
    if model is not None:
        try:
            import onnxruntime
            session = onnxruntime.InferenceSession(str(model), providers=["CPUExecutionProvider"])
        except Exception:  # noqa: BLE001  a missing package or a broken runtime is "no provider", not a failed post
            session = None
    _SESSION.append(session)
    return session


def available():
    from . import desk
    return bool(desk.growth("cutouts")) and (_tool() is not None or _onnx_session() is not None)


def cutout_onnx(photo, out, session=None):
    """Write the photo's subject as a PNG with alpha (the photo's own size) with u2net_human_seg, the way rembg runs it:
    320 x 320, ImageNet mean and deviation, the output scaled to 0..1 by its own minimum and maximum."""
    session = session or _onnx_session()
    if session is None:
        return False
    try:
        import numpy as np
        from PIL import Image
        img = Image.open(photo).convert("RGB")
        x = np.asarray(img.resize((320, 320), Image.Resampling.LANCZOS), dtype=np.float32)
        x = x / max(float(x.max()), 1e-6)
        x = (x - np.array([0.485, 0.456, 0.406], dtype=np.float32)) / np.array([0.229, 0.224, 0.225], dtype=np.float32)
        pred = session.run(None, {session.get_inputs()[0].name: x.transpose(2, 0, 1)[None].astype(np.float32)})[0][0][0]
        pred = (pred - pred.min()) / max(float(pred.max() - pred.min()), 1e-6)
        mask = Image.fromarray((pred * 255).astype("uint8")).resize(img.size, Image.Resampling.LANCZOS)
        out_img = img.convert("RGBA")
        out_img.putalpha(mask)
        out_img.save(out)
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
        if not done and not cutout_onnx(photo, out):
            out.unlink(missing_ok=True)
            return None
    return out if out.exists() and MIN_AREA <= coverage(out) <= MAX_AREA else None
