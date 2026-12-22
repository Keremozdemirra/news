"""Pictures the last site build already made. Every build drew the photos, share cards and crops of the whole archive again,
so each new story made it slower, until on 2026-12-15 it passed the job's time limit and the live site stood still for a week.
A picture is kept under a hash of everything it is made from, so a changed photo, headline or template makes a new one.

Off unless DESK_PIC_CACHE names a folder (site.yml sets it): tests and a build on the Mac draw everything."""
import hashlib
import os
import shutil
import threading
from pathlib import Path

VERSION = 1   # raise it to redraw everything, for a change the hash cannot see (another ffmpeg or Chrome)
_used, _lock, counts = set(), threading.Lock(), {"kept": 0, "made": 0}


def folder():
    d = os.environ.get("DESK_PIC_CACHE")
    return Path(d) if d else None


def key(*parts):
    """One name for a picture. A Path stands for the file's bytes, anything else for its text."""
    h = hashlib.sha256(str(VERSION).encode())
    for p in parts:
        h.update(b"\0" + (hashlib.sha256(p.read_bytes()).digest() if isinstance(p, Path) else str(p).encode()))
    return h.hexdigest()


def make(dest, parts, draw):
    """`dest` from the store, or drawn by draw() and stored. draw() says whether it worked; a failure is never stored."""
    root = folder()
    if root is None:
        return draw()
    dest = Path(dest)
    try:
        kept = root / (key(*parts) + dest.suffix)
    except OSError:
        return draw()
    with _lock:
        _used.add(kept.name)
    if kept.is_file() and kept.stat().st_size:
        shutil.copyfile(kept, dest)
        with _lock:
            counts["kept"] += 1
        return True
    ok = draw()
    if ok and dest.is_file():
        root.mkdir(parents=True, exist_ok=True)
        part = kept.with_name(f"{kept.name}.{threading.get_ident()}.part")
        shutil.copyfile(dest, part)
        part.replace(kept)   # whole or not at all: a build cut off here leaves no half picture behind
        with _lock:
            counts["made"] += 1
    return ok


def sweep():
    """Drop what this build did not use, so the store follows the site. Returns the counts and starts them again."""
    root = folder()
    if root is not None and root.is_dir():
        for f in root.iterdir():
            if f.name not in _used:
                f.unlink(missing_ok=True)
    got = dict(counts)
    _used.clear()
    counts.update(kept=0, made=0)
    return got
