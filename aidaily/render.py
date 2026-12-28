"""Render stories to PNG cards (and the weekly carousel to PDF) with headless Chrome.

The daily video was cut on 2026-09-28. Templates live in templates.py.
"""
import shutil
import subprocess
import tempfile
from datetime import datetime
from pathlib import Path

from . import templates as T

MAC_CHROME = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
# the GitHub Actions Ubuntu image ships google-chrome on PATH
CHROME = MAC_CHROME if Path(MAC_CHROME).exists() else (shutil.which("google-chrome") or shutil.which("chromium") or "google-chrome")


def thumb(src, out, width, quality=80):
    """A smaller JPEG for the web pages, so a reader on a phone does not pull the 1080 px card. `width` is a ceiling on the longer
    side: a picture already smaller is only re-encoded, never enlarged (sips -Z and an ffmpeg scale both enlarge, which made a 800 px
    photo a soft 1400 px one)."""
    from . import focus
    size = focus.jpeg_size(src)
    if size and max(size) <= width:
        width = max(size)
    if shutil.which("sips"):
        cmd = ["sips", "-Z", str(width), "-s", "format", "jpeg", "-s", "formatOptions", str(quality), str(src), "--out", str(out)]
    else:
        cmd = ["ffmpeg", "-y", "-loglevel", "error", "-i", str(src), "-vf", f"scale='min({width},iw)':-2", "-q:v", str(2 if quality >= 90 else 4), str(out)]
    subprocess.run(cmd, check=True, capture_output=True, timeout=60)
    return out


def jpeg(png, quality=92):
    """Instagram takes JPEG only. sips on macOS, ffmpeg elsewhere; no Python image package needed."""
    out = Path(png).with_suffix(".jpg")
    if shutil.which("sips"):
        cmd = ["sips", "-s", "format", "jpeg", "-s", "formatOptions", str(quality), str(png), "--out", str(out)]
    else:
        cmd = ["ffmpeg", "-y", "-loglevel", "error", "-i", str(png), "-q:v", "2", str(out)]
    subprocess.run(cmd, check=True, capture_output=True, timeout=60)
    return out


# Chrome's own message when it finished the page but not its shutdown in time: on a busy machine it then exits
# non-zero although the screenshot or the DOM is complete (seen 2026-11-30 with the load average above 25)
TEARDOWN = "Teardown watchdog expired"


def chrome(args, out=None, timeout=60, tries=2):
    """Headless Chrome with a profile of its own per call (several renders can run at once without fighting over one);
    returns its stdout. `out` is the file the call must write. A second try: Chrome now and then aborts on start
    (SIGABRT, 2026-11-26), and one crash must not cost a run's posts. A non-zero exit is accepted only when the work is
    there (the file written by this call, or the DOM on stdout) and Chrome says its teardown timed out."""
    for attempt in range(1, tries + 1):
        if out is not None:
            Path(out).unlink(missing_ok=True)  # so a file found afterwards was written by this call
        with tempfile.TemporaryDirectory() as profile:
            try:
                r = subprocess.run([CHROME, "--headless=new", "--mute-audio", "--use-mock-keychain", "--disable-gpu", f"--user-data-dir={profile}", *args],
                                   capture_output=True, text=True, errors="replace", timeout=timeout)
            except subprocess.TimeoutExpired:
                if attempt == tries:
                    raise
                continue
        done = Path(out).exists() and Path(out).stat().st_size > 0 if out is not None else bool(r.stdout.strip())
        if r.returncode == 0 or (done and TEARDOWN in r.stderr):
            return r.stdout
        if attempt == tries:
            raise subprocess.CalledProcessError(r.returncode, [CHROME, *args], r.stdout, r.stderr)


INK = "<!--ink-->"  # a still cover whose wordmark takes its ink from what lies under it


def prepared(html_text, h):
    """The page as it is drawn and measured. A cover is inked here, when it is rendered, so building its HTML starts no browser."""
    if INK not in html_text:
        return html_text
    from . import cards
    return cards.inked(html_text.replace(INK, ""), h)


def shoot(html_text, png, w, h):
    html_text = prepared(html_text, h)
    with tempfile.NamedTemporaryFile("w", suffix=".html", delete=False) as f:
        f.write(html_text)
    try:
        chrome(["--hide-scrollbars", f"--window-size={w},{h}", "--virtual-time-budget=6000", f"--screenshot={png}",
                f"file://{f.name}"], out=png)
    finally:
        Path(f.name).unlink(missing_ok=True)


def pdf(html_text, out_pdf):
    with tempfile.NamedTemporaryFile("w", suffix=".html", delete=False) as f:
        f.write(html_text)
    subprocess.run([CHROME, "--headless=new", "--mute-audio", "--use-mock-keychain", "--disable-gpu", "--no-pdf-header-footer", "--virtual-time-budget=6000",
                    f"--print-to-pdf={out_pdf}", f"file://{f.name}"], check=True, capture_output=True, timeout=90)
    Path(f.name).unlink()


def pack(slots, out_dir, brand=T.BRAND):
    """One card per story across the day's slots, plus manifest.json for the share page.

    Returns the list of card files, in slot order (breaking first).
    """
    import json
    out = Path(out_dir)
    # a rerun must never leave yesterday's card beside today's
    if out.exists():
        shutil.rmtree(out)
    out.mkdir(parents=True)
    files, manifest, seen = [], [], set()
    for slot in ("breaking", "funding", "top", "business"):
        for s in slots.get(slot, []):
            if s["url"] in seen:
                continue
            seen.add(s["url"])
            f = out / f"card-{len(files) + 1:02d}.png"
            shoot(T.card(s, brand), f, 1080, 1350)
            files.append(f)
            manifest.append({"file": f.name, "slot": slot, "url": s["url"], "headline": s.get("headline") or s["title"],
                             "category": s.get("category", ""), "source": s.get("source", ""),
                             "x_post": s.get("x_post", ""), "linkedin_post": s.get("linkedin_post", ""),
                             "score": s.get("score", 0), "photo_file": s.get("_assets", {}).get("file", ""),
                             "photo_kind": s.get("_assets", {}).get("kind", ""), "photo_alt": s.get("_assets", {}).get("alt", ""),
                             "photo_alt_file": s.get("_assets", {}).get("file", ""),
                             # what the card drew, so the record, the credit and the site's photo are that asset
                             "credit": s.get("_assets", {}).get("credit", ""), "photo": s.get("_assets", {}).get("photo", ""), "outlets": len(s.get("timeline") or s.get("outlets") or [])})
    (out / "manifest.json").write_text(json.dumps(manifest, indent=1))
    return files
