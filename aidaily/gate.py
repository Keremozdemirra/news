"""The visual gate: every rendered card and story frame is measured before it is queued.

Kerem, 2026-11-27: "make sure all content is always perfect", after a wrong logo (OpenAIRE on an OpenAI post), a logo
squeezed under Instagram's slide counter and cards half empty. A person checking each post cannot keep up with the
desk, so the rules are checked on the rendered page itself:

- text: every text box inside the canvas, none clipped by its own box, no two text blocks overlapping
- margins: no text box (layout_problems) and no ink (edge_ink, on the screenshot) within EDGE px of the sides or the bottom,
  except a photo that runs to the edge; 2 Dec 2026: "$400M" ended at x=1069 of 1080 on a live card
- platform zones: nothing of ours in the space the app draws over (zones() per format)
- logo chips: the one chip spec (templates.logo_chip): its height, the same padding on all sides, one corner radius
- credit: 22 px or more on a 1080 px canvas
- faces: no text over the face of the person in the photo (focus.detect_face, mapped through the crop)
- dead space: no empty band across the canvas deeper than DEAD of its height (measured on the screenshot)
- photo: shown only when it is of the story (feedlayouts.photo_fit "high")
- variety: not the layout the platform's previous post had

check() returns a list of problems, [] when the asset passes. The queue (desk._card) renders a failing card again in
the safest layout (pure type: no photo, no logo); if that fails too the post is held with the problems in its record.
"""
import json
import re
import subprocess
import tempfile
from pathlib import Path

from . import focus
from . import render as R
from . import templates as T

DEAD = 0.15
CREDIT_MIN = 22
EDGE = 72  # nothing of ours within this many px of the sides or the bottom (the 3:4 grid crop, the tag button)

MEASURE = """<script>(document.fonts?document.fonts.ready:Promise.resolve()).then(()=>setTimeout(()=>{
const out={text:[],chips:[],credits:[],clipped:[],bleed:[]};
// a photo that touches an edge is the one thing allowed in the margins: its box is exempt from the ink scan
const W=innerWidth,H=innerHeight,touch=(b,s)=>Math.max(b.width,b.height)>=300&&Math.min(b.width,b.height)>1&&s.visibility!=='hidden'&&+s.opacity>0&&(b.left<=1||b.right>=W-1||b.bottom>=H-1);
document.querySelectorAll('img,video').forEach(i=>{const b=i.getBoundingClientRect();if(touch(b,getComputedStyle(i)))out.bleed.push([b.left,b.top,b.right,b.bottom]);});
document.querySelectorAll('*').forEach(i=>{const s=getComputedStyle(i);if(s.backgroundImage&&s.backgroundImage.includes('url(')){const b=i.getBoundingClientRect();if(touch(b,s))out.bleed.push([b.left,b.top,b.right,b.bottom]);}});
// a text box is its glyph area: tight leading (a figure at line-height .82) leaves the font's content area
// hanging past the line box, where nothing is drawn, so that overhang is taken off before any check
const walk=document.createTreeWalker(document.body,NodeFilter.SHOW_TEXT);
const seen=new Set();const els=[];
while(walk.nextNode()){const n=walk.currentNode;if(!n.textContent.trim())continue;const el=n.parentElement;
 if(!el||seen.has(el)||el.closest('script,style'))continue;seen.add(el);const s=getComputedStyle(el);
 if(s.visibility==='hidden'||s.display==='none'||+s.opacity===0)continue;
 const r=document.createRange();r.selectNodeContents(el);const b=r.getBoundingClientRect();
 if(b.width<1||b.height<1)continue;
 const fs=parseFloat(s.fontSize),lh=s.lineHeight==='normal'?fs*1.2:parseFloat(s.lineHeight),pad=Math.max(0,(fs*1.15-lh)/2);
 out.text.push({t:el.textContent.trim().slice(0,40),x1:b.left,y1:b.top+pad,x2:b.right,y2:b.bottom-pad,fs:fs,
   block:(el.closest('h1,h2,p,[data-text],[data-credit],span,div')||el).tagName});els.push(el);
 if(el.scrollWidth>el.clientWidth+2&&s.overflow!=='visible'||el.scrollHeight>el.clientHeight+2&&s.overflow==='hidden')
   out.clipped.push(el.textContent.trim().slice(0,40));}
out.text.forEach((t,i)=>{t.nest=els.map((e,j)=>j!==i&&(e.contains(els[i])||els[i].contains(e))?j:-1).filter(j=>j>=0)});
// a block scaled down with CSS zoom (templates.SHRINK) keeps its computed sizes; what the reader sees is that times the zoom
const zoom=el=>{const h=parseFloat(getComputedStyle(el).height);return h>0?Math.round(100*el.getBoundingClientRect().height/h)/100:1};
document.querySelectorAll('[data-chip]').forEach(c=>{const s=getComputedStyle(c);const b=c.getBoundingClientRect();
 out.chips.push({x1:b.left,y1:b.top,x2:b.right,y2:b.bottom,h:c.offsetHeight||b.height,p:[s.paddingTop,s.paddingRight,s.paddingBottom,s.paddingLeft],r:s.borderTopLeftRadius});});
document.querySelectorAll('[data-credit]').forEach(c=>{out.credits.push(parseFloat(getComputedStyle(c).fontSize)*zoom(c))});
document.body.setAttribute('data-gate',JSON.stringify(out));},400))</script></body>"""


def zones(fmt):
    """[(x1, y1, x2, y2)] the app draws over, on the format's canvas.

    feed (1080x1350): Instagram's carousel counter ("2/2") in the top right.
    story (1080x1920): Instagram's progress bar and account row at the top, the reply bar at the bottom; the frame's
    own safe area (templates.SAFE_TOP / SAFE_BOTTOM, 250 px each) is what the stories were built to.
    reel (1080x1920): the Reels player's crop and button column: text only from x 120 to 880 and y 250 to 1500
    (reelcard.py, measured on a 19.5:9 phone by the video session, 2026-11-27)."""
    if fmt == "feed":
        return [(1080 - T.IG_COUNTER, 0, 1080, T.IG_COUNTER)]
    if fmt == "story":
        return [(0, 0, 1080, T.SAFE_TOP - 1), (0, 1920 - T.SAFE_BOTTOM + 1, 1080, 1920)]
    if fmt == "reel":
        return [(0, 0, 1080, 249), (0, 1501, 1080, 1920), (0, 0, 119, 1920), (881, 0, 1080, 1920)]
    return []


def size(fmt):
    return (1080, 1350) if fmt == "feed" else (1080, 1920)


def measure(html, fmt):
    """The page's text boxes, chips and credit sizes as the browser lays them out."""
    w, h = size(fmt)
    with tempfile.TemporaryDirectory() as tmp:
        f = Path(tmp) / "g.html"
        f.write_text(html.replace("</body>", MEASURE, 1) if "</body>" in html else html + MEASURE)
        try:
            dom = R.chrome(["--hide-scrollbars", f"--window-size={w},{h}", "--virtual-time-budget=6000", "--dump-dom", f.as_uri()],
                           timeout=90)
        except subprocess.CalledProcessError as e:  # a crash with the DOM half written still reports below what it can
            dom = e.output or ""
    m = re.search(r'data-gate="([^"]*)"', dom)
    if not m:
        raise RuntimeError("the page did not report its layout")
    return json.loads(m.group(1).replace("&quot;", '"').replace("&amp;", "&").replace("&lt;", "<").replace("&gt;", ">"))


def _hit(a, b):
    return a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3]


def layout_problems(m, fmt):
    """Problems found in a measure() result."""
    w, h = size(fmt)
    out = []
    for t in m["text"]:
        box = (t["x1"], t["y1"], t["x2"], t["y2"])
        if t["x1"] < -1 or t["y1"] < -1 or t["x2"] > w + 1 or t["y2"] > h + 1:
            out.append(f"text off the canvas: {t['t']!r}")
        elif t["x1"] < EDGE - 1 or t["x2"] > w - EDGE + 1 or (fmt == "feed" and t["y2"] > h - EDGE + 1):
            out.append(f"text within {EDGE} px of the edge: {t['t']!r} (x {t['x1']:.0f} to {t['x2']:.0f}, bottom {t['y2']:.0f} of {h})")
        for z in zones(fmt):
            if _hit(box, z):
                out.append(f"text in the app's zone {z}: {t['t']!r}")
                break
    for c in m["clipped"]:
        out.append(f"text clipped by its box: {c!r}")
    texts = m["text"]
    for i, a in enumerate(texts):
        for j in range(i + 1, len(texts)):
            b = texts[j]
            if j in a.get("nest", []):  # a span inside its own line is not an overlap
                continue
            if _hit((a["x1"] + 2, a["y1"] + 2, a["x2"] - 2, a["y2"] - 2), (b["x1"] + 2, b["y1"] + 2, b["x2"] - 2, b["y2"] - 2)):
                out.append(f"text overlaps: {a['t']!r} and {b['t']!r}")
    for c in m["chips"]:
        pads = {round(float(p.rstrip("px"))) for p in c["p"]}
        if len(pads) != 1 or abs(next(iter(pads)) - round(c["h"] * T.CHIP_PAD)) > 1:
            out.append(f"logo chip padding {sorted(pads)} is not the chip spec")
        if abs(round(float(str(c["r"]).rstrip("px") or 0)) - round(c["h"] * T.CHIP_RADIUS)) > 1:
            out.append(f"logo chip corner radius {c['r']} is not the chip spec")
        for z in zones(fmt):
            if _hit((c["x1"], c["y1"], c["x2"], c["y2"]), z):
                out.append(f"logo chip in the app's zone {z}")
    for fs in m["credits"]:
        if fs < CREDIT_MIN:
            out.append(f"photo credit at {fs:.0f} px, below {CREDIT_MIN}")
    return out


def edge_ink(png, fmt="feed", bleed=None, margin=EDGE, tol=40, least=6):
    """Problems for ink inside `margin` px of the left or right edge, or bottom of the canvas: any pixel whose luma
    differs from the page's ground by more than `tol`, text or not (a button, a rule, a logo chip). The ground is the most
    common value of the strip. `bleed`: [(x1, y1, x2, y2)] boxes of photos that touch an edge, exempt. With `bleed` None
    (a finished JPG, where the page is not at hand) a band of 40 or more rows in which half the pixels are not the flat ground,
    or 8 or more rows whose first and last pixels are both ink, is a photo running to the edge and is exempt. A strip with fewer than `least` ink pixels is anti-aliasing, not ink. Never
    raises: no decoder, no verdict."""
    w, h = size(fmt)
    try:
        raw = subprocess.run(["ffmpeg", "-loglevel", "error", "-i", str(png), "-f", "rawvideo", "-pix_fmt", "gray", "-"],
                             capture_output=True, timeout=60, check=True).stdout
    except (OSError, subprocess.SubprocessError):
        return []
    if len(raw) < w * h:
        return []
    boxes = [(x1 - 1, y1 - 1, x2 + 1, y2 + 1) for x1, y1, x2, y2 in (bleed or [])]
    # a glyph's anti-aliasing may touch the margin line itself: the strips start 2 px inside it
    edge = margin - 2
    strips = {"left": (0, edge, 0, h), "right": (w - edge, w, 0, h), "bottom": (0, w, h - edge, h)}
    marks_of = {}
    for name, (x1, x2, y1, y2) in strips.items():
        free, where = [], []  # the strip's pixels outside every exempt box, row by row
        for y in range(y1, y2):
            spans = [(x1, x2)]
            for bx1, by1, bx2, by2 in boxes:
                if by1 <= y < by2:
                    spans = [t for a, b in spans for t in ((a, min(b, bx1)), (max(a, bx2), b)) if t[0] < t[1]]
            for a, b in spans:
                free.append(raw[y * w + a:y * w + b])
                where.append((y, a, b))
        flat = b"".join(free)
        if not flat:
            continue
        ground = max(range(256), key=flat.count)
        lo, hi = max(0, ground - tol), min(255, ground + tol)
        is_ink = bytes(0 if lo <= v <= hi else 1 for v in range(256))
        marks_of[name] = (where, [row.translate(is_ink) for row in free])
    if bleed is None:
        # A photo running to the edge, found in the pixels: a run of 40 or more rows in which hardly any pixel is the flat
        # ground. A photo is noisy and rich in tones everywhere, however dark at its edge; type on a ground is mostly exact
        # ground; a filled box has one tone; a rule across the slide is a row or two, not a band.
        ground = max(range(256), key=b"".join(raw[y * w:y * w + edge] + raw[y * w + w - edge:(y + 1) * w] for y in range(h)).count)
        flat = bytes(1 if abs(v - ground) <= 4 else 0 for v in range(256))
        busy = [raw[y * w:(y + 1) * w].translate(flat).count(1) < 0.5 * w and len(set(raw[y * w:(y + 1) * w])) >= 24 for y in range(h)]
        # and a photo's fade into the ground: ink on the very first and the very last pixel of the row, eight rows or more
        touching = [abs(raw[y * w] - ground) > tol and abs(raw[y * w + w - 1] - ground) > tol for y in range(h)]
        photo = set()
        for rows_, least_rows in ((busy, 40), (touching, 8)):
            run = []
            for y in range(h + 1):
                if y < h and rows_[y]:
                    run.append(y)
                    continue
                if len(run) >= least_rows:
                    photo.update(range(max(0, run[0] - 24), min(h, run[-1] + 13)))  # the scrim over the photo's top and its fade at the foot are nearly ground
                run = []
        for name, (where, marks) in marks_of.items():
            marks_of[name] = (where, [bytes(len(m)) if y in photo else m for (y, a, b), m in zip(where, marks)])
    out = []
    for name, (where, marks) in marks_of.items():
        count = sum(m.count(1) for m in marks)
        if count >= least:
            ys = [where[i][0] for i, m in enumerate(marks) if 1 in m]
            xs = [where[i][1] + k for i, m in enumerate(marks) for k in (m.find(1), m.rfind(1)) if k >= 0]
            out.append(f"ink within {margin} px of the {name} edge: {count} px at x {min(xs)} to {max(xs)}, y {min(ys)} to {max(ys)}")
    return out


def dead_space(png, fmt):
    """The deepest band across the whole canvas with nothing in it, as a share of its height. Measured on a 54-wide
    grey decode: a row is empty when its pixels hardly differ from one another."""
    w, h = 54, (67 if fmt == "feed" else 96)
    try:
        raw = subprocess.run(["ffmpeg", "-loglevel", "error", "-i", str(png), "-vf", f"scale={w}:{h}:flags=area",
                              "-f", "rawvideo", "-pix_fmt", "gray", "-"], capture_output=True, timeout=60, check=True).stdout
    except (OSError, subprocess.SubprocessError):
        return 0.0
    if len(raw) < w * h:
        return 0.0
    # only the part of the canvas we may fill: the app's own bands (a story's top and bottom 250 px) are empty by rule
    lo, hi = (0, h) if fmt == "feed" else (round(h * T.SAFE_TOP / 1920), round(h * (1920 - T.SAFE_BOTTOM) / 1920))
    if fmt == "reel":
        lo, hi = round(h * 250 / 1920), round(h * 1500 / 1920)
    run = best = 0
    for y in range(lo, hi):
        row = raw[y * w:(y + 1) * w]
        empty = max(row) - min(row) < 10
        run = run + 1 if empty else 0
        best = max(best, run)
    return best / h  # as a share of the whole canvas


def blank_chips(png, chips):
    """The logo chips that show nothing: a white or very light logo on the white chip (a reversed wordmark from
    Commons) leaves an empty white box. Each chip is decoded small in grey; a chip whose darkest and lightest pixels
    hardly differ carries no visible mark."""
    out = []
    for c in chips:
        # inside the rounded corners, where the photo behind the chip shows
        k = (c["y2"] - c["y1"]) * T.CHIP_RADIUS
        x1, y1, w, h = round(c["x1"] + k), round(c["y1"] + k), round(c["x2"] - c["x1"] - 2 * k), round(c["y2"] - c["y1"] - 2 * k)
        if w < 8 or h < 8:
            continue
        try:
            raw = subprocess.run(["ffmpeg", "-loglevel", "error", "-i", str(png), "-vf",
                                  f"crop={w}:{h}:{x1}:{y1},scale=48:16:flags=area",
                                  "-f", "rawvideo", "-pix_fmt", "gray", "-"], capture_output=True, timeout=60, check=True).stdout
        except (OSError, subprocess.SubprocessError):
            continue
        if raw and max(raw) - min(raw) < 40:
            out.append(c)
    return out


def _where(photo_uri, box_w, box_h, about, pos):
    """The photo's object-position as (x, y) shares: the one the card drew (`pos`, "center" or "40% 20%"), else the templates' crop."""
    if pos:
        return tuple(float(v.rstrip("%")) / 100 for v in ("50% 50%" if pos == "center" else pos).split())
    return tuple(float(v.rstrip("%")) / 100 for v in T._pos(photo_uri, box_w, box_h, about).split())


def face_box(photo_uri, box_w, box_h, top=0, about=None, pos=None):
    """(x1, y1, x2, y2) on the canvas of the face in a photo drawn at (0, top) as box_w x box_h with object-fit cover
    and the crop the templates use (or `pos`, the position the card drew), or None."""
    from urllib.parse import unquote, urlparse
    path = unquote(urlparse(photo_uri).path) if photo_uri.startswith("file:") else ""
    if not path or not Path(path).exists():
        return None
    found = focus.detect_face(path)
    dims = focus.jpeg_size(path)
    if not found or not dims:
        return None
    fx, fy, fw = found
    iw, ih = dims
    scale = max(box_w / iw, box_h / ih)
    dw, dh = iw * scale, ih * scale
    px, py = _where(photo_uri, box_w, box_h, about, pos)
    ox, oy = (box_w - dw) * px, (box_h - dh) * py
    cx, cy, r = ox + fx * dw, top + oy + fy * dh, fw * dw / 2
    return (cx - r, cy - r * 1.3, cx + r, cy + r * 1.3)


# The detector is a skin mask: a head with ears and neck reads 0.7 to 0.8 of the frame on portraits that show the whole face
# (Jensen Huang's, viewed on the cards, 2 Dec 2026), so the finding's 60% would refuse most of them. At 0.9 the head fills the
# frame edge to edge: the case is a torso with the head cut off (2026-12-02-0159-1, a leader's photo whose crop band landed on a
# jacket and a microphone) or a face cut to eyes and nose.
FACE_FILLS = 0.9


def face_share(photo_uri, box_w, box_h, about=None, pos=None):
    """The detected head's width as a share of the frame it is drawn in (0 when no head is found)."""
    from urllib.parse import unquote, urlparse
    path = unquote(urlparse(photo_uri).path) if photo_uri.startswith("file:") else ""
    if not path or not Path(path).exists():
        return 0.0
    found, dims = focus.detect_face(path, widest=1.0), focus.jpeg_size(path)  # 1.0: a head that fills the photo is the case
    if not found or not dims:
        return 0.0
    scale = max(box_w / dims[0], box_h / dims[1])
    return found[2] * dims[0] * scale / box_w


SKIN_UNDER_TEXT = 0.35  # share of skin-toned photo under the headline that means a face or neck sits under it
# a photo whose subject is lettering: a sign, a plaque, a billboard. Type over it reads as one jumble (1216-1: the
# headline over "2800 & 2806 Scott Blvd", audit 2026-12-01)
LETTERING = re.compile(r"\b(signs?|signage|plaques?|billboards?|banners?|nameplates?|marquees?|placards?|lettering)\b", re.I)


def skin_under(photo_uri, box, box_w, box_h, top=0, about=None, pos=None):
    """The share of skin-toned pixels of the photo under a canvas box (x1, y1, x2, y2), the photo drawn at (0, top) as
    box_w x box_h with object-fit cover and the templates' crop. 0 when the photo cannot be read. The face detector
    finds no head in half the portraits (Kristen Michal's chin under the headline passed, audit 2026-12-01); skin under
    the type is what a reader sees there, found or not."""
    from urllib.parse import unquote, urlparse
    path = unquote(urlparse(photo_uri).path) if photo_uri.startswith("file:") else ""
    dims = focus.jpeg_size(path) if path and Path(path).exists() else None
    if not dims:
        return 0.0
    iw, ih = dims
    w = 96
    h = max(8, round(w * ih / iw))
    raw = focus._decode(path, w, h)
    if raw is None:
        return 0.0
    mask = focus.skin_mask(raw, w, h)
    scale = max(box_w / iw, box_h / ih)
    dw, dh = iw * scale, ih * scale
    px, py = _where(photo_uri, box_w, box_h, about, pos)
    ox, oy = (box_w - dw) * px, top + (box_h - dh) * py
    x1, y1, x2, y2 = box
    n = k = 0
    for y in range(int(y1), int(y2), 8):
        for x in range(int(x1), int(x2), 8):
            u, v = (x - ox) / dw, (y - oy) / dh
            if 0 <= u < 1 and 0 <= v < 1:
                n += 1
                k += mask[int(v * h)][int(u * w)]
    return k / n if n else 0.0


def photo_text_problems(m, story, layout):
    """Type over a face or over lettering on a full-bleed photo card, and a face cropped to eyes and nose."""
    a = (story or {}).get("_assets") or {}
    if layout != "photo" or not a.get("photo"):
        return []
    from . import feedlayouts as FL
    ph, pos = FL.photo_box(story, a)
    about = {"person": story.get("person"), "photo_file": story.get("photo_file") or a.get("file", "")}
    out = []
    # the cover sets its type under the photo, on ink; any text that reaches into the photo's box (the headline, the
    # kicker; not the 22 px credit) is checked against the face the detector finds, whatever the photo is of: a crowd, a
    # building's staff or a stand-in shows faces too (audit 2026-12-02: the kicker ran across a chin at y=723)
    texts = [t for t in m["text"] if t.get("fs", 0) >= 24 and t["y1"] < ph]
    if texts:
        face = face_box(a["photo"], 1080, ph, 0, about, pos)
        for t in texts:
            if face and _hit((t["x1"], t["y1"], t["x2"], t["y2"]), face):
                out.append(f"text over the face: {t['t']!r}")
                break
        big = [t for t in texts if t.get("fs", 0) >= 60]
        if big and a.get("kind") == "person":
            box = (min(t["x1"] for t in big), min(t["y1"] for t in big), max(t["x2"] for t in big), max(t["y2"] for t in big))
            share = skin_under(a["photo"], box, 1080, ph, 0, about, pos)
            if share > SKIN_UNDER_TEXT:
                out.append(f"text over the face: {share:.0%} of the photo under the headline is skin")
        if LETTERING.search(a.get("file", "") or "") and big:
            out.append(f"text over lettering: the photo is a sign ({a.get('file')!r})")
    # only where a face is the subject: the detector is a skin mask, so a beige hall or a textile reads as a head
    # filling the frame (2026-11-26-1446-10 airport gates 1.13, 1830-3 textile 1.16)
    if (a.get("kind") == "person" or story.get("_leader")) and face_share(a["photo"], 1080, ph, about, pos) > FACE_FILLS:
        out.append("the face fills the frame: a crop of eyes and nose is not a photo of the person")
    return out


# bumped when the visual gate learns a new rule; a card drawn under an older gate is not offered again on its own.
# A change to desk.audit() (the text and photo checks) bumps desk.AUDIT_VERSION instead: 2 Dec, bumping this for an audit
# fix shut every card already on the site out of fill_feed_slot
GATE_VERSION = 3


def check(html, fmt="feed", png=None, story=None, layout="", prev="", face=None):
    """Every problem with one rendered asset. png: its screenshot (for dead space); story: the story it shows (photo
    and logo rules); face: the face box on the canvas, when a photo of a person is drawn under text."""
    m = measure(html, fmt)
    problems = layout_problems(m, fmt)
    if png is not None:
        problems += edge_ink(png, fmt, m.get("bleed") or [])
        d = dead_space(png, fmt)
        if d > DEAD:
            problems.append(f"empty band {d:.0%} of the canvas deep")
        for _ in blank_chips(png, m["chips"]):
            problems.append("a logo chip shows no logo: a light logo on its white chip")
    if layout and prev and layout == prev:
        problems.append(f"same layout as the previous post ({layout})")
    if story is not None:
        from . import feedlayouts as FL
        a = story.get("_assets") or {}
        if a.get("photo") and layout in ("photo", "split", "place") and FL.photo_fit(story) != "high":
            problems.append("photo shown that is not of the story")
        pair = (story.get("_extras") or {}).get("pair") or []
        if layout == "split" and (len(pair) != 2 or any(s.get("logo") or not s.get("file") for _, s in pair)):
            problems.append("split cover without a real photo on each side")
        head_ = (story.get("headline") or story.get("title") or "").lower()
        for n in a.get("logo_names") or []:
            if not T.in_headline(n, head_):
                problems.append(f"logo of {n}, whom the headline does not name")
    if story is not None:
        problems += photo_text_problems(m, story, layout)
    if face:
        for t in m["text"]:
            if t.get("fs", 0) >= 40 and _hit((t["x1"], t["y1"], t["x2"], t["y2"]), face):
                problems.append(f"text over the face: {t['t']!r}")
                break
    return problems
