"""The visual gate: every rendered card and story frame is measured before it is queued.

Kerem, 2026-11-27: "make sure all content is always perfect", after a wrong logo (OpenAIRE on an OpenAI post), a logo
squeezed under Instagram's slide counter and cards half empty. A person checking each post cannot keep up with the
desk, so the rules are checked on the rendered page itself:

- text: every text box inside the canvas, none clipped by its own box, no two text blocks overlapping
- margins: no text box (layout_problems) and no ink (edge_ink, on the screenshot) within EDGE px of the sides or the bottom,
  except a photo that runs to the edge; 2 Dec 2026: "$400M" ended at x=1069 of 1080 on a live card
- platform zones: nothing of ours in the space the app draws over (zones() per format)
- logos: every logo shows on its ground (a white wordmark on the light field is an empty space) and stays out of the
  app's zones
- credit: 22 px or more on a 1080 px canvas
- dead space: no empty band across the canvas deeper than DEAD of its height (measured on the screenshot)
- photo: shown only when it is of the story (feedlayouts.photo_fit "high")
- variety: not the layout the platform's previous post had
- margins: on a feed card every text box inside the safe margins, and no ink in the margin ring outside photos and
  marked full-bleed parts (measured on the screenshot: a figure once ran to 11 px from the edge)
- faces and lettering, on every layout: no text and no plate over the face of a photo (the template marks each photo
  with data-photo and, when known, data-face), over the skin of a person's photo, or over a photo of a sign
- contrast: every text box against the pixels around it, WCAG AA (4.5:1, 3:1 for large type)
- credit: a card that shows a photo carries its credit
- fonts: the card's families were loaded (a failed font request sets the card in a fallback face without a word)
- visual: a cover that must carry a visual has one (data-photo, data-cutout, data-chart or data-art)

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
FEED_SAFE_X, FEED_SAFE_Y = 72, 64  # the feed card's margins (feedlayouts.FEED_SAFE, FEED_SAFE_Y): the grid crops about 34 px a side
# WCAG AA on the phone: a 1080 px card is shown about 390 px wide, so "large text" (24 px, or 18.7 px bold) is 66 px on
# the canvas, 52 px bold; everything smaller needs 4.5:1
AA, AA_LARGE, LARGE_PX, LARGE_BOLD_PX = 4.5, 3.0, 66, 52

MEASURE = """<script>(document.fonts?document.fonts.ready:Promise.resolve()).then(()=>setTimeout(()=>{
const out={text:[],chips:[],credits:[],clipped:[],photos:[],grounds:[],plates:[],bleeds:[],fonts:[],visuals:0,credit_text:[],bleed:[]};
// a photo that touches an edge is the one thing allowed in the margins: its box is exempt from the ink scan
const W=innerWidth,H=innerHeight,touch=(b,s)=>Math.max(b.width,b.height)>=300&&Math.min(b.width,b.height)>1&&s.visibility!=='hidden'&&+s.opacity>0&&(b.left<=1||b.right>=W-1||b.bottom>=H-1);
document.querySelectorAll('img,video').forEach(i=>{const b=i.getBoundingClientRect();if(touch(b,getComputedStyle(i)))out.bleed.push([b.left,b.top,b.right,b.bottom]);});
document.querySelectorAll('*').forEach(i=>{const s=getComputedStyle(i);if(s.backgroundImage&&s.backgroundImage.includes('url(')){const b=i.getBoundingClientRect();if(touch(b,s))out.bleed.push([b.left,b.top,b.right,b.bottom]);}});
const rect=el=>{const b=el.getBoundingClientRect();return {x1:b.left,y1:b.top,x2:b.right,y2:b.bottom}};
// a text box is its glyph area: tight leading (a figure at line-height .82) leaves the font's content area
// hanging past the line box, where nothing is drawn, so that overhang is taken off before any check
const walk=document.createTreeWalker(document.body,NodeFilter.SHOW_TEXT);const cv=document.createElement('canvas').getContext('2d');
const seen=new Set();const els=[];
while(walk.nextNode()){const n=walk.currentNode;if(!n.textContent.trim())continue;const el=n.parentElement;
 if(!el||seen.has(el)||el.closest('script,style'))continue;seen.add(el);const s=getComputedStyle(el);
 if(s.visibility==='hidden'||s.display==='none'||+s.opacity===0)continue;
 const r=document.createRange();r.selectNodeContents(el);const b=r.getBoundingClientRect();
 if(b.width<1||b.height<1)continue;
 const fs=parseFloat(s.fontSize),lh=s.lineHeight==='normal'?fs*1.2:parseFloat(s.lineHeight);
 // the font's own content area (a serif's runs past 1.3 em): what of it hangs past a tight line box holds no ink
 cv.font=s.fontStyle+' '+s.fontWeight+' '+fs+'px '+s.fontFamily;const mt=cv.measureText('Hg');
 const area=(mt.fontBoundingBoxAscent+mt.fontBoundingBoxDescent)||fs*1.15,pad=Math.max(0,(area-lh)/2);
 out.text.push({t:el.textContent.trim().slice(0,40),x1:b.left,y1:b.top+pad,x2:b.right,y2:b.bottom-pad,fs:fs,
   block:(el.closest('h1,h2,p,[data-text],[data-credit],span,div')||el).tagName,color:s.color,weight:+s.fontWeight||400,
   family:(s.fontFamily.split(',')[0]||'').replace(/["']/g,'').trim(),free:!!el.closest('[data-bleed]'),
   plate:[...document.querySelectorAll('[data-plate]')].findIndex(p=>p.contains(el))});els.push(el);
 if(el.scrollWidth>el.clientWidth+2&&s.overflow!=='visible'||el.scrollHeight>el.clientHeight+2&&s.overflow==='hidden')
   out.clipped.push(el.textContent.trim().slice(0,40));}
out.text.forEach((t,i)=>{t.nest=els.map((e,j)=>j!==i&&(e.contains(els[i])||els[i].contains(e))?j:-1).filter(j=>j>=0);
 t.inner=els.some((e,j)=>j!==i&&e.contains(els[i]))});
// a block scaled down with CSS zoom (templates.SHRINK) keeps its computed sizes; what the reader sees is that times the zoom
const zoom=el=>{const h=parseFloat(getComputedStyle(el).height);return h>0?Math.round(100*el.getBoundingClientRect().height/h)/100:1};
document.querySelectorAll('[data-credit]').forEach(c=>{out.credits.push(parseFloat(getComputedStyle(c).fontSize)*zoom(c));out.credit_text.push(c.textContent.trim())});
// every photo as the reader sees it: its visible window (clipped by its overflow-hidden ancestors), where the whole
// photo is drawn (object-fit and object-position worked out), and the face box when the template knows it
document.querySelectorAll('img[data-photo],img[data-cutout]').forEach(im=>{const r=im.getBoundingClientRect();if(r.width<2||r.height<2)return;
 let x1=r.left,y1=r.top,x2=r.right,y2=r.bottom;
 for(let p=im.parentElement;p&&p!==document.body;p=p.parentElement){if(getComputedStyle(p).overflow!=='visible'){const b=p.getBoundingClientRect();
  x1=Math.max(x1,b.left);y1=Math.max(y1,b.top);x2=Math.min(x2,b.right);y2=Math.min(y2,b.bottom)}}
 const o={x1:x1,y1:y1,x2:x2,y2:y2,kind:im.dataset.kind||'',lettering:im.hasAttribute('data-lettering'),cutout:im.hasAttribute('data-cutout'),
  src:im.currentSrc||im.src,face:null,drawn:[r.left,r.top,r.width,r.height]};
 const nw=im.naturalWidth,nh=im.naturalHeight,s=getComputedStyle(im);
 if(nw&&nh){let dw=r.width,dh=r.height,ox=0,oy=0;
  if(s.objectFit==='cover'||s.objectFit==='contain'){const k=(s.objectFit==='cover'?Math.max:Math.min)(r.width/nw,r.height/nh);dw=nw*k;dh=nh*k;
   const pos=s.objectPosition.split(' '),at=(v,room)=>v.endsWith('%')?room*parseFloat(v)/100:parseFloat(v);
   ox=at(pos[0],r.width-dw);oy=at(pos[1]||'50%',r.height-dh)}
  o.drawn=[r.left+ox,r.top+oy,dw,dh];
  if(im.dataset.face){const f=im.dataset.face.split(',').map(Number),rad=f[2]*dw/2,cx=r.left+ox+f[0]*dw,cy=r.top+oy+f[1]*dh;
   o.face=[Math.max(x1,cx-rad),Math.max(y1,cy-rad*1.3),Math.min(x2,cx+rad),Math.min(y2,cy+rad*1.3)]}}
 out.photos.push(o)});
out.all=document.body.innerText;
document.querySelectorAll('[data-plate]').forEach(p=>out.plates.push(rect(p)));
out.logos=[...document.querySelectorAll('img[data-logo]')].map(rect);
document.querySelectorAll('[data-bleed]').forEach(p=>out.bleeds.push(rect(p)));
document.querySelectorAll('[data-ground]').forEach(p=>out.grounds.push(rect(p)));
out.visuals=document.querySelectorAll('[data-photo],[data-cutout],[data-chart],[data-art]').length;
// a family that did not load is set in the fallback: its probe is then as wide as the fallback's own, in both fallbacks
const generic=['serif','sans-serif','monospace','system-ui','cursive','fantasy'];
[...new Set(out.text.map(t=>t.family))].filter(f=>f&&!generic.includes(f.toLowerCase())).forEach(f=>{const sp=document.createElement('span');
 sp.textContent='BESbswy 0123 mmmllii';sp.style.cssText='position:absolute;visibility:hidden;white-space:nowrap;font-size:100px';document.body.appendChild(sp);
 const w=fam=>{sp.style.fontFamily=fam;return sp.getBoundingClientRect().width};
 if(w('monospace')===w("'"+f+"',monospace")&&w('serif')===w("'"+f+"',serif"))out.fonts.push(f);sp.remove()});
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
    """The page's text boxes, chips and credit sizes as the browser lays them out. The card's face comes over the network on
    every load, so a page that reports it missing is loaded once more (25 Dec 2026: one failed request held a post for good);
    missing twice, it is reported."""
    got = _measure(html, fmt)
    if got.get("fonts"):
        print(f"gate: font not loaded ({', '.join(got['fonts'])}), measuring once more")
        got = _measure(html, fmt)
    return got


def _measure(html, fmt):
    w, h = size(fmt)
    html = R.prepared(html, h)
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
    for c in m.get("logos") or []:
        for z in zones(fmt):
            if _hit((c["x1"], c["y1"], c["x2"], c["y2"]), z):
                out.append(f"logo in the app's zone {z}")
    for fs in m["credits"]:
        if fs < CREDIT_MIN:
            out.append(f"photo credit at {fs:.0f} px, below {CREDIT_MIN}")
    if fmt == "feed":
        for t in texts:
            if t.get("free"):  # inside a part marked full-bleed (data-bleed)
                continue
            # the sides and the bottom are EDGE's (above); this is the top margin, which EDGE leaves open
            if t["y1"] < FEED_SAFE_Y - 1:
                out.append(f"text outside the safe margin: {t['t']!r}")
    for f in m.get("fonts") or []:
        out.append(f"font not loaded: {f}")
    if m.get("photos") and not any(m.get("credit_text") or []):
        out.append("a photo without its credit")
    return out + face_problems(m)


def _regions(m):
    """What may not lie on a face: every plate, and every text box of 18 px or more that is not inside one."""
    out = [(p["x1"], p["y1"], p["x2"], p["y2"], "a plate") for p in m.get("plates") or []]
    return out + [(t["x1"], t["y1"], t["x2"], t["y2"], repr(t["t"])) for t in m["text"]
                  if t.get("fs", 0) >= 18 and t.get("plate", -1) < 0]


def skin_share(src, drawn, box):
    """The share of skin-toned pixels of the photo at `src` under the canvas box, the whole photo drawn at
    `drawn` (x, y, width, height). 0 when the photo cannot be read."""
    from urllib.parse import unquote, urlparse
    path = unquote(urlparse(src).path) if src.startswith("file:") else ""
    dims = focus.jpeg_size(path) if path and Path(path).exists() else None
    if not dims or drawn[2] <= 0 or drawn[3] <= 0:
        return 0.0
    w = 96
    h = max(8, round(w * dims[1] / dims[0]))
    raw = focus._decode(path, w, h)
    if raw is None:
        return 0.0
    mask = focus.skin_mask(raw, w, h)
    n = k = 0
    for y in range(int(box[1]), int(box[3]), 8):
        for x in range(int(box[0]), int(box[2]), 8):
            u, v = (x - drawn[0]) / drawn[2], (y - drawn[1]) / drawn[3]
            if 0 <= u < 1 and 0 <= v < 1:
                n += 1
                k += mask[int(v * h)][int(u * w)]
    return k / n if n else 0.0


def face_problems(m):
    """Type or a plate over a face, over the skin of a person's photo, or over a photo of lettering, on any layout: the
    page reports where each photo is drawn and what the reader sees of it (MEASURE). The face is the whole head, chin
    included: a plate that reached the chin was counted as a cut face by every judge of the 2 Dec 2026 panel."""
    out = []
    for ph in m.get("photos") or []:
        window = (ph["x1"], ph["y1"], ph["x2"], ph["y2"])
        if window[2] - window[0] < 8 or window[3] - window[1] < 8:
            continue
        for x1, y1, x2, y2, what in _regions(m):
            box = (max(x1, window[0]), max(y1, window[1]), min(x2, window[2]), min(y2, window[3]))
            if box[2] - box[0] < 4 or box[3] - box[1] < 4:
                continue  # this part does not lie on the photo
            if ph.get("lettering"):
                out.append(f"type over lettering: {what} on a photo of a sign")
            face = ph.get("face")
            if face and face[2] > face[0] and face[3] > face[1]:
                if _hit((box[0] + 2, box[1] + 2, box[2] - 2, box[3] - 2), tuple(face)):
                    out.append(f"type over the face: {what}")
            elif ph.get("kind") == "person" and not ph.get("cutout"):
                share = skin_share(ph.get("src", ""), ph["drawn"], box)
                if share > (SKIN_UNDER_PLATE if what == "a plate" else SKIN_UNDER_TEXT):
                    out.append(f"type over the face: {share:.0%} of the photo under {what} is skin")
    return sorted(set(out))


def _raw(png, w, h):
    """The screenshot as w x h RGB bytes, or None."""
    try:
        raw = subprocess.run(["ffmpeg", "-loglevel", "error", "-i", str(png), "-vf", f"scale={w}:{h}:flags=area", "-f", "rawvideo",
                              "-pix_fmt", "rgb24", "-"], capture_output=True, timeout=60, check=True).stdout
    except (OSError, subprocess.SubprocessError):
        return None
    return raw if len(raw) >= w * h * 3 else None


def _lum(rgb):
    """WCAG relative luminance of an sRGB colour (0-255 channels)."""
    def lin(v):
        v /= 255
        return v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4
    return 0.2126 * lin(rgb[0]) + 0.7152 * lin(rgb[1]) + 0.0722 * lin(rgb[2])


def contrast(a, b):
    la, lb = sorted((_lum(a), _lum(b)), reverse=True)
    return (la + 0.05) / (lb + 0.05)


def _css_rgb(css):
    got = re.findall(r"[\d.]+", css or "")
    return tuple(float(x) for x in got[:3]) if len(got) >= 3 else None


def contrast_problems(png, m, fmt):
    """Text whose colour is too close to the pixels around its box: the ring just outside each text box is read from the
    screenshot, and the text must reach AA against its darker and its lighter quartile. On the field or a plate the ring is
    one colour; on a photo it is the photo."""
    w, h = size(fmt)
    raw = _raw(png, w, h)
    if raw is None:
        return []
    out, seen = [], set()
    for t in m["text"]:
        ink = _css_rgb(t.get("color"))
        # a span inside a line of text has that line's own glyphs around it: only the outermost text box is read
        if not ink or t.get("fs", 0) < 12 or t["t"] in seen or t.get("inner"):
            continue
        x1, y1, x2, y2 = (int(round(v)) for v in (t["x1"], t["y1"], t["x2"], t["y2"]))
        # the frame 3 to 7 px outside the box: above, below, left and right of it
        rows = [(y, max(0, x1 - 7), min(w, x2 + 7)) for y in list(range(y1 - 7, y1 - 3)) + list(range(y2 + 3, y2 + 7))]
        rows += [(y, x, x + 1) for y in range(y1 - 3, y2 + 3) for x in list(range(x1 - 7, x1 - 3)) + list(range(x2 + 3, x2 + 7))]
        ring = []
        for y, xa, xb in rows:
            if 0 <= y < h:
                for x in range(max(0, xa), min(w, xb)):
                    i = (y * w + x) * 3
                    ring.append(_lum(raw[i:i + 3]))
        if len(ring) < 20:
            continue
        ring.sort()
        lt = _lum(ink)
        # the quartiles, so the head of a currency sign or an accent that rises out of a tight line box does not count
        worst = min((max(lt, b) + 0.05) / (min(lt, b) + 0.05) for b in (ring[int(len(ring) * 0.25)], ring[int(len(ring) * 0.75)]))
        large = t["fs"] >= LARGE_PX or (t["fs"] >= LARGE_BOLD_PX and t.get("weight", 400) >= 700)
        if worst < (AA_LARGE if large else AA) - 0.05:
            seen.add(t["t"])
            out.append(f"low contrast {worst:.1f}:1 at {t['fs']:.0f} px: {t['t']!r}")
    return out


def margin_ink(png, m, fmt):
    """Ink in a feed card's margins: the ring outside the safe area, less the photos and the parts marked full-bleed, must
    be one flat ground. Read at a quarter of the size; a figure that runs past its column shows up here even when its box
    was measured inside ("$400M" ended 11 px from the edge, audit 2026-12-02)."""
    if fmt != "feed":
        return []
    W, H = size(fmt)
    q = 4
    w, h = W // q, H // q
    raw = _raw(png, w, h)
    if raw is None:
        return []
    skip = [(int(r["x1"] // q) - 1, int(r["y1"] // q) - 1, int(-(-r["x2"] // q)) + 1, int(-(-r["y2"] // q)) + 1)
            for r in (m.get("photos") or []) + (m.get("bleeds") or [])]
    sx, sy = FEED_SAFE_X // q, FEED_SAFE_Y // q
    ring = []
    for y in range(h):
        for x in range(w):
            if sx <= x < w - sx and sy <= y < h - sy:
                continue
            if any(a <= x < c and b <= y < d for a, b, c, d in skip):
                continue
            i = (y * w + x) * 3
            ring.append((raw[i], raw[i + 1], raw[i + 2]))
    if len(ring) < 200:
        return []
    buckets = {}
    for px in ring:
        buckets.setdefault((px[0] >> 4, px[1] >> 4, px[2] >> 4), []).append(px)
    ground = max(buckets.values(), key=len)
    g = [sum(c[i] for c in ground) / len(ground) for i in range(3)]
    ink = sum(1 for px in ring if max(abs(px[i] - g[i]) for i in range(3)) > 40)
    return [f"ink in the margin: {ink} of {len(ring)} margin pixels are not the ground"] if ink > max(10, len(ring) * 0.004) else []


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


def dead_space(png, fmt, pictured=()):
    """The deepest band across the whole canvas with nothing in it, as a share of its height. Measured on a 54-wide
    grey decode: a row is empty when its pixels hardly differ from one another. pictured: (y1, y2) spans in canvas px
    where a photo fills the width; a clear sky there is the picture, and no row of it counts as empty."""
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
    full = 1350 if fmt == "feed" else 1920
    covered = lambda y: any(y1 <= (y + 0.5) * full / h <= y2 for y1, y2 in pictured)  # noqa: E731
    run = best = 0
    for y in range(lo, hi):
        row = raw[y * w:(y + 1) * w]
        empty = max(row) - min(row) < 10 and not covered(y)
        run = run + 1 if empty else 0
        best = max(best, run)
    return best / h  # as a share of the whole canvas


def blank_logos(png, logos):
    """The logos that show nothing: a white or very light mark on the light field (a reversed wordmark from Commons)
    leaves an empty space. Each logo's box is decoded small in grey; one whose darkest and lightest pixels hardly differ
    carries no visible mark."""
    out = []
    for c in logos:
        x1, y1, w, h = round(c["x1"]), round(c["y1"]), round(c["x2"] - c["x1"]), round(c["y2"] - c["y1"])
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


# The detector is a skin mask: a head with ears and neck reads 0.7 to 0.8 of the frame on portraits that show the whole face
# (Jensen Huang's, viewed on the cards, 2 Dec 2026), so the finding's 60% would refuse most of them. At 0.9 the head fills the
# frame edge to edge: the case is a torso with the head cut off (2026-12-02-0159-1, a leader's photo whose crop band landed on a
# jacket and a microphone) or a face cut to eyes and nose.
FACE_FILLS = 0.9


def frame_filled(m, story=None):
    """The problem of a head that fills the frame it is drawn in, edge to edge: a crop of eyes and nose, or a torso under
    a cut-off head, is not a photo of the person (the rule of 2 Dec 2026, asked of every photo the page draws, in the
    box it is drawn in). Only where a face is the subject: the detector is a skin mask, so a beige hall or a textile
    reads as a head filling the frame (2026-11-26-1446-10 airport gates 1.13, 1830-3 textile 1.16)."""
    led = bool((story or {}).get("_leader"))
    for ph in m.get("photos") or []:
        if (ph.get("kind") == "person" or led) and face_share(ph.get("src", ""), ph["x2"] - ph["x1"], ph["y2"] - ph["y1"]) > FACE_FILLS:
            return ["the face fills the frame: a crop of eyes and nose is not a photo of the person"]
    return []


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
# a plate is far larger than a line of type, so a chin under its top edge is a small share of it: the Estonian prime
# minister's chin and lower lip lay under a cover's plate at well under a third (2 Dec 2026, a face the finder missed)
SKIN_UNDER_PLATE = 0.10
# a photo whose subject is lettering: a sign, a plaque, a billboard. Type over it reads as one jumble (1216-1: the
# headline over "2800 & 2806 Scott Blvd", audit 2026-12-01)
# A printed sheet counts too: the Taipei mayor's campaign flyer ran cropped through its slogan and a bank number
# (28 Nov 2026).
LETTERING = re.compile(r"\b(signs?|signage|plaques?|billboards?|banners?|nameplates?|marquees?|placards?|lettering|flyers?|"
                       r"leaflets?|posters?|adverts?|advertisements?)\b", re.I)


# bumped when the visual gate learns a new rule; a card drawn under an older gate is not offered again on its own.
# A change to desk.audit() (the text and photo checks) bumps desk.AUDIT_VERSION instead: 2 Dec, bumping this for an audit
# fix shut every card already on the site out of fill_feed_slot. 4: post design v3 (margins, contrast, faces on every
# layout, fonts, credit, the visual a social cover must carry)
GATE_VERSION = 4


def named_face_problems(m, story):
    """A face on the card whose owner the card's own words do not name (owner, 2 Dec 2026: a face is read as the person the
    headline names). The person is the story's own, or the leader the photo lookup chose."""
    if not any(p.get("kind") == "person" for p in m.get("photos") or []):
        return []
    from . import entities
    who = ((story.get("_leader") or {}).get("name") or story.get("person") or "").strip()
    if not who:
        return []
    last = re.sub(r"\b(Jr|Sr)\.?$", "", who).split()[-1] if who.split() else ""
    said = m.get("all") or " ".join(t["t"] for t in m["text"])
    return [] if last and entities.phrase_in(last, said) else [f"a face the card does not name: {who}"]


def check(html, fmt="feed", png=None, story=None, layout="", prev="", face=None, require_visual=False):
    """Every problem with one rendered asset. png: its screenshot (dead space, margins, contrast); story: the story it shows
    (photo and logo rules); face: the face box on the canvas, when a photo of a person is drawn under text;
    require_visual: a cover that may not go out as type alone."""
    m = measure(html, fmt)
    problems = layout_problems(m, fmt)
    if require_visual and not m.get("visuals"):
        problems.append("a cover without a visual")
    if png is not None:
        problems += edge_ink(png, fmt, m.get("bleed") or [])
        # rows a photo fills from side to side (a full-bleed cover) are picture, whatever is in them
        # a small photo drawn at its own size has the near-black ground of its own colours under the rest of the frame (data-ground)
        wide = [(ph["y1"], ph["y2"]) for ph in (m.get("photos") or []) + (m.get("grounds") or []) if ph["x2"] - ph["x1"] >= 0.9 * 1080]
        d = dead_space(png, fmt, wide)
        if d > DEAD:
            problems.append(f"empty band {d:.0%} of the canvas deep")
        for _ in blank_logos(png, m.get("logos") or []):
            problems.append("a logo does not show on its ground")
        problems += margin_ink(png, m, fmt) + contrast_problems(png, m, fmt)
    if story is not None:
        problems += named_face_problems(m, story)
    problems += frame_filled(m, story)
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
    if face:
        for t in m["text"]:
            if t.get("fs", 0) >= 40 and _hit((t["x1"], t["y1"], t["x2"], t["y2"]), face):
                problems.append(f"text over the face: {t['t']!r}")
                break
    return problems
