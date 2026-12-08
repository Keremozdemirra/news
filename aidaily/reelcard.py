"""The 9:16 video card (a feed post sent as a Reel, and the Short's beats) in the full-bleed system of the feed covers
(cards.plate_cover, owner's direction of 7 Dec 2026): the photo or footage fills the frame, a soft black fade rises from the
bottom (or falls from the top), the words are white Libre Franklin 800 on it, "boardread." stands top left and
boardread.news bottom right, the credit at the foot. No plate, no tab box, no serif, no accent colour. When the story's
company has a logo and the picture is of its person, the logo stands beside the head as on the covers (_logo).

Two places for the words (PLACES): "lower" (the fade rises from the bottom, the default) and "top" (the fade falls from the
top, for a subject that lies low in the frame). The older names stay readable so a queued Reel still renders: "middle",
"photo-top" and "photo-bottom" are drawn as "lower". "plain" (no picture) remains only for the cross-check replay and
the Short's structures; the desk never ships it (a video with no photo or footage does not go out).

Where: the camera frames the photo so a face stands in the upper third of the frame (frame_origin), and each place is
measured on that framing. A place is out when a face is in it (focus.py's point, with room for the measured head); of the
rest, the quietest wins (the least detail under the words), together with any within QUIET_RATIO of it. Among the places
that qualify the post id picks one, and the last Reel's layout goes to the back.

Safe area, measured on the Instagram player of a 19.5:9 phone (2026-11-27): the 9:16 video fills the screen's height, so
about 54 px of each side of a 1080 px frame is cut off, and the like/comment/share column covers the right of the lower
half. Text runs from x=120 to x=880 and from y=250 down to y=1500 (clear of the username and caption over the bottom fifth).

The sequence: the headline, then one fact from the published dek set large on its own (a figure when the dek has one the
headline lacks), then who reported it, then the end frame (the picture under a darker fade with the site set large).
Each beat is its own layer over the same picture and fade; the credit keeps one place through the whole video.

(reel.py is the daily recap Reel, a different thing.)
"""
import re
import subprocess
import zlib

from . import templates as T

W, H = 1080, 1920
LEFT, RIGHT = 120, 880
SAFE_TOP, SAFE_BOTTOM = 250, H - T.REEL_SAFE_BOTTOM  # 250 .. 1500
LAYOUTS = ("lower", "top", "middle", "photo-top", "photo-bottom")   # the last three are the older names, drawn as "lower"
PLACES = ("lower", "top")
LEGACY = {"middle": "lower", "photo-top": "lower", "photo-bottom": "lower"}
FACE_AT = 0.34   # where a face stands in the frame (a share of its height) when the photo is taller than the crop

TAB_H, TAB_Y, LINE_Y = 64, 318, 960      # the tab's height; covers.TOP and covers.LINE_Y, so a band Reel opens on its cover
WIN = (LEFT, 396, W - 72, LINE_Y)        # the photo window of the band layout (covers.cover): x0, y0, x1, y1
PAD = (28, 36, 34)                       # the plate's padding: top, sides, bottom
CREDIT_Y = 1383                          # the credit's one place on every layout: its top; three lines end at the safe bottom
PLAIN_LINE = 1408                        # the line above the closing row of a frame with no picture

# per layout: the band the picture fills (y0, y1); the box the words take (top, bottom, anchor); over a full picture the
# span the tab and plate may cover, which must be free of faces
GEO = {
    # the words stand on the fade: the box they take (top, bottom, anchor); over a full picture the span they cover, which must be free of faces
    "lower": {"band": (0, H), "box": (560, 1360, "end"), "span": (860, SAFE_BOTTOM)},
    "top": {"band": (0, H), "box": (400, 1100, "start"), "span": (SAFE_TOP, 940)},
    # the cross-check replay (replay.py): a shallow window, the checklist and the source card under its line
    "check": {"band": (WIN[1], 640), "box": (664, 1424, "start"), "credit": 1434},
    # no picture: type on the field (the Short's data and brief structures); never picked for a photo
    "plain": {"band": (0, 0), "box": (350, 1370, "center")},
}
for _old in LEGACY:   # a queued Reel under an older name draws as "lower"
    GEO[_old] = GEO["lower"]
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

def frame_origin(src_w, src_h, fx, fy, face=False, band_h=H):
    """(ax, ay, aw, ah): the crop of the photo (photo px) the Reel frames before the camera moves. It is centred across on
    the focal point; down, a face is held at FACE_AT of the frame's height (the head above the words on the fade), anything
    else is centred on the point."""
    aw = min(src_w, src_h * W / band_h)
    ah = aw * band_h / W
    ax = min(max(fx * src_w - aw / 2, 0), src_w - aw)
    ay = min(max(fy * src_h - (FACE_AT if face else 0.5) * ah, 0), src_h - ah)
    return ax, ay, aw, ah


def origin_share(src_w, src_h, fx, fy, face=False, band_h=H):
    """frame_origin as the shares of the free room it uses (ffmpeg's crop and the cameras' object-position)."""
    ax, ay, aw, ah = frame_origin(src_w, src_h, fx, fy, face, band_h)
    return (ax / (src_w - aw) if src_w > aw + 0.5 else 0.5), (ay / (src_h - ah) if src_h > ah + 0.5 else 0.5)


def subject_y(src_w, src_h, fx, fy, band_h=H, face=True):
    """Where the focal point lands, in px from the top of a band of `band_h` filled from the photo and cropped around
    the point as cardvideo.camera crops it (the camera push moves it a little toward the centre, never out)."""
    ax, ay, aw, ah = frame_origin(src_w, src_h, fx, fy, face, band_h)
    return (fy * src_h - ay) * band_h / ah


def busyness(path, src_size, fxy, spans, face=False):
    """How much detail the full-bleed 9:16 crop has in each (y0, y1) span: the mean luminance step between
    neighbouring pixels of a 54x96 decode. Sky, wall and shadow score low; text over them reads."""
    sw, sh = src_size
    fx, fy = fxy
    ax, ay, aw, ah = frame_origin(sw, sh, fx, fy, face)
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
    """Px above and below the focal point that the words keep clear of: half the measured head (`head`, a share of the
    photo's height) on the 9:16 frame plus FACE_GAP, else FACE_MARGIN."""
    if not head:
        return FACE_MARGIN
    sw, sh = src_size
    ah = min(sw, sh * W / H) * H / W  # the crop's height in photo px
    return head * sh * H / ah / 2 + FACE_GAP


def allowed(src_size, fxy, face, path=None, head=None):
    """The places the words may take: those free of a face and quiet enough (the quietest and any close to it). A face
    is held in the upper third by the framing, so "lower" is open unless the head is big enough to reach the words; when
    no place is free the words stay "lower" (the fade is darkest there and the framing keeps the head above it). Footage
    (src_size None) has no face to protect, the library holds no clips of people (broll), and moves, so every place is open."""
    if not src_size:
        return list(PLACES)
    free = list(PLACES)
    if face:
        y, m = subject_y(*src_size, *fxy, face=True), face_margin(src_size, head)
        free = [n for n in PLACES if GEO[n]["span"][1] < y - m or GEO[n]["span"][0] > y + m]
    if free and path:
        b = busyness(path, src_size, fxy, [GEO[n]["span"] for n in free], face=bool(face))
        if b:
            low = min(b)
            free = [n for n, v in zip(free, b) if v <= low * QUIET_RATIO and v <= BUSY_MAX]
    return free or ["lower"]


def pick(seed, options, avoid=None):
    """One of `options` by the post id; `avoid` (the last Reel's layout) only when nothing else is allowed."""
    options = [LEGACY.get(o, o) for o in options]
    avoid = LEGACY.get(avoid, avoid)
    usable = [n for n in PLACES if n in options and n != avoid] or [n for n in PLACES if n in options]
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


LABEL_STEPS = "92:2,84:3,76:3,68:4,60:4,52:5"   # the headline's sizes on the fade (Libre Franklin 800) in a 760 px column, each with the lines it may take
MARK_Y = SAFE_TOP + 12                          # "boardread." as the stories set it: 262 px from the top, at the left of the safe band
ROW_BOTTOM = SAFE_BOTTOM                        # the foot row (credit left, site right) ends on the players' safe line
BODY_BOTTOM = 1360                              # the words end here, above the credit row
LOGO_W_MAX, LOGO_W_MIN = 300, 190
BRIGHT = 0.45


def _fade(name):
    """The fade the words stand on, and the wash under the mark and the foot: transparent layers laid over the picture."""
    if name == "top":
        rise = ('<div class="c-grad" style="position:absolute;left:0;right:0;top:0;height:1100px;background:linear-gradient(to bottom,rgba(0,0,0,.92) 0%,'
                'rgba(0,0,0,.88) 32%,rgba(0,0,0,.7) 50%,rgba(0,0,0,.34) 72%,rgba(0,0,0,0) 100%)"></div>'
                '<div class="c-grad" style="position:absolute;left:0;right:0;bottom:0;height:820px;background:linear-gradient(to top,rgba(0,0,0,.9) 0%,rgba(0,0,0,.85) 48%,'
                'rgba(0,0,0,.55) 68%,rgba(0,0,0,0) 100%)"></div>')
    else:
        rise = ('<div class="c-grad" style="position:absolute;left:0;right:0;bottom:0;height:1500px;background:linear-gradient(to top,rgba(0,0,0,.94) 0%,'
                'rgba(0,0,0,.93) 34%,rgba(0,0,0,.88) 48%,rgba(0,0,0,.7) 62%,rgba(0,0,0,.3) 80%,rgba(0,0,0,0) 100%)"></div>'
                '<div class="c-grad" style="position:absolute;left:0;right:0;top:0;height:700px;background:linear-gradient(to bottom,rgba(0,0,0,.74),rgba(0,0,0,.55) 35%,rgba(0,0,0,.3) 60%,rgba(0,0,0,0))"></div>')
    return rise


def _mark():
    return f'<div class="fdmark c-meta" data-text style="left:{LEFT}px;top:{MARK_Y}px">{T.e(T.BRAND["name"])}</div>'


def _foot(story, extra_credit=""):
    """The credit at the foot, left, and boardread.news right: one row that ends on the safe line, in one place all video."""
    credit = re.sub(r"\.\s*Edited\b", ", edited", _credit_raw(story))
    if extra_credit:
        credit = f"{credit} \u00b7 {extra_credit}" if credit else extra_credit
    cr = (f'<div class="cr c-foot fdcr" data-credit style="font-size:{CREDIT_PX}px;line-height:1.3;max-width:560px">{T.e(credit)}</div>' if credit else '<div></div>')
    return (f'<div class="fdrow c-foot-row" style="position:absolute;left:{LEFT}px;width:{RIGHT - LEFT}px;bottom:{H - ROW_BOTTOM}px;margin:0">{cr}'
            f'<span class="fdsite c-foot" data-text style="font-size:26px">{T.e(T.domain())}</span></div>')


def _credit_raw(story):
    # a clip's credit (broll.credit: the archive-footage label and the video's author) stands whether or not the story has a photo
    return T.credit_line(story) if story.get("_footage") or T.layout(story) == "photo" else ""


def _tone_under(path, box):
    """Mean luminance (0 to 1) of a box of the photo (photo px), by ffmpeg."""
    x0, y0, x1, y1 = (int(max(v, 0)) for v in box)
    try:
        r = subprocess.run(["ffmpeg", "-loglevel", "error", "-i", str(path), "-vf", f"crop={max(x1 - x0, 4)}:{max(y1 - y0, 4)}:{x0}:{y0},scale=1:1:flags=area,format=gray",
                            "-f", "rawvideo", "-"], capture_output=True, timeout=30, check=True).stdout
        return r[0] / 255 if r else 0.5
    except (OSError, subprocess.SubprocessError):
        return 0.5


def logo(story, name="lower"):
    """(markup, credit text): the story's logo placed on the Reel's frame as the covers place it (cards._scene_logo): beside
    the head of its person, at the upper head, on the side with room, never over the face; top right for premises. The
    mark's variant (white on a dark wall, dark on a light one) is read from the picture behind it. ("", "") when the story
    has no logo of its own, the picture shows no head to stand beside, a footage clip is the picture, or there is no room of
    LOGO_W_MIN px inside the safe band."""
    from . import cards, cardvideo as CV, focus as F
    a = story.get("_assets") or {}
    if story.get("_footage") or not a.get("photo"):
        return "", ""
    title = story.get("headline") or story.get("title") or ""
    pair = cards._subject_logo(story, a, title)
    src = CV.photo_path(story)
    if not pair or not src:
        return "", ""
    uri, name = pair
    sw, sh = CV.probe_size(src)
    fx, fy, face, head = CV.reel_focus(story)
    ax, ay, aw, ah = frame_origin(sw, sh, fx, fy, face)
    r = W / aw
    aspect = max(T._aspect(uri) if uri.endswith(".svg") else T._raster_aspect(uri), 0.2)
    if a.get("kind") == "person":
        found = F.detect_face(src, (sw, sh))
        if not found:
            return "", ""
        cx, cy, fw = found
        fx_, fy_, fwid = (cx * sw - ax) * r, (cy * sh - ay) * r, fw * sw * r
        fh = fwid * 1.3
        head_t, head_l, head_r = fy_ - fh / 2 - 0.35 * fh, fx_ - fwid / 2 - 0.33 * fwid, fx_ + fwid / 2 + 0.33 * fwid
        gap = 40   # the camera's push moves the head toward the logo by up to 20 px
        room_l, room_r = head_l - gap - LEFT, RIGHT - (head_r + gap)
        side = "right" if room_r >= room_l else "left"
        w = min(LOGO_W_MAX, max(room_l, room_r), 120 * aspect * 2.6)
        if w < LOGO_W_MIN or w / aspect < 36:
            return "", ""
        h_ = w / aspect
        y1 = max(SAFE_TOP + 90, fy_ - 0.35 * fh - h_ / 2)   # level with the upper face
        x1 = head_r + gap + min(30, (room_r - w) / 2) if side == "right" else head_l - gap - w - min(30, (room_l - w) / 2)
    else:
        w = min(280, 110 * aspect * 2.4)
        h_ = w / aspect
        x1, y1 = RIGHT - w, SAFE_TOP + 70 + 0
    # the picture behind the box, in photo px
    box = (ax + x1 / r, ay + y1 / r, ax + (x1 + w) / r, ay + (y1 + h_) / r)
    # the fade darkens the picture before the logo is seen: "top" is nearly black over the upper half, "lower" under the mark about half
    dark = 0.9 if (name == "top" and y1 < 900) else 0.5 if y1 < 560 else 0.0
    lum, tone = _tone_under(src, box) * (1 - dark), cards._logo_tone(uri)
    shown, css, edited = uri, "", False
    if lum < 0.4 and tone < 0.6:
        shown = cards._white_variant(uri)
        css, edited = ("" if shown != uri else ";filter:brightness(0) invert(1)"), True
    elif lum > BRIGHT and tone > 0.6:
        shown = cards._dark_variant(uri)
        css, edited = ("" if shown != uri else ";filter:brightness(0)"), True
    # a variant that still does not contrast with the wall (a mark whose parts name their own black) is not shown: nothing is
    # drawn that cannot be read, as the covers' comment says
    if edited and ((lum < 0.4 and cards._logo_tone(shown) < 0.6 and "filter" not in css) or (lum > BRIGHT and cards._logo_tone(shown) > 0.6 and "filter" not in css)):
        return "", ""
    img = (f'<img class="c-chips" data-logo src="{shown}" style="position:absolute;left:{x1:.0f}px;top:{y1:.0f}px;width:{w:.0f}px;height:{h_:.0f}px{css}">')
    return img, cards._logo_credit(a, name, edited)


def _label(story):
    """The small grey line over the headline: the topic, and the person's name when the headline lacks it (as the covers do)."""
    from . import cards
    title = story.get("headline") or story["title"]
    who = cards._named(story, title) if (story.get("_assets") or {}).get("kind") == "person" else ""
    topic = story.get("topic") if story.get("topic") in T.TOPICS else T.LABEL.get(story.get("category"), "News")
    return " \u00b7 ".join(t for t in ("Breaking" if T.breaking(story) else "", topic, who) if t)


def _col(name, body):
    top, bottom, anchor = GEO[name]["box"]
    just = {"end": "flex-end", "start": "flex-start"}.get(anchor, "center")
    return (f'<div class="col fd" data-col style="left:{LEFT}px;width:{RIGHT - LEFT}px;top:{top}px;height:{bottom - top}px;justify-content:{just};padding-bottom:14px">{body}</div>')


def _headline(story, hidden=False):
    from . import cards
    title = cards.glue(story.get("headline") or story["title"])
    return (f'<h1 class="c-head fdh" data-text data-fill data-even data-steps="{LABEL_STEPS}" data-max="52" data-lines="6" '
            f'style="font-size:92px;margin:0;{"visibility:hidden" if hidden else ""}">{T.t(title)}</h1>')


def _page(inner):
    from . import cards
    return cards.page(inner, H, "transparent", motion=True)


def overlay(story, name="lower"):
    """Every part of the Reel's first beat in one transparent 1080x1920 page (the card video of shape "reel" without a
    sequence): the fade, the mark, the label and the headline, the logo, the foot. cardvideo.layer_html hides the parts by class."""
    name = LEGACY.get(name, name)
    img, logo_credit = logo(story, name)
    body = (f'<div class="fdtop c-meta" data-text>{T.e(_label(story))}</div>' + _headline(story))
    return _page(_fade(name) + _mark() + img + _col(name, body) + _foot(story, logo_credit))


def layer(story, name, part):
    """One transparent 1080x1920 layer of layout `name`: base (what stays: the fade, the mark, the logo, the credit row), meta (the
    label), head, fact, source or end. Every part is drawn on its own page with the same geometry, so the layers line up."""
    name = LEGACY.get(name, name)
    if name in ("plain", "check"):   # the replay's and the Short's own structures keep their geometry
        return _legacy_layer(story, name, part)
    if part == "base":
        img, logo_credit = logo(story, name)
        inner = _fade(name) + _mark() + img + _foot(story, logo_credit)
    elif part in ("meta", "head"):
        hide = ' style="visibility:hidden"' if part == "head" else ""
        label = f'<div class="fdtop c-meta" data-text{hide}>{T.e(_label(story))}</div>'
        inner = _col(name, label + _headline(story, hidden=part == "meta"))
    elif part == "fact":
        big, line = fact(story)
        n = len(line)
        figure = (f'<div class="num" data-text data-figure style="font-size:260px;font-weight:800;line-height:.95;letter-spacing:-0.04em;white-space:nowrap;'
                  f'margin-bottom:18px;color:#fff">{T.t(big)}</div>' if big else "")
        top_px = (84 if n <= 45 else 72 if n <= 90 else 60) - (10 if big else 0)
        text = (f'<div data-text data-fill data-even data-max="{top_px}" data-lines="{6 if big else 7}" style="font-size:{top_px}px;font-weight:700;'
                f'line-height:1.1;letter-spacing:-0.02em;text-wrap:balance;color:#fff">{T.t(line)}</div>')
        inner = _col(name, figure + text)
    elif part == "source":
        text = (f'<div data-text data-fill data-even data-max="84" data-lines="5" style="font-size:84px;font-weight:800;line-height:1.06;'
                f'letter-spacing:-0.025em;text-wrap:balance;color:#fff">{T.t(source_line(story))}</div>')
        inner = _col(name, text)
    elif part == "end":
        # the end frame is the picture under a darker fade with the site set large: no flat frame, no plate
        inner = ('<div style="position:absolute;inset:0;background:rgba(0,0,0,.62)"></div>'
                 f'<div class="col fd" style="left:{LEFT}px;width:{RIGHT - LEFT}px;top:700px;height:600px;justify-content:center">'
                 f'<div class="fdtop" data-text>{T.e(story.get("end_line", "Full story:"))}</div>'
                 f'<div data-text data-figure style="font-size:104px;font-weight:800;line-height:1.02;letter-spacing:-0.03em;white-space:nowrap;color:#fff">{T.e(T.domain())}</div></div>')
    else:
        raise ValueError(part)
    return _page(inner)


def _legacy_layer(story, name, part):
    """The layers of the "plain" and "check" structures (the replay and the Short's data and brief frames), as before."""
    txt = room(name)
    if part == "base":
        inner = _ground(name, story, _credit_text(story) if name != "plain" else "")
    elif part in ("meta", "head"):
        title = story.get("headline") or story["title"]
        big_type = name == "plain"
        top_px = 170 if big_type else (116 if len(title) <= 40 else 96)
        head = _fit(title, top_px, 52, 7 if big_type else 5, txt, 1.07)
        inner = _column(name, head) if part == "head" else ""
    elif part == "fact":
        big, line = fact(story)
        parts = _fit(big, 260, 110, 1, 280, 0.95, track="-0.025em", extra="margin-bottom:20px;white-space:nowrap") if big else ""
        n = len(line)
        top_px = (92 if n <= 45 else 80 if n <= 90 else 66) + 16 + (24 if name == "plain" else 0) - (12 if big else 0)
        parts += _fit(line, top_px, 40, 6 if big else 7, txt - (300 if big else 0), 1.16, weight=500, track="-0.008em", wrap="pretty")
        inner = page_inner(name, parts, story, ink=True)
    elif part == "source":
        inner = page_inner(name, _fit(source_line(story), 110 if name == "plain" else 76, 44, 5, txt, 1.1, weight=700, wrap="pretty"), story, ink=True)
    elif part == "end":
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
