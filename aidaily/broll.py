"""Archive footage behind the card text: a vetted clip library, like scenes.json for photos.

aidaily/broll.json lists clips a person watched frame by frame: wide B-roll of a kind of place or thing (an oil
field, a wind farm, a container terminal, a harvest, a runway, a motorway), with no identifiable person, no brand
the story does not name, and no event that could be mistaken for the news. Each clip records its source, licence,
author and page, and the second it starts at.

Allowed sources, checked 2026-11-27: Wikimedia Commons under CC0, CC BY (no SA, NC or ND), or public domain that
names a US federal author (footage.commons_check, the same rules as the photo guard), and NASA. Pexels's licence
allows edits and social posts, but its API needs a key and asks for a link back on every use; it is not used.

The clip must fit the headline the way a scene photo must (a rule's `match`, then scenes.fits for place-named or
one-subject clips), so a gas story never gets an oil field and a match report never gets a stadium concert. The
video always says what it is: "Archive footage from before this event" goes on screen beside the credit. When no
clip fits, the post keeps its photo and the photo moves instead.
"""
import json
import re
import subprocess
import urllib.parse
from pathlib import Path

from . import scenes

DATA = Path(__file__).with_name("broll.json")
LABEL = "Archive footage from before this event"
UA = "boardread.news build (+https://boardread.news/about/)"


def load():
    data = json.loads(DATA.read_text())
    from . import pdclips  # the public-domain federal tier (E046): the same fields, so pick() ranks it with the rest
    return {**data, "clips": data["clips"] + pdclips.clips() + found()}


def _found_path():
    from . import desk
    return desk.STATE / "footage_found.json"


def found():
    """Clips discover() found and checked for a story, kept so the audit and the later renders read the same clip again."""
    try:
        clips = json.loads(_found_path().read_text()).get("clips", [])
    except (OSError, ValueError):
        return []
    from . import footage
    return [c for c in clips if c.get("author") not in footage.commercial_accounts()]


def record(clip):
    # every library clip carries the day it was checked (test_broll.Library); a caller that left it out is stamped today
    clip = dict(clip, checked=clip.get("checked") or __import__("datetime").date.today().isoformat())
    clips = [c for c in found() if c["id"] != clip["id"]]
    prior = next((c for c in found() if c["id"] == clip["id"]), None)
    if prior:
        clip = dict(clip, **{"for": list(dict.fromkeys(prior.get("for", []) + clip.get("for", [])))})
    path = _found_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"clips": (clips + [clip])[-300:]}, indent=1) + "\n")


def discover(post, now=None, log=None):
    """A licensed clip found by search for this story (footage.match: the NASA library, Wikimedia Commons under CC0, CC BY or
    federal public domain, and the Internet Archive's federal public-domain items), checked on the file itself (readable,
    long enough, 720 p, no face in the stills, not a slate), recorded and returned in the library's shape; None when the
    library has no clip for it and nothing found passes. The agency, wire and company refusals are footage.match's."""
    from . import footage as F
    try:
        c, _ = F.match(post, now, log=log)
        if not c:
            return None
        url = {"nasa": lambda: F.nasa_files(c)[0][0], "commons": lambda: c["url"], "archive": lambda: F.archive_file(c),
               "dvids": lambda: F.dvids_file(c), "kremlin": lambda: F.kremlin_file(c)}.get(c["source"], lambda: c["url"])()  # ecav, bluesky, telegram carry their file in the candidate
        if not url:
            return None
        dur, height = F.probe(url)
        if not F.MIN_SECONDS + 2 <= dur <= c.get("max_seconds", F.MAX_SECONDS) or height < 720:
            return None
        start = F.pick_start(url) if c["source"] == "nasa" else 0.0
        seconds = int(min(dur, start + 90))
        official = c["source"] in F.OFFICIAL  # officials at work on their government's own camera may be on screen
        if seconds - start < 8 or (not official and F.shows_people(url, start, min(seconds - start, 30))):
            return None
        if c["source"] in ("bluesky", "telegram", "kremlin"):  # an official account (or a feed that carries a channel's bug) may re-post TV; the clip is judged on its own stills
            from . import videodesk
            tv, why = videodesk.broadcast_overlay(url, start, min(seconds - start, 30), c["source"])
            if tv:
                if log is not None:
                    log.append(("discover", f"broadcaster overlay: {why}"))
                return None
    except Exception as e:  # noqa: BLE001  no footage is a normal outcome: the photo moves instead
        if log is not None:
            log.append(("discover", f"failed: {str(e)[:80]}"))
        return None
    who = re.sub(r"\s+", " ", c["creator"]).strip() if c["source"] != "nasa" else (c["creator"] if c["creator"].startswith("NASA") else "NASA")
    clip = {"id": f"{c['source']}-{re.sub(r'[^a-z0-9]+', '-', c['id'].lower()).strip('-')[:60]}", "source": c["source"], "url": url,
            "file": c["id"].removeprefix("File:"), "licence": c["licence"] if c["source"] != "archive" else "public domain",
            "author": who, "page": c["page"], "date": c["date"].date().isoformat(), "start": start, "seconds": seconds, "people": official,
            "match": ".", "dynamic": True, "for": [post["headlines"][0]], "age": c.get("age", ""), "audio": False,
            "alt": c["title"], "said": f"{c['title']} {F._strip(c.get('desc') or '')}"[:1500], "own": bool(c.get("own")), "aliases": c.get("aliases"), "checked": (now or __import__("datetime").datetime.now()).date().isoformat()}
    record(clip)
    return clip


def credit(clip):
    """What the licence needs, after the label. CC BY: creator, licence, source, and that it was changed."""
    who = clip.get("author") or "unknown author"
    lic = clip["licence"]
    src = {"nasa": "NASA", "archive": "the Internet Archive", "dvids": "DVIDS", "ecav": "the European Commission Audiovisual Service",
           "kremlin": "kremlin.ru", "bluesky": "Bluesky", "telegram": "Telegram"}.get(clip["source"], "Wikimedia Commons")
    event = clip.get("age") == "event"  # footage of the event itself is no "archive footage from before"
    label = "" if event else f"{LABEL}. "
    if clip["source"] in ("bluesky", "telegram"):
        return f"{label}Video: {who}, on {src}"
    if clip["source"] == "kremlin":  # CC BY 4.0 asks for a reference to the source, the licence and a note of the change
        tail = "Video: kremlin.ru, CC BY 4.0. Edited"
    elif lic.startswith("CC0"):
        tail = f"Video: {who}, CC0, via {src}"
    elif lic.startswith("CC BY"):
        tail = f"Video: {who}, {lic}, via {src}. Edited"
    else:
        tail = f"Video: {who}, public domain, via {src}"
    return f"{label}{tail}"


def fits(clip, headline, min_seconds=0):
    from . import footage as F
    if clip.get("people") and clip.get("source") not in F.OFFICIAL:  # an official's own camera is the one place people may be on screen
        return False
    if clip.get("dynamic"):   # found for these headlines by discover(): the search was the fit
        return headline in clip.get("for", []) and (not min_seconds or clip.get("seconds", 0) - clip.get("start", 0) >= min_seconds)  # identifiable people stay out unless a clip is the story's own subject, which this library never is
    if min_seconds and clip.get("seconds", 0) - clip.get("start", 0) < min_seconds:
        return False
    if not re.search(clip["match"], headline or "", re.I):
        return False
    # one weak word is no subject: "arms export rules" put a container ship behind a Swiss referendum (craft review
    # 2026-11-30). The scene photos' scoring applies: a strong term counts in full, a weak one half.
    if scenes.rule_score(clip, headline, headline) < 2:
        return False
    if clip.get("skip") and re.search(clip["skip"], headline or "", re.I):
        return False
    if not scenes.fits(clip, headline):
        return False
    return names_the_subject(clip, headline)


def names_the_subject(clip, headline):
    """The rule of the search (footage.relevance) applied to the library: the story's specific subject (the named person, company,
    product, mission or place; not a country, an agency or a date) must appear in the clip's title or description, else there is
    no clip. A regex on a kind of thing put a rice harvest under Declan Rice, a traffic timelapse under Trump's pardons, a rocket launch
    under the Roman Space Telescope's first images and the ISS under an Nvidia story (owner, 8 Dec 2026)."""
    from . import footage as F
    named = [n for n in F.subjects({"headlines": [headline or ""]}) if n.lower() not in F.GENERIC]
    if not named:
        return False
    squash = lambda t: re.sub(r"[\s\-_]+", "", str(t).lower().replace("\u2019", "'"))  # noqa: E731
    text = squash(" ".join(str(clip.get(k, "")) for k in ("id", "file", "nasa_id", "alt", "title")))
    return any(squash(n) in text for n in named)


def best(post, used=(), min_seconds=0, seed="", search=True):
    """The clip for a story: when it names a specific subject (a telescope, a ship, a company: footage.GENERIC lists the names that
    are no subject) a clip found for that subject comes first, since the library's regex clips are wide B-roll of a kind of thing
    (a rocket launch under a story about a telescope's images); else, or when the search finds none, the library's clip."""
    from . import footage as F
    head = post["headlines"][0]
    if search and any(x.lower() not in F.GENERIC for x in F.subjects(post)):
        found_ = discover(post)
        if found_ and (not min_seconds or usable(found_) >= min_seconds):
            return found_
    return pick(head, used=used, min_seconds=min_seconds, seed=seed)


MAX_SAME_DAY = 2  # one clip at most twice in 24 hours, even when nothing else fits: after that the photo moves


def pick(headline, used=(), min_seconds=0, data=None, seed=""):
    """The clip for a headline, or None. `used` lists the clip ids of the last 24 hours, one entry per use. A clip
    not used today comes first (rotated by the story, like scene photos); then the least used one, while it is
    under MAX_SAME_DAY."""
    clips = [c for c in (data or load())["clips"] if fits(c, headline, min_seconds)]
    used = list(used)
    clips = [c for c in clips if used.count(c["id"]) < MAX_SAME_DAY]
    if not clips:
        return None
    fresh = [c for c in clips if c["id"] not in used]
    pool = fresh or sorted(clips, key=lambda c: used.count(c["id"]))[:1]
    ring = scenes.order([dict(c, file=c["id"]) for c in pool], set(), seed=seed or headline)
    return next(c for c in pool if c["id"] == ring[0]["file"])


def source_url(clip, size="1080p"):
    """Commons serves VP9 transcodes beside the original; a 1080p one is far smaller than a 4K original and is what
    the card needs. NASA clips carry their MP4 URL."""
    if clip["source"] != "commons" or clip.get("url"):
        return clip["url"]
    name = clip["file"].replace(" ", "_")
    path = clip["path"]  # "c/c8": the two hash folders Commons files sit in
    q = urllib.parse.quote(name)
    return f"https://upload.wikimedia.org/wikipedia/commons/transcoded/{path}/{q}/{q}.{size}.vp9.webm"


def still_ok(clip, info_fn=None):
    """The clip's licence read again at render time, like a photo's: (ok, why)."""
    if clip["source"] != "commons":
        return True, ""
    from . import footage as F
    info_fn = info_fn or (lambda f: F._json(f"{F.COMMONS_API}?action=query&format=json&prop=imageinfo&iiprop=extmetadata"
                                              f"&iiextmetadatafilter={F.COMMONS_META}&titles={urllib.parse.quote('File:' + f)}"))
    try:
        page = next(iter(info_fn(clip["file"])["query"]["pages"].values()))
        meta = {k: F._strip(v.get("value", "")) for k, v in page["imageinfo"][0]["extmetadata"].items()}
    except Exception as e:  # noqa: BLE001  unreachable: no footage this time, the photo moves instead
        return False, f"licence could not be read: {str(e)[:80]}"
    c = {"licence": meta.get("LicenseShortName", ""), "creator": meta.get("Artist", ""), "credit": meta.get("Credit", ""),
         "desc": meta.get("ImageDescription", ""), "restrictions": meta.get("Restrictions", "")}
    if c["licence"] != clip["licence"]:
        return False, f"licence now reads {c['licence']!r}, recorded {clip['licence']!r}"
    bad = F.commons_check(c)
    return (not bad), "; ".join(bad)


def trim(clip):
    """ffmpeg's arguments that cut a source's own banner off the picture. The White House lays "Text POTUS to 45470" and a QR code over the lowest
    18 % of every live recording: an advert, and not ours (18 Dec 2026, measured on a 1080p frame: it begins at 882)."""
    return ["-vf", "crop=iw:trunc(ih*0.405)*2:0:0"] if clip["source"] == "whitehouse" else []


def fetch(clip, dest, seconds):
    """The clip's working segment as a local file (one request, the needed seconds only)."""
    dest = Path(dest)
    for size in ("1080p", "720p"):
        # the clip's own sound comes along only when a person checked it (no music, no speech): audio.py
        sound = ["-c:a", "aac", "-b:a", "192k", "-ac", "2"] if clip.get("audio") else ["-an"]
        p = subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-user_agent", UA, "-ss", str(clip.get("start", 0)),
                            "-t", f"{seconds + 0.5:.2f}", "-i", source_url(clip, size), *sound, *trim(clip), "-c:v", "libx264",
                            "-preset", "veryfast", "-crf", "14", str(dest)], capture_output=True, text=True, timeout=300)
        if p.returncode == 0 and dest.exists() and dest.stat().st_size:
            return dest
    raise RuntimeError(f"footage {clip['id']}: {p.stderr[-200:]}")


def _letters_outside(frame, width, box):
    """Look for a band of high-contrast letter strokes extending outside the crop."""
    left, top, right, bottom = box
    # Allow two anti-aliased pixels between ink and background. Architecture often
    # repeats vertical edges but rarely has this many short, contrasting strokes.
    streak = 0
    for y in range(len(frame) // width):
        row = frame[y * width:(y + 1) * width]
        edges = [m.start() for m in re.finditer(rb"[\x00-\x50][\x51-\xae]{0,2}[\xaf-\xff]", row)
                 if row[m.end() - 1] - row[m.start()] >= 125]
        ink = any(b - a <= 135 and (a < left or b >= right or y < top or y >= bottom)
                  for a, b in zip(edges, edges[6:]))
        streak = streak + 1 if ink else 0
        if streak >= 4:
            return True
    return False


def cuts_text(path, sw, sh, w, h, seconds, fx=0.5, offset=0):
    """Sample the segment being played. Measure against its actual crop, including off-centre focus."""
    aw = min(sw, sh * w / h)
    ah = aw * h / w
    if sw - aw < 2 and sh - ah < 2:
        return False
    x = min(max(fx * sw - aw / 2, 0), sw - aw)
    y = (sh - ah) / 2
    scale = 640 / max(sw, sh)
    width, height = round(sw * scale), round(sh * scale)
    box = tuple(round(v * scale) for v in (x, y, x + aw, y + ah))
    frames = subprocess.run(["ffmpeg", "-v", "error", "-ss", str(offset), "-t", str(seconds), "-i", str(path),
                             "-vf", f"fps=3:round=up,scale={width}:{height}:flags=area,format=gray",
                             "-f", "rawvideo", "-"], capture_output=True, check=True, timeout=30).stdout
    size = width * height
    return any(_letters_outside(frames[i:i + size], width, box) for i in range(0, len(frames), size))


def background(src_w, src_h, w, h, seconds, fps=30, fx=0.5, src="[0:v]", out="[bg]", path=None, offset=0, fit_top=None):
    """Cover the window unless it would cut lettering. Keep both layers on the same clock."""
    if path and cuts_text(path, src_w, src_h, w, h, seconds, fx, offset):
        y = "(H-h)/2" if fit_top is None else f"min({fit_top},(H-h)/2)"
        return (f"{src}fps={fps},trim=duration={seconds},setpts=PTS-STARTPTS,split[ground][whole];"
                f"[ground]scale={w}:{h}:force_original_aspect_ratio=increase,crop={w}:{h},setsar=1,"
                f"scale=108:192:flags=area,gblur=sigma=4,scale={w}:{h}:flags=bicubic,setsar=1,"
                "eq=brightness=-0.28:saturation=0.8[soft];"
                f"[whole]scale={w}:{h}:force_original_aspect_ratio=decrease:force_divisible_by=2:flags=lanczos,setsar=1[fit];"
                f"[soft][fit]overlay=(W-w)/2:'{y}',format=rgba{out}")
    aw = min(src_w, src_h * w / h)
    ah = aw * h / w
    ax = min(max(fx * src_w - aw / 2, 0), src_w - aw)
    ay = (src_h - ah) / 2
    return (f"{src}crop={int(aw)}:{int(ah)}:{int(ax)}:{int(ay)},fps={fps},scale={w}:{h}:flags=lanczos,setsar=1,"
            f"trim=duration={seconds},setpts=PTS-STARTPTS,format=rgba{out}")


def usable(clip):
    return clip.get("seconds", 0) - clip.get("start", 0)
