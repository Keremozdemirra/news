"""The look of the format carousels, in post design v3 (templates.py, cards.py): the grey field, ink type, Newsreader for
every headline, quote and figure, Libre Franklin for labels and rows, the wordmark on its black tab top-left, one ink
line above the foot. No accent colour, no ghost glyph, no callout box: what a slide sets apart, it sets apart by size.

(Until 2 Dec 2026 these were dark slides with an accent kicker, the calm system of The Rundown AI and TNW; the owner
called the yellow ones machine-made, and every card now shares the covers' system.)

The names below are the dark system's, kept so the format modules read as before: INK is the ground, TEXT the type.

Every slide is a 1080x1350 page that the visual gate (gate.py) measures: text inside the canvas, nothing under the
Instagram counter (top right, 120 px), credits at 22 px or more, no empty band deeper than 15 % of the canvas. A slide's
headline is grown in the browser until its slide is full (feedlayouts.FIT), which is what keeps the band away.
"""
import re

from .. import templates as T

INK = T.FIELD            # the ground
INK_2 = "#F0F0F0"        # a raised row: a tint of the paper it lies on
RULE = T.LINE
TEXT = T.BLACK
MUTED = T.GREY           # 5.0:1 on the field, 6.9:1 on paper
ACCENT = T.BLACK         # the system has no accent: the one figure or word a slide leads with is ink like the rest
W, H = 1080, 1350
PAD = 72


def head():
    return T.head().replace("<body>", f'<body style="background:{INK}">')


def kicker(label, extra=""):
    """The format's name as a plain label in ink, with the date or the step beside it in grey."""
    tail = f'<span style="color:{MUTED};font-weight:500"> {T.e(extra)}</span>' if extra else ""
    return f'<div data-text data-kick style="font-size:26px;font-weight:700;letter-spacing:-0.005em">{T.e(label)}{tail}</div>'


def ghost(text):
    """The free space of a spread slide: a plain flexible gap. (It held a large faint glyph in the dark system; the
    headline now grows into the space instead.)"""
    return '<div style="flex:1;min-height:0"></div>'


MID = ghost("")
KICK = re.compile(r"<div data-text data-kick .*?</div>", re.S)


def shell(inner, foot="", brand=T.BRAND, spread=False):
    """One slide: the tab top-left (clear of the counter), the content, the line, a foot with the domain."""
    from .. import feedlayouts as FL
    # the slide's label stands beside the tab, on the head row every other slide of the desk has (templates.dk_head)
    label = KICK.search(inner)
    if label:
        inner = inner[:label.start()] + inner[label.end():]
    return head() + f"""
<div style="width:{W}px;height:{H}px;padding:64px {PAD}px 64px;background:{INK};color:{TEXT};font-family:{T.SANS};display:flex;flex-direction:column;overflow:hidden">
<div style="min-height:52px;flex:none;display:flex;align-items:center;gap:22px"><span class="tab" data-text>{T.e(brand['name'])}</span>{label.group(0) if label else ""}</div>
<div data-col style="flex:1;min-height:0;display:flex;flex-direction:column;justify-content:{'flex-start' if spread else 'center'};padding:{'40px' if spread else '28px'} 0 20px">{inner}</div>
{T.rule(PAD)}
<div style="display:flex;justify-content:space-between;align-items:baseline;padding-top:22px;font-size:24px;color:{MUTED};flex:none">
<span>{T.e(foot)}</span><span>{T.e(T.domain())}</span></div>
</div>{FL.FIT}</body></html>"""


def headline(text, size=84, weight=700, color=TEXT, margin=26):
    """A slide's headline in Newsreader. `size` is where it starts; the browser grows it until the slide's column is
    full, to 2.2 times that at most: the headline takes the room a ghost glyph used to fill, and a cap of 1.5 left a
    third of a sparse slide empty."""
    return (f'<h1 class="serif" data-text data-fill data-max="{round(size * 2.2)}" data-lines="7" style="margin-top:{margin}px;font-size:{size}px;'
            f'font-weight:600;line-height:1.07;letter-spacing:{T.HEAD_TRACK};color:{color}">{T.t(text)}</h1>')


def small(text, size=34, color=MUTED, margin=28, weight=500):
    return f'<div style="margin-top:{margin}px;font-size:{size}px;font-weight:{weight};line-height:1.35;color:{color}">{T.t(text)}</div>'


def credit(text, margin=28, size=24):
    """The source line: a data-credit element, which the gate requires to be 22 px or more."""
    return f'<div data-credit style="margin-top:{margin}px;font-size:{size}px;line-height:1.4;color:{MUTED}">{T.t(text)}</div>'
