"""The number of the day (E110): one data card a day at /card/<date>/, from the official series /numbers/ already shows.

The card is the daily series that moved most, in per cent, on its latest reading up to that day. It is worked out again
from state/markets.json on every build, using only readings dated on or before the day, so a dated page keeps showing
the same card. The newest card is also drawn as a 1200x675 image (og/card-<date>.jpg), the front page's link preview.
"""
from datetime import date, timedelta
from html import escape as E

from . import explainers, markets

DAYS = 14
W, H = 1200, 675


START = "2026-11-26"  # the desk's first day: cards are chosen forward from here, so a dated page never changes


def unusual(pts):
    """How unusual the last move is: its size over the typical size of the 30 moves before it (mean absolute move),
    so a yield and a price compare fairly. 0 without enough history."""
    moves = [b[1] - a[1] for a, b in zip(pts[-32:-1], pts[-31:])]
    if len(moves) < 6:
        return 0.0
    typical = sum(abs(x) for x in moves[:-1]) / (len(moves) - 1)
    return abs(moves[-1]) / typical if typical else 0.0


def pick(m, day, used=()):
    """The day's card: {key, label, unit, v, d, ch, pct, pts, score} for the daily series whose last reading up to `day`
    (at most four days old, and not already a card in `used`) moved most unusually, or None."""
    best = None
    for key in markets.IMPORTANCE:
        pts = [p for p in (m or {}).get("series", {}).get(key) or [] if p[0] <= day]
        if len(pts) < 2 or (key, pts[-1][0]) in used or (date.fromisoformat(day) - date.fromisoformat(pts[-1][0])).days > 4 \
                or not markets.is_fresh(key, pts[-1][0], date.fromisoformat(day)):
            continue
        (d, v), prev = pts[-1], pts[-2][1]
        if not prev:
            continue
        score = unusual(pts)
        if best is None or score > best["score"]:
            best = {"key": key, "label": markets.SERIES[key][0], "unit": markets.SERIES[key][1], "v": v, "d": d,
                    "ch": v - prev, "pct": 100 * (v - prev) / prev, "pts": pts, "score": score}
    return best


def cards(m, today):
    """{day: card} from START to today; a reading is a card once, so a weekend without new readings shows the next most
    unusual move of the week, and a day with nothing left has no card."""
    out, used, d = {}, set(), date.fromisoformat(START)
    while d.isoformat() <= today:
        c = pick(m, d.isoformat(), used)
        if c:
            out[d.isoformat()] = c
            used.add((c["key"], c["d"]))
        d += timedelta(days=1)
    return out


def change_text(c):
    nd = markets.SERIES[c["key"]][2]
    sign = "+" if c["ch"] > 0 else ""
    if c["unit"] == "%":  # a yield moves in percentage points; a per cent of a per cent reads wrong
        return f'{markets.sign_arrow(c["ch"])} {sign}{c["ch"]:.{nd}f} points'
    return f'{markets.sign_arrow(c["ch"])} {sign}{c["ch"]:.{nd}f} ({sign}{c["pct"]:.1f}%)'


def source(c):
    return markets.SRC_OF[markets.SERIES[c["key"]][3]]


def image_html(c, day, fonts):
    """The card as a page for headless Chrome: wordmark, date, the series, its value and move, its last 30 readings."""
    face = "".join(f"@font-face{{font-family:'Libre Franklin';font-weight:{w};src:url('file://{fonts / f'LibreFranklin-{w}.woff2'}') format('woff2')}}" for w in (400, 600, 800))
    chart = markets.chart(c["pts"][-30:], 1072, 210, 30)
    unit = f'<small>{E(markets.after(c["unit"]))}</small>' if markets.after(c["unit"]) else ""
    return f"""<!doctype html><meta charset="utf-8"><style>{face}
*{{box-sizing:border-box;margin:0}}body{{width:{W}px;height:{H}px;background:#000;color:#fff;font-family:'Libre Franklin',Arial,sans-serif;padding:48px 64px 40px;display:flex;flex-direction:column;justify-content:space-between;overflow:hidden}}
.top{{display:flex;justify-content:space-between;align-items:baseline}}.w{{font-weight:800;font-size:36px;letter-spacing:-.055em}}.d{{font-weight:600;font-size:24px;color:#b4b4b4}}
.l{{font-weight:600;font-size:30px;color:#b4b4b4;margin-top:22px}}.v{{font-weight:800;font-size:96px;letter-spacing:-.035em;line-height:1}}.v small{{font-size:30px;font-weight:600;margin-left:10px;color:#b4b4b4}}
.c{{font-weight:700;font-size:34px;margin-top:6px}}svg{{display:block;width:1072px;height:210px}}
.b{{display:flex;justify-content:space-between;font-size:20px;color:#a8a8a8;border-top:2px solid #6a6a6a;padding-top:14px}}.b b{{color:#fff}}</style>
<body><div class="top"><span class="w">boardread.</span><span class="d">The number of the day · {date.fromisoformat(day):%-d %b %Y}</span></div>
<div><div class="l">{E(c["label"])}, {E(markets.dlabel(c["key"], c["d"]))}</div><div class="v">{E(markets.fmt(c["key"], c["v"]))}{unit}</div><div class="c">{E(change_text(c))}</div></div>
{chart}<div class="b"><span>{E(source(c))} The most unusual move of the day among the official series.</span><b>boardread.news/card</b></div></body>"""


def slug_for(key):
    return next((s for s, v in explainers.EXPLAINERS.items() if v[1] == key), None)


def page_body(c, day, base, prev=None, nxt=None, image=None):
    unit = f'<small>{E(markets.after(c["unit"]))}</small>' if markets.after(c["unit"]) else ""
    exp = slug_for(c["key"])
    nav = "".join(f'<a href="{base}/card/{d}/" rel="{r}">{t}</a>' for d, r, t in ((prev, "prev", "&larr; The day before"), (nxt, "next", "The day after &rarr;")) if d)
    img = (f'<p class="meta"><a href="{base}{image}">The card as an image</a> (1200 by 675), to share.</p>') if image else ""
    return (f'<div class="pagehead"><h1>The number of the day</h1><p>{date.fromisoformat(day):%A %-d %B %Y}: the official series whose latest move was the most unusual, against its last 30 moves.</p></div>'
            f'<div class="prose explain datacard"><h2>{E(c["label"])}</h2><p class="mv"><b>{E(markets.fmt(c["key"], c["v"]))}</b>{unit} '
            f'<span class="chg">{E(change_text(c))}</span></p>{markets.chart(c["pts"][-30:], 640, 160, 30)}'
            f'<p class="meta">{E(markets.dlabel(c["key"], c["d"]))}, against the reading before. {E(source(c))}</p>'
            + (f'<p>{E(markets.SERIES[c["key"]][4])} <a href="{base}/explain/{exp}/">What it is and how it is measured</a>.</p>' if exp
               else f'<p>{E(markets.SERIES[c["key"]][4])}</p>')
            + img + f'<p>A new card is posted each day. <a href="{base}/follow/">Where to follow BoardRead</a>.</p>'
            + (f'<nav class="prevnext" aria-label="Other days">{nav}</nav>' if nav else "") + "</div>")


def build(out, sm, m, today=None):
    """Write /card/<day>/ for the last DAYS days that have a card and /card/ for the newest; draw the newest as an image.
    Returns the newest image's site path, or None."""
    from . import site as S  # site imports this module
    today = today or S.today()
    rows = sorted(cards(m, today).items(), reverse=True)[:DAYS]
    if not rows:
        return None
    newest_day, newest = rows[0]
    image = draw(S, out, newest, newest_day)
    for i, (d, c) in enumerate(rows):
        prev = rows[i + 1][0] if i + 1 < len(rows) else None
        nxt = rows[i - 1][0] if i else None
        S.put(out, f"/card/{d}/", S.page(f"The number of the day, {d} · BoardRead", page_body(c, d, S.BASE, prev, nxt, image if i == 0 else None),
                                         f"{c['label']}: {markets.fmt(c['key'], c['v'])}, {change_text(c)}.", f"/card/{d}/",
                                         image=image if i == 0 else None, active="numbers"))
        sm.append((f"{S.SITE}/card/{d}/", f"{d}T00:00:00Z"))  # a dated card is fixed once its day is out
    # /card/ is the newest dated card under a short name: canonical to it, out of the sitemap (one copy of each page)
    S.put(out, "/card/", S.page("The number of the day · BoardRead", page_body(newest, newest_day, S.BASE, rows[1][0] if len(rows) > 1 else None, None, image),
                                f"{newest['label']}: {markets.fmt(newest['key'], newest['v'])}, {change_text(newest)}.", "/card/",
                                image=image, active="numbers", canonical=f"/card/{newest_day}/"))
    return image


def draw(S, out, c, day):
    import subprocess
    from . import render
    dest = out / "og" / f"card-{day}.jpg"
    dest.parent.mkdir(exist_ok=True)
    png = dest.with_suffix(".png")
    try:
        render.shoot(image_html(c, day, S.ASSETS / "fonts"), png, W, H)
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(png), "-q:v", "3", str(dest)], check=True, capture_output=True, timeout=60)
    except (OSError, subprocess.SubprocessError):
        return None
    finally:
        png.unlink(missing_ok=True)
    return f"{S.BASE}/og/card-{day}.jpg" if dest.exists() else None
