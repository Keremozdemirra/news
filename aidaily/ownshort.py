"""One element of our own in every Short (E042): two bars against the figure before, or a market
series against its own last readings. The two that listed newsrooms (who reported it and when, what each added) are gone: no
picture names the sources, the description does (owner, 10 Dec 2026).

YouTube's inauthentic-content rule asks for something the channel made, not a slideshow of a headline. Each element
is drawn here from data the desk already holds, and adds no claim the story page does not carry:

  compare   a primary-source fact from enrich ("$96.22 billion ... against $46.74 billion a year earlier") drawn as two
            bars. Both figures are read from the published fact's own text; the source is the fact's own label.
  history   the story is about a market series the desk keeps (Brent, the 10-year yield, the yen ...): the last 90
            readings of that series as one line, its low and high; the publisher goes in the description (source_of).

element(post) picks one by the data the story has, in that order, and says why. add() puts it into a Short's plan
right after the opening claim, so the claim stays frame 0 (shortforms, 2026-11-30) and the element is the second beat.
Standard library only. The switch is growth.shorts_own_element (shorts.py reads it).
"""
import re
from datetime import datetime

from . import reelcard as RC
from . import shortforms as SF
from . import templates as T

BAR_SECONDS, HISTORY_SECONDS = 5.5, 6.0
HISTORY_POINTS = 90
FRESH_DAYS = 6  # a series whose last reading is older than this says nothing about today's story
INK, MUTED = T.TEXT, T.GREY  # the second series and secondary text are the one grey; the plate or the field is the ground

# the story's own words that point at one of the desk's market series; headline and dek only (a passing mention in the
# body is not the story). Monthly series (gold, silver) are left out: a month's average is not a day's move.
SERIES_WORDS = (
    ("brent", r"\bbrent\b|\boil prices?\b|\bcrude\b"),
    ("wti", r"\bWTI\b|west texas"),
    ("ust10", r"10-year (?:u\.s\. )?(?:treasury|yield|note|bond)|ten-year (?:treasury|yield)|10-year"),
    ("ust2", r"2-year (?:u\.s\. )?(?:treasury|yield|note)"),
    ("usdjpy", r"\byen\b|USD/JPY|dollar-yen"),
    ("eurusd", r"EUR/USD|euro-dollar"),
    ("gbpusd", r"\bsterling\b|GBP/USD"),
    ("usdcny", r"\byuan\b|renminbi"),
    ("gasoline", r"gasoline prices?|petrol prices?|gas prices?"),
    ("henryhub", r"natural gas prices?|Henry Hub"),
)
NAMES = {"ust10": "10-year Treasury yield", "ust2": "2-year Treasury yield", "brent": "Brent crude", "wti": "WTI crude"}

# an amount: a currency sign, a percent or a scale word makes a number a figure, so a date or a count never is one
AMOUNT = re.compile(r"(?P<cur>[$€£¥])\s?(?P<n>\d[\d,]*(?:\.\d+)?)\s?(?P<unit>billion|million|trillion|bn|m\b|k\b)?"
                    r"|(?P<n2>\d[\d,]*(?:\.\d+)?)\s?(?P<unit2>%|percent|billion|million|trillion|bn\b)", re.I)
LINK = re.compile(r"\b(?:against|compared with|up from|down from|from|versus|vs\.?)\b", re.I)


def _num(m):
    raw = m.group("n") or m.group("n2")
    return float(raw.replace(",", ""))


def _scale(unit):
    return {"bn": 1e9, "billion": 1e9, "million": 1e6, "m": 1e6, "trillion": 1e12, "k": 1e3}.get((unit or "").lower(), 1.0)


def _tidy(s, cap=26):
    s = re.sub(r"^(?:for|in|at|during|the)\s+(?:the\s+)?", "", s.strip(" ,.;"), flags=re.I)
    s = re.sub(r"\s+", " ", s)
    return (s[:1].upper() + s[1:]) if len(s) <= cap else ""


def comparison(text):
    """(rows, ok) from one fact sentence: two amounts of the same kind joined by 'against' or 'from', as
    [(label, shown, value)] now first. Labels come from the words around the amounts; both amounts are printed as the
    sentence prints them. None when the sentence does not hold such a pair."""
    link = LINK.search(text)
    if not link:
        return None
    before = [m for m in AMOUNT.finditer(text) if m.end() <= link.start()]
    after = [m for m in AMOUNT.finditer(text) if m.start() >= link.end()]
    if not before or not after:
        return None
    a, b = before[-1], after[0]
    unit_a = (a.group("unit") or a.group("unit2") or "").lower()
    unit_b = (b.group("unit") or b.group("unit2") or "").lower()
    if (a.group("cur") or "") != (b.group("cur") or "") or _scale(unit_a) != _scale(unit_b) or unit_a.startswith("%") != unit_b.startswith("%"):
        return None
    va, vb = _num(a) * _scale(unit_a), _num(b) * _scale(unit_b)
    if va <= 0 or vb <= 0:
        return None
    # the label of the second is what follows it up to the next break ("a year earlier", "in September 2026"); the
    # first's is what follows it up to the link word ("in October 2026", "for the quarter")
    tail_b = re.split(r"[.;,]|\b(?:and|while|as|but)\b", text[b.end():], maxsplit=1)[0]
    tail_a = text[a.end():link.start()]
    lab_b = _tidy(tail_b) or "Before"
    lab_a = _tidy(re.split(r"[,;]|\b(?:in its|in the|filed|reported)\b", tail_a, maxsplit=1)[0]) or "Latest"
    if lab_a.lower() == lab_b.lower():
        return None
    return [(lab_a, a.group(0).strip(), va), (lab_b, b.group(0).strip(), vb)]


def compare_of(post):
    """The first primary-source fact that holds a figure against an earlier one: (rows, fact)."""
    for fact in post.get("context") or []:
        rows = comparison(fact.get("text", ""))
        if rows:
            return rows, fact
    return None


def history_of(post, markets):
    """(key, points) of the market series the story is about, with a fresh last reading, or None."""
    from . import desk
    from . import markets as M
    head = f"{post['headlines'][0]} {post.get('dek', '')}"
    series = (markets or {}).get("series", {})
    today = desk.now().date()
    for key, words in SERIES_WORDS:
        if key not in M.SERIES or M.SERIES[key][3] == "wb" or not re.search(words, head, re.I):
            continue
        pts = series.get(key) or []
        if len(pts) < 30:
            continue
        if (today - datetime.fromisoformat(pts[-1][0]).date()).days > FRESH_DAYS:
            continue
        return key, pts[-HISTORY_POINTS:]
    return None


def element(post, markets=None):
    """{"kind", "why", "data"} for the element this story can carry, or None: the fact's own comparison first, then the series."""
    if (c := compare_of(post)):
        return {"kind": "compare", "why": f"fact: {c[1].get('label', '')}", "data": c}
    if markets is None:
        markets = _markets()
    if (h := history_of(post, markets)):
        return {"kind": "history", "why": f"series {h[0]}", "data": h}
    return None


_MARKETS = []


def _markets():
    if not _MARKETS:
        from . import markets as M
        try:
            _MARKETS.append(M.load(live=False))
        except Exception:  # noqa: BLE001  no markets file: the chart kinds that need it are simply not offered
            _MARKETS.append(None)
    return _MARKETS[0]


# ---- drawing ---------------------------------------------------------------------------------------------------

def _panel(title, inner, foot=""):
    """A titled block: the label, the content, the foot. It sits on the beat's plate or on the field, so it has no ground of
    its own."""
    foot = (f'<div style="margin-top:16px;font-size:30px;font-weight:600;color:{MUTED};line-height:1.25">{T.e(foot)}</div>' if foot else "")
    return (f'<div style="width:100%">'
            f'<div style="font-size:30px;font-weight:700;letter-spacing:-0.005em;color:{T.TEXT};'
            f'margin-bottom:20px">{T.e(title)}</div>{inner}{foot}</div>')


def _fit_px(text, room, max_px, em):
    """The largest font size, at most max_px and at least 24, at which `text` (em = its width in font sizes per
    character, measured high) stays inside `room` px."""
    return max(24, min(max_px, int(room / (em * max(len(text), 1)))))


def _two_lines(text, limit=13):
    """`text` as one line, or two split at the space nearest the middle when it is longer than `limit` characters: a bar
    is 250 px wide, and a label of 26 characters centred on it ran past the right edge of the text box."""
    if len(text) <= limit or " " not in text:
        return [text]
    cut = min((i for i, c in enumerate(text) if c == " "), key=lambda i: abs(i - len(text) / 2))
    return [text[:cut], text[cut + 1:]]


def bars_svg(rows, w=688, h=330):
    """Two bars from zero, the newer in ink and the older in grey, with the figure above each and its label below, in
    one or two lines. Each text is centred on its bar and sized so it ends inside the svg: the plate's inner width is 688 px, and
    "$96.22 billion" at 52 px, centred on a 250 px bar, ran out past both (gate refusal, 30 Nov 2026). The figures take
    the unit short ("$96.22B")."""
    top = max(v for _, _, v in rows)
    bw, gap = 250, w - 2 * 250
    labels = [_two_lines(lab) for lab, _, _ in rows]
    n_lines = max(len(x) for x in labels)
    base = h - 14 - 40 * n_lines
    out = [f'<svg width="{w}" height="{h}" viewBox="0 0 {w} {h}" style="display:block">']
    for i, ((lab, shown, v), parts) in enumerate(zip(rows, labels)):
        x = i * (bw + gap)
        bh = max(14, (base - 70) * v / top)
        out.append(f'<rect x="{x}" y="{base - bh:.1f}" width="{bw}" height="{bh:.1f}" fill="{INK if i == 0 else MUTED}"/>')
        shown = T.short_figure(shown)
        room = 2 * min(x + bw / 2, w - (x + bw / 2)) - 8  # a centred text may grow to the nearer edge of the svg
        out.append(f'<text x="{x + bw / 2}" y="{base - bh - 12:.1f}" fill="{INK}" font-size="{_fit_px(shown, room, 56, 0.6)}" '
                   f'font-weight="800" font-family="Libre Franklin" text-anchor="middle">{T.e(shown)}</text>')
        size = _fit_px(max(parts, key=len), room, 30, 0.6)
        for j, part in enumerate(parts):
            out.append(f'<text x="{x + bw / 2}" y="{base + 6 + 36 * (j + 1)}" fill="{MUTED}" font-size="{size}" font-weight="600" '
                       f'font-family="Libre Franklin" text-anchor="middle">{T.e(part)}</text>')
    out.append(f'<line x1="0" y1="{base}" x2="{w}" y2="{base}" stroke="{INK}" stroke-width="3"/></svg>')
    return "".join(out)


def history_html(key, pts):
    from . import markets as M
    name = NAMES.get(key, M.SERIES[key][0])
    vals = [v for _, v in pts]
    lo, hi = min(vals), max(vals)
    head = (f'<div style="display:flex;justify-content:space-between;align-items:baseline;margin-bottom:6px">'
            f'<span style="font-size:40px;font-weight:700">{T.e(name)}</span>'
            f'<span class="hd num" style="font-size:56px;font-weight:800;letter-spacing:-0.02em">{T.e(M.fmt(key, vals[-1]))}</span></div>')
    chart = SF.chart_svg(pts, 688, 150)
    return _panel(f"Last {len(pts)} readings", head + chart,
                  f"Low {M.fmt(key, lo)} · High {M.fmt(key, hi)}")


def source_of(el):
    """The description's line for a series that is drawn ("Data: U.S. Department of the Treasury."), "" for anything else."""
    from . import markets as M
    return M.SRC_OF.get(M.SERIES[el["data"][0]][3], "").replace("Source: ", "Data: ") if el and el["kind"] == "history" else ""


def compare_html(rows, fact):
    return _panel("Against its own past", bars_svg(rows), f"{fact.get('label', '')}".strip())


def html_of(el):
    k, d = el["kind"], el["data"]
    if k == "compare":
        return compare_html(*d)
    return history_html(*d)


SECONDS = {"compare": BAR_SECONDS, "history": HISTORY_SECONDS}


# ---- the plan --------------------------------------------------------------------------------------------------

def add(plan, post, layout, markets=None):
    """(plan, element kind or None). The element goes in as the second beat, after the opening claim. Trailing text
    beats are dropped to keep the Short inside SF.MAX_SECONDS; a narrated plan (its beats follow the voice), a plan
    that still would not fit, or a story with no element comes back unchanged."""
    el = element(post, markets)
    if not el or getattr(plan, "cues", ()):
        return plan, None
    pages, total = plan
    base, end = pages[0], pages[-1]
    if base[3] != "base" or end[3] != "end":
        return plan, None
    beats = []  # [(seconds, [html])]: the text pages that start together are one beat
    for h, a, b, k in pages[1:-1]:
        if k != "text" or b is None:
            return plan, None
        if beats and beats[-1][0] == a:
            beats[-1][2].append(h)
        else:
            beats.append((a, b - a, [h]))
    if not beats:
        return plan, None
    end_len = total - end[1]
    beats = [(d, hs) for _, d, hs in beats]
    beats.insert(1, (SECONDS[el["kind"]], [RC.page(layout, html_of(el))]))
    while sum(d for d, _ in beats) + end_len > SF.MAX_SECONDS and len(beats) > 2:
        beats.pop()
    if sum(d for d, _ in beats) + end_len > SF.MAX_SECONDS:
        return plan, None
    out, t = [base], 0.0
    for d, hs in beats:
        out += [(h, round(t, 2), round(t + d, 2), "text") for h in hs]
        t += d
    out.append((end[0], round(t, 2), None, "end"))
    new = SF.Plan((out, round(t + end_len, 2)))
    new.cues = ()
    return new, el["kind"]
