"""Every Instagram story format in the one look the owner approved on 7 Dec 2026 (previews/covers-1207, stories round 2).

A photo runs full bleed over all 1920 px with a soft black fade rising behind the type; a format with no photo is set on
a near-black field in the same type, and fills the frame with its content, so no band of it stands empty. White Libre
Franklin 800 for headlines and figures, "boardread." at y 262, no accent colour, no logo on a pill, no boxed plate.
Nothing of ours sits in Instagram's top 250 px or bottom 300 px: the content column runs from y 360 to y 1620.

The functions here have the names and signatures of the story_* functions of templates.py, which re-exports them, so
the desk's builders and the quiz pairs are unchanged. The markers the tests and the gate read (data-opt, data-on, data-t,
data-slot, data-result, data-move, data-credit, data-logo, data-chart) are kept.
"""
import re

from . import storycover
from . import templates as T

e = T.e
_CAP = re.compile(r"^[A-Z][\w.\u2019'&-]*$")


def names_together(text):
    """A proper name never splits over two lines ("Washington" over "State youth policy", "John" over "Walsh"): runs of capitalised
    words (up to three words and 24 characters, the length of a long name) are joined with no-break spaces. A headline's own
    entities are what it capitalises; a lower-case word ends the run."""
    words, out, i = (text or "").split(" "), [], 0
    while i < len(words):
        j = i
        while j + 1 < len(words) and j - i < 2 and _CAP.match(words[j]) and _CAP.match(words[j + 1]) \
                and len(" ".join(words[i:j + 2])) <= 24:
            j += 1
        out.append("\u00a0".join(words[i:j + 1]))
        i = j + 1
    return " ".join(out)


def t(s):
    """T.t with proper names kept on one line."""
    return T.t(names_together(s))
FIELD, WHITE = "#0a0a0b", "#ffffff"
DIM, MUTE, HAIR = "#d6d6d6", "#a9a9a9", "rgba(255,255,255,.26)"
UP, DOWN = "#7be0a4", "#ff9b92"  # a market move is the one place green and red appear (brand rule); the arrow carries it too
SIDE, TOP, BOTTOM = 72, 360, 300
FRANKLIN = "font-family:'Libre Franklin',Arial,sans-serif"


def _fit(text, steps):
    return T._scale(re.sub(r"<[^>]+>", " ", text), steps)


def stage(body, *, label="", foot="", photo="", credit="", pos=None, top=120, zoom=1.0, align="flex-end", extra="", kind=None, scale=1.0, roomy=False):
    """The 1080x1920 frame. body fills the column between y 360 and the foot row (which ends at y 1620); it is shrunk
    as one block when it would not fit (templates.SHRINK)."""
    layer = storycover.photo_layer(photo, pos, top, zoom, kind, scale, roomy) if photo else ""
    washes = ('<div style="position:absolute;left:0;right:0;top:0;height:700px;background:linear-gradient(to bottom,rgba(0,0,0,.84) 0%,'
              'rgba(0,0,0,.62) 40%,rgba(0,0,0,0) 100%)"></div>'
              '<div style="position:absolute;left:0;right:0;bottom:0;height:1500px;background:linear-gradient(to top,rgba(0,0,0,.92) 0%,'
              'rgba(0,0,0,.94) 30%,rgba(0,0,0,.88) 48%,rgba(0,0,0,.68) 66%,rgba(0,0,0,.24) 84%,rgba(0,0,0,0) 100%)"></div>') if photo else ""
    date = (f'<div class="num" data-text style="position:absolute;right:{SIDE}px;top:{storycover.WORDMARK_TOP + 14}px;font-size:34px;font-weight:600;'
            f'color:{WHITE};text-shadow:0 2px 14px rgba(0,0,0,.6)">{e(label)}</div>') if label else ""
    lines = [credit] if isinstance(credit, str) else list(credit or [])  # one line per credit: a photo's and a logo's are never run together
    creds = [T.entities.edited(T.entities.clean_credit(re.sub(r"\s+https?://[^\s,]+", "", c))) for c in lines if c]
    foot_row = (f'<div style="margin-top:30px">'
                + "".join(f'<div data-credit style="{storycover.hide_free(c)}font-size:22px;line-height:1.3;color:{MUTE};margin-bottom:12px;text-wrap:balance">{e(c)}</div>' for c in creds)
                + f'<div style="display:flex;justify-content:space-between;align-items:flex-end;gap:40px">'
                f'<div style="font-size:30px;font-weight:700;color:{DIM}">{e(foot)}</div>'
                f'<div style="font-size:26px;font-weight:600;color:{DIM};white-space:nowrap">boardread.news</div></div></div>')
    return T.head() + f"""
<div class="story" style="position:relative;width:1080px;height:1920px;overflow:hidden;background:{FIELD};color:{WHITE};{FRANKLIN}">
{layer}{washes}{extra}
<div data-text style="position:absolute;left:{SIDE}px;top:{storycover.WORDMARK_TOP}px;font-weight:800;font-size:58px;letter-spacing:-0.03em;line-height:1">boardread.</div>{date}
<div style="position:absolute;left:{SIDE}px;right:{SIDE}px;top:{TOP}px;bottom:{BOTTOM}px;display:flex;flex-direction:column">
<div data-shrink style="flex:1;min-height:0;display:flex;flex-direction:column;justify-content:{align}">{body}</div>{foot_row}</div>
</div>{T.SHRINK}</body></html>"""


def _head(text, size, color=WHITE, top=0, weight=800, lh=1.02, track=-0.03):
    return (f'<div style="margin-top:{top}px;font-size:{size}px;font-weight:{weight};line-height:{lh};letter-spacing:{track}em;color:{color};'
            f'text-wrap:balance;padding-right:8px">{text}</div>')


def _kicker(text, on_photo=True):
    """A label over a photo needs contrast even on a bright patch (pink blossoms under "Top 5", 7 Dec: 3.2:1), but never a dark
    pad around it: the owner called the patch around "The number" bad (8 Dec). So the picture darkens across the whole width,
    from clear above the label to the fade below it: it reads as the frame's own bottom fade rising, not as a box."""
    label = (f'<div style="font-size:30px;font-weight:600;letter-spacing:.12em;text-transform:uppercase;color:#f2f2f2;'
             f'text-shadow:0 0 6px rgba(0,0,0,.8),0 2px 20px rgba(0,0,0,.6)">{e(text)}</div>')
    if not on_photo:  # on the flat ground the darkening would show as a darker block
        return f'<div style="align-self:flex-start;margin-bottom:22px">{label}</div>'
    return (f'<div style="align-self:stretch;margin:-120px -300px -398px;padding:120px 300px 420px;'
            f'background:linear-gradient(to bottom,rgba(0,0,0,0),rgba(0,0,0,.8) 120px,rgba(0,0,0,.8) 55%,rgba(0,0,0,0))">'
            f'{label}</div>')


def _logo_white(uri, h=120):
    """A licensed logo drawn white on the picture, no plate behind it."""
    from . import cards
    if not uri or not T.logo_on_field(uri):
        return ""
    w, lh = T.logo_size(T._aspect(uri) if uri.endswith(".svg") else T._raster_aspect(uri), h)
    uri, white = cards.flat_white(uri)
    return f'<img data-logo src="{uri}" style="display:block;width:{w}px;height:{lh}px;filter:{white}drop-shadow(0 4px 18px rgba(0,0,0,.5))">'


def _rows(items, size, num_size, gap, fill=False):
    """Numbered rows, hairline between. fill: each row takes an equal share of the column."""
    out = ""
    for i, h in items:
        out += (f'<div style="{"flex:1;" if fill else ""}display:grid;grid-template-columns:{int(num_size * 1.1)}px minmax(0,1fr);column-gap:18px;align-items:center;'
                f'padding:{gap}px 0;border-top:1px solid {HAIR}">'
                f'<span style="font-size:{num_size}px;font-weight:800;color:{MUTE};letter-spacing:-0.03em;line-height:1">{i}</span>'
                f'<span style="font-size:{size}px;font-weight:700;line-height:1.1;letter-spacing:-0.02em;text-wrap:pretty">{t(h)}</span></div>')
    return out


def story_list(title, headlines, label, foot=T.CTA_ARTICLES, lead_photo="", lead_credit="", kicker="Briefing", lead_kind=""):
    """A numbered list. With a lead photo it is the front page: the photo full bleed at the top, the lead big, the rest under it.
    lead_kind "person" says the photo is of a person (the post's photo_kind): a portrait runs full bleed, or the frame's width when it
    has too few pixels for that, with its head between the wordmark and y 900, above the rows; only when its head would not fit there
    is it set smaller, from y 330. Any other photo, tall or not, covers the frame and the rows lie on its fade. Without a photo the title is
    set large and the rows share the frame."""
    n = len(headlines)
    if lead_photo and n >= 3:
        lead, rest = headlines[0], list(enumerate(headlines[1:], 2))
        person = lead_kind == "person"
        small = person and storycover._tall(lead_photo)
        size = (34 if n >= 5 else 38) if small else (40 if n >= 5 else 44)
        lead_px = _fit(lead, ((50, 62), (75, 56), (999, 50))) if small else _fit(lead, ((50, 78), (75, 68), (999, 60)))
        body = (_kicker(kicker)
                + f'<div style="display:grid;grid-template-columns:{70 if small else 84}px minmax(0,1fr);column-gap:16px;align-items:baseline">'
                f'<span style="font-size:{62 if small else 76}px;font-weight:800;letter-spacing:-0.03em;line-height:1">1</span>'
                f'{_head(t(lead), lead_px, lh=1.04, track=-0.025)}</div>'
                f'<div style="margin-top:{22 if small else 34}px">{_rows(rest, size, 36 if small else 40, 12 if small else 17)}</div>')
        if n == 3 and lead_kind == "company" and not storycover._tall(lead_photo):
            # a building with its sign on it: cropped to a 9:16 sliver, SpaceX's headquarters was a wall of windows ("Last 12
            # hours", 22 Dec 2026). It runs across the top as in the company file, whole enough to be recognised. With
            # more rows the type starts too high for that, and the full-bleed crop shows more of the building
            band = storycover.band_layer(lead_photo, 1080, "company", top=130)
            if band:
                shade = ('<div style="position:absolute;left:0;right:0;top:0;height:560px;background:linear-gradient(to bottom,rgba(0,0,0,.72),'
                         'rgba(0,0,0,.62) 58%,rgba(0,0,0,0))"></div>')
                return stage(body, label=label, foot=foot, credit=lead_credit, extra=band + shade)
        return stage(body, label=label, foot=foot, photo=lead_photo, credit=lead_credit, top=330 if small else 120,
                     scale=0.66 if small else 1.0, kind="person" if person else None, roomy=True)
    size = 66 if n <= 3 else 54 if n == 4 else 46
    body = (_head(title, 132 if n <= 3 else 124, lh=0.98) + f'<div style="margin-top:40px;flex:1;display:flex;flex-direction:column">'
            f'{_rows(list(enumerate(headlines, 1)), size, 62, 0, fill=True)}</div>')
    return stage(body, label=label, foot=foot, align="flex-start")


def story_number(figure, headline, label, unit="", qualifier="", photo="", credit="", photo_kind=""):
    """One figure from a published post and its headline. A quantity carries its unit; a qualifier the headline puts before
    it ("Up to") stays, so the figure is never stated more firmly than the post stated it."""
    run = max((sum(0.6 if c.islower() else 0.75 for c in w) for w in figure.split()), default=0.75)
    size = min(380 if len(figure) <= 4 else 320, int(936 / run))
    pre = f'<div style="font-size:72px;font-weight:600;color:{DIM};line-height:1">{e(qualifier)}</div>' if qualifier else ""
    unit_html = f'<div style="font-size:110px;font-weight:800;line-height:1;margin-top:10px;letter-spacing:-0.03em">{e(unit)}</div>' if unit else ""
    fig = (pre + f'<div class="num" style="font-size:{size}px;font-weight:800;line-height:.86;letter-spacing:-0.055em;margin-top:{8 if qualifier else 0}px">{e(figure)}</div>' + unit_html)
    if photo and photo_kind == "person" and storycover._tall(photo):
        photo = ""  # the figure and the headline would lie over a face: a portrait never carries this frame
    head_size = _fit(headline, ((50, 72), (75, 64), (999, 56))) if photo else _fit(headline, ((50, 104), (75, 92), (999, 80)))
    if photo:
        body = _kicker("The number") + fig + _head(t(headline), head_size, top=48, weight=700, lh=1.08, track=-0.02)
        return stage(body, label=label, foot=T.CTA_ARTICLE, photo=photo, credit=credit, kind="person" if photo_kind == "person" else None)
    # no photo: the figure stands at the top of the column and the headline at its foot, so the frame is the figure
    return stage(f'{_kicker("The number", False)}{fig}<div style="flex:1"></div>{_head(t(headline), head_size, weight=700, lh=1.08, track=-0.02)}',
                 label=label, foot=T.CTA_ARTICLE, align="flex-start")


def story_numbers(rows, label):
    """The week in numbers: up to four figures, each with its headline. A row is (figure, headline, unit, qualifier)."""
    n = len(rows)
    fig, txt = (150, 46) if n <= 3 else (122, 40)
    items = ""
    for f, h, *extra in rows:
        u, q = (list(extra) + ["", ""])[:2]
        items += (f'<div style="flex:1;display:flex;flex-direction:column;justify-content:center;border-top:1px solid {HAIR}">'
                  f'<div class="num" style="font-size:{fig}px;font-weight:800;letter-spacing:-0.045em;line-height:1">'
                  + (f'<span style="font-size:{fig * 4 // 10}px;color:{DIM};letter-spacing:-0.02em">{e(q)} </span>' if q else "")
                  + e(f) + (f'<span style="font-size:{fig // 2}px;letter-spacing:-0.03em"> {e(u)}</span>' if u else "")
                  + f'</div><div style="margin-top:10px;font-size:{txt}px;font-weight:600;line-height:1.18;color:{DIM}">{t(h)}</div></div>')
    body = _head("The week<br>in numbers", 120, lh=0.98) + f'<div style="margin-top:36px;flex:1;display:flex;flex-direction:column">{items}</div>'
    return stage(body, label=label, foot=T.CTA_ARTICLES, align="flex-start")


def story_company(logo_uri, name, rows, label, photo="", credit="", logo_credit="", photo_kind=""):
    """Company file: the company's logo, its newest headline large and the two before it smaller, each with its date. The photo runs
    across the top at the frame's width and melts into black above the type. Covering all 1920 px it was cropped to a sliver of
    itself, and the crop with the most detail kept the windows of SpaceX's headquarters and lost the sign (the owner: "very bad",
    23 Dec 2026). A photo with too few pixels for the width leaves the frame to the type."""
    person = photo_kind == "person" and bool(photo) and storycover._tall(photo)
    band = (storycover.band_layer(photo, 820) if person else storycover.band_layer(photo, 980, photo_kind or "scene", top=130)) if photo else None
    lead_steps, row_steps = ((((55, 60), (80, 54), (999, 48)), ((60, 40), (999, 36))) if person else
                             (((45, 84), (65, 74), (90, 64), (999, 56)), ((60, 46), (85, 42), (999, 38))) if band else
                             (((45, 116), (65, 100), (90, 86), (999, 74)), ((60, 56), (85, 50), (999, 44))))
    (first_day, first), rest = rows[0], rows[1:]
    row_px = min((_fit(h, row_steps) for _, h in rest), default=0)  # one size for the older rows: two sizes read as a slip
    day = lambda d: f'<div class="num" style="font-size:28px;font-weight:600;color:{DIM}">{e(d)}</div>'  # noqa: E731
    lead = day(first_day) + _head(t(first), _fit(first, lead_steps), top=10, lh=1.04)
    older = "".join(f'<div style="margin-top:{26 if band else 40}px;padding-top:{22 if band else 36}px;border-top:1px solid {HAIR}">{day(d)}'
                    f'<div style="margin-top:6px;font-size:{row_px}px;font-weight:700;line-height:1.12;letter-spacing:-0.02em;text-wrap:balance">{t(h)}</div></div>'
                    for d, h in rest)
    logo = _logo_white(logo_uri, 96 if band else 130)
    mark = logo or _head(e(name), _fit(name, ((14, 96), (24, 76), (999, 60))), lh=1.0)
    credits = [c for c in (credit if band else "", logo_credit if logo else "") if c]
    if band:
        shade = ('<div style="position:absolute;left:0;right:0;top:0;height:560px;background:linear-gradient(to bottom,rgba(0,0,0,.72),rgba(0,0,0,.62) 58%,'
                 'rgba(0,0,0,0))"></div>')  # the wordmark and date read on any photo
        return stage(f'<div style="margin-bottom:44px">{mark}</div>{lead}{older}', label=label, foot=T.CTA_ARTICLES, credit=credits, extra=band + shade)
    return stage(f'{mark}<div style="flex:1"></div>{lead}{older}', label=label, foot=T.CTA_ARTICLES, credit=credits, align="flex-start")


def story_person(photo_uri, name, headline, credit, label):
    """In the news: the person of the day in a licensed portrait, full bleed, with the headline that put them there. The name
    is one line, so the block stays below the chin."""
    size = max(64, min(124, int(936 / (0.6 * max(len(name), 1)))))
    body = (_kicker("In the news")
            + f'<div style="font-size:{size}px;font-weight:800;line-height:1;letter-spacing:-0.03em;white-space:nowrap">{t(name)}</div>'
            + _head(t(headline), _fit(headline, ((55, 52), (80, 46), (999, 42))), color=DIM, top=22, weight=500, lh=1.14, track=-0.01))
    return stage(body, label=label, foot=T.CTA_ARTICLE, photo=photo_uri, credit=credit, top=330, kind="person", scale=0.86, roomy=True)


def story_today(logo_uris, label):
    """In the news today: the logos of the companies in today's headlines, white on the field, no tile behind them."""
    from . import cards
    logo_uris = logo_uris[:9] if len(logo_uris) >= 9 else logo_uris[:6] if len(logo_uris) >= 6 else logo_uris[:4]
    n = len(logo_uris)
    cols = 2 if n <= 4 else 3
    rows = -(-n // cols)
    cells = "".join(f'<div style="display:flex;align-items:center;justify-content:center;border-top:1px solid {HAIR};padding:20px">'
                    f'<img data-logo src="{u}" style="max-width:74%;max-height:58%;object-fit:contain;filter:{white}drop-shadow(0 0 0 transparent)"></div>'
                    for u, white in map(cards.flat_white, logo_uris))
    body = (_head("In the news<br>today", 132, lh=0.98) + f'<div style="margin-top:36px;flex:1;display:grid;grid-template-columns:repeat({cols},minmax(0,1fr));'
            f'grid-template-rows:repeat({rows},1fr)">{cells}</div>')
    return stage(body, label=label, foot=T.CTA_ARTICLES, align="flex-start")


def today_card(items, day_label, fmt="story"):
    """The day's four stories as one numbered frame (the story size of covers.today_card)."""
    longest = max((len(x) for x in items[:4]), default=0)
    size = 62 if longest <= 60 else 54 if longest <= 85 else 48
    rows = "".join(
        f'<div style="flex:1;display:grid;grid-template-columns:96px minmax(0,1fr);column-gap:22px;align-items:center;border-top:1px solid {HAIR}">'
        f'<span class="num" style="font-size:104px;font-weight:800;letter-spacing:-0.04em;line-height:1;color:{MUTE}">{i}</span>'
        f'<span style="font-size:{size}px;font-weight:700;line-height:1.1;letter-spacing:-0.02em;text-wrap:pretty">{t(x)}</span></div>'
        for i, x in enumerate(items[:4], 1))
    body = (_head("Today", 150, lh=0.96) + f'<div class="num" style="margin-top:8px;font-size:38px;font-weight:500;color:{DIM}">{e(day_label)}</div>'
            f'<div style="margin-top:34px;flex:1;display:flex;flex-direction:column">{rows}</div>')
    return stage(body, label="", foot=T.CTA_ARTICLES, align="flex-start")


# ---- quiz pairs ----------------------------------------------------------------------------------------------------------
BLANK = f'<span style="display:inline-block;min-width:220px;border-bottom:10px solid {WHITE}">&nbsp;</span>'
QA_FOOT_TOP = 1520


def _marked(headline, mark):
    """The headline with the filled-in value picked out: white on black reversed, as the lit option is."""
    m = re.search(rf"(?<![\w.,$€£]){re.escape(mark)}(?!\w)", headline, re.I) if mark else None
    if not m:
        return e(headline)
    return (f'{e(headline[:m.start()])}<span style="background:{WHITE};color:{FIELD};padding:0 10px;box-decoration-break:clone;'
            f'-webkit-box-decoration-break:clone">{e(m.group(0))}</span>{e(headline[m.end():])}')


def _slots(options, kind, photo):
    """(columns, cell height, option top) as templates._qa_slots, but beside a portrait the four names stand two by two, so the
    options take half the room and the face keeps its."""
    cols, cell_h, top = T._qa_slots(options, kind, photo)
    if photo:
        cols = 2
        rows = -(-len(options) // cols)
        top = QA_FOOT_TOP - 56 - (rows * cell_h + (rows - 1) * T.QA_OPT_GAP)
    return cols, cell_h, top


def _qa(options, label, *, title, prompt="", prompt_size=60, kind="text", photo="", credit="", chip="",
        right=None, figs=(), subs=(), kinds=(), cta=T.CTA_ANSWER, text_px=None):
    """One frame of a quiz pair. right=None is the question; an index is the answer with that option lit (reversed:
    white ground, black type, as the other rows go grey). Both frames come from the same slots, so swiping from the question to
    the answer lights an option in place."""
    cols, cell_h, _ = _slots(options, kind, photo)
    cell_w = (936 - (cols - 1) * 20) // cols
    px = text_px or T._fit_px(options, cell_w - 64 - 90, 92 if kind == "bigger" else 58 if cols == 1 else 56)
    rows = -(-len(options) // cols)
    opt_h = rows * cell_h + (rows - 1) * T.QA_OPT_GAP
    opt_top = QA_FOOT_TOP - 50 - opt_h
    cells = ""
    for i, o in enumerate(options):
        on = right == i
        look = f"background:{WHITE};color:{FIELD}" if on else f"color:{MUTE if right is not None else WHITE};background:rgba(10,10,11,.55)"
        x, y = (i % cols) * (cell_w + 20), (i // cols) * (cell_h + T.QA_OPT_GAP)
        sub_c = "#444" if on else MUTE
        fig = (f'<span class="num" style="position:absolute;right:32px;top:30px;font-size:72px;font-weight:800;letter-spacing:-0.03em">{e(figs[i])}</span>'
               if right is not None and i < len(figs) and figs[i] else "")
        sub = (f'<div style="position:absolute;left:32px;right:32px;bottom:26px;font-size:34px;font-weight:600;line-height:1.2;color:{sub_c};'
               f'white-space:nowrap">{e(subs[i])}</div>' if right is not None and i < len(subs) and subs[i]
               and len(subs[i]) * 34 * 0.5 <= cell_w - 64 else "")
        kind_l = (f'<div style="margin-top:12px;font-size:44px;font-weight:600;color:{sub_c}">{e(kinds[i])}</div>'
                  if i < len(kinds) and kinds[i] else "")
        if kind == "bigger":
            inner = (f'<div style="font-size:64px;font-weight:800;line-height:1;color:{FIELD if on else MUTE}">{"AB"[i]}</div>'
                     f'<div style="margin-top:22px;white-space:nowrap"><span data-t style="font-size:{px}px;font-weight:800;line-height:1;letter-spacing:-0.03em">{e(o)}</span></div>'
                     f'{kind_l}{fig}{sub}')
            pad = "28px 32px"
        else:
            inner = (f'<span style="font-size:{max(px - 6, 34)}px;font-weight:800;width:62px;flex:none;color:{FIELD if on else MUTE}">{"ABCD"[i]}</span>'
                     f'<span data-t style="font-size:{px}px;font-weight:700;letter-spacing:-0.02em;white-space:nowrap">{e(o)}</span>')
            pad = "0 32px"
        flex = "" if kind == "bigger" else "display:flex;align-items:center;gap:20px;"
        cells += (f'<div data-opt="{"ABCD"[i]}"{" data-on" if on else ""} data-box style="position:absolute;left:{x}px;top:{y}px;width:{cell_w}px;'
                  f'height:{cell_h}px;{flex}padding:{pad};border:2px solid {WHITE if right is None or on else "rgba(255,255,255,.35)"};{look}">{inner}</div>')
    title_h = 116 if photo else 280
    slot = 200 if photo else max(round(prompt_size * 1.16), opt_top - 44 - 40 - title_h - TOP)
    title_top = opt_top - 44 - slot - 40 - title_h if not photo else TOP
    p_top = (opt_top - 44 - slot) if photo else title_top + title_h + 40  # beside a portrait the prompt sits under the chin, above the options
    title_html = (f'<div data-slot="title" style="position:absolute;left:{SIDE}px;right:{SIDE}px;top:{title_top}px;height:{title_h}px;'
                  f'display:flex;align-items:flex-end;justify-content:space-between;gap:24px">'
                  f'<div style="font-size:{104 if photo else 136}px;font-weight:800;line-height:1;letter-spacing:-0.035em">{title}</div>{chip}</div>')
    cred = re.sub(r"\s+https?://[^\s,]+", "", credit or "")
    cred = T.entities.edited(T.entities.clean_credit(cred)) if cred else ""
    prompt_html = (f'<div data-slot="prompt" style="position:absolute;left:{SIDE}px;right:{SIDE}px;top:{p_top}px;height:{opt_top - 44 - p_top}px;'
                   f'display:flex;flex-direction:column;justify-content:flex-end">'
                   f'<div style="font-size:{prompt_size}px;font-weight:700;line-height:1.16;letter-spacing:-0.02em;color:{WHITE if right is None else DIM};'
                   f'text-wrap:balance">{prompt}</div></div>')
    layer = ""
    washes = ""
    if photo:
        # the portrait is set from under the title (a quiz title never sits on the face); the fade carries it down to the options
        layer = storycover.photo_layer(photo, None, 380, 1.0, "person", 0.6)
        washes = ('<div style="position:absolute;left:0;right:0;top:0;height:560px;background:linear-gradient(to bottom,rgba(0,0,0,.7),rgba(0,0,0,0))"></div>'
                  f'<div style="position:absolute;left:0;right:0;top:{opt_top - 330}px;bottom:0;background:linear-gradient(to bottom,rgba(0,0,0,0),'
                  'rgba(0,0,0,.82) 40%,rgba(0,0,0,.9))"></div>')
    foot = (f'<div data-slot="foot" style="position:absolute;left:{SIDE}px;right:{SIDE}px;top:{QA_FOOT_TOP}px">'
            + (f'<div data-credit style="{"visibility:hidden;" if storycover.hide_free(cred) else ""}font-size:22px;line-height:1.3;color:{MUTE};margin-bottom:12px">{e(cred)}</div>' if cred else "")
            + f'<div style="display:flex;justify-content:space-between;font-size:30px;font-weight:700;color:{DIM}"><span>{e(cta)}</span>'
            f'<span style="font-size:26px;font-weight:600">boardread.news</span></div></div>')
    return T.head() + f"""
<div class="story" style="position:relative;width:1080px;height:1920px;overflow:hidden;background:{FIELD};color:{WHITE};{FRANKLIN}">
{layer}{washes}
<div data-text style="position:absolute;left:{SIDE}px;top:{storycover.WORDMARK_TOP}px;font-weight:800;font-size:58px;letter-spacing:-0.03em;line-height:1">boardread.</div>
<div class="num" data-text style="position:absolute;right:{SIDE}px;top:{storycover.WORDMARK_TOP + 14}px;font-size:34px;font-weight:600;color:{DIM}">{e(label)}</div>
{title_html}{prompt_html}
<div data-slot="options" style="position:absolute;left:{SIDE}px;top:{opt_top}px;width:936px">{cells}</div>
{foot}
</div></body></html>"""


def quiz_pair(title, options, right, label, *, hint="", headline="", mark="", kind="text", photo="", q_credit="", a_credit="",
              logo_uri="", figs=(), subs=(), kinds=()):
    """(question, answer) for one quiz, from one set of slots. hint is the question's headline with ___ for the gap;
    headline and mark are the answer's full headline and the value picked out in it."""
    cols, cell_h, opt_top = _slots(options, kind, photo)
    from . import feedlayouts as FL
    room = opt_top - 44 - T.QA_PROMPT_GAP - T.QA_TITLE_H - T.QA_TITLE_TOP
    size = (44 if photo else FL.fill_size(max(hint, headline, key=len), 936, room, lh=1.16, top=104, floor=52)) if (hint or headline) else 60
    px = T._fit_px(options, (936 - (cols - 1) * 20) // cols - 64 - 90, 92 if kind == "bigger" else 58 if cols == 1 else 56)
    size = int(size * 0.9) if not photo else size  # the prompt sits in a slot a line shorter than the old one
    common = dict(prompt_size=size, kind=kind, photo=photo, figs=figs, subs=subs, kinds=kinds, text_px=px)
    # a possessive or a comma stays on the blank's line: "___'s $300 million" never starts a line with "'s"
    q = _qa(options, label, title=title, prompt=re.sub(r"___(\S*)", lambda m: f'<span style="white-space:nowrap">{BLANK}{m.group(1)}</span>', e(hint)), credit=q_credit, **common)
    chip = _logo_white(logo_uri, 64) if logo_uri else ""
    title_a = f'<span style="white-space:nowrap">Answer {"ABCD"[right]}</span>'
    if kind == "bigger" and len(figs) == 2 and len(options) == 2:
        title_a = f'<span data-result style="font-size:0.62em;line-height:1.06;letter-spacing:-0.01em;display:block">{T.bigger_result(options, right, figs, kinds)}</span>'
    a = _qa(options, label, title=title_a, prompt=_marked(headline, mark), credit=a_credit, chip=chip, right=right, cta=T.CTA_ARTICLE, **common)
    return q, a


def story_quiz(hint, label, options=(), title="Guess the<br>company"):
    return quiz_pair(title, list(options), 0, label, hint=hint)[0]


def story_whois(photo_uri, label, options, credit=""):
    return quiz_pair("Who is this?", list(options), 0, label, kind="photo", photo=photo_uri, q_credit=credit)[0]


def story_bigger(kind, a, b, label):
    return quiz_pair("Which is<br>bigger?", [a[0], b[0]], 0, label, kind="bigger", kinds=[kind, kind])[0]


def story_answer(letter, options, label, headline="", mark="", logo_uri="", photo_uri="", credit=""):
    texts = [o if isinstance(o, str) else o[0] for o in options]
    figs = [("" if isinstance(o, str) else (tuple(o) + ("", ""))[1]) for o in options]
    subs = [("" if isinstance(o, str) else (tuple(o) + ("", ""))[2]) for o in options]
    kind = "bigger" if any(figs) else "photo" if photo_uri else "text"
    return quiz_pair("", texts, "ABCD".index(letter), label, headline=headline, mark=mark, kind=kind, photo=photo_uri,
                     a_credit=credit, logo_uri=logo_uri, figs=figs, subs=subs)[1]


# ---- data frames ---------------------------------------------------------------------------------------------------------
def _move_color(move):
    m = (move or "").lstrip()
    return UP if m.startswith(("▲", "Up")) else DOWN if m.startswith(("▼", "Down")) else MUTE


def story_markets(title, rows, label, source, more=False):
    """Markets close: official prints only, one row each (name, value, move, date). The rows share the frame. more: the name of the
    next frame ("Rates", "Rates and energy"), which the foot promises; False when there is none."""
    items = "".join(f'<div style="flex:1;display:grid;grid-template-columns:minmax(0,1fr) auto;column-gap:32px;align-items:center;border-top:1px solid {HAIR}">'
                    f'<div><div style="font-size:54px;font-weight:800;letter-spacing:-0.03em;line-height:1.05">{e(n)}</div>'
                    + (f'<div class="num" style="margin-top:4px;font-size:32px;font-weight:500;color:{MUTE}">{e(d)}</div>' if d else "")
                    + f'</div><div style="text-align:right;white-space:nowrap"><div class="num" style="font-size:70px;font-weight:800;letter-spacing:-0.04em;line-height:1">{e(v)}</div>'
                    f'<div class="num" data-move style="margin-top:6px;font-size:36px;font-weight:700;color:{_move_color(c)}">{e(c)}</div></div></div>'
                    for n, v, c, d in rows)
    body = (_head(e(title), 112, lh=0.98) + f'<div style="margin-top:36px;flex:1;display:flex;flex-direction:column">{items}</div>'
            f'<div data-credit style="margin-top:24px;font-size:26px;line-height:1.3;color:{MUTE}">{e(source)}</div>')
    return stage(body, label=label, foot=f"{more} next" if isinstance(more, str) and more else "Rates and energy next" if more else "More numbers: link in bio", align="flex-start")


def story_chart(name, pts, first, last, move, span, label, source):
    """One series over its last months: the name, the move in words, the line, the first and last values under its ends."""
    body = (_head(e(name), 124, lh=1.0)
            + f'<div data-move style="margin-top:18px;font-size:54px;font-weight:700;line-height:1.1;letter-spacing:-0.02em;color:{_move_color(move)}">{e(move)}</div>'
            f'<div style="flex:1;min-height:40px;display:flex;align-items:center">{T._chart_svg(pts, 936, 760, ink=WHITE, rule=MUTE, halo=FIELD)}</div>'
            f'<div class="num" style="display:flex;justify-content:space-between;font-size:36px;font-weight:700;color:{MUTE}">'
            f'<span>{e(first)}</span><span style="color:{WHITE}">{e(last)}</span></div>'
            f'<div data-credit style="margin-top:22px;font-size:26px;line-height:1.3;color:{MUTE}">{e(source)}</div>')
    return stage(body, label=label, foot="More numbers: link in bio", align="flex-start")


def story_follow(handle, line, label):
    body = (_head(e(handle), 150, lh=1.0)
            + _head(e(line), 112, color=DIM, top=56, weight=600, lh=1.04, track=-0.025)
            + f'<div style="margin-top:72px;font-size:54px;font-weight:500;line-height:1.24;color:{MUTE}">Written with AI from the reports of named newsrooms, with a link to each one.</div>')
    return stage(body, label=label, foot="Tap the name above to follow", align="center")


def story_games(rows, label, link):
    """Today's games: each game's name and puzzle number, then where to play. No hint of any answer."""
    items = "".join(f'<div style="flex:1;display:flex;justify-content:space-between;align-items:center;border-top:1px solid {HAIR}">'
                    f'<span style="font-size:92px;font-weight:800;letter-spacing:-0.035em">{e(n)}</span>'
                    f'<span class="num" style="font-size:56px;font-weight:600;color:{MUTE}">{e(no)}</span></div>' for n, no in rows)
    body = (_head("Today&rsquo;s<br>games", 164, lh=0.96) + f'<div style="margin-top:44px;flex:1;display:flex;flex-direction:column">{items}</div>'
            f'<div style="margin-top:30px;font-size:56px;font-weight:700;letter-spacing:-0.02em;color:{DIM}">{e(link)}</div>')
    return stage(body, label=label, foot="Updated daily", align="flex-start")


EXPORTS = ("story_list", "story_number", "story_numbers", "story_company", "story_person", "story_today", "story_markets",
           "story_chart", "story_follow", "story_games", "story_quiz", "story_whois", "story_bigger", "story_answer", "quiz_pair", "_qa")
