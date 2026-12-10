"""The weekly carousels in the system the owner approved on 7 Dec 2026 for the feed covers and the stories: a licensed
photo of the subject full bleed, a soft black fade rising from the bottom, white Libre Franklin 800 on it, "boardread."
top left, the credit and boardread.news at the foot. No accent colour, no plate, no box, no slide of type on a flat ground.

  cover()   the feed cover itself (cards.plate_cover), with the format's name in the label: the company's logo stands
            beside its person, the credit says "Archive photo" and ", edited" when the photo is cropped.
  stage()   an inner slide: a photo under a longer fade, the slide's rows set on it from the foot upward; with no photo,
            the rows on the dark field. photos() decides which: never the same photo on two slides in a row.
  pick()    the subject's photo through the desk's own picker (templates.assets: wire and handout files, edited
            composites, namesakes, other faces and licences other than public domain, CC0 and CC BY are refused there).

A format without a photo is not rendered (NoPhoto): a text-only slide is the old design. Every slide keeps the desk's
72 px margins on the sides and at the foot (gate.EDGE); the foot row ends at y 1278 of 1350.
"""
import re

from .. import cards
from .. import templates as T
from . import sourcing as S

W, H, MX, MB = cards.W, cards.H, cards.MX, cards.MB
BG = "#0a0a0b"
WHITE, DIM, MUTE = "#ffffff", "#d6d6d6", "#a9a9a9"
HAIR = "rgba(255,255,255,.26)"
FOOT_PAD = 20   # air between the content block and the credit row


class NoPhoto(S.Unsourced):
    """No licensed photo of the subject that the cover can carry: the format is not rendered."""


SPEC_KEYS = ("company", "person", "person_role", "venue", "image_query", "orgs", "photo_file", "photo_kind", "company_domain",
             "topic", "dek", "id")


def story_of(spec, headline):
    """The picker's story for a subject: the fields the desk's own picker reads, and the headline the face rule is checked
    against (a person's face goes on a slide only when the headline names them)."""
    story = {k: spec[k] for k in SPEC_KEYS if spec.get(k)}
    story.setdefault("topic", "News")
    story["headline"] = story["title"] = headline
    return story


def pick(specs, headline, label, avoid=()):
    """(story, assets) for the first subject in `specs` (one dict, or a list in order of preference) with a licensed photo
    that the cover can carry full bleed. NoPhoto when none has one. `avoid`: files a second photo of the same format must
    not repeat."""
    why = []
    for spec in ([specs] if isinstance(specs, dict) else list(specs)):
        story = story_of(spec, spec.get("headline") or headline)
        T.USED.update(avoid)
        T.USED.update(spec.get("avoid", ()))
        a = T.assets(story)
        name = spec.get("person") or spec.get("company") or spec.get("venue") or spec.get("image_query") or "the subject"
        if not a.get("photo"):
            why.append(f"no photo of {name}")
        elif cards.framing(story, "photo") != "plate":
            why.append(f"the photo of {name} may not be covered or cropped")
        else:
            story["cover_label"] = label
            story["_text_low"] = True   # the words stand on the bottom fade; the top variant of a low subject is the desk's, not the format's
            return story, a
    raise NoPhoto("; ".join(why) or "no subject for a photo")


def cover(story, a, title, label=None):
    """The format's cover: the feed cover of the desk, with `label` in place of the topic."""
    story = dict(story, cover_label=label or story.get("cover_label", ""))
    html = cards.plate_cover(story, "photo", a, title, False)
    # a pale sky behind the wordmark (the SEC building, a hazy ECB tower) leaves it under 3:1: the format's covers darken the top wash
    return html.replace("rgba(0,0,0,.68),rgba(0,0,0,.34) 40%,rgba(0,0,0,0)", "rgba(0,0,0,.8),rgba(0,0,0,.45) 45%,rgba(0,0,0,0)", 1)


def credit_text(story, a):
    credit = T.credit_line(story)
    return re.sub(r"\.\s*Edited\b", ", edited", credit)   # one form on every slide: ", edited" after the licence


def photo_lines(pics):
    """The caption's credit for the photos of a format's slides, [] when there are none: the slides draw no credit (templates.head).
    `pics`: (story, assets) pairs, an empty second entry for a slide with no photo."""
    from .. import desk
    line = desk.photo_line({}, [T.entities.clean_credit(a["credit"]) for _, a in pics if a and a.get("credit")])
    return ["", line] if line else []


def _photo_band(a, clear):
    """(markup, solid, lowered): the photo as a band from the top of the card to `solid`, where the fade turns solid.
    A place or building is shown whole in a band that ends there; a portrait is cropped on its face and let down under the
    wordmark, in a band deep enough that the chin ends above the fade."""
    from .. import focus, gate
    kind, path = a.get("kind", ""), cards._path(a["photo"])
    dims = focus.jpeg_size(path) if path else None
    lettering = " data-lettering" if gate.LETTERING.search(a.get("file", "") or "") else ""
    face = cards._gate_face(path, dims) if kind == "person" and dims else None
    face_attr = f' data-face="{face[0]:.3f},{face[1]:.3f},{face[2]:.3f}"' if face else ""
    if kind == "person":
        solid, lowered = max(clear, 830) + 110, 120
        pos = T._story_pos(a["photo"], W, solid - lowered, True)
        fade = f";-webkit-mask-image:linear-gradient(to bottom,transparent 0,#000 {lowered * 0.9:.0f}px);mask-image:linear-gradient(to bottom,transparent 0,#000 {lowered * 0.9:.0f}px)"
        return (f'<div class="fill" style="left:0;top:{lowered}px;width:{W}px;height:{solid - lowered}px{fade}"><img data-photo data-bleed data-kind="person"{face_attr}{lettering} '
                f'src="{a["photo"]}" style="object-position:{pos}"></div>', solid, lowered)
    solid = clear + 110
    pos = T._story_pos(a["photo"], W, solid, False)
    return (f'<div class="fill" style="left:0;top:0;width:{W}px;height:{solid}px"><img data-photo data-bleed data-kind="{T.e(kind)}"{lettering} '
            f'src="{a["photo"]}" style="object-position:{pos}"></div>', solid, 0)


def stage(story, a, body, label, clear=520, foot="", spread=False):
    """An inner slide, 1080x1350: the photo in a band above `clear` (card px), a fade from there down, the label and `body`
    set from the foot upward. body is markup in the helpers' type; it is scaled down as one block when it does not fit
    (templates.SHRINK), so nothing is cut and no band of the slide stands empty. spread: the body fills the column."""
    if not a:  # no photo: this slide's picture would repeat the one before it (photos()); the type on the dark field, from the top
        pics, washes, credit, clear = "", "", "", cards.MY + 84
    else:
        pics, washes, credit, clear = _bleed(story, a, clear)
    mark = f'<div class="fdmark c-meta" data-text style="left:{MX}px;top:{cards.MY}px">{T.e(T.BRAND["name"])}</div>'
    cr = f'<div class="cr c-foot fdcr" data-credit>{T.e(credit)}</div>' if credit else ""
    foot_row = (f'<div class="fdrow" style="margin-top:{FOOT_PAD}px">{cr}<span class="fdsite c-foot" data-text>{T.e(foot or T.domain())}</span></div>')
    top = f'<div class="fdtop c-meta" data-text>{T.e(label)}</div>'
    if spread and not a:  # on the dark field the type grows into the room the photo held, so no band of the slide stands empty
        inner = (f'{top}<div data-shrink style="flex:1;min-height:0;display:flex;flex-direction:column">'
                 f'<div data-grow style="flex:1;min-height:0;display:flex;flex-direction:column">{body}</div></div>')
    elif spread:
        inner = f'{top}<div data-shrink style="flex:1;min-height:0;display:flex;flex-direction:column">{body}</div>'
    else:
        inner = f'<div data-shrink style="flex:1;min-height:0;display:flex;flex-direction:column;justify-content:flex-end">{top}{body}</div>'
    block = (f'<div class="col fd" style="left:{MX}px;right:{MX}px;top:{clear + 8}px;bottom:{MB}px;color:{WHITE}">{inner}{foot_row}</div>')
    html = cards.page(pics + washes + mark + block, H, BG)
    return html.replace("</body>", (GROW if not a else "") + T.SHRINK + "</body>", 1)


# A slide with no photo: its type is zoomed up (to 1.6x at most) until the empty spacers in it (flex-grown divs with no text)
# and the room under the last row are down to 120 px (rows that share the column by flex are measured at their own height), so the slide reads as type set for the whole frame and not as a photo slide with its photo missing.
GROW = """<script>(document.fonts?document.fonts.ready:Promise.resolve()).then(()=>{document.querySelectorAll('[data-grow]').forEach(b=>{
const fg=d=>parseFloat(getComputedStyle(d).flexGrow)>0;
const gaps=[...b.querySelectorAll('div')].filter(d=>!d.textContent.trim()&&!d.querySelector('img')&&fg(d));
const rows=[...b.children].filter(k=>k.textContent.trim()&&fg(k)),was=rows.map(k=>k.style.flexGrow);rows.forEach(k=>k.style.flexGrow=0);
const over=()=>b.scrollHeight>b.clientHeight+1;
const free=()=>gaps.reduce((a,g)=>a+g.getBoundingClientRect().height,0)+b.getBoundingClientRect().bottom-[...b.children].pop().getBoundingClientRect().bottom;
let z=1;while(z<1.6&&free()>120&&!over()){z+=0.02;b.style.zoom=z}
while(z>1&&over()){z-=0.02;b.style.zoom=z}
rows.forEach((k,i)=>k.style.flexGrow=was[i])})})</script>"""


def _bleed(story, a, clear):
    """(photo markup, washes, credit, top of the type) of an inner slide that has a photo."""
    pics, solid, lowered = _photo_band(a, clear)
    clear = solid - 110
    credit = credit_text(story, a)
    if lowered and credit and not re.search(r"\bedited\b", credit, re.I):
        credit = credit.rstrip(".") + ", edited"
    washes = (f'<div style="position:absolute;left:0;right:0;top:0;height:300px;background:linear-gradient(to bottom,rgba(0,0,0,.78),rgba(0,0,0,.45) 45%,rgba(0,0,0,0))"></div>'
              f'<div style="position:absolute;left:0;right:0;top:{solid - 300}px;height:300px;background:linear-gradient(to bottom,rgba(0,0,0,0) 0,rgba(0,0,0,.4) 40%,'
              f'rgba(0,0,0,.82) 75%,rgba(0,0,0,.94) 100%)"></div>'
              f'<div style="position:absolute;left:0;right:0;top:{solid}px;bottom:0;background:rgba(0,0,0,.94)"></div>')
    return pics, washes, credit, clear


# type of the bodies: Libre Franklin 800 for headlines and figures, 500 for notes
def head(text, size, color=WHITE, top=0, weight=800, lh=1.04):
    return (f'<div data-text style="margin-top:{top}px;font-size:{size}px;font-weight:{weight};line-height:{lh};letter-spacing:-0.025em;'
            f'color:{color};text-wrap:balance;padding-right:8px">{T.t(cards.glue(text))}</div>')


def note(text, size=32, color=DIM, top=14, weight=500, lh=1.3):
    return (f'<div data-text style="margin-top:{top}px;font-size:{size}px;font-weight:{weight};line-height:{lh};color:{color};'
            f'text-wrap:pretty;padding-right:8px">{T.t(text)}</div>')


def credit(text, top=18, size=22):
    """A source line: a data-credit element, which the gate requires to be 22 px or more."""
    return f'<div data-credit style="margin-top:{top}px;font-size:{size}px;line-height:1.35;color:{MUTE}">{T.t(text)}</div>'


def rule(top=0, bottom=0):
    return f'<div style="margin:{top}px 0 {bottom}px;border-top:1px solid {HAIR}"></div>'


def scale(text, steps):
    """The first size whose length bound `text` fits: steps is ((max_chars, px), ...), the last px is the floor."""
    return T._scale(re.sub(r"<[^>]+>", " ", text), steps)


def spec_of(post):
    """The photo subject of a published post: the fields its own cover was picked from (the person, company, venue, picture
    query, and the file the post already carries), so a card of the format shows the picture of the story it comes from."""
    return {k: post[k] for k in SPEC_KEYS if post.get(k)}


def photos(specs, headline, label, pic, n):
    """The picture of each of a carousel's n slides, the cover's (`pic`) first. No photo is ever on two slides in a row (the owner,
    9 Dec 2026: one ECB photo on five slides of an explainer): other licensed photos of the subject, or of the place a portrait's
    story names, take turns with the cover's; with no second photo the inner slides carry none ((story, None): type on the dark field)."""
    pool, used = [pic], [pic[1].get("file", "")]
    tries = []
    for spec in ([specs] if isinstance(specs, dict) else list(specs)):
        place = {k: spec[k] for k in ("venue", "image_query", "topic") if spec.get(k)}
        if place.get("venue") or place.get("image_query"):
            tries.append(place)
        tries.append(spec)
    for spec in tries:
        if len(pool) >= min(n, 3):
            break
        try:
            more = pick(spec, headline, label, avoid=list(used))
        except NoPhoto:
            continue
        f = more[1].get("file", "")
        if f and f not in used:
            pool.append(more)
            used.append(f)
    if len(pool) == 1:
        return [pic] + [(pic[0], None)] * (n - 1)
    return [pool[i % len(pool)] for i in range(n)]


def no_repeat(pics):
    """True when no two slides in a row show the same photo file."""
    files = [p[1].get("file") if p[1] else None for p in pics]
    return all(not (a and a == b) for a, b in zip(files, files[1:]))


def inner_pic(spec, headline, label, pic):
    """The picture of the inner slides. A tight portrait does not carry a slide of text (the chin lands under the heading), so
    when the cover's photo is a person and the story names a place or institution (venue, picture query) that has a licensed
    photo too, the inner slides show the place; else the person's own photo, as it is."""
    if pic[1].get("kind") != "person":
        return pic
    place = {k: spec[k] for k in ("venue", "image_query", "topic") if spec.get(k)}
    if not (place.get("venue") or place.get("image_query")):
        return pic
    try:
        return pick(place, headline, label, avoid=[pic[1].get("file", "")])
    except NoPhoto:
        return pic
