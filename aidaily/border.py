"""A light or dark strip left along an edge of a source photo (a scanner's or an exporter's line) shows on a card as a white
rule: it is cut off the downloaded file before anything crops it (2026-12-28-2138-1, "3 49 David Bedingham.jpg")."""
import os
import subprocess
from pathlib import Path

from . import focus

MOST = 0.03        # a border is at most this share of the side; a longer run of one colour is sky, a wall or the night
SAME = 24          # how far a pixel may sit from its line's middle and still be that colour
STEP = 40          # how much lighter or darker the picture beside the border has to be
MARGIN = 0.02      # a light margin this deep on both sides and the foot is a mount
STRAIGHT = 0.5     # a mounted print has upright edges: this much of each side of what it holds is picture


def _line(px):
    """(middle grey, nearly one light or dark colour) of one row or column of RGB bytes."""
    grey = [(px[i] * 3 + px[i + 1] * 6 + px[i + 2]) // 10 for i in range(0, len(px), 3)]
    mid = sorted(grey)[len(grey) // 2]
    one = sum(abs(g - mid) <= SAME for g in grey) >= 0.98 * len(grey)
    return mid, one and (mid >= 205 or mid <= 40)


def _depth(lines, count):
    """The border's depth on one side: `lines(i)` is the i-th row or column counted from that edge."""
    first, border = _line(lines(0))
    if not border:
        return 0
    most = int(count * MOST)
    n = 1
    while n <= most:
        mid, one = _line(lines(n))
        if not one or abs(mid - first) > SAME:
            break
        n += 1
    if n > most:
        return 0
    inside = _line(lines(n + 2))[0]     # two lines on, past the soft edge JPEG leaves
    if abs(inside - first) < STEP:
        return 0
    soft = _line(lines(n))[0]
    return n + (abs(soft - first) < abs(soft - inside))


def edges(raw, w, h):
    """(left, top, right, bottom) pixels of border in a w x h RGB picture."""
    row = lambda y: raw[y * w * 3:(y + 1) * w * 3]
    col = lambda x: b"".join(raw[(y * w + x) * 3:(y * w + x) * 3 + 3] for y in range(h))
    return (_depth(col, w), _depth(row, h), _depth(lambda i: col(w - 1 - i), w), _depth(lambda i: row(h - 1 - i), h))


def framed(path):
    """A picture mounted in a plain light margin down both sides and along the foot: a poster, a print or a stamp, lettering
    and all. The top is not asked: trim() may have cut a thin mount there (the Eisenkot poster, 29 December)."""
    size = focus.jpeg_size(path)
    raw = size and focus._decode(path, *size)
    if not raw:
        return False
    w, h = size
    row = lambda y: raw[y * w * 3:(y + 1) * w * 3]
    col = lambda x: b"".join(raw[(y * w + x) * 3:(y * w + x) * 3 + 3] for y in range(h))

    def plain(line):
        mid, one = _line(line)
        return one and mid >= 205

    sides = [(col, i) for i in (*range(0, int(w * MARGIN), 4), *range(w - 1, w - 1 - int(w * MARGIN), -4))]
    foot = [(row, i) for i in range(h - 1, h - 1 - int(h * MARGIN / 2), -4)]   # thinner: lettering sits close above
    return all(plain(line(i)) for line, i in sides + foot) and _upright(raw, w, h, _line(col(0))[0] - SAME)


def _upright(raw, w, h, ground):
    """True when what stands on the plain ground has a straight left and right edge, as a print has. A thing photographed
    on white (a phone, a chip) touches the sides of its own outline only in places: both were refused as mounts."""
    step = 2
    dark = lambda x, y: (raw[(y * w + x) * 3] * 3 + raw[(y * w + x) * 3 + 1] * 6 + raw[(y * w + x) * 3 + 2]) // 10 < ground
    cols = {x: [y for y in range(0, h, step) if dark(x, y)] for x in range(0, w, step)}
    held = [x for x, ys in cols.items() if len(ys) > 1]
    if not held:
        return False
    top, bottom = min(cols[x][0] for x in held), max(cols[x][-1] for x in held)
    tall = max(1, (bottom - top) // step + 1)
    near = max(4, w // 100)  # past a soft or slightly tilted edge
    return all(max(len(cols[x]) for x in held if abs(x - edge) <= near) >= STRAIGHT * tall for edge in (held[0], held[-1]))


def trim(path):
    """Cuts the borders off the JPEG at `path`, in place; a picture that cannot be read or cut stays as it is."""
    path = Path(path)
    size = focus.jpeg_size(path)
    if not size:
        return False
    w, h = size
    raw = focus._decode(path, w, h)
    if raw is None:
        return False
    left, top, right, bottom = edges(raw, w, h)
    if not (left or top or right or bottom):
        return False
    out = path.with_name(path.stem + ".trim.jpg")
    try:
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-noautorotate", "-i", str(path), "-vf",
                        f"crop={w - left - right}:{h - top - bottom}:{left}:{top}", "-q:v", "2", str(out)],
                       capture_output=True, timeout=60, check=True)
        os.replace(out, path)
    except (OSError, subprocess.SubprocessError):
        out.unlink(missing_ok=True)
        return False
    return True
