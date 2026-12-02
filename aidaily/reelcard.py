"""The 9:16 video card (a feed post sent as a Reel, and the Short's beats): the overlay of post design v3
(templates.py, cards.py), a short sequence instead of one static block.

Over a picture that fills the frame the words sit on a white plate with the black wordmark tab on its top-left corner,
in one of three places:

  top      the tab at the top of the safe area, the plate under it (sky, ceiling, wall behind)
  middle   the plate across the middle
  lower    the plate in the lower third

When none of the three is free of a face and quiet, the picture goes into the window of the Reel's cover and the words
hang from the line under it on the grey field (photo-top; photo-bottom is the same frame under its old name, so a queued
Reel still renders). The band Reel therefore opens exactly on its cover. No picture at all (plain): type on the field.

Where: each of the three places is measured on the frame. A place is out when a face is in it (focus.py's point, with
room for the measured head); of the rest, the quietest wins (the least detail under the plate), together with any
within QUIET_RATIO of it. When every free place is busy (BUSY_MAX) or a face fills the frame, the band layout takes
over. Among the places that qualify the post id picks one, and the last Reel's layout goes to the back.

Safe area, measured on the Instagram player of a 19.5:9 phone (2026-11-27): the 9:16 video fills the screen's
height, so about 54 px of each side of a 1080 px frame is cut off, and the like/comment/share column covers the right
of the lower half. Text runs from x=120 to x=880 (about 6% of the screen on the left after the crop, clear of the
right 15%), from y=250 down to y=1500 (clear of the username and caption over the bottom fifth).

The sequence: the headline, then one fact from the published dek set large on its own (a figure when the dek has
one the headline lacks), then who reported it, then the end frame. Each beat is its own plate; the credit keeps one
place through the whole video. Ink on paper, the field and nothing else: no gradient, no colour, no added imagery.

(reel.py is the daily recap Reel, a different thing.)
"""
import re
import subprocess
import zlib

from . import templates as T

W, H = 1080, 1920
LEFT, RIGHT = 120, 880
SAFE_TOP, SAFE_BOTTOM = 250, H - T.REEL_SAFE_BOTTOM  # 250 .. 1500
LAYOUTS = ("top", "middle", "lower", "photo-top", "photo-bottom")
PLACES = ("top", "middle", "lower")

TAB_H, TAB_Y, LINE_Y = 64, 318, 960      # the tab's height; covers.TOP and covers.LINE_Y, so a band Reel opens on its cover
WIN = (LEFT, 396, W - 72, LINE_Y)        # the photo window of the band layout (covers.cover): x0, y0, x1, y1
PAD = (28, 36, 34)                       # the plate's padding: top, sides, bottom
CREDIT_Y = 1383                          # the credit's one place on every layout: its top; three lines end at the safe bottom
PLAIN_LINE = 1408                        # the line above the closing row of a frame with no picture

# per layout: the band the picture fills (y0, y1); the box the words take (top, bottom, anchor); over a full picture the
# span the tab and plate may cover, which must be free of faces
GEO = {
    "top": {"band": (0, H), "box": (SAFE_TOP, 900, "start"), "span": (SAFE_TOP, 900)},
    "middle": {"band": (0, H), "box": (560, 1240, "center"), "span": (560, 1240)},
    "lower": {"band": (0, H), "box": (753, 1371, "end"), "span": (753, SAFE_BOTTOM)},
    "photo-top": {"band": (WIN[1], LINE_Y), "box": (LINE_Y + 30, 1371, "start")},
    "photo-bottom": {"band": (WIN[1], LINE_Y), "box": (LINE_Y + 30, 1371, "start")},
    # the cross-check replay (replay.py): a shallow window, the checklist and the source card under its line
    "check": {"band": (WIN[1], 640), "box": (664, 1424, "start"), "credit": 1434},
    # no picture: type on the field (the Short's data and brief structures); never picked for a photo
    "plain": {"band": (0, 0), "box": (350, 1370, "center")},
}
CREDIT_PX = 26  # the video session's jury (2 Dec 2026) could not read 24 px on a phone-sized crop, and the credit carries the licence
# room kept around the subject's point: half a measured head plus a gap, or, when the head was not measured, a margin
# that clears a close-up of a head and shoulders
FACE_GAP, FACE_MARGIN = 60, 380
# places within this ratio of the quietest count as alike; above BUSY_MAX no place is quiet enough to set text on
QUIET_RATIO, BUSY_MAX = 1.2, 30

HEAD_SECONDS, HEAD_ALONE, SOURCE_SECONDS, END_SECONDS = 4.2, 5.4, 2.0, 1.6
FADE_IN, FADE_OUT, RISE = 0.4, 0.3, 26
FACT_MAX_CHARS = 170
# a number worth setting large: money, a share, or a count in the thousands or with a unit word
NUMBER = re.compile(r"(?:[A-Z]{1,2})?[$€£¥₩]\s?\d[\d,.]*\s?(?:[BMKT]\b|bn\b|billion|million|trillion)?"
                    r"|\b\d[\d,.]*\s?(?:%|percent\b)"
                    r"|\b\d[\d.]*\s(?:billion|million|trillion)(?:\s(?:won|yen|euros?|dollars?|pounds?|yuan))?"
                    r"|\b\d{1,3}(?:,\d{3})+\b", re.I)


# where the text may go

def subject_y(src_w, src_h, fx, fy, band_h=H):
    """Where the focal point lands, in px from the top of a band of `band_h` filled from the photo and cropped around
    the point as cardvideo.camera crops it (the camera push moves it a little toward the centre, never out)."""
    aw = min(src_w, src_h * W / band_h)
    ah = aw * band_h / W
    ay = min(max(fy * src_h - ah / 2, 0), src_h - ah)
    return (fy * src_h - ay) * band_h / ah


def busyness(path, src_size, fxy, spans):
    """How much detail the full-bleed 9:16 crop has in each (y0, y1) span: the mean luminance step between
    neighbouring pixels of a 54x96 decode. Sky, wall and shadow score low; text over them reads."""
    from . import focus as F
    sw, sh = src_size
    fx, fy = fxy
    aw = min(sw, sh * W / H)
    ah = aw * H / W
    ax = min(max(fx * sw - aw / 2, 0), sw - aw)
    ay = min(max(fy * sh - ah / 2, 0), sh - ah)
    w, h = 54, 96
    try:
        r = subprocess.run(["ffmpeg", "-loglevel", "error", "-i", str(path), "-vf",
                            f"crop={int(aw)}:{int(ah)}:{int(ax)}:{int(ay)},scale={w}:{h}:flags=area,format=gray",
                            "-f", "rawvideo", "-"], capture_output=True, timeout=60, check=True)
    except (OSError, subprocess.SubprocessError):
        return None
    g = r.stdout
    if len(g) != w * h:
        return None
    out = []
    for y0, y1 in spans:
        a, b = int(y0 * h / H), max(int(y1 * h / H), int(y0 * h / H) + 2)
        steps = [abs(g[y * w + x] - g[y * w + x + 1]) + abs(g[y * w + x] - g[(y + 1) * w + x])
                 for y in range(a, min(b, h - 1)) for x in range(w - 1)]
        out.append(sum(steps) / max(len(steps), 1))
    return out


def face_margin(src_size, head):
    """Px above and below the focal point that the text keeps clear of: half the measured head (`head`, a share of the
    photo's height) on the 9:16 frame plus FACE_GAP, else FACE_MARGIN."""
    if not head:
        return FACE_MARGIN
    sw, sh = src_size
    ah = min(sw, sh * W / H) * H / W  # the crop's height in photo px
    return head * sh * H / ah / 2 + FACE_GAP


def allowed(src_size, fxy, face, path=None, head=None):
    """The layouts the text may take: the places free of a face and quiet enough (the quietest and any close to it),
    else the band layout. Footage (src_size None) has no face to protect, the library holds no clips of people
    (broll), and moves, so every place is open."""
    if not src_size:
        return list(PLACES)
    free = list(PLACES)
    if face:
        y, m = subject_y(*src_size, *fxy), face_margin(src_size, head)
        free = [n for n in PLACES if GEO[n]["span"][1] < y - m or GEO[n]["span"][0] > y + m]
    if free and path:
        b = busyness(path, src_size, fxy, [GEO[n]["span"] for n in free])
        if b:
            low = min(b)
            free = [n for n, v in zip(free, b) if v <= low * QUIET_RATIO and v <= BUSY_MAX]
    # a face is cropped into the window and the words hang from the line under it, so the band layout is always safe
    return free + ["photo-top"] if face else free or ["photo-top"]


def pick(seed, options, avoid=None):
    """One of `options` by the post id; `avoid` (the last Reel's layout) only when nothing else is allowed."""
    usable = [n for n in LAYOUTS if n in options and n != avoid] or [n for n in LAYOUTS if n in options]
    return usable[zlib.crc32(str(seed).encode()) % len(usable)]


# what the Reel says

def _sentences(text):
    return [s.strip() for s in re.split(r"(?<=[.!?])\s+(?=[A-Z“\"'])", text or "") if s.strip()]


def _words(s):
    return set(re.findall(r"[a-z0-9]+", s.lower()))


def fact(story):
    """(big, line): one sentence of the published dek that the headline does not already say, and a figure from that
    sentence, as written there, when it has one the headline lacks (else ""). A sentence with such a figure goes
    first. Both empty when the dek adds nothing."""
    head = story.get("headline") or story.get("title") or ""
    hw = _words(head)
    found = []
    for s in _sentences(story.get("dek", "")):
        if not 30 <= len(s) <= FACT_MAX_CHARS:
            continue
        sw = _words(s)
        if sw and len(sw & hw) / len(sw) > 0.6:  # the dek restating the headline is no second beat
            continue
        m = next((m for m in NUMBER.finditer(s) if m.group(0).strip() not in head), None)
        found.append((T.short_figure(m.group(0).strip().rstrip(".,")) if m else "", s))
    return next((f for f in found if f[0]), found[0] if found else ("", ""))


def source_line(story):
    """Who reported it, by name ("Reported by Reuters, Bloomberg and Nikkei Asia"), when more than one newsroom did; who
    announced it, for a release. "" when the meta line already says it all."""
    if story.get("primary"):
        return f"Announced by {re.sub(r' [Bb]log$', '', story['primary'])}"
    names = [n for n in (story.get("outlets") or []) if n][:3]
    if len(names) < 2:  # one newsroom: the meta line already says "Source: <name>"
        return ""
    return "Reported by " + (names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1])


def plan(story):
    """([(part, t_in, t_out)], total seconds). t_out None stays to the end; the parts are the layers layer() draws."""
    big, line = fact(story)
    src = source_line(story)
    head = HEAD_SECONDS if line else HEAD_ALONE
    out, t = [("base", 0.0, None), ("meta", 0.0, head), ("head", 0.0, head)], head
    if line:
        d = round(min(max(len(line.split()) / 3.0 + (1.2 if big else 0.8), 3.0), 4.6), 2)
        out.append(("fact", t, t + d))
        t += d
    if src:
        out.append(("source", t, t + SOURCE_SECONDS))
        t += SOURCE_SECONDS
    out.append(("end", t, None))
    return out, round(t + END_SECONDS, 2)


# the layers

FIT = """<script>
// The text fills the box width: the largest size from data-max down at which it takes at most data-lines lines,
// fits data-room px of height and breaks no word. Run once the fonts are in, so every layer of a Reel measures alike.
function fit(){document.querySelectorAll('[data-fit]').forEach(function(el){
  var max=+el.dataset.max,min=+el.dataset.min,lines=+el.dataset.lines,room=+el.dataset.room,lh=parseFloat(el.dataset.lh);
  for(var s=max;s>=min;s-=2){el.style.fontSize=s+'px';
    var h=el.getBoundingClientRect().height;
    if(Math.round(h/(s*lh))<=lines&&h<=room&&el.scrollWidth<=el.clientWidth+1)break;}
});}
document.fonts.ready.then(fit);
</script>"""


def _fit(text, max_px, min_px, lines, room, lh, weight=800, track=T.HEAD_TRACK, extra="", wrap="balance"):
    """Words the browser sizes to their room, in the serif: a weight of 700 or more is the headline's 600, anything
    lighter the running text's 500 (the callers still name the weights of the old sans)."""
    w = 600 if weight >= 700 else 500
    return (f'<div class="serif" data-fit data-max="{max_px}" data-min="{min_px}" data-lines="{lines}" data-room="{room}" data-lh="{lh}" '
            f'style="font-size:{max_px}px;font-weight:{w};line-height:{lh};letter-spacing:{track};text-wrap:{wrap};'
            f'max-width:100%;overflow-wrap:normal;{extra}">{T.t(text)}</div>')  # max-width: in a flex column the box shrinks to its text, and the width test never fires


def _credit_text(story):
    """The photo or footage credit line exactly as every card sets it (archive label, "Edited" for CC BY)."""
    return T.e(T.credit_line(story)) if T.layout(story) == "photo" else ""


def _tabs(story=None, hidden=False):
    """The wordmark's tab (ink, on a plate and on paper alike), and "Breaking" on a paper tab beside it for a story at
    the desk's bar."""
    more = T._breaking(story).replace('class="tab"', 'class="tab tall"') if story else ""
    return (f'<div data-text style="display:flex;flex:none;gap:2px{";visibility:hidden" if hidden else ""}">'
            f'<span class="tab tall">{T.e(T.BRAND["name"])}</span>{more}</div>')


def _wordmark():
    """The wordmark as every 9:16 frame carries it: the tab."""
    return _tabs()


def framed(name):
    """True where the picture fills the frame, so the words need a plate under them."""
    return GEO[name]["band"] == (0, H)


def _column(name, body):
    top, bottom, anchor = GEO[name]["box"]
    just = "center" if anchor == "center" else "flex-" + anchor
    return (f'<div style="position:absolute;left:{LEFT}px;width:{RIGHT - LEFT}px;top:{top}px;height:{bottom - top}px;'
            f'display:flex;flex-direction:column;align-items:flex-start;justify-content:{just}">{body}</div>')


def _plate(inner, hidden=False, ink=False):
    """The plate a beat stands on over a full picture. ink: the Reel's own beats (headline, fact, source), on the ink
    plate of the feed covers, white type. The Short's structures bring their own ink type and rules and keep a paper
    plate (they are switched off and their replacement is built from the same tokens)."""
    look = f"background:{T.BLACK};color:{T.WHITE}" if ink else f"background:{T.WHITE}"
    return (f'<div data-plate style="width:100%;flex:none;{look};padding:{PAD[0]}px {PAD[1]}px {PAD[2]}px'
            f'{";visibility:hidden" if hidden else ""}">{inner}</div>')


def _ground(name, story=None, credit=""):
    """What stays on screen under every beat of layout `name`: over a full picture only the credit on its strip; for the
    band layouts the field around the window, the line the picture stands on, the tab and the credit; with no picture
    the field, the tab, the line and the way to the article."""
    y0, y1 = GEO[name]["band"]
    if framed(name):
        return (f'<div data-credit style="position:absolute;left:{LEFT}px;top:{CREDIT_Y}px;max-width:{RIGHT - LEFT}px;background:{T.BLACK};'
                f'padding:8px 14px;font-size:{CREDIT_PX}px;font-weight:500;line-height:1.3;color:{T.SOFT_ON_INK}">{credit}</div>' if credit else "")
    if name == "plain":
        return (f'<div style="position:absolute;inset:0;background:{T.FIELD}"></div>'
                f'<div style="position:absolute;left:{LEFT}px;top:{SAFE_TOP}px">{_tabs(story)}</div>'
                f'<div data-bleed style="position:absolute;left:{LEFT}px;right:72px;top:{PLAIN_LINE}px;height:3px;background:{T.BLACK}"></div>'
                f'<div style="position:absolute;left:{LEFT}px;width:{RIGHT - LEFT}px;top:{PLAIN_LINE + 26}px;font-size:34px;font-weight:500;'
                f'color:{T.GREY}">{T.e((story or {}).get("end_line", "Full story:"))} '
                f'<span style="color:{T.BLACK};font-weight:700">{T.e(T.domain())}</span></div>')
    cy = GEO[name].get("credit", CREDIT_Y)
    return (f'<div style="position:absolute;left:{WIN[0]}px;top:{y0}px;width:{WIN[2] - WIN[0]}px;height:{y1 - y0}px;'
            f'box-shadow:0 0 0 {H}px {T.FIELD}"></div>'   # the field everywhere but the window, where the picture shows through
            f'<div data-bleed style="position:absolute;left:{LEFT}px;right:72px;top:{y1}px;height:3px;background:{T.BLACK}"></div>'
            f'<div style="position:absolute;left:{LEFT}px;top:{TAB_Y}px">{_tabs(story)}</div>'
            + (f'<div data-credit style="position:absolute;left:{LEFT}px;width:{RIGHT - LEFT}px;top:{cy}px;font-size:{CREDIT_PX}px;'
               f'font-weight:500;line-height:1.3;color:{T.GREY}">{credit}</div>' if credit else ""))


def layer(story, name, part):
    """One transparent 1080x1920 layer of layout `name`: base (what stays: the credit, and for a band or plain layout
    the field, the line and the tab), meta (the tab of the headline's plate), head, fact, source or end. Every part is
    drawn on its own page with the same geometry, so the layers line up."""
    txt = room(name)
    if part == "base":
        inner = _ground(name, story, _credit_text(story) if name != "plain" else "")
    elif part in ("meta", "head"):
        title = story.get("headline") or story["title"]
        big_type = name == "plain"  # no picture: the type fills the frame
        top_px = 170 if big_type else (116 if len(title) <= 40 else 96) if not framed(name) else (104 if len(title) <= 40 else 88)
        head = _fit(title, top_px, 52, 7 if big_type else 5, txt, 1.07)
        if framed(name):
            # the tab and its plate are two layers of one object: each page draws both and hides the other
            inner = _column(name, _tabs(story, hidden=part == "head") + _plate(head, hidden=part == "meta", ink=True))
        else:  # the tab stands on the base; the headline hangs from the line
            inner = _column(name, head) if part == "head" else ""
    elif part == "fact":
        big, line = fact(story)
        parts = _fit(big, 260, 110, 1, 280, 0.95, track="-0.025em", extra="margin-bottom:20px;white-space:nowrap") if big else ""
        n = len(line)   # a short sentence is set larger, so its beat is not a small line in an empty frame
        top_px = (92 if n <= 45 else 80 if n <= 90 else 66) + (0 if framed(name) else 16) + (24 if name == "plain" else 0) - (12 if big else 0)
        parts += _fit(line, top_px, 40, 6 if big else 7, txt - (300 if big else 0), 1.16, weight=500, track="-0.008em", wrap="pretty")
        inner = page_inner(name, parts, story, ink=True)
    elif part == "source":
        inner = page_inner(name, _fit(source_line(story), 110 if name == "plain" else 76, 44, 5, txt, 1.1, weight=700, wrap="pretty"), story, ink=True)
    elif part == "end":
        # the v3 end frame: the field, the tab, the ink line, the site in Newsreader and the way to it in grey; centred
        # on the frame (craft review 2026-11-30: it sat high), still far above the app's bottom bar
        inner = (f'<div style="position:absolute;inset:0;background:{T.FIELD};color:{T.BLACK}">'
                 f'<div class="tab tall" style="position:absolute;left:{LEFT}px;top:704px">{T.e(T.BRAND["name"])}</div>'
                 f'<div style="position:absolute;left:{LEFT}px;right:72px;top:832px;height:3px;background:{T.BLACK}"></div>'
                 f'<div style="position:absolute;left:{LEFT}px;right:{W - RIGHT}px;top:872px">'
                 f'<div class="serif" style="font-size:60px;font-weight:500;line-height:1.1;letter-spacing:{T.HEAD_TRACK};color:{T.GREY}">'
                 f'{T.e(story.get("end_line", "Full story:"))}</div>'
                 f'<div class="serif" style="margin-top:12px;font-size:112px;font-weight:600;line-height:1.05;letter-spacing:{T.HEAD_TRACK}">'
                 f'{T.e(T.domain())}</div></div></div>')
    else:
        raise ValueError(part)
    return _wrap(inner)


def _wrap(inner):
    return T.head().replace("<body>", '<body style="background:transparent">') + (
        f'<div style="position:relative;width:{W}px;height:{H}px;color:{T.BLACK};font-family:\'Libre Franklin\',sans-serif;'
        f'overflow:hidden">{inner}</div>{FIT}</body></html>')


def page_inner(name, inner, story=None, ink=False):
    """`inner` as a beat of layout `name`: on a plate with the tab on its corner over a full picture, else straight on
    the paper under the line."""
    return _column(name, _tabs(story) + _plate(inner, ink=ink) if framed(name) else inner)


def page(name, inner):
    """A transparent layer with `inner` as a beat of layout `name`: the Short's beats use the Reel's geometry."""
    return _wrap(page_inner(name, inner))


def room(name):
    """The height the words of a beat may take: the box, less the tab and the plate's padding over a full picture."""
    top, bottom, _ = GEO[name]["box"]
    return bottom - top - (TAB_H + PAD[0] + PAD[2] if framed(name) else 0)
