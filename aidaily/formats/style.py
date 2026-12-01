"""The look of the format carousels: dark, calm, legible at grid size.

Decision 2026-12-01 (boardread/competitor-grid-study, addendum): the calm system of The Rundown AI and TNW, not the
tabloid one. A near-black ground, a small letter-spaced accent kicker naming the format, a white sentence-case headline
in a medium-bold sans, a tiny brand mark top-left, no all-caps headline, at most one accent word or figure per slide.

ACCENT is the one colour of the formats. templates.py has none (brand v2 is black and white); when the cover redesign
fixes the brand accent, change ACCENT here and nothing else.

Every slide is a 1080x1350 page that the visual gate (gate.py) measures: text inside the canvas, nothing under the
Instagram counter (top right, 120 px), credits at 22 px or more, no empty band deeper than 15 % of the canvas.
"""
from .. import templates as T

INK = "#0C0E11"          # the ground
INK_2 = "#161A20"        # a raised row
RULE = "#2A303A"
TEXT = "#F4F5F7"
MUTED = "#A3ABB8"        # 7.9:1 on INK
ACCENT = "#F2B84B"       # amber: not apexround's green or red, not technology's blue
W, H = 1080, 1350
PAD = 84


def head():
    return (f'<!doctype html><html lang="en"><head><meta charset="utf-8"><link href="{T.FONTS}" rel="stylesheet">'
            "<style>body{margin:0;background:" + INK + "}*{box-sizing:border-box}h1,h2{text-wrap:balance;margin:0}"
            "body{overflow-wrap:break-word}.num{font-variant-numeric:tabular-nums}</style></head><body>")


def kicker(label, extra=""):
    """The small spaced accent label. Uppercase by design: it is a label, never a headline."""
    tail = f'<span style="color:{MUTED};letter-spacing:0.02em;text-transform:none;font-weight:500"> {T.e(extra)}</span>' if extra else ""
    return (f'<div style="font-size:29px;font-weight:700;letter-spacing:0.18em;text-transform:uppercase;color:{ACCENT}">'
            f'{T.e(label)}{tail}</div>')


GHOST = "#2B313C"   # a large faint glyph: contrast enough for the gate's dead-space test, quiet enough to read as texture


def ghost(text):
    """The free space of a spread slide, filled by one large faint glyph (a step number, a tick, a quote mark) that
    scales with the space (container query units), so it never overflows into the blocks around it. Pass "" for a
    plain flexible gap."""
    if not text:
        return '<div style="flex:1;min-height:0"></div>'
    return (f'<div style="flex:1;min-height:0;position:relative;container-type:size"><div style="position:absolute;inset:0;display:flex;'
            f'align-items:center;justify-content:flex-end;font-size:min(96cqh,460px);font-weight:800;line-height:1;letter-spacing:-0.04em;'
            f'color:{GHOST}">{T.e(text)}</div></div>')


MID = ghost("")


def shell(inner, foot="", brand=T.BRAND, spread=False):
    """One slide: brand mark top-left (clear of the counter), the content, a foot with the domain."""
    return head() + f"""
<div style="width:{W}px;height:{H}px;padding:64px {PAD}px 60px;background:{INK};color:{TEXT};font-family:'Libre Franklin',sans-serif;display:flex;flex-direction:column">
<div style="font-size:32px;font-weight:800;letter-spacing:{T.TRACK};min-height:44px">{T.e(brand['name'])}</div>
<div style="flex:1;display:flex;flex-direction:column;justify-content:{'flex-start' if spread else 'center'};padding:{'44px' if spread else '28px'} 0 20px">{inner}</div>
<div style="display:flex;justify-content:space-between;align-items:baseline;border-top:2px solid {RULE};padding-top:22px;font-size:24px;color:{MUTED}">
<span>{T.e(foot)}</span><span>{T.e(T.domain())}</span></div>
</div></body></html>"""


def headline(text, size=84, weight=700, color=TEXT, margin=26):
    return (f'<h1 style="margin-top:{margin}px;font-size:{size}px;font-weight:{weight};line-height:1.1;letter-spacing:-0.025em;color:{color}">'
            f'{T.t(text)}</h1>')


def small(text, size=34, color=MUTED, margin=28, weight=500):
    return f'<div style="margin-top:{margin}px;font-size:{size}px;font-weight:{weight};line-height:1.35;color:{color}">{T.t(text)}</div>'


def credit(text, margin=28, size=24):
    """The source line: a data-credit element, which the gate requires to be 22 px or more."""
    return f'<div data-credit style="margin-top:{margin}px;font-size:{size}px;line-height:1.4;color:{MUTED}">{T.t(text)}</div>'
