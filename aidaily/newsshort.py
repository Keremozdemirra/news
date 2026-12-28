"""A news Short in the look of the feed covers: a full-bleed photo of the story's subject, a soft black fade rising from the
bottom, one white headline, the wordmark top-left, and the voice's words as captions over the fade.

Why this module exists (7 Dec 2026). Eight samples of the earlier builds scored 7.0 at best against a 7.5 bar, and the
owner rejected the look they shared. What failed, in the judges' own words, and what this builder does instead:

  - Pictures. One photo of a sign or a building held through three framings; a tree hiding the tower. Here every beat is a
    different on-subject picture (a person's portrait for a person, the place for a place), found for the story, looked at
    by a person before a render, and a picture is never repeated.
  - Dark empty cards. A figure card, a sum card and an end card were flat dark frames with type on them: the shape the owner
    rejected on 2 Dec. Nothing here is type on a flat field. A figure is set large over the photo; the end is the last photo.
  - Boxes. Plates, credit chips and a black box behind every caption line. Here type sits straight on the photo and its
    fade; the only dark is the bottom gradient.
  - Captions on lettering and on the headline plate. The headline is the first beat's only text and its sentence is the
    one the voice speaks; captions begin with the second beat, in a band that ends above YouTube's bottom 350 px.
  - A caption that left a speaker half-covered by a plate in a close-up. The face is placed in the upper half of every
    framing by the beat's camera centre, and a picture of a person who is not the story's subject carries a name line.

The voice is the one the owner picked (ElevenLabs, voicedbrief.VOICE_ID); every sentence is spoken on its own so the
words, their timings and the cuts come from the same source. Sentences come from the record (dek and body) and from
what the newsrooms named for the story reported, nothing else.

Standard library, numpy-free: Chrome shoots the text layers, ffmpeg does the camera, the cuts and the mix.
"""
import json
import math
import re
import shutil
import subprocess
import tempfile
import urllib.parse
from pathlib import Path

from . import briefmotion as BM
from . import cardvideo as CV
from . import templates as T
from . import video as V
from . import voicedbrief as VB

W, H, FPS = 1080, 1920, 30
LEAD, GAP, TAIL = 0.2, 0.25, 0.6
HOOK_MAX = 3.5  # the headline's shot: a longer hook sentence hands over to captions on a second framing of its picture
MAX_SHOT = 4.4  # a picture held longer than this is cut to a second framing of itself (never a third)
LEFT, TEXT_W = 64, 840  # the text column: clear of the right-hand button column the players draw
SAFE_BOTTOM = 1570  # YouTube draws its title, channel and caption in the bottom 350 px
CAP_BOTTOM = 1500
ZM = BM.ZM
LUFS, PEAK = -14.0, -1.5
ENC = ["-c:v", "libx264", "-profile:v", "high", "-preset", "medium", "-crf", "18", "-maxrate", "9M", "-bufsize", "18M",
       "-g", "60", "-keyint_min", "60", "-sc_threshold", "0", "-pix_fmt", "yuv420p",
       "-color_range", "tv", "-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709",
       "-c:a", "aac", "-b:a", "160k", "-ar", "48000", "-ac", "2", "-movflags", "+faststart", "-use_editlist", "0"]


def run(cmd, timeout=900):
    return subprocess.run(cmd, check=True, capture_output=True, text=True, timeout=timeout)


def run_bytes(cmd, timeout=900):
    return subprocess.run(cmd, check=True, capture_output=True, timeout=timeout).stdout


# ---- pictures ---------------------------------------------------------------------------------------------------------

def flickr_owner(wikitext):
    """The Flickr owner Commons' licence review recorded ({{FlickreviewR|...|author=Senate Democrats|...}}), or the owner a "Files from the
    X Flickr stream" category names, or "". Commons' author field can name the institution the picture is about ("United States
    Senate") where the reviewed account is the one that published it."""
    m = re.search(r"(?is)\{\{\s*flickreview[^{}]*?\bauthor\s*=\s*([^|}\n]+)", wikitext or "")
    if m:
        return m.group(1).strip()
    c = re.search(r"\[\[Category:Files from the (.+?) Flickr stream\]\]", wikitext or "")
    return c.group(1).strip() if c else ""


def reviewed_credit(credit, wikitext):
    """The credit with the author replaced by the reviewed Flickr owner when there is one and it differs."""
    owner = flickr_owner(wikitext)
    m = re.match(r"^(Photo: )(.+?)(, (?:CC|Public|Apache)[^,]*.*)$", credit)
    if owner and m and owner.lower() not in m.group(2).lower() and m.group(2).lower() not in owner.lower():
        return f"{m.group(1)}{owner}{m.group(3)}"
    return credit


def _wikitext(E, name):
    import urllib.parse
    try:
        return E._get("https://commons.wikimedia.org/w/api.php?action=parse&format=json&prop=wikitext&page=" + urllib.parse.quote("File:" + name))["parse"]["wikitext"]["*"]
    except (OSError, KeyError, ValueError):
        return ""


def fetch_photo(name, dest, width=2400):
    """(path, credit) of a Commons file with its licence read again now: CC0, CC BY or public domain, no agency. The credit names the
    Flickr owner from the licence review (this file's, or its parent's for a crop) when Commons recorded one."""
    from . import entities as E
    info = E._commons_info(name, width=width)
    ok, credit = E.photo_ok(info)
    if not ok:
        raise ValueError(f"{name}: licence does not allow reuse")
    wt = _wikitext(E, name)
    if not flickr_owner(wt):
        parent = re.search(r"(?is)\{\{\s*(?:extracted from|image extracted)\s*\|\s*(?:1=)?([^|}]+)", wt)
        if parent:
            wt += "\n" + _wikitext(E, parent.group(1).strip())
    credit = reviewed_credit(credit, wt)
    Path(dest).write_bytes(E._get(info.get("thumburl") or info["url"], raw=True))
    shown = E.clean_credit(credit) + (". Edited" if re.search(r"\bCC BY\b", credit) else "")
    return Path(dest), shown


MIN_WINDOW_PX = 720  # a window narrower than this many source pixels would be blown up past 1.5x: not used
CHIN_MAX = 1100  # no chin below this line of a 1920 frame that carries words: they start under it
CARD_CHIN = 960  # the ground of a code-drawn card: the white card starts at CARD_TOP, under the chin
CARD_TOP = 1000
MOVE_UP = 110  # the most a picture is moved up to lift a chin, in frame px


def face_span(path, head=None):
    """(top, chin) of the face in a picture, as shares of its height, or None: the head box the picture check measured, else the
    same finder the cover gate uses."""
    if head:
        return head[1], head[3]
    from . import focus
    dims = focus.jpeg_size(path) or CV.probe_size(path)
    # widest=1.0: in a portrait of one person a head that fills most of the width is still the head
    face = focus.detect_face(path, size=dims, widest=1.0)
    if not face or not 0.15 <= face[0] <= 0.85 or face[1] > 0.6:
        return None
    across = face[2] * dims[0] / dims[1]  # the head's width as a share of the picture's height
    return max(0.0, face[1] - 0.65 * across), min(1.0, face[1] + 0.75 * across)


def face_place(sw, sh, span, cx, chin_max):
    """(x, y, width, height) of the picture on the frame so the chin ends at or above chin_max. The picture keeps its own top edge
    at the frame's top, so no head is cut: it is made smaller until the chin fits, never narrower than the frame. Only when that is
    not enough is it moved up, and never past the top of the head (nor far, since the finder can take a bright jacket for a face)."""
    top, chin = span
    cover = max(W / sw, H / sh)
    least = max(W / sw, 0.75 * H / sh)
    k = min(cover, max(least, chin_max / (chin * sh)))
    w, h = max(W, round(sw * k)), round(sh * k)
    x = min(max(W / 2 - cx * w, W - w), 0)
    y = max(min(0, chin_max - chin * h), -min(top * h, MOVE_UP))
    return round(x), round(y), w, h


def face_frame(path, dest, chin_max=CHIN_MAX, head=None, fx=0.5):
    """(1080x1920 picture with the chin above chin_max, edited) or None when the picture has no face to keep clear. Where the
    picture ends above the foot of the frame, its foot melts into a soft dark copy of itself; that counts as an edit."""
    span = face_span(path, head)
    if not span:
        return None
    sw, sh = CV.probe_size(path)
    x, y, w, h = face_place(sw, sh, span, (head[0] + head[2]) / 2 if head else fx, chin_max)
    seen = min(h + y, H)
    shown = f"scale={w}:{h}:flags=lanczos,crop={W}:{seen}:{-x}:{-y}"
    edited = seen < H
    if edited:
        graph = (f"split[a][b];[b]scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H},gblur=sigma=60,eq=brightness=-0.12[bg];"
                 f"[a]{shown},format=rgba,geq=r='r(X,Y)':g='g(X,Y)':b='b(X,Y)':a='255*clip((H-Y)/220,0,1)'[top];[bg][top]overlay=0:0")
    else:
        graph = shown
    run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(path), "-filter_complex", graph + ",format=rgb24", "-frames:v", "1", str(dest)])
    return Path(dest), edited


def clear_faces(pics, tmp):
    """Every photograph of a person is reframed once, so no words and no card lie on a face. A picture of several people keeps its
    own framing (head_plan), which already leaves the others out."""
    for n, pic in enumerate(pics):
        if pic.get("card") or pic.get("clip") or not pic.get("face", True) or pic.get("others"):
            continue
        framed = face_frame(pic["path"], Path(tmp) / f"clear{n}.png", head=pic.get("head"), fx=pic.get("fx") or 0.5)
        if framed:
            pic.update(path=framed[0], head=None, fx=0.5, fy=0.5, face=False, z=1.0, edited=pic.get("edited") or framed[1])


HEAD_TOP = 0.13  # a head's top sits this far (of the window's height) below the window's top: clear of the wordmark


def head_move(head, src_size):
    """The framing that keeps a whole head in frame with headroom: `head` is the head's box as fractions of the picture
    (x0, y0, x1, y1), src_size its pixel size. The zoom is the largest at which the head is at most half the window's height and
    three quarters of its width, never under 1; the window's centre puts the head's top HEAD_TOP below the window's top, which leaves
    the slow push (slow_push) room to come closer with the head whole. Returns BM.camera's tuple."""
    x0, y0, x1, y1 = head
    sw, sh = src_size
    k = max(W * ZM / sw, H * ZM / sh)  # the canvas is the picture scaled to cover a window ZM times the output
    cw, ch = sw * k, sh * k
    vw1, vh1 = W * ZM / cw, H * ZM / ch  # the window's size as fractions of the picture at zoom 1
    z = max(1.0, min(0.75 * vw1 / max(x1 - x0, 1e-6), 0.5 * vh1 / max(y1 - y0, 1e-6), sw * vw1 / MIN_WINDOW_PX))
    vh = vh1 / z
    cy = min(1 - vh / 2, max(vh / 2, y0 + (0.5 - HEAD_TOP) * vh))
    cx = (x0 + x1) / 2
    return (z, z, (cx, cy), (cx, cy))


def head_headroom(head, src_size):
    """The head's top as a fraction of the window's height below the window's top, with the best centre the picture allows."""
    z0, _, (_, cy), _ = head_move(head, src_size)
    sw, sh = src_size
    k = max(W * ZM / sw, H * ZM / sh)
    vh = H * ZM / (sh * k) / z0
    return (head[1] - (cy - vh / 2)) / vh


def window_box(move, src_size):
    """The picture region (x0, y0, x1, y1 as fractions) a camera move shows at its widest (the end of a pull, the start of a push)."""
    z = min(move[0], move[1])
    (cx, cy) = move[2]
    sw, sh = src_size
    k = max(W * ZM / sw, H * ZM / sh)
    vw, vh = W * ZM / (sw * k) / z, H * ZM / (sh * k) / z
    return (cx - vw / 2, cy - vh / 2, cx + vw / 2, cy + vh / 2)


def overlaps(a, b):
    return a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3]


def clear_of_others(move, others, src_size):
    """No part of another person's face (boxes given for the picture, as fractions) falls inside the window of the move."""
    win = window_box(move, src_size)
    return not any(overlaps(win, o) for o in others)


def shift_clear(move, head, others, src_size, step=0.01, limit=0.3):
    """Move the window sideways, as little as it takes, until no other face is in it while the whole head still is. Returns the new move
    or None when no such window exists (the caller falls back: a cut-out on a dark field, or another picture)."""
    if clear_of_others(move, others, src_size):
        return move
    (cx, cy) = move[2]
    for i in range(1, int(limit / step) + 1):
        for sign in (1, -1):
            m = (move[0], move[1], (cx + sign * i * step, cy), (cx + sign * i * step, cy))
            wx0, _, wx1, _ = window_box(m, src_size)
            if wx0 <= head[0] and head[2] <= wx1 and clear_of_others(m, others, src_size):
                return m
    return None


def stage_cutout(cut, dest):
    """A cut-out PNG (alpha) set on a dark field, scaled to stand in the lower three quarters with room above the head for the
    wordmark. Raises when the matte is not a single subject."""
    from . import cutout
    box = cutout.bbox(cut)
    if not box or not 0.08 <= cutout.coverage(cut) <= 0.92:
        raise RuntimeError("the matte found no single subject")
    sw, sh = CV.probe_size(cut)
    x0, y0, x1, y1 = box
    cw, ch = round((x1 - x0) * sw), round((y1 - y0) * sh)
    scale = min(1000 / cw, 1330 / ch)
    ow, oh = round(cw * scale), round(ch * scale)
    run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i", f"color=c=0x15110e:s={W}x{H}", "-i", str(cut), "-filter_complex",
         f"[1:v]crop={cw}:{ch}:{round(x0 * sw)}:{round(y0 * sh)},scale={ow}:{oh}[c];[0:v][c]overlay=x={(W - ow) // 2}:y={1500 - oh}:format=auto,format=rgb24[o]",
         "-map", "[o]", "-frames:v", "1", str(dest)])
    return Path(dest)


def cached_cutout(path):
    """The cut-out already in the desk's cut-out cache for this photograph (aidaily/cutout.py names it by the photo's hash), or None.
    Nothing is made here: a render never waits on, or fails for, a matte."""
    import hashlib
    from . import cutout
    try:
        out = cutout._cache() / f"cut-{hashlib.sha1(Path(path).read_bytes()).hexdigest()[:16]}.png"
    except OSError:
        return None
    return out if out.exists() else None


def cutout_on_dark(path, dest):
    """A person set on a dark field (the covers' treatment) when a photograph has no frame that shows them without someone else's face or
    an agency's seal: Apple Vision's matte (aidaily/cutout.py's tool, run directly: this is a preview render on a Mac, the desk's
    growth.cutouts switch is for the published cards) of the one person in the picture. Raises when no matte can be made."""
    import subprocess as _sp
    from . import cutout
    tool = cutout._tool()
    if tool is None:
        raise RuntimeError("no cut-out tool on this machine")
    cut = Path(dest).with_suffix(".cut.png")
    _sp.run([str(tool), str(path), str(cut)], check=True, capture_output=True, timeout=120)
    return stage_cutout(cut, dest)


def name_unverified(pic, head, others):
    """A shot's name line sits under the named face, so no other face may be in that frame, frontal or in profile. A picture of a person
    is checked only when somebody has looked at it: `solo` (one face, seen) or a marked `head` with the other faces' boxes. Anything else
    that names a person, and any `group` picture left unmarked, is unverified."""
    if pic.get("solo"):
        return False
    if pic.get("group") and not (head and others):
        return True
    return bool(pic.get("who")) and not (head and others)


def resolve_unclear(plan, spec, tmp):
    """A render never stops for a head that no window shows without another person's face, and no named shot is left unchecked. For each
    such shot, in order: the cut-out of that photograph when one is already cached (set on a dark field, credited as edited); else the
    next eligible picture of the story that no shot uses yet; else a place picture (the story's place, never a face). The shot's picture
    index is replaced in the plan; labels and credits follow the new picture.
    Afterwards a picture that comes back later in the video (not as the second framing of the shot just before it) is replaced by the next
    eligible picture nobody uses; when every picture is spent it stays."""
    tmp = Path(tmp)
    used = {sh["pic"] for sh in plan}

    def clear(pic):
        head, others = pic.get("head"), pic.get("others", ())
        if name_unverified(pic, head, others):
            return False
        return not (head and others) or head_plan(pic["path"], head, tmp / "probe-clear.png", others=others)[1] is not None

    for sh in plan:
        pic = spec["pics"][sh["pic"]]
        head, others = sh.get("head", pic.get("head")), sh.get("others", pic.get("others", ()))
        if not name_unverified(pic, head, others) and (not (head and others) or head_plan(pic["path"], head, tmp / "probe-clear.png", others=others)[1] is not None):
            continue
        cut = cached_cutout(pic["path"])
        if cut:
            try:
                staged = stage_cutout(cut, tmp / f"cut{sh['pic']}.png")
                spec["pics"].append(dict(pic, path=staged, fx=.5, fy=.5, face=False, edited=True, head=None, others=(), solo=True, z=1.0))
                sh["pic"] = len(spec["pics"]) - 1
                continue
            except (RuntimeError, OSError, subprocess.SubprocessError):
                pass
        spare = [i for i, p in enumerate(spec["pics"]) if i not in used and i != sh["pic"] and clear(p)]
        if not spare:
            spare = [i for i, p in enumerate(spec["pics"]) if p.get("place") and not p.get("who") and i != sh["pic"]]
        if not spare:
            spare = [i for i in range(len(spec["pics"])) if i != sh["pic"]]
        if spare:
            sh["pic"] = spare[0]
            used.add(spare[0])
    seen, k = [], 0
    while k < len(plan):  # a run is one picture's consecutive shots (the hook's second framing, a long shot's two framings)
        j = k
        while j + 1 < len(plan) and plan[j + 1]["pic"] == plan[k]["pic"]:
            j += 1
        pic = plan[k]["pic"]
        # the story's own footage comes back on purpose (autoshort.plan_beats: every other beat) and plays on from where it left off: it is
        # never swapped for a still (14 Dec 2026: the Paul Martin Short lost every return of the Prime Minister's video to the photos)
        if pic in seen and not spec["pics"][pic].get("clip"):
            fresh = [i for i, p in enumerate(spec["pics"]) if i not in used and i not in seen and clear(p)]
            if fresh:
                for sh in plan[k:j + 1]:
                    sh["pic"] = fresh[0]
                used.add(fresh[0])
                pic = fresh[0]
            elif k > 0:  # nothing unused is left: the picture on screen continues (merge_runs makes it one beat), the old one does not return
                pic = plan[k - 1]["pic"]
                for n in range(k, j + 1):
                    plan[n]["pic"] = pic
        if not seen or seen[-1] != pic:
            seen.append(pic)
        k = j + 1
    return plan


def keep_opening(plan, spec, hook_end, tmp):
    """The last word on which picture opens the video: one marked opens=False (autoshort.checked_pictures: somebody else's face) never stands
    under the headline, whatever step put it there, nor on a later line that does not name its person. In its place the first picture that
    may open and whose person is certain, else the plain ground."""
    from . import entities as E
    pics = spec["pics"]
    texts = [s.get("text", "") for s in spec.get("sentences") or []]
    for k, sh in enumerate(plan):
        pic = pics[sh["pic"]]
        if pic.get("opens", True):
            continue
        line = texts[sh["sentence"]] if isinstance(sh.get("sentence"), int) and sh["sentence"] < len(texts) else ""
        if k > 0 and sh["t0"] >= hook_end and pic.get("who") and E.surname_named(pic["who"], line):
            continue
        near = {plan[j]["pic"] for j in (k - 1, k + 1) if 0 <= j < len(plan)}
        may = [i for i, p in enumerate(pics) if p.get("opens", True) and not p.get("type_text") and not p.get("figure") and not p.get("bars") and not p.get("map")
               and not name_unverified(p, p.get("head"), p.get("others", ()))]
        if not may:
            bg = Path(tmp) / "cardbg.png"
            if not bg.exists():
                card_background(tmp)
            pics.append(dict(path=bg, credit="", fx=.5, fy=.5, face=False, z=1.0, card=True, kind="ground", solo=True, opens=True))
            may = [len(pics) - 1]
        sh.update(pic=min(may, key=lambda i: (i in near, i)), callout=None)
        for key in ("head", "others"):
            sh.pop(key, None)
    return plan


def head_plan(path, head, dest, others=()):
    """(picture path, move) that keep a whole head in frame with HEAD_TOP of headroom. When the photograph has too little room above
    the head, the ground above it is extended (extend_top) by the smallest amount that gives the headroom, and the head box and the
    credit follow. Returns (path, move, edited)."""
    sw, sh = CV.probe_size(path)
    x0, y0, x1, y1 = head
    f = 0.0
    while f < 0.6:
        box = (x0, (y0 + f) / (1 + f), x1, (y1 + f) / (1 + f))
        if head_headroom(box, (sw, round(sh * (1 + f)))) >= HEAD_TOP - 0.005:
            break
        f += 0.03
    box = (x0, (y0 + f) / (1 + f), x1, (y1 + f) / (1 + f))
    move = head_move(box, (sw, round(sh * (1 + f))))
    if others:  # other faces are given for the original picture: their boxes follow the extension too
        shifted = [(o[0], (o[1] + f) / (1 + f), o[2], (o[3] + f) / (1 + f)) for o in others]
        move = shift_clear(move, box, shifted, (sw, round(sh * (1 + f))))
        if move is None:
            return None, None, False
    if f > 0:
        path = extend_top(path, dest, f)
    return path, move, f > 0


PUSH_PER_SECOND = 0.02  # how much closer a picture comes each second: the same in every beat, whatever its length


def move_for(fx, fy, face=True, z=1.0):
    """The framing a picture starts from (BM.camera's tuple). fx, fy is the subject's centre as a fraction of the picture. A face is kept
    in the upper half of the frame: the window centre sits below the face, so the face lands at about a third of the frame height."""
    c = (fx, min(0.72, fy + (0.13 if face else 0.0)))
    return (z, z, c, c)


def slow_push(framing, seconds):
    """Every picture moves the same way: from its framing, straight in, at one speed. Push, pull and pan used to alternate from beat to beat,
    which read as zooming in and out, and a pan at the picture's edge stood still (owner, 10 Dec 2026)."""
    z, _, c, _ = framing
    return (z, z * (1 + PUSH_PER_SECOND * seconds), c, c)


# ---- text layers (Chrome, transparent) ----------------------------------------------------------------------------------

BASE_CSS = ("*{text-shadow:0 2px 18px rgba(0,0,0,.75),0 0 3px rgba(0,0,0,.45)}")


def curly(text):
    """Typographic apostrophes for everything shown on screen (the speech keeps what the script says)."""
    return re.sub(r"(?<=\w)-(?=\w)", "-\u2060", re.sub(r"(?<=\w)'(?=\w)", "\u2019", text or ""))


def page(body, css=""):
    return V.head_css() + f"<style>{BASE_CSS}{css}</style>" + body + "</body></html>"


def on_screen_credit(credit):
    """The credit as one line on screen: author and licence kept, the host named in the description instead."""
    return re.sub(r",? via Wikimedia Commons", "", credit)


def credit_with_edit(credit, edited):
    """A picture the renderer extended, fitted on a blurred ground or set on a field has been edited: its credit says so."""
    return credit if not edited or re.search(r"(?i)\bedited\b", credit) else credit.rstrip(". ") + ". Edited"


NEAR_BLACK = "#111"
MARK_W = 270  # the wordmark's width at 52 px
MARK_BELOW = 1486  # its top under the words of a Short, above the players' own caption


def luminance(path, box, q=0.5):
    """Median relative luminance (WCAG) of the region `box` (x0, y0, x1, y1 as shares of the picture)."""
    x0, y0, x1, y1 = box
    r = subprocess.run(["ffmpeg", "-loglevel", "error", "-i", str(path), "-vf",
                        f"crop=iw*{x1 - x0:.4f}:ih*{y1 - y0:.4f}:iw*{x0:.4f}:ih*{y0:.4f},scale=32:12:flags=area,format=rgb24",
                        "-frames:v", "1", "-f", "rawvideo", "-"], capture_output=True, timeout=60)
    if len(r.stdout) != 32 * 12 * 3:
        return 0.0
    lin = [(v / 255 / 12.92) if v <= 10 else ((v / 255 + 0.055) / 1.055) ** 2.4 for v in r.stdout]
    # the median: a few white letters on a red wall must not make the corner read as light
    return sorted(0.2126 * lin[i] + 0.7152 * lin[i + 1] + 0.0722 * lin[i + 2] for i in range(0, len(lin), 3))[int(32 * 12 * q)]


def ink_on(lum):
    """Near-black or white, whichever contrasts more with a ground of this luminance: no shade is laid under the wordmark."""
    return NEAR_BLACK if (lum + 0.05) / (0.0056 + 0.05) > 1.05 / (lum + 0.05) else "#fff"


def corner(path, box):
    """(ink, calm) for the wordmark on this part of a picture: calm when one even ground lies there and the ink reads on it.
    Lettering on a sponsor wall or a lit facade is not calm, whatever its average."""
    low, mid, high = (luminance(path, box, q) for q in (0.1, 0.5, 0.9))
    ink = ink_on(mid)
    worst = 1.05 / (high + 0.05) if ink == "#fff" else (low + 0.05) / (0.0056 + 0.05)
    return ink, worst >= 3.0 and (high + 0.05) / (low + 0.05) <= 2.2


def mark_place(frame, person=True, left=LEFT, right=W - LEFT - MARK_W, y=None, below=MARK_BELOW):
    """(x, ink, y) of the wordmark on a 1080x1920 picture: the top left corner, the top right one when the head is in the left, and
    under the words (`below`) when neither is free and calm: it never lies on hair, a forehead or lettering."""
    from . import focus
    y = WORDMARK_TOP if y is None else y
    head = None
    face = focus.detect_face(frame, size=(W, H), widest=1.0) if person else None
    if face:
        half, across = 0.65 * face[2] * W, face[2] * W
        head = (face[0] * W - half, face[1] * H - across, face[0] * W + half, face[1] * H + 0.75 * across)

    def covered(x):
        if not head:
            return 0
        return (max(0, min(x + MARK_W, head[2]) - max(x, head[0])) * max(0, min(y + 60, head[3]) - max(y, head[1])))
    for x in sorted((left, right), key=covered):
        if covered(x) > 0.05 * MARK_W * 60:
            break
        ink, calm = corner(frame, (x / W, y / H, (x + MARK_W) / W, (y + 60) / H))
        if calm:
            return x, ink, y
    return left, "#fff", below   # on the shade under the words


def frame_of(pic, dest):
    """The 1080x1920 cut of a picture as a beat shows it at its start, for measuring what lies under the wordmark."""
    run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(pic["path"]), "-vf",
         f"scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H}:(iw-{W})*{pic.get('fx') or 0.5}:(ih-{H})*{pic.get('fy') or 0.5}",
         "-frames:v", "1", str(dest)])
    return dest


def mark_html(x, ink, y=None):
    return (f'<div class=a style="left:{x}px;top:{y or WORDMARK_TOP}px;font-size:52px;font-weight:800;letter-spacing:-0.035em;color:{ink};'
            f'text-shadow:none">boardread.</div>')


def base_layer(credit, site=False, fade=True, mark=(LEFT, "#fff")):
    """The part every frame shares: one soft shade up from the bottom, just strong enough for the words (the upper half stays as
    photographed), and the wordmark where mark_place put it. The credit is kept in the markup and not drawn (templates.head: the
    caption carries it; owner, 10 Dec 2026). `fade` false (a code-drawn card) lays nothing over the card."""
    shade = (f'<div class=a style="left:0;bottom:0;width:{W}px;height:{H - CHIN_MAX + 140}px;background:linear-gradient(to top,rgba(0,0,0,.84) 0%,rgba(0,0,0,.78) 42%,'
             f'rgba(0,0,0,.66) 68%,rgba(0,0,0,.36) 85%,rgba(0,0,0,0) 100%)"></div>') if fade else ""
    body = (shade
            + (mark_html(*mark) if mark else "") +
            f'<div class=a data-credit style="display:none;left:{LEFT}px;bottom:{H - 1560}px;width:{640 if site else TEXT_W + 40}px;font-size:{22 if site else 24}px;font-weight:500;'
            f'color:rgba(255,255,255,.78);line-height:1.25">{T.e(credit)}</div>'
            + (f'<div class=a style="right:{W - 900}px;bottom:{H - 1560}px;font-size:26px;font-weight:600;color:#fff">boardread.news</div>' if site else ""))
    return page(body)


WORDS_FADE = ""  # the one bottom shade (base_layer) is the only dark laid on a picture


FIT_JS = """<script>document.fonts.ready.then(function(){var el=document.getElementById('h');
for(var s=+el.dataset.max;s>=+el.dataset.min;s-=2){el.style.fontSize=s+'px';
if(Math.round(el.getBoundingClientRect().height/(s*1.04))<=+el.dataset.lines&&el.scrollWidth<=el.clientWidth+1
&&el.getBoundingClientRect().height<=+(el.dataset.h||1e4))break;}});</script>"""


def headline_layer(text, topic):
    body = (f'<div class=a style="left:{LEFT}px;width:{TEXT_W}px;bottom:{H - CAP_BOTTOM + 35}px">{WORDS_FADE}'
            f'<div style="font-size:26px;font-weight:600;letter-spacing:.14em;text-transform:uppercase;color:rgba(255,255,255,.8);margin-bottom:20px">{T.e(topic)}</div>'
            f'<div id=h data-max=94 data-min=56 data-lines=4 data-h={CAP_BOTTOM - 35 - CHIN_MAX - 70} style="text-wrap:balance;font-weight:800;letter-spacing:-0.03em;line-height:1.04;font-size:94px">{T.e(curly(text))}</div></div>')
    return page(body) .replace("</body>", FIT_JS + "</body>")


def strap_layer(name, role):
    """The line under a picture: who or where it shows (bold) and, under it, what it is (role, file photo and its date)."""
    body = (f'<div class=a style="left:{LEFT}px;top:1206px;width:{TEXT_W}px">'
            f'<div style="font-size:38px;font-weight:800;letter-spacing:-0.01em;line-height:1.1">{T.e(curly(name))}</div>'
            + (f'<div style="font-size:28px;font-weight:500;color:rgba(255,255,255,.85);line-height:1.2;margin-top:2px">{T.e(curly(role))}</div>' if role else "")
            + "</div>")
    return page(body)


MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")


def file_label(date_text, story_date="2026-12-06"):
    """"File photo, <when>" for a picture that is not from the event: any photo dated before the story's day. A year for older
    pictures, month and year for this year's; "File photo" alone when Commons gives no usable date."""
    text = re.sub(r"<[^>]+>", " ", date_text or "")
    iso = re.search(r"\b((?:19|20)\d{2})-(\d{2})-(\d{2})\b", text)
    if iso and "-".join(iso.groups()) >= story_date:
        return None
    if re.search(r"(?i)\bbetween\b|unknown", text) or not re.search(r"\b(?:19|20)\d{2}\b", text):
        return "File photo"
    year = re.search(r"\b((?:19|20)\d{2})\b", text).group(1)
    if iso and year == story_date[:4]:
        return f"File photo, {MONTHS[int(iso.group(2)) - 1]} {year}"
    named = re.search(r"(?i)\b(january|february|march|april|may|june|july|august|september|october|november|december)\s+((?:19|20)\d{2})", text)
    if named and named.group(2) == story_date[:4]:
        return f"File photo, {named.group(1)[:3].title()} {named.group(2)}"
    return f"File photo, {year}"


def shot_strap(pic, callout=False):
    """The name line a shot carries, from its picture alone, so it survives every cut and split: the person's name only when that
    person's face is in the picture, otherwise the place. That the pictures are from the archive is said in the caption. Under a
    large figure a place is not named (a figure over "White House ballroom" reads as the ballroom's cost)."""
    name = pic.get("who") or (None if callout else pic.get("place"))
    role = pic.get("role") or ""
    if not name and role:
        return (role, "")
    return (name, role) if (name or role) else None


def callout_word(callout, words, t0, t1):
    """Start time of the spoken number a large figure belongs to ("1974", "$345M" -> the word "$345") inside [t0, t1), or None."""
    digits = re.sub(r"\D", "", callout[0])
    if digits:
        for w, a, _ in words:
            if t0 - 0.1 <= a < t1 - 0.3 and re.sub(r"\D", "", w) == digits:
                return a
    return None


def callout_start(sh, words):
    """Seconds into the shot at which its large figure appears: on the spoken number it belongs to, so a stat card never sits over words
    that come before it. A figure with no digit match inside the shot starts with the shot."""
    a = callout_word(sh["callout"], words, sh["t0"], sh["t1"])
    return 0.1 if a is None else max(0.1, a - sh["t0"] - 0.1)


WORDMARK_TOP = 360  # below Instagram's own header (account name, "Original audio") and YouTube Shorts' top bar, which cover about the first 330 px of a 1920 px frame
CALLOUT_SECONDS = 3.6  # a stat card stays this long after its number is spoken, not for the rest of a long beat


HOLD = 4.7      # seconds a picture may stay; the video gate refuses 5.0 (videogate.MAX_HOLD)
PIECE = 3.6     # the length a held beat is cut to, about
CARD_LEAST = 2.2  # a text card up for less than this cannot be read: the picture before it stays instead
LINKS = {"a", "an", "the", "and", "or", "but", "so", "that", "which", "who", "to", "of", "in", "on", "for", "with", "by", "at", "as", "from", "because", "if"}
CARD_WORDS = 18  # a passage longer than this is too much type for one card


def cut_points(t0, t1, words):
    """The times that cut [t0, t1] into pieces of at most HOLD seconds, each on the start of a word: after a full stop first, after a comma next."""
    if t1 - t0 <= HOLD:
        return []
    marks = []
    for (a, _, _), (_, start, _) in zip(words, words[1:]):
        if t0 + 1.2 <= start - 0.05 <= t1 - 1.2:
            end = a.rstrip("\"'\u201d\u2019)")[-1:]
            marks.append((start - 0.05, 0.0 if end in ".!?" else 0.5 if end in ",;:" else 1.6))
    n = -(-int((t1 - t0) * 100) // int(HOLD * 100))
    n = max(n, round((t1 - t0) / PIECE))
    best = {0: {t0: (0.0, [])}}  # pieces so far -> {time reached: (cost, cuts)}
    for k in range(1, n + 1):
        row = {}
        for t, c in (marks if k < n else [(t1, 0.0)]):
            for s, (cost, cuts) in best[k - 1].items():
                if 1.2 <= t - s <= HOLD:
                    total = cost + c + abs(t - s - (t1 - t0) / n)
                    if t not in row or total < row[t][0]:
                        row[t] = (total, cuts + [t] if k < n else cuts)
        best[k] = row
    if t1 in best[n]:
        return best[n][t1][1]
    return [t0 + (t1 - t0) * k / n for k in range(1, n)]  # no words to cut on (a long pause): even pieces


def passage(words, a, b, before=True, after=True):
    """The words spoken between a and b, for a card: the rest of the sentence too, at an end (`before`, `after`), while it fits ("The hunt near Chennai began
    Saturday ...", not "Chennai began Saturday ...")."""
    def ends(w):
        return re.sub(r"[\"'\u201d\u2019)]+$", "", w)[-1:] in (".", "!", "?")
    inside = [i for i, (_, t, _) in enumerate(words) if a - 0.02 <= t < b - 0.02]
    if not inside:
        return []
    i, j = inside[0], inside[-1]
    for k in range(i, min(i + 4, j - 2)):  # the last words of the sentence before are not where a card starts
        if ends(words[k][0]):
            i = k + 1
            break
    k = i
    while k > 0 and not ends(words[k - 1][0]):
        k -= 1
    if before and j - k < CARD_WORDS:
        i = k
    k = j
    while k + 1 < len(words) and not ends(words[k][0]):
        k += 1
    if after and k - i < CARD_WORDS:
        j = k
    said = [w for w, _, _ in words[i:j + 1]]
    bare = lambda w: w.lower().strip(",;:")  # noqa: E731
    if said and not ends(said[-1]) and (bare(said[-1]) in LINKS or re.search(r"s['\u2019]$|['\u2019]s$", said[-1])):  # "... final rules so life insurers'" waits for its noun
        cut = next((k for k in range(len(said) - 1, 3, -1) if bare(said[k]) in LINKS), len(said))
        said = said[:cut]
    return said


def text_card(spec, tmp, text):
    """The index of a new card: `text` large on the charcoal ground."""
    if not (Path(tmp) / "cardbg.png").exists():
        card_background(tmp)
    text = text.strip().rstrip(",;:.")
    spec["pics"].append(dict(path=Path(tmp) / "cardbg.png", credit="", fx=.5, fy=.5, face=False, z=1.0, card=True, kind="card", solo=True,
                             type_text=text[:1].upper() + text[1:], kicker=""))
    return len(spec["pics"]) - 1


def sync_cards(plan, spec, words, tmp):
    """A text card shows what the voice says while it is up (captions are off over it, so other words there read as a mistake), and two text cards
    running are parted by a later picture that names nobody. A quote card keeps its quote while that is what is being said. A face is not shown while
    the voice names somebody else whose picture the story has (Kelly's sentence ran under Trump's portrait, 11 Dec 2026)."""
    pics = spec["pics"]
    typed = lambda sh: bool(pics[sh["pic"]].get("type_text"))  # noqa: E731
    for k in range(1, len(plan)):
        if typed(plan[k]) and typed(plan[k - 1]):
            for m in range(k + 1, len(plan)):
                p = pics[plan[m]["pic"]]
                around = [plan[x]["pic"] for x in (m - 1, m + 1) if 0 <= x < len(plan)]
                if not p.get("card") and not p.get("who") and not (any(pics[x].get("type_text") for x in around if x != plan[k]["pic"]) and m > k + 1):
                    keep = ("t0", "t1", "sentence", "first")
                    one, two = plan[k], plan[m]
                    plan[k], plan[m] = dict(two, **{x: one.get(x) for x in keep}), dict(one, **{x: two.get(x) for x in keep})
                    break
    for k in range(len(plan) - 1, 0, -1):
        a, b = plan[k - 1], plan[k]
        if typed(b) and b["t1"] - b["t0"] < CARD_LEAST and not pics[a["pic"]].get("card") and b["t1"] - a["t0"] <= HOLD:
            a["t1"] = b["t1"]
            del plan[k]
    surname = lambda name: re.sub(r"\W", "", (name or "").split()[-1] if name else "").lower()  # noqa: E731
    for k, sh in enumerate(plan[1:], start=1):
        who = surname(pics[sh["pic"]].get("who"))
        if not who:
            continue
        said = {re.sub(r"('s|\u2019s)?\W*$", "", w).lower() for w in passage(words, sh["t0"], sh["t1"], False, False)}
        if who in said:
            continue
        near = {plan[x]["pic"] for x in (k - 1, k + 1) if x < len(plan)}
        other = next((i for i, p in enumerate(pics) if surname(p.get("who")) in said - {""} and i not in near
                      and (any(x["pic"] == i for x in plan) or not (p.get("head") and p.get("others")))), None)  # one already shown was found clear of other faces
        if other is not None:
            sh.update(pic=other, callout=None, again=any(x["pic"] == other for x in plan[:k]))
            for key_ in ("fx", "fy", "z", "head", "others", "face"):
                sh.pop(key_, None)
    for k, sh in enumerate(plan):
        if not typed(sh):
            continue
        pic = pics[sh["pic"]]
        said = passage(words, sh["t0"], sh["t1"], before=not (k and typed(plan[k - 1])), after=not (k + 1 < len(plan) and typed(plan[k + 1])))
        if pic.get("quote"):
            quote = {re.sub(r"\W", "", w).lower() for w in pic["type_text"].split()}
            if len(quote & {re.sub(r"\W", "", w).lower() for w in said}) >= 0.5 * len(quote):
                continue
        if said and not CREDIT.search(" ".join(said)):
            sh["pic"] = text_card(spec, tmp, " ".join(said))
    return plan


CREDIT = re.compile(r"(?i)\breported (?:the story|it)\b")


def relieve(plan, spec, words, tmp):
    """No picture stays past HOLD (11 Dec 2026: a voiced Reel with few pictures held one for 8.1 s and the video gate threw the video away). A beat
    that runs longer is cut where the sentence allows. What follows on the first piece: a picture nobody used; else the passage itself, set large on
    the charcoal ground while it is spoken; else a picture from earlier, never the one just before or just after."""
    out, real = [], [i for i, p in enumerate(spec["pics"]) if not p.get("card")]
    used = {sh["pic"] for sh in plan}

    def clear(i):
        p = spec["pics"][i]
        return not name_unverified(p, p.get("head"), p.get("others", ())) and not (p.get("head") and p.get("others"))

    for k, sh in enumerate(plan):
        cuts = [sh["t0"]] + cut_points(sh["t0"], sh["t1"], words) + [sh["t1"]]
        after = plan[k + 1]["pic"] if k + 1 < len(plan) else None
        for j, (a, b) in enumerate(zip(cuts, cuts[1:])):
            if j == 0:
                out.append(dict(sh, t1=b))
                continue
            last = j == len(cuts) - 2
            said = passage(words, a, b)
            spare = next((i for i in real if i not in used and clear(i)), None)
            seen = [x["pic"] for x in out]
            back = [i for i in real if i != seen[-1] and not (last and i == after) and clear(i)]
            back.sort(key=lambda i: max([n for n, x in enumerate(seen) if x == i], default=-1))
            card_next = last and after is not None and spec["pics"][after].get("card")
            # footage before any still: the story's own clip, when it is not the picture just cut away from, plays on (it moves, so it is no hold)
            footage = next((i for i in back if spec["pics"][i].get("clip")), None)
            if footage is not None:
                pic = footage
            elif spare is not None:
                pic = spare
                used.add(pic)
            elif back and (spec["pics"][seen[-1]].get("card") or card_next or not 3 <= len(said) <= CARD_WORDS
                           or CREDIT.search(" ".join(said))):
                # the credit line set large on charcoal became the feed cover of the Bank of Korea Short (116 views, 15 Dec 2026):
                # who reported it is spoken over the story's own picture, never shown as the only thing on screen
                pic = back[0]
            else:
                pic = text_card(spec, tmp, " ".join(said))
            out.append({"pic": pic, "t0": a, "t1": b, "sentence": sh.get("sentence"), "first": False, "callout": None, "again": pic in seen})
    return out


def callout_window(sh, words, seconds):
    """(start, end) of the stat card inside its beat: from its spoken number for CALLOUT_SECONDS, never past the beat."""
    start = min(callout_start(sh, words), max(seconds - 0.5, 0.1))
    return start, min(seconds - 0.1, start + CALLOUT_SECONDS)


MARK, PAPER, INK = "#ffd84a", "#fbfbf9", "#111"   # the marker under the figure or the quoted words, the card it stands on, its type


def paper(inner, top, extra=""):
    """A white card for a number or quoted words, ink type, no shadow on the letters. It lies on the story's picture."""
    return (f'<div class=a style="left:{LEFT - 40}px;top:{top}px;width:{TEXT_W + 80}px;box-sizing:border-box;padding:44px 40px;background:{PAPER};'
            f'color:{INK};box-shadow:0 24px 70px rgba(0,0,0,.45);{extra}">{inner}</div>')


def marked(html_text):
    return f'<span style="background:linear-gradient({MARK},{MARK}) left 62%/100% 76% no-repeat;-webkit-box-decoration-break:clone">{html_text}</span>'


INK_CSS = "*{text-shadow:none}"


def callout_layer(big, small):
    inner = (f'<div style="font-size:{200 if len(big) <= 5 else 150}px;font-weight:800;letter-spacing:-0.05em;line-height:1">{marked(T.e(curly(big)))}</div>'
             + (f'<div style="font-size:44px;font-weight:600;margin-top:18px;line-height:1.14;text-wrap:balance">{T.e(curly(small))}</div>' if small else ""))
    return page(paper(inner, CARD_TOP), INK_CSS)


def logo_layer(svg, css, white=False):
    """A brand mark on the picture, with no pool and no shadow: the variant that suits the ground is chosen by pick_logo.
    `white` turns a one-colour file white."""
    tint = "filter:brightness(0) invert(1);" if white else ""
    return page(f'<img src="{Path(svg).as_uri()}" style="position:absolute;{css};{tint}">')


LIGHT_WALL = 150  # mean luma (0-255) behind a mark above which the dark-text variant is used


def backdrop_luma(frame_png, box):
    """Mean luma of the picture behind a logo: the first frame of the hook, cropped to the logo's box (x, y, w, h)."""
    x, y, w, h = box
    out = run_bytes(["ffmpeg", "-loglevel", "error", "-i", str(frame_png), "-vf", f"crop={w}:{h}:{x}:{y},scale=1:1,format=gray",
                     "-f", "rawvideo", "-"])
    return out[0] if out else 0


def pick_logo(luma, on_dark, on_light):
    """The white-text variant on a dark wall, the dark-text variant on a light one; a mark with only one variant keeps it."""
    return on_light if on_light and luma > LIGHT_WALL else on_dark


def _mean_rgb(path, box):
    """Mean colour of a (x, y, w, h) patch of a picture, as hex, read with ffmpeg."""
    x, y, w, h = box
    raw = run_bytes(["ffmpeg", "-loglevel", "error", "-i", str(path), "-vf", f"crop={w}:{h}:{x}:{y},scale=1:1,format=rgb24", "-f", "rawvideo", "-"])
    return "0x%02x%02x%02x" % tuple(raw[:3])


def _feather(w, h, inset_xy, inset_bottom, sigma):
    """A black ground with a white rectangle blurred into a soft mask, as a filter-graph source."""
    return (f"color=c=black:s={w}x{h},drawbox=x={inset_xy}:y={inset_xy}:w={w - 2 * inset_xy}:h={h - inset_xy - inset_bottom}:color=white:t=fill,"
            f"gblur=sigma={sigma},format=gray")


def inset_on_dark(path, dest, width=1000, right=-90, top=210, ground_at="tl"):
    """A studio portrait set smaller on a dark field (the covers' treatment), as a 1080 x 1920 picture: the field takes the colour of
    the photo's own ground (read at a corner: "tl" or "tr") and the photo melts into it through a feathered edge, which frees room
    above and beside the head for the wordmark and a logo. ffmpeg only: the desk takes no imaging library at run time."""
    sw, sh = CV.probe_size(path)
    height = round(sh * width / sw)
    ground = _mean_rgb(path, (0, 0, 60, 60) if ground_at == "tl" else (sw - 60, 0, 60, 60))
    run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(path), "-f", "lavfi", "-i", f"color=c={ground}:s={W}x{H}",
         "-f", "lavfi", "-i", _feather(width, height, 110, 160, 70),
         "-filter_complex", f"[0:v]scale={width}:{height}:flags=lanczos,format=rgba[p];[2:v]format=gray[m];[p][m]alphamerge[pa];"
                            f"[1:v][pa]overlay=x={W - width - right}:y={top}:format=auto,format=rgb24[o]",
         "-map", "[o]", "-frames:v", "1", str(dest)])
    return Path(dest)


def extend_top(path, dest, frac=0.28):
    """A tight portrait whose head meets the top edge: the ground above it is extended (the top row smeared upward and softened), so a
    full-bleed 9:16 crop puts the head lower and the wordmark clear of it, with no inset and no visible edge."""
    sw, sh = CV.probe_size(path)
    pad = round(sh * frac)
    run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(path), "-vf",
         f"format=gbrp,pad=iw:ih+{pad}:0:{pad}:color=black,fillborders=top={pad}:mode=smear,split[a][b];"
         f"[b]gblur=sigma=25,crop=iw:{pad + 80}:0:0[bt];[a][bt]overlay=0:0,format=rgb24", "-frames:v", "1", str(dest)])
    return Path(dest)


def fit_on_blur(path, dest, top=330):
    """A wide picture whose subject would be cut by a 9:16 crop (a jet seen from above): the whole picture fitted to the frame's width,
    over a blurred, darkened copy of itself that fills the rest and melts into the picture's top and bottom edges (the stills
    treatment of CNBC and Barron's, benchmark note 2)."""
    sw, sh = CV.probe_size(path)
    height = round(sh * W / sw)
    run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(path), "-f", "lavfi",
         "-i", f"color=c=black:s={W}x{height},drawbox=x=0:y=70:w={W}:h={height - 140}:color=white:t=fill",
         "-filter_complex", f"[0:v]split[a][b];[a]crop=iw:ih*0.1:0:0,scale={W}:{H // 2}[t];[b]crop=iw:ih*0.1:0:ih*0.9,scale={W}:{H // 2}[u];"
                            f"[t][u]vstack,gblur=sigma=60,eq=brightness=-0.1[g];"
                            f"[0:v]scale={W}:{height}:flags=lanczos,format=rgba[f];[1:v]gblur=sigma=45,format=gray[m];[f][m]alphamerge[fa];"
                            f"[g][fa]overlay=x=0:y={top}:format=auto,format=rgb24[o]",
         "-map", "[o]", "-frames:v", "1", str(dest)])
    return Path(dest)


def caption_html(chunk, active):
    rows, k = [], 0
    for line in lines_of(chunk):
        spans = []
        for w in line:
            cls = "on" if k == active else "past" if k < active else "next"
            spans.append(f'<span class="w {cls}">{T.e(curly(w))}</span>')
            k += 1
        rows.append(f'<div class="l">{" ".join(spans)}</div>')
    css = (f".cap{{position:absolute;left:{LEFT - 12}px;width:{TEXT_W + 24}px;bottom:0;text-align:center}}"
           ".l{font-size:66px;font-weight:800;letter-spacing:-0.02em;line-height:1.2;white-space:nowrap}"
           ".w{text-shadow:0 3px 20px rgba(0,0,0,.95),0 0 4px rgba(0,0,0,.7)}"
           ".past{color:#fff}.next{color:rgba(255,255,255,.55)}.on{color:#fff}")
    return V.head_css() + f"<style>{css}</style><div class=cap>{''.join(rows)}</div></body></html>"


# Phrases a caption never breaks across two chunks or two lines.
PROTECTED = ("ABC's This Week", "The New York Times", "New York State Assembly", "National Park Service", "Justice Department",
             "Central Command", "Prime Minister", "United States", "Strait of Hormuz", "Revolutionary Guard", "White House", "Democratic leader", "Reagan National Defense Forum")


def _phrase_spans(tokens):
    """[(start, end)] token ranges of every protected phrase in a token list (compared without punctuation and case)."""
    norm = [re.sub(r"[^\w']", "", t).lower() for t in tokens]
    spans = []
    for ph in PROTECTED:
        want = [re.sub(r"[^\w']", "", t).lower() for t in ph.split()]
        for i in range(len(norm) - len(want) + 1):
            if norm[i:i + len(want)] == want:
                spans.append((i, i + len(want)))
    return spans


LEANING = set("a an the of to in on at for from by with and or but that this my our your his her its their".split())
CAP_BAND = 250  # tall enough for two 66 px lines
LINE_CHARS, CHUNK_CHARS, CHUNK_WORDS = 21, 40, 7  # 66 px bold: about 21 letters fill the 840 px column


def runs_of(words, hidden):
    """The words outside the hidden spans, as one list per unbroken stretch: the word before a text card and the word after it were read as
    one caption ("friends / Von der Leyen recalls", 17 Dec 2026)."""
    out, open_ = [], False
    for w in words:
        if any(a - 0.05 <= w[1] < b for a, b in hidden):
            open_ = False
            continue
        if not open_:
            out.append([])
            open_ = True
        out[-1].append(w)
    return out


def chunks(words):
    """Caption chunks of at most two lines: a sentence end closes one, a comma closes one of three words or more, and a chunk never
    ends inside a protected phrase (the phrase moves to the next chunk whole)."""
    merged = VB.merge_domain(words)
    spans = _phrase_spans([w[0] for w in merged])
    inside = {i for a, b in spans for i in range(a + 1, b)}  # a cut before these tokens would split a phrase
    out, cur = [], []
    for k, w in enumerate(merged):
        over = cur and (len(cur) >= CHUNK_WORDS or len(" ".join(x[0] for x in cur + [w])) > CHUNK_CHARS)
        if over and k not in inside:
            keep = len(cur)  # "for many years a / lot of money" (23 Dec 2026): a word that leans on the next one goes over with it
            while keep > 3 and len(cur) - keep < 2 and cur[keep - 1][0].lower() in LEANING and k - len(cur) + keep - 1 not in inside:
                keep -= 1
            out.append(cur[:keep])
            cur = cur[keep:]
        elif over:  # the limit falls inside a phrase: hand the phrase's start over to the next chunk
            start = max(a for a, b in spans if a < k < b)
            keep = len(cur) - (k - start)
            if keep > 0:
                out.append(cur[:keep])
                cur = cur[keep:]
        cur.append(w)
        end = w[0].rstrip("\"'\u201d\u2019)")[-1:]  # the full stop of a quoted sentence stands inside the quote marks
        if (end and end in ".!?") or (end and end in ",;:" and len(cur) >= 3 and (k + 1) not in inside):
            out.append(cur)
            cur = []
    if cur:
        out.append(cur)
    return out


def lines_of(chunk):
    ws = [w[0] for w in chunk]
    if len(" ".join(ws)) <= LINE_CHARS:
        return [ws]
    spans = _phrase_spans(ws)
    inside = {i for a, b in spans for i in range(a + 1, b)}
    options = [i for i in range(1, len(ws)) if i not in inside] or list(range(1, len(ws)))
    best = min(options, key=lambda i: abs(len(" ".join(ws[:i])) - len(" ".join(ws[i:]))))
    return [ws[:best], ws[best:]]


def caption_stream(tmp, words, total, hidden=()):
    """The concat list that shows each word's caption for as long as it is the word being said (voicedbrief's method, this
    module's type)."""
    chunks_ = [c for run_ in runs_of(words, hidden) for c in chunks(run_)]
    d = Path(tmp) / "captions"
    d.mkdir(exist_ok=True)
    blank = BM.shoot("<!doctype html><html><body style='background:transparent'></body></html>", d / "blank.png", W, CAP_BAND)
    jobs = [(d / f"c{ci}w{wi}.png", chunk, wi) for ci, chunk in enumerate(chunks_) for wi in range(len(chunk))]
    BM.pmap(lambda j: CV.shoot_layer(caption_html(j[1], j[2]), j[0], W, CAP_BAND), jobs)
    lines, t = [], 0.0
    for ci, chunk in enumerate(chunks_):
        for wi, (_, a, b) in enumerate(chunk):
            nxt = chunk[wi + 1][1] if wi + 1 < len(chunk) else (chunks_[ci + 1][0][1] if ci + 1 < len(chunks_) else b + 0.25)
            end = max(min(nxt, b + 0.5), a + 0.08)
            if a > t + 0.01:
                lines += [f"file '{blank}'", f"duration {a - t:.3f}"]
            lines += [f"file '{d / f'c{ci}w{wi}.png'}'", f"duration {end - max(a, t):.3f}"]
            t = end
    lines += [f"file '{blank}'", f"duration {max(total - t, 0.5):.3f}", f"file '{blank}'"]
    lst = d / "list.txt"
    lst.write_text("\n".join(lines))
    return lst


# ---- voice -------------------------------------------------------------------------------------------------------------

def mp3_seconds(path):
    out = run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(path)]).stdout.strip()
    return float(out)


def _post(url, headers, body, timeout=120):
    """voice._post with the desk's certificate context (entities.CTX): a python.org build has no system roots of its own."""
    import urllib.error
    import urllib.request
    from . import entities as E
    req = urllib.request.Request(url, data=body, method="POST", headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=timeout, context=E.CTX) as r:
            return r.status, r.read()
    except urllib.error.HTTPError as e:
        return e.code, e.read()


SETTINGS = VB.SETTINGS  # eleven_v4 takes no speed setting (a request with one comes back identical): pace is in the script


# What the voice ran together or could be misheard as, found by transcribing the renders with whisper on 7 Dec: acronyms are read
# letter by letter at a steady pace and "Ratcliffe" is told to say its T; the screen keeps the original spelling.
RESPELL = {"CIA": "C I A", "CNBC": "C N B C", "NPR": "N P R", "NYT": "N Y T", "DOJ": "D O J", "Ratcliffe": "Rat-cliff"}


def respell(text):
    """(text for the voice, spoken tokens per original word): each original word becomes one or more spoken tokens."""
    out, counts = [], []
    for w in text.split():
        core = re.sub(r"^\W+|\W+$", "", w)
        rep_ = RESPELL.get(core)
        spoken = w.replace(core, rep_, 1) if rep_ else w
        out.append(spoken)
        counts.append(len(spoken.split()))
    return " ".join(out), counts


def to_display(words, text, counts):
    """The voice's word timings (one entry per spoken token) folded back to the script's own words."""
    shown = text.split()
    if sum(counts) != len(words) or len(counts) != len(shown):
        return words  # the voice or VO.spoken changed the token count: keep what it gave
    out, k = [], 0
    for w, c in zip(shown, counts):
        out.append((w, words[k][1], words[k + c - 1][2]))
        k += c
    return out


VOICE_ID = None  # a voice id for this run (autoshort.voice_id: growth.shorts_voice_id, else voicedbrief.VOICE_ID)


def speak(text, out_mp3, key, post=_post):
    """(path, words) for one sentence, words as the script spells them. The cache (BOARDREAD_TTS_CACHE, a local preview setting)
    is keyed on the voiced text, voice, model and settings, so an unchanged sentence costs no characters on a re-render."""
    import base64
    import hashlib
    import os
    from . import voice as VO
    voiced, counts = respell(text)
    cache = os.environ.get("BOARDREAD_TTS_CACHE")
    h = hashlib.sha1(json.dumps([VO.spoken(voiced), VOICE_ID or VB.VOICE_ID, VB.MODEL, SETTINGS], sort_keys=True).encode()).hexdigest()[:20]
    hit = (Path(cache) / f"ns-{h}.mp3", Path(cache) / f"ns-{h}.json") if cache else None
    if hit and hit[0].exists() and hit[1].exists():
        shutil.copy(hit[0], out_mp3)
        return Path(out_mp3), to_display([tuple(w) for w in json.loads(hit[1].read_text())], text, counts)
    body = json.dumps({"text": VO.spoken(voiced), "model_id": VB.MODEL, "voice_settings": SETTINGS}).encode()
    code, raw = post(VO.TIMED.format(voice=VOICE_ID or VB.VOICE_ID), {"xi-api-key": key, "Content-Type": "application/json"}, body, 120)
    try:
        got = json.loads(raw or b"{}")
    except ValueError:
        got = {}
    if code != 200 or not got.get("audio_base64"):
        d = got.get("detail")
        raise VO.VoiceError(f"text-to-speech refused ({code}): {d.get('status') if isinstance(d, dict) else str(d)[:80]}")
    Path(out_mp3).write_bytes(base64.b64decode(got["audio_base64"]))
    words = VB.words_of(got.get("alignment") or got.get("normalized_alignment") or {})
    if hit:
        hit[0].parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(out_mp3, hit[0])
        hit[1].write_text(json.dumps(words))
    return Path(out_mp3), to_display(words, text, counts)


TEMPO = 1.1  # the voice reads about 2.4 words a second, slow for a Short; ffmpeg's atempo keeps the pitch at this size


def silent_speak(text, out_mp3, key=None):
    """The silent Short's stand-in for a voice: (path, words) with a reading pace (about 2.5 words a second, the voice's own) and an
    mp3 of silence as long as the sentence. Every cut, caption and card follows these times exactly as it follows a voice's."""
    words, t = [], 0.0
    for w in text.split():
        d = 0.16 + 0.04 * len(w.strip(".,;:!?\"'"))
        words.append((w, round(t, 3), round(t + d, 3)))
        t += d + 0.03
    run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i", "anullsrc=r=44100:cl=mono", "-t", f"{t + 0.2:.3f}", "-q:a", "9", str(out_mp3)])
    return Path(out_mp3), words


silent_speak.silent = True


def speak_all(tmp, sentences, key, speak_fn=speak):
    """[(mp3, words, seconds)] one per sentence, sped up by TEMPO (or the speaker's own `tempo`) with the word timings scaled to match. Each sentence is its
    own request, so the cuts follow the thought."""
    out, tempo = [], getattr(speak_fn, "tempo", TEMPO)
    for i, text in enumerate(sentences):
        mp3, words = speak_fn(text, Path(tmp) / f"v{i}.mp3", key)
        fast = Path(tmp) / f"v{i}f.mp3"
        # trailing silence is trimmed (the word timings do not move); the leading edge is left alone. A silent Short keeps its silence:
        # it is the time the captions need
        trim = "" if getattr(speak_fn, "silent", False) else ",areverse,silenceremove=start_periods=1:start_duration=0.02:start_threshold=-45dB,areverse"
        run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(mp3), "-af", f"atempo={tempo}{trim}", str(fast)])
        out.append((fast, [(w, a / tempo, b / tempo) for w, a, b in words], mp3_seconds(fast)))
    return out


def timeline(spoken):
    """Start of each sentence on the clock, the whole voice's words with those offsets, and the total length."""
    t, starts, words = LEAD, [], []
    for _, w, secs in spoken:
        starts.append(t)
        words += [(x, a + t, b + t) for x, a, b in w]
        t += secs + GAP
    return starts, words, t - GAP + TAIL


def mix(tmp, spoken, starts, total):
    """One WAV: each sentence at its start, levelled to -14 LUFS (the level YouTube plays at), true peak under -1.5 dBTP."""
    ins, parts = [], []
    for i, (mp3, _, _) in enumerate(spoken):
        ins += ["-i", str(mp3)]
        parts.append(f"[{i}:a]aresample=48000,aformat=channel_layouts=mono,adelay={int(starts[i] * 1000)}:all=1[a{i}]")
    mixed = "".join(f"[a{i}]" for i in range(len(spoken))) + f"amix=inputs={len(spoken)}:normalize=0:duration=longest,apad=whole_dur={total:.3f}"
    chain = ";".join(parts) + f";{mixed},loudnorm=I={LUFS}:TP={PEAK}:LRA=7,aresample=48000,aformat=channel_layouts=stereo[a]"
    wav = Path(tmp) / "voice.wav"
    run(["ffmpeg", "-y", "-loglevel", "error"] + ins + ["-filter_complex", chain, "-map", "[a]", "-t", f"{total:.3f}", str(wav)])
    return wav


# ---- beats -------------------------------------------------------------------------------------------------------------

def shoot_all(tmp, jobs):
    """jobs: [(name, html)] -> {name: png}, shot in parallel."""
    d = Path(tmp) / "layers"
    d.mkdir(exist_ok=True)

    def one(j):
        png = d / f"{j[0]}.png"
        CV.shoot_layer(j[1], png, W, H)
        return j[0], png
    return dict(BM.pmap(one, jobs))


def layer_chain(idx, label, t0, t1, rise=0, fade_in=0.35, fade_out=0.3):
    """An overlay of input idx that fades in at t0 and out at t1, rising `rise` px as it arrives. A layer that starts at 0 is on
    from the first frame (a feed shows that frame as the cover)."""
    out_st = max(t1 - fade_out, t0 + fade_in)
    fin = f"fade=t=in:st={t0:.3f}:d={fade_in}:alpha=1," if t0 > 0 else ""
    y = f"{rise}*pow(1-min(max((t-{t0})/0.55,0),1),3)" if rise else "0"
    return f"[{idx}:v]format=rgba,{fin}fade=t=out:st={out_st:.3f}:d={fade_out}:alpha=1[{label}]", y


def beat_video(tmp, name, ph, move, seconds, layers):
    """One beat as a silent MP4: the picture with its camera move, the base layer, then timed layers
    [(png, t0, t1, rise)] (headline, name line, figure, logo)."""
    out = Path(tmp) / f"{name}.mp4"
    n = lambda: f"-loop 1 -framerate {FPS} -t {seconds + 0.2:.3f}".split()  # noqa: E731
    cmd = ["ffmpeg", "-y", "-loglevel", "error"] + n() + ["-i", str(ph["canvas"])] + n() + ["-i", str(ph["base"])]
    for png, *_ in layers:
        cmd += n() + ["-i", str(png)]
    chain = [BM.camera(ph["cw"], ph["ch"], H, slow_push(move, seconds + 0.2), seconds + 0.2, W), f"[1:v]format=rgba[bl]",
             "[win][bl]overlay=0:0:format=auto[b0]"]
    last = "b0"
    for k, (_, t0, t1, rise) in enumerate(layers):
        fc, y = layer_chain(k + 2, f"l{k}", t0, t1, rise)
        chain += [fc, f"[{last}][l{k}]overlay=x=0:y='{y}':format=auto:eval=frame[b{k + 1}]"]
        last = f"b{k + 1}"
    chain.append(f"[{last}]trim=duration={seconds:.3f},setpts=PTS-STARTPTS,fps={FPS},format=yuv420p[v]")
    run(cmd + ["-filter_complex", ";".join(chain), "-map", "[v]", "-t", f"{seconds:.3f}"] + BM.BEAT_ENC + [str(out)])
    return out


def clip_beat(tmp, name, clip, offset, seconds, base, layers, fx=0.5):
    """One beat of the story's own footage: the clip from `offset`, fitted when the crop would cut text (it moves on its own, so no camera
    move), the base layer and the timed layers on top, exactly as beat_video lays them."""
    from . import broll
    out = Path(tmp) / f"{name}.mp4"
    j = json.loads(run_bytes(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=width,height", "-of", "json", str(clip["path"])]))
    sw, sh_ = j["streams"][0]["width"], j["streams"][0]["height"]
    n = lambda: f"-loop 1 -framerate {FPS} -t {seconds + 0.2:.3f}".split()  # noqa: E731
    cmd = ["ffmpeg", "-y", "-loglevel", "error", "-ss", f"{offset:.3f}", "-i", str(clip["path"])] + n() + ["-i", str(base)]
    for png, *_ in layers:
        cmd += n() + ["-i", str(png)]
    # Leave room for our lower third below the source subtitles and the wordmark above.
    bg = broll.background(sw, sh_, W, H, round(seconds + 0.2, 3), FPS, fx, src="[0:v]tpad=stop_mode=clone:stop_duration=6,",
                          out="[win]", path=clip["path"], offset=offset, fit_top=WORDMARK_TOP + 90)
    chain = [bg, "[1:v]format=rgba[bl]",
             "[win][bl]overlay=0:0:format=auto[b0]"]
    last = "b0"
    for k, (_, t0, t1, rise) in enumerate(layers):
        fc, y = layer_chain(k + 2, f"l{k}", t0, t1, rise)
        chain += [fc, f"[{last}][l{k}]overlay=x=0:y='{y}':format=auto:eval=frame[b{k + 1}]"]
        last = f"b{k + 1}"
    chain.append(f"[{last}]trim=duration={seconds:.3f},setpts=PTS-STARTPTS,fps={FPS},format=yuv420p[v]")
    run(cmd + ["-filter_complex", ";".join(chain), "-map", "[v]", "-an", "-t", f"{seconds:.3f}"] + BM.BEAT_ENC + [str(out)])
    return out


def assemble(tmp, beats, captions, wav, total, out_mp4, hidden=()):
    tmp = Path(tmp)
    lst = tmp / "beats.txt"
    lst.write_text("\n".join(f"file '{b}'" for b in beats))
    y = CAP_BOTTOM - CAP_BAND
    chain = (f"[0:v]fps={FPS},setsar=1[b];[1:v]fps={FPS},format=rgba[c];"
             f"[b][c]overlay=x=0:y={y}:format=auto:eval=frame:shortest=0" + (":enable='" + "*".join(f"not(between(t,{a:.3f},{b:.3f}))" for a, b in hidden) + "'" if hidden else "")
             + f",trim=duration={total:.3f},setpts=PTS-STARTPTS,format=yuv420p[v]")
    run(["ffmpeg", "-y", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", str(lst), "-f", "concat", "-safe", "0",
         "-i", str(captions), "-i", str(wav), "-filter_complex", chain, "-map", "[v]", "-map", "2:a", "-t", f"{total:.3f}",
         "-r", str(FPS)] + ENC + [str(out_mp4)])
    return out_mp4


READ_PER_WORD = 0.25   # about 1 second per 4 words, the owner's rule for a text beat
MIN_READ = 2.5         # and never shorter than this
HEAD_SECONDS, END_SECONDS = 3.0, 2.6
MAX_READ = 5.0         # no picture stays longer (videogate.MAX_HOLD): a text beat of more than 20 words is read a little faster rather than held


def read_seconds(text):
    return min(MAX_READ, max(MIN_READ, len(text.split()) * READ_PER_WORD))


def read_layer(text, step="", label=""):
    """A complete sentence or fact, set large in white Libre Franklin on the bottom fade, to be read (the silent design: no word-by-word captions).
    `step` ("2 / 4") is the quiet cue that this is a short read; `label` (the name or "File photo" line of a picture's first appearance) sits above it,
    so no second layer competes for the same lines."""
    body = (f'<div class=a style="left:{LEFT}px;width:{TEXT_W}px;bottom:{H - 1490}px">{WORDS_FADE}'
            + (f'<div style="font-size:26px;font-weight:600;color:rgba(255,255,255,.85);margin-bottom:6px">{T.e(label)}</div>' if label else "")
            + (f'<div style="font-size:24px;font-weight:600;letter-spacing:.14em;color:rgba(255,255,255,.7);margin-bottom:16px">{T.e(step)}</div>' if step else "")
            + f'<div id=h data-max=76 data-min=44 data-lines=6 data-h={1490 - CHIN_MAX - (108 if label else 70)} style="text-wrap:balance;font-weight:700;letter-spacing:-0.02em;line-height:1.1;font-size:76px">{T.e(curly(text))}</div></div>')
    return page(body).replace("</body>", FIT_JS + "</body>")


def end_card(tmp, name="end"):
    """The closing card: the site address large, the pointer to the full story under it. boardread.news stays on the end card only."""
    body = (ground_html(tmp) + f'<div class=a style="left:0;top:0;width:{W}px;height:{H}px;background:rgba(0,0,0,.45)"></div>'
            f'<div class=a style="left:{LEFT}px;top:1120px;width:{TEXT_W}px;font-size:96px;font-weight:800;letter-spacing:-0.035em">boardread.news</div>'
            f'<div class=a style="left:{LEFT}px;top:1260px;width:{TEXT_W}px;font-size:44px;font-weight:600;color:rgba(255,255,255,.85)">Full story and sources</div>')
    png = Path(tmp) / f"{name}.png"
    CV.shoot_layer(page(body), png, W, H)
    return png


def build_silent(spec, out_mp4, tmp=None):
    """The reading-first silent Short. spec = the build() spec plus spec["beats"]: [{kind: "headline"|"text"|"card"|"end", pic, text, step}].
    The headline card first, then text beats (each held for read_seconds), figure and quote cards, the end card; a different picture per beat,
    a label once when its picture first appears, no captions and no audio. Returns {"seconds", "beats"}."""
    tmp = Path(tmp or tempfile.mkdtemp(prefix="newsshort-silent-"))
    tmp.mkdir(parents=True, exist_ok=True)
    ground_from(tmp, spec["pics"])
    clear_faces(spec["pics"], tmp)
    plan, t = [], 0.0
    for b in spec["beats"]:
        secs = HEAD_SECONDS if b["kind"] == "headline" else END_SECONDS if b["kind"] == "end" else (read_seconds(b["text"]) if b.get("text") else 2.8)
        plan.append(dict(b, t0=t, t1=t + secs))
        t += secs
    total = t
    jobs, seen = [], set()
    for k, b in enumerate(plan):
        pic = spec["pics"][b["pic"]]
        first = b["pic"] not in seen
        seen.add(b["pic"])
        strap = shot_strap(pic) if first and b["kind"] != "headline" else None
        label = " \u00b7 ".join(x for x in (strap or ()) if x)
        credit = " \u00b7 ".join(x for x in (shot_strap(pic) or ()) if x) + " \u00b7 " if b["kind"] == "headline" and shot_strap(pic) else ""
        line = (credit + on_screen_credit(credit_with_edit(pic["credit"], pic.get("edited")))).lstrip(" \u00b7")
        jobs.append((f"base{k}", base_layer(line, fade=b["kind"] not in ("end",) and not pic.get("card"),
                                            mark=None if pic.get("card") else mark_place(frame_of(pic, tmp / f"mark{k}.png"), pic.get("face", True)))))
        if strap and b["kind"] != "text":
            jobs.append((f"strap{k}", strap_layer(*strap)))
        if b["kind"] == "text" and pic.get("card"):  # no picture left for this beat: designed type on the charcoal ground, not a small line in black
            jobs.append((f"type{k}", type_layer(b["text"], b.get("kicker", ""))))
        elif b["kind"] == "text":
            jobs.append((f"read{k}", read_layer(b["text"], b.get("step", ""), label)))
        elif pic.get("type_text"):
            jobs.append((f"type{k}", type_layer(pic["type_text"], pic.get("kicker", ""))))
        if b["kind"] == "headline":
            jobs.append((f"head{k}", headline_layer(spec["headline"], spec["topic"])))
    layers = shoot_all(tmp, jobs)
    beats = []
    clip_at = {}
    for k, b in enumerate(plan):
        pic = spec["pics"][b["pic"]]
        cv = tmp / f"scanvas{b['pic']}_{k}.png"
        cw, ch = BM.canvas(pic["path"], cv, H, W)
        seconds = b["t1"] - b["t0"]
        if pic.get("head"):
            hp, move, ext = head_plan(pic["path"], pic["head"], tmp / f"shead{b['pic']}_{k}.png", pic.get("others", ()))
            if move is None:
                move = move_for(pic.get("fx"), pic.get("fy"), pic.get("face", True), pic.get("z", 1.0))
            elif ext and hp != pic["path"]:
                cv = tmp / f"scanvasH{b['pic']}_{k}.png"
                cw, ch = BM.canvas(hp, cv, H, W)
        else:
            move = move_for(pic.get("fx"), pic.get("fy"), pic.get("face", True), pic.get("z", 1.0))
        timed = []
        if pic.get("figure"):
            beats.append(figure_beat(tmp, pic["figure"], pic.get("small", ""), seconds, f"sfig{k}"))
            continue
        if pic.get("bars") or pic.get("map"):
            vid = bars_beat(tmp, pic["bars"][0], pic["bars"][1], seconds, f"sbars{k}", labels=pic["bars"][2:4] or ("BEFORE", "NOW"), what=pic.get("small", "")) if pic.get("bars") else map_beat(tmp, *pic["map"], seconds, f"smap{k}")
            if vid:
                beats.append(vid)
                continue
        if f"type{k}" in layers:
            timed.append((layers[f"type{k}"], 0.0, seconds + 0.3, 30))   # on to the cut: a fade-out inside the beat left it empty for 0.1 s
        if b["kind"] == "headline":
            timed.append((layers[f"head{k}"], 0.0, seconds - 0.05, 0))
        if f"strap{k}" in layers:
            timed.append((layers[f"strap{k}"], 0.05, seconds - 0.05, 12))
        if f"read{k}" in layers:
            timed.append((layers[f"read{k}"], 0.0, seconds + 0.3, 24))
        if pic.get("clip"):  # the story's own footage moves on its own: each return plays on from where it left off
            off = clip_at.get(b["pic"], 0.0)
            off = 0.0 if off + seconds > pic["clip"]["seconds"] - 0.3 else off
            clip_at[b["pic"]] = off + seconds
            beats.append(clip_beat(tmp, f"sbeat{k}", pic["clip"], off, seconds, layers[f"base{k}"], timed, pic.get("fx", 0.5)))
            continue
        beats.append(beat_video(tmp, f"sbeat{k}", {"canvas": cv, "cw": cw, "ch": ch, "base": layers[f"base{k}"]}, move, seconds, timed))
    wav = tmp / "silence.wav"
    run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo", "-t", f"{total:.3f}", str(wav)])
    captions = caption_stream(tmp, [], total)
    assemble(tmp, beats, captions, wav, total, out_mp4)
    return {"seconds": round(total, 2), "beats": [(round(b["t0"], 2), round(b["t1"], 2), b["pic"]) for b in plan]}


def fetch_logo(name, dest):
    """A logo file from Commons with its licence read again: public domain, CC0, Apache, MIT or BSD (credit on screen). Returns the path."""
    from . import entities as E
    info = E._commons_info(name)
    lic = ((info.get("extmetadata") or {}).get("LicenseShortName") or {}).get("value", "")
    if not (E.PD_LICENCE.match(lic.strip()) or re.match(r"^(Apache|MIT|BSD)\b", lic.strip(), re.I)):
        raise ValueError(f"{name}: licence {lic!r} is not public domain, Apache, MIT or BSD")
    Path(dest).write_bytes(E._get(info["url"], raw=True))
    return Path(dest)


def _abs_words(spoken, starts, i):
    return [(w, a + starts[i], b + starts[i]) for w, a, b in spoken[i][1]]


def shot_plan(sentences, starts, spoken, total):
    """The cuts. Each sentence carries one to three shots; the sentence's speech is divided evenly and every cut lands on the nearest
    word start, so a picture changes where the voice does. Returns [{pic, t0, t1, sentence, ...shot keys}]."""
    plan = []
    for i, s in enumerate(sentences):
        shots = s["shots"]
        word_starts = [a for _, a, _ in _abs_words(spoken, starts, i)]
        for j, sh in enumerate(shots):
            if j == 0:
                t0 = 0.0 if i == 0 else starts[i] - GAP / 2
            else:
                ideal = starts[i] + spoken[i][2] * j / len(shots)
                t0 = min(word_starts, key=lambda w: abs(w - ideal)) - 0.05 if word_starts else ideal
            plan.append(dict(sh, t0=t0, sentence=i, first=j == 0))
    for a, b in zip(plan, plan[1:]):
        a["t1"] = b["t0"]
    plan[-1]["t1"] = total
    return plan


def split_long(plan, pics, words):
    """Kept for its callers: a shot is never split into two framings of its picture (owner, 8 Dec 2026: the same picture is never in two
    beats running). A picture that holds across several lines is one beat (merge_runs) with one slow move."""
    return plan


SAME_PLACE_MAX = 7.0  # seconds one picture may carry when it stands in for a run of pictures of the same place


def _same_place(pics, a, b):
    """Two different pictures of the same place with no person named in either (owner, 12 Dec 2026: four Capitol photos in a row, each
    framed at its own scale, read as the building zooming in and out)."""
    if not pics or a == b:
        return False
    pa, pb = pics[a], pics[b]
    place = (pa.get("place") or "").strip().casefold()
    return bool(place) and place == (pb.get("place") or "").strip().casefold() and not pa.get("who") and not pb.get("who") \
        and not any(p.get(k) for p in (pa, pb) for k in ("card", "figure", "bars", "map"))


def merge_runs(plan, pics=None):
    """Consecutive shots of the same picture become one beat: first start to last end, one slow move, no re-cut. The first stat card in the run
    stays (it finds its spoken number inside the longer beat); a stat card is never two overlays. With `pics`, a shot of another picture of
    the same place joins the run too, while the run stays within SAME_PLACE_MAX seconds."""
    out = []
    for sh in plan:
        if out and (out[-1]["pic"] == sh["pic"] or (_same_place(pics, out[-1]["pic"], sh["pic"])
                                                    and sh["t1"] - out[-1]["t0"] <= SAME_PLACE_MAX)):
            prev = out[-1]
            prev["t1"] = sh["t1"]
            if not prev.get("callout") and sh.get("callout"):
                prev["callout"] = sh["callout"]
            continue
        out.append(dict(sh))
    return out


CARD_BG = "radial-gradient(ellipse at 50% 58%,#25272c 0%,#101114 52%,#000 100%)"


def _wordmark_on_picture(tmp):
    photo = Path(tmp) / "ground.jpg"
    return mark_html(*(mark_place(photo, below=1570) if photo.exists() else (LEFT, "#fff")))


def _counted(value, g):
    """The figure as written, its number scaled by g while it counts up."""
    m = FIGURE.match(value)
    if not m or g >= 1:
        return value
    dec = len(m.group(2).split(".")[1]) if "." in m.group(2) else 0
    v = float(m.group(2).replace(",", "")) * g
    return m.group(1) + (f"{v:,.{dec}f}" if "," in m.group(2) else f"{v:.{dec}f}") + m.group(3)


def ground_html(tmp):
    """What a code-drawn beat lies on: the story's own picture (ground_from), full frame under a shallow neutral shade. The charcoal
    vignette stays only for a spec that brings no picture at all."""
    photo = Path(tmp) / "ground.jpg"
    if not photo.exists():
        return f'<div class=a style="left:0;top:0;width:{W}px;height:{H}px;background:{CARD_BG}"></div>'
    return (f'<img class=a style="left:0;top:0;width:{W}px;height:{H}px;object-fit:cover" src="{photo.resolve().as_uri()}">'
            f'<div class=a style="left:0;bottom:0;width:{W}px;height:{H // 2}px;background:linear-gradient(to top,rgba(0,0,0,.55),rgba(0,0,0,.2) 55%,rgba(0,0,0,0))"></div>')


def ground_from(tmp, pics):
    """The ground of a spec's code-drawn beats: a photograph without a face where the story has one (a place picture), else the
    person, moved so the chin stands above the card (CARD_CHIN). Its credit is already the post's (the same picture runs as its own
    beat)."""
    real = [p for p in pics if not p.get("card") and not p.get("figure") and not p.get("bars") and not p.get("map")
            and str(p.get("path", "")).lower().endswith((".jpg", ".jpeg", ".png", ".webp"))]
    if not real:
        return False
    pic = next((p for p in real if not p.get("face", True)), real[0])
    dest = Path(tmp) / "ground.jpg"
    if pic.get("face", True) and face_frame(pic["path"], dest, chin_max=CARD_CHIN, head=pic.get("head"), fx=pic.get("fx") or 0.5):
        return True
    fx, fy = pic.get("fx", .5), pic.get("fy", .5)
    run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(pic["path"]), "-vf",
         f"scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H}:(iw-{W})*{fx}:(ih-{H})*{fy}", "-frames:v", "1", str(dest)])
    return True


def card_background(tmp, name="cardbg"):
    """The ground of a code-drawn beat (ground_html): the story's picture, or a charcoal vignette that is never flat black."""
    body = ground_html(tmp)
    png = Path(tmp) / f"{name}.png"
    CV.shoot_layer(page(body), png, W, H)
    return png


def type_layer(text, kicker=""):
    """The words of a code-drawn beat on a white card under the chin (CARD_TOP). Quoted words take the yellow marker; a kicker is
    only ever the name of the person quoted."""
    shown = T.e(curly(text))
    quoted = re.search("\u201c[^\u201d]+\u201d|&quot;.+?&quot;", shown)
    if quoted:
        shown = shown[:quoted.start()] + marked(quoted.group(0)) + shown[quoted.end():]
    inner = ((f'<div style="font-size:30px;font-weight:700;letter-spacing:.14em;margin-bottom:20px">{T.e(kicker)}</div>' if kicker else "")
             + f'<div id=h data-max=88 data-min=40 data-lines=7 data-h={430 if kicker else 480} style="font-weight:800;letter-spacing:-0.025em;line-height:1.1;font-size:88px">{shown}</div>')
    return page(paper(inner, CARD_TOP), INK_CSS).replace("</body>", FIT_JS + "</body>")


FIGURE = re.compile(r"^([^\d]*)(\d[\d,]*(?:\.\d+)?)(.*)$")


def _sequence_video(tmp, pngs, count, seconds, name):
    """An MP4 of exactly `seconds` from frame PNGs: the frames play over `count` seconds, the last holds."""
    each = count / len(pngs)
    lines = []
    for png in pngs:
        lines += [f"file '{png}'", f"duration {each:.4f}"]
    lines += [f"file '{pngs[-1]}'", f"duration {max(seconds - count, 0.2):.4f}", f"file '{pngs[-1]}'"]
    lst = Path(tmp) / f"{name}-list.txt"
    lst.write_text("\n".join(lines))
    out = Path(tmp) / f"{name}.mp4"
    run(["ffmpeg", "-y", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", str(lst), "-vf", f"fps={FPS},scale={W}:{H},setsar=1,trim=duration={seconds:.3f},setpts=PTS-STARTPTS,format=yuv420p",
         "-t", f"{seconds:.3f}"] + BM.BEAT_ENC + [str(out)])
    return out


def _motion_steps(count):
    """One drawn frame per output frame while a card moves. 14 drawn frames over 2 s held each for about four video frames at 30 fps,
    and the map zoom read as stepping (owner, 12 Dec 2026, Toronto Short JQrErfKcp5I)."""
    return max(2, round(count * FPS))


def _ease(i, n):
    return 1 - (1 - (i + 1) / n) ** 3


def _number(text):
    m = re.search(r"\d[\d,]*(?:\.\d+)?", text or "")
    return float(m.group(0).replace(",", "")) if m else None


def _scaled(text, g):
    """`text` ("3,000", "$3.2bn", "4.85%") with its number scaled by g (0..1), keeping the prefix, the suffix, the comma style and the decimals."""
    m = FIGURE.match(text)
    if not m:
        return text
    val = float(m.group(2).replace(",", "")) * g
    dec = len(m.group(2).split(".")[1]) if "." in m.group(2) else 0
    shown = f"{val:,.{dec}f}" if "," in m.group(2) else f"{val:.{dec}f}"
    return f"{m.group(1)}{shown}{m.group(3)}"


def change_line(a, b):
    """The change between two figures in large type: a percentage ("\u221295%"), or points when both are percentages ("+0.25 pts")."""
    na, nb = _number(a), _number(b)
    if not na or not nb:
        return ""
    if "%" in a and "%" in b:
        d = nb - na
        return f"{'+' if d > 0 else chr(0x2212)}{abs(d):.2f}".rstrip("0").rstrip(".") + " pts"
    pct = (nb - na) / na * 100
    body = f"{abs(pct):.0f}" if abs(pct) >= 10 else f"{abs(pct):.1f}"
    return f"{'+' if pct > 0 else chr(0x2212)}{body}%"


BAR_ROWS, BAR_MIN = (1292, 1402), 76   # the two bars' rows on the card; neither is ever shorter than BAR_MIN px


def bars_beat(tmp, a, b, seconds, name, labels=("BEFORE", "NOW"), what=""):
    """A number change as motion on a white card under the chin: what changed in words, the change in large type, and two horizontal
    bars on one baseline, the earlier one grey and the new one yellow, growing while their numbers count up. The smaller bar never
    drops below BAR_MIN px, so an extreme ratio (60,000 against 3,000) keeps both visible. Returns an MP4 of `seconds`, or None when
    either figure is not a number."""
    na, nb = _number(a), _number(b)
    if not na or not nb or max(na, nb) <= 0:
        return None
    count = min(1.4, max(seconds - 0.8, 0.5))
    steps = _motion_steps(count)
    change = change_line(a, b)
    wide = TEXT_W - 300  # the longest bar; its number stands to the right of it

    def frame(j):
        g = _ease(j, steps)
        rows = ""
        for y, value, n, label, colour in zip(BAR_ROWS, (a, b), (na, nb), labels, ("#b9b9b4", "#e0a800")):
            w = max(BAR_MIN * g, wide * n / max(na, nb) * g)
            rows += (f'<div class=a style="left:{LEFT}px;top:{y}px;font-size:26px;font-weight:700;letter-spacing:.1em;color:#444">{T.e(label.upper())}</div>'
                     f'<div class=a style="left:{LEFT}px;top:{y + 38}px;width:{w:.0f}px;height:52px;background:{colour}"></div>'
                     f'<div class=a style="left:{LEFT + w + 20:.0f}px;top:{y + 36}px;font-size:54px;font-weight:800;letter-spacing:-0.03em;line-height:1;white-space:nowrap">{T.e(curly(_counted(value, g)))}</div>')
        body = (ground_html(tmp) + paper("", CARD_TOP, "height:540px") + _wordmark_on_picture(tmp)
                + (f'<div id=h data-max=40 data-min=28 data-lines=2 data-h=96 class=a style="left:{LEFT}px;top:1032px;width:{TEXT_W}px;font-weight:700;line-height:1.15;font-size:40px">{T.e(curly(what))}</div>' if what else "")
                + (f'<div class=a style="left:{LEFT}px;top:{1144 if what else 1080}px;font-size:110px;font-weight:800;letter-spacing:-0.04em;line-height:1">{T.e(change)}</div>' if change else "")
                + rows)
        png = Path(tmp) / f"{name}-f{j}.png"
        CV.shoot_layer(page(body, f".a{{color:{INK}}}" + INK_CSS).replace("</body>", (FIT_JS if what else "") + "</body>"), png, W, H)
        return png
    return _sequence_video(tmp, BM.pmap(frame, list(range(steps))), count, seconds, name)


LAND_URL = "https://raw.githubusercontent.com/nvkelso/natural-earth-vector/master/geojson/ne_110m_land.geojson"
MAP_CREDIT = "Map: Natural Earth, public domain"


def land_rings():
    """Polygon rings [[(lon, lat), ...], ...] of Natural Earth's 110 m land (public domain), cached with the desk's other downloads."""
    from . import entities as E
    cache = E.CACHE / "ne_110m_land.geojson"
    if not cache.exists():
        cache.parent.mkdir(parents=True, exist_ok=True)
        cache.write_bytes(E._get(LAND_URL, raw=True))
    rings = []
    for f in json.loads(cache.read_text())["features"]:
        g = f["geometry"]
        polys = g["coordinates"] if g["type"] == "MultiPolygon" else [g["coordinates"]]
        for poly in polys:
            rings.append([(x, y) for x, y in poly[0]])
    return rings


def map_beat(tmp, lat, lon, label, seconds, name, rings=None):
    """A map pin for a named place as motion: the land slowly closes in on the place (about 150 degrees wide to 40), the pin lands with a ring, the
    name under it. Natural Earth land on a white card over the story's picture. Returns an MP4 of `seconds`."""
    import math
    rings = rings or land_rings()
    count = min(2.0, max(seconds - 0.8, 0.6))
    steps = _motion_steps(count)
    cy = CARD_TOP + 215

    def frame(j):
        span = 150 - (150 - 40) * _ease(j, steps)
        k = W / span
        cx = math.cos(math.radians(min(max(lat, -70), 70)))

        def pt(x, y):
            return f"{W / 2 + (x - lon) * k * cx:.1f},{cy + (lat - y) * k:.1f}"
        paths = "".join("M" + "L".join(pt(x, y) for x, y in r) + "Z" for r in rings)
        ring = 16 + 70 * (1 - _ease(j, steps))
        body = (ground_html(tmp) + paper("", CARD_TOP, "height:540px")
                + f'<svg class=a style="left:{LEFT}px;top:{CARD_TOP + 30}px" width="{TEXT_W}" height="370" viewBox="{LEFT} {cy - 185} {TEXT_W} 370"><path d="{paths}" fill="#d6d6d0" stroke="#8a8a84" stroke-width="1.2" stroke-opacity=".7"/>'
                f'<circle cx="{W / 2}" cy="{cy}" r="{ring:.1f}" fill="none" stroke="#e0a800" stroke-width="10"/><circle cx="{W / 2}" cy="{cy}" r="16" fill="#111"/></svg>'
                + _wordmark_on_picture(tmp)
                + f'<div class=a style="left:{LEFT}px;top:{CARD_TOP + 420}px;width:{TEXT_W}px;font-size:80px;font-weight:800;letter-spacing:-0.035em;line-height:1.02;white-space:nowrap">{T.e(curly(label))}</div>')
        png = Path(tmp) / f"{name}-f{j}.png"
        CV.shoot_layer(page(body, f".a{{color:{INK}}}" + INK_CSS), png, W, H)
        return png
    return _sequence_video(tmp, BM.pmap(frame, list(range(steps))), count, seconds, name)


def figure_beat(tmp, big, small, seconds, name):
    """A figure card as motion: the number counts up from zero (eased, about a second), then holds; the wordmark and what it counts under it.
    Returns an MP4 of exactly `seconds`. A figure that is not a plain number is shown whole."""
    m = FIGURE.match(big)
    count = min(1.2, max(seconds - 0.8, 0.4))
    steps = _motion_steps(count)
    values = []
    for i in range(steps):
        if m:
            target = float(m.group(2).replace(",", ""))
            dec = len(m.group(2).split(".")[1]) if "." in m.group(2) else 0
            v = target * (1 - (1 - (i + 1) / steps) ** 3)
            shown = f"{v:,.{dec}f}" if "," in m.group(2) else f"{v:.{dec}f}"
            values.append(f"{m.group(1)}{shown}{m.group(3)}")
        else:
            values.append(big)

    def frame(j):
        inner = (f'<div style="font-size:{230 if len(big) <= 5 else 170}px;font-weight:800;letter-spacing:-0.05em;line-height:1.05;white-space:nowrap">{marked(T.e(curly(values[j])))}</div>'
                 + (f'<div style="font-size:48px;font-weight:600;margin-top:18px;line-height:1.15">{T.e(curly(small))}</div>' if small else ""))
        body = ground_html(tmp) + _wordmark_on_picture(tmp) + paper(inner, CARD_TOP)
        png = Path(tmp) / f"{name}-f{j}.png"
        CV.shoot_layer(page(body, INK_CSS), png, W, H)
        return png
    pngs = BM.pmap(frame, list(range(steps)))
    each = count / steps
    lines = []
    for j, png in enumerate(pngs):
        lines += [f"file '{png}'", f"duration {each:.4f}"]
    lines += [f"file '{pngs[-1]}'", f"duration {max(seconds - count, 0.2):.4f}", f"file '{pngs[-1]}'"]
    lst = Path(tmp) / f"{name}-list.txt"
    lst.write_text("\n".join(lines))
    out = Path(tmp) / f"{name}.mp4"
    run(["ffmpeg", "-y", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", str(lst), "-vf", f"fps={FPS},scale={W}:{H},setsar=1,trim=duration={seconds:.3f},setpts=PTS-STARTPTS,format=yuv420p",
         "-t", f"{seconds:.3f}"] + BM.BEAT_ENC + [str(out)])
    return out


def build(spec, out_mp4, key, tmp=None, speak_fn=speak, keep=False):
    """Render one Short.

    spec = {id, headline, topic, sources:[...],
            pics: [{path, credit, fx, fy, face: bool, z,
                    who: person whose face is in the picture, place: what a place picture shows, role, file: "File photo, <when>"}],
            sentences: [{text, shots: [{pic: index into pics, callout: (big, small) | None,
                                        fx, fy, z: overrides for a second framing of the same picture}]}],
            logo: {svg, css} | None}
    The first sentence is the hook the headline carries; captions start where the headline's shot ends.
    Returns {"seconds", "beats", "words"}."""
    tmp = Path(tmp or tempfile.mkdtemp(prefix="newsshort-"))
    tmp.mkdir(parents=True, exist_ok=True)
    if ground_from(tmp, spec["pics"]) and (tmp / "cardbg.png").exists():
        card_background(tmp)
    clear_faces(spec["pics"], tmp)
    sentences = spec["sentences"]
    spoken = speak_all(tmp, [s["text"] for s in sentences], key, speak_fn)
    starts, words, total = timeline(spoken)
    wav = mix(tmp, spoken, starts, total)
    plan = split_long(shot_plan(sentences, starts, spoken, total), spec["pics"], words)
    hook_end = plan[0]["t1"]  # the headline leaves and the captions take over here, whatever the beats do after
    plan = keep_opening(resolve_unclear(plan, spec, tmp), spec, hook_end, tmp)
    plan = sync_cards(relieve(merge_runs(plan, spec["pics"]), spec, words, tmp), spec, words, tmp)
    plan = merge_runs(keep_opening(plan, spec, hook_end, tmp), spec["pics"])   # the steps between pick pictures too

    for sh in plan:  # a head that needs ground added above it makes its picture an edited one: the credit says so first
        pic = spec["pics"][sh["pic"]]
        if sh.get("head", pic.get("head")) and "edited" not in pic:
            _, mv, pic["edited"] = head_plan(pic["path"], sh.get("head", pic.get("head")), tmp / f"head{sh['pic']}.png", others=sh.get("others", pic.get("others", ())))
    jobs = []
    named = set()  # a place is named once per Short: four Capitol shots each saying "United States Senate" read as a flicker
    for k, sh in enumerate(plan):
        pic = spec["pics"][sh["pic"]]
        strap = None if sh.get("again") else shot_strap(pic, bool(sh.get('callout')))  # a label shows once per picture
        if strap and strap[0] and not pic.get("who"):
            key = strap[0].casefold()
            strap = None if key in named else strap
            named.add(key)
        label = " \u00b7 ".join(x for x in strap if x) + " \u00b7 " if k == 0 and strap else ""  # the headline owns the hook's lower third
        logo_note = f" \u00b7 {spec['logo']['credit']}" if k == 0 and spec.get("logo", {}).get("credit") else ""
        credit_line = label + on_screen_credit(credit_with_edit(pic["credit"], pic.get("edited"))) + logo_note + ("" if spec.get("voiced") is False else " \u00b7 Voice: AI")
        jobs.append((f"base{k}", base_layer(credit_line.lstrip(" \u00b7"), fade=not pic.get("card"),
                                            mark=None if pic.get("card") else mark_place(frame_of(pic, tmp / f"mark{k}.png"), pic.get("face", True)))))
        if strap and k > 0:
            jobs.append((f"strap{k}", strap_layer(*strap)))
        if sh.get("callout"):
            jobs.append((f"call{k}", callout_layer(*sh["callout"])))
        if pic.get("type_text"):
            jobs.append((f"type{k}", type_layer(pic["type_text"], pic.get("kicker", ""))))
    jobs.append(("headline", headline_layer(spec["headline"], spec["topic"])))
    layers = shoot_all(tmp, jobs)

    prepared, beats, clip_at = {}, [], {}
    if spec.get("logo"):
        lg = spec["logo"]
        pic0 = spec["pics"][plan[0]["pic"]]
        cv0 = tmp / f"canvas{plan[0]['pic']}.png"
        cw0, ch0 = BM.canvas(pic0["path"], cv0, H, W)
        prepared[plan[0]["pic"]] = (cv0, cw0, ch0)
        g0 = lambda key_, d=None: plan[0].get(key_, pic0.get(key_, d))  # noqa: E731
        probe = beat_video(tmp, "probe", {"canvas": cv0, "cw": cw0, "ch": ch0, "base": layers["base0"]},
                           move_for(g0("fx"), g0("fy"), g0("face", True), g0("z", 1.0)), 0.2, [])
        frame0 = tmp / "probe.png"
        run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(probe), "-frames:v", "1", str(frame0)])
        luma = backdrop_luma(frame0, lg["box"])
        svg = pick_logo(luma, lg["on_dark"], lg.get("on_light"))
        layers.update(shoot_all(tmp, [("logo", logo_layer(svg, lg["css"], lg.get("white", False)))]))
        spec["logo_chosen"] = {"file": Path(svg).name, "luma": luma}
    for k, sh in enumerate(plan):
        pic = spec["pics"][sh["pic"]]
        if sh["pic"] not in prepared:
            cv = tmp / f"canvas{sh['pic']}.png"
            cw, ch = BM.canvas(pic["path"], cv, H, W)
            prepared[sh["pic"]] = (cv, cw, ch)
        cv, cw, ch = prepared[sh["pic"]]
        ph = {"canvas": cv, "cw": cw, "ch": ch, "base": layers[f"base{k}"]}
        seconds = sh["t1"] - sh["t0"]
        g = lambda key_, d=None: sh.get(key_, pic.get(key_, d))  # noqa: E731  a shot may override its picture's framing
        if g("head"):
            hp, move, ext = head_plan(pic["path"], g("head"), tmp / f"head{sh['pic']}.png", g("others", ()))
            if move is None:  # unreachable after resolve_unclear; a render never stops here either
                move = move_for(g("fx"), g("fy"), g("face", True), g("z", 1.0))
            elif ext and hp != pic["path"]:
                cv = tmp / f"canvasH{sh['pic']}.png"
                cw, ch = BM.canvas(hp, cv, H, W)
                ph = dict(ph, canvas=cv, cw=cw, ch=ch)
        else:
            move = move_for(g("fx"), g("fy"), g("face", True), g("z", 1.0))
        timed = []
        if pic.get("figure"):  # a figure card is its own motion: the number counts up (the wordmark is drawn in it)
            beats.append(figure_beat(tmp, pic["figure"], pic.get("small", ""), seconds, f"fig{k}"))
            continue
        if pic.get("bars") or pic.get("map"):  # a bar for a change, a pin for a place: their own motion too
            vid = bars_beat(tmp, pic["bars"][0], pic["bars"][1], seconds, f"bars{k}", labels=pic["bars"][2:4] or ("BEFORE", "NOW"), what=pic.get("small", "")) if pic.get("bars") else map_beat(tmp, *pic["map"], seconds, f"map{k}")
            if vid:
                beats.append(vid)
                continue
        if pic.get("type_text"):
            timed.append((layers[f"type{k}"], 0.0, seconds + 0.3, 30))   # on to the cut: a fade-out inside the beat left it empty for 0.1 s
        if k == 0:
            timed.append((layers["headline"], 0.0, min(seconds - 0.05, starts[0] + spoken[0][2] + 0.35, max(hook_end - 0.05, 0.5)), 0))  # gone when the captions start
            if "logo" in layers:
                timed.append((layers["logo"], 0.0, min(seconds, 3.6), 0))
        if f"strap{k}" in layers:
            timed.append((layers[f"strap{k}"], 0.05, seconds - 0.05, 12))
        if sh.get("callout"):
            c0, c1 = callout_window(sh, words, seconds)
            timed.append((layers[f"call{k}"], c0, c1, 30))
        if pic.get("clip"):  # the story's own footage: each return to it plays on from where it left off
            off = clip_at.get(sh["pic"], 0.0)
            if off + seconds > pic["clip"]["seconds"] - 0.3:
                off = 0.0
            clip_at[sh["pic"]] = off + seconds
            beats.append(clip_beat(tmp, f"beat{k}", pic["clip"], off, seconds, layers[f"base{k}"], timed, g("fx", 0.5)))
            continue
        beats.append(beat_video(tmp, f"beat{k}", ph, move, seconds, timed))

    cap_from = hook_end - 0.05  # captions take over where the headline leaves
    hidden = [(sh["t0"], sh["t1"]) for sh in plan if spec["pics"][sh["pic"]].get("type_text")]  # a text card IS the text: no captions over it
    captions = caption_stream(tmp, [w for w in words if w[1] >= cap_from], total, hidden)
    assemble(tmp, beats, captions, wav, total, out_mp4, hidden)
    info = {"logo": spec.get("logo_chosen"), "seconds": round(total, 2), "beats": [(round(p["t0"], 2), round(p["t1"], 2), p["pic"]) for p in plan],
            "words": [(w, round(a, 2), round(b, 2)) for w, a, b in words], "starts": [round(x, 2) for x in starts]}
    if not keep:
        shutil.rmtree(tmp, ignore_errors=True)
    return info
