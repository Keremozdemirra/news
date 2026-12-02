"""Ranking carousels: a list of figures, each with a named source and the date of that source.

Three slides: the cover (the format, the headline, the leader), the list, and the sources (every row's publisher, date
and address, and what "reported" means). A row without publisher, https URL and date is dropped; with fewer than
MIN_ROWS rows left the ranking is not rendered (sourcing.Unsourced).

Datasets:
  moves(m, today)      the biggest 30-day moves among the series the desk already fetches (ECB, EIA), from
                       state/markets.json: every row's figure is the publisher's reading on its own date
  valuations()         content/valuations.json: latest priced rounds, from company announcements or named newsrooms;
                       rows from a press report the company has not confirmed are marked "reported"
"""
import json
from datetime import date, timedelta
from pathlib import Path

from .. import explainers, markets
from .. import templates as T
from . import sourcing as S
from . import style as ST

MIN_ROWS = 4
DATA = Path(__file__).with_name("content")

# the series that move in per cent, with the publisher page that explains them; yields move in points and are left out
PUBLISHERS = {
    "ecb": ("ECB euro reference rates", explainers.ECB_REF), "calc": ("ECB euro reference rates, cross rate calculated by BoardRead", explainers.ECB_REF),
    "eia": ("U.S. Energy Information Administration", explainers.EIA),
}
MOVES_FROM = ("brent", "wti", "henryhub", "gasoline", "eurusd", "usdjpy", "gbpusd", "usdcny", "eurgbp", "eurtry")
SPAN_DAYS = 30
MAX_AGE_DAYS = 10   # a series whose latest reading is older than this is not "now"


def _value(key, v):
    label, unit, nd = markets.SERIES[key][:3]
    n = f"{v:,.{nd}f}"
    if unit.startswith("$/"):
        return f"${n}/{unit[2:]}"
    return n + (f" {unit}" if unit not in ("", "%") else "")


def moves(m, today=None):
    """The 30-day moves, biggest first: rows {name, value_text, note, delta, source}. Each row compares the latest reading
    with the last one on or before 30 days earlier (at most 6 days older than that), both from the same publisher."""
    today = today or date.today()
    rows = []
    for key in MOVES_FROM:
        pts = (m or {}).get("series", {}).get(key) or []
        if len(pts) < 2:
            continue
        d1, v1 = pts[-1]
        end = date.fromisoformat(d1)
        if (today - end).days > MAX_AGE_DAYS or not markets.is_fresh(key, end, today):
            continue
        cut = (end - timedelta(days=SPAN_DAYS)).isoformat()
        base = [p for p in pts if p[0] <= cut]
        if not base or (date.fromisoformat(cut) - date.fromisoformat(base[-1][0])).days > 6 or not base[-1][1]:
            continue
        d0, v0 = base[-1]
        pct = 100 * (v1 - v0) / v0
        pub, url = PUBLISHERS[markets.SERIES[key][3]]
        rows.append({"name": markets.SERIES[key][0], "value_text": _value(key, v1), "delta": pct, "value_num": abs(pct),
                     "note": f"{_value(key, v0)} on {_dm(d0)}, {_value(key, v1)} on {_dm(d1)}",
                     "source": {"publisher": pub, "title": markets.SERIES[key][4], "date": d1, "url": url}})
    rows.sort(key=lambda r: -r["value_num"])
    today_l = f"{today.day} {today:%b %Y}"
    return {"key": "moves-30d", "title": f"The biggest 30-day moves in the markets we track, as of {today_l}", "kicker": "Markets",
            "rows": rows[:6], "lead": "move", "read": today.isoformat(),
            "foot": "Moves are the change between two readings of the same series, as published. Prices are spot prices or "
                    "reference rates, not forecasts."}


def valuations(path=None):
    d = json.loads(Path(path or DATA / "valuations.json").read_text())
    d = {**d, "kicker": "Ranking", "lead": "first",
         "foot": "A valuation is the price of the latest round, not a market price. Reported figures come from press reports "
                 "the company has not confirmed. Euro figures are not converted."}
    return d


def _dm(d):
    return f"{int(d[8:10])} {date.fromisoformat(d):%b}"


def rows_of(ds):
    """The rows that carry a full source, in rank order; Unsourced when too few remain."""
    rows = [r for r in ds.get("rows", []) if S.source_ok(r.get("source")) and r.get("name") and r.get("value_text")]
    rows.sort(key=lambda r: -r.get("value_num", 0))
    if len(rows) < MIN_ROWS:
        raise S.Unsourced(f"{ds.get('key')}: only {len(rows)} rows with a full source, {MIN_ROWS} needed")
    return rows


def _delta(r):
    return f"{'+' if r['delta'] > 0 else '−'}{abs(r['delta']):.1f}%"


def _shown(r, ds):
    return _delta(r) if ds.get("lead") == "move" else r["value_text"]


def cover(ds, rows, label):
    first = rows[0]
    hero = _shown(first, ds)
    inner = (f'<div>{ST.kicker(ds["kicker"], label)}{ST.headline(ds["title"], size=84, margin=30)}</div>'
             + f'<div style="padding-top:34px;border-top:2px solid {ST.RULE}">'
               f'<div style="font-size:30px;color:{ST.MUTED};font-weight:500">{T.t("Number one" if ds.get("lead") != "move" else "Biggest move")}</div>'
               f'<div style="display:flex;align-items:baseline;gap:28px;margin-top:6px"><span class="num serif" style="font-size:170px;font-weight:600;line-height:1;'
               f'letter-spacing:-0.04em;color:{ST.ACCENT}">{T.t(hero)}</span>'
               f'<span style="font-size:48px;font-weight:700">{T.t(first["name"])}</span></div>'
             + ST.small(f"{len(rows)} entries, each with its source and date. Swipe.", 32, margin=34) + "</div>")
    names = [f"{r['name']} {_shown(r, ds)}" for r in rows[1:4]]
    also = "  \u00b7  ".join(names if sum(map(len, names)) <= 40 else names[:2])   # one line at this size
    inner = inner.replace(f'</div><div style="padding-top:34px;border-top', f'</div>{ST.MID}<div style="font-size:36px;line-height:1.4;color:{ST.MUTED};font-weight:500"><span style="color:{ST.TEXT};font-weight:700">Also in the list</span><br>{T.t(also)}</div>{ST.MID}<div style="padding-top:34px;border-top', 1)
    return ST.shell(inner, foot=f"{len(rows)} rows, sourced", spread=True)


def listing(ds, rows, label):
    reported = ds.get("lead") != "move"
    body = ""
    for i, r in enumerate(rows, 1):
        up = r.get("delta", 0) > 0
        flag = ' <span style="color:%s;font-weight:600">reported</span>' % ST.ACCENT if r.get("reported") else ""
        figure = _shown(r, ds)
        tone = ST.ACCENT if i == 1 else ST.TEXT
        body += (f'<div style="flex:1;display:grid;grid-template-columns:64px 1fr auto;column-gap:20px;align-items:center;padding:12px 0;border-bottom:1px solid {ST.RULE}">'
                 f'<span class="num" style="font-size:40px;font-weight:700;color:{ST.MUTED}">{i}</span>'
                 f'<div><div style="font-size:44px;font-weight:700;letter-spacing:-0.02em;line-height:1.1">{T.t(r["name"])}</div>'
                 f'<div style="margin-top:6px;font-size:26px;line-height:1.3;color:{ST.MUTED}">{T.t(r["note"])}{flag}</div></div>'
                 f'<span class="num serif" style="font-size:58px;font-weight:600;letter-spacing:-0.03em;color:{tone}">{T.t(figure)}</span></div>')
    head_ = "Latest priced round" if reported else "Change over 30 days"
    inner = (ST.kicker(ds["kicker"], label) + f'<div style="margin-top:22px;font-size:40px;font-weight:700;color:{ST.TEXT}">{T.t(head_)}</div>'
             f'<div style="margin-top:14px;border-top:2px solid {ST.RULE};flex:1;display:flex;flex-direction:column">{body}</div>')
    return ST.shell(inner, foot=label, spread=True)


def sources(ds, rows, label):
    lines = ""
    for r in rows:
        s = r["source"]
        lines += (f'<div style="padding:18px 0;border-bottom:1px solid {ST.RULE}">'
                  f'<div style="font-size:30px;font-weight:700">{T.t(r["name"])} <span style="font-weight:500;color:{ST.MUTED}">'
                  f'· {T.t(s["publisher"])}, {T.t(_dm(s["date"]) + " " + s["date"][:4])}</span></div>'
                  f'<div data-credit style="margin-top:4px;font-size:23px;line-height:1.3;color:{ST.MUTED}">{T.t(S.short_url(s["url"], 62))}</div></div>')
    if ds.get("excluded"):
        x = ds["excluded"][0]
        s = x["source"]
        lines += (f'<div style="padding:18px 0"><div style="font-size:26px;line-height:1.35;color:{ST.MUTED}">Left out: {T.t(x["name"])}, {T.t(x["why"])} '
                  f'({T.t(s["publisher"])}, {T.t(_dm(s["date"]) + " " + s["date"][:4])}).</div></div>')
    inner = (ST.kicker("Sources", label) + f'<div style="margin-top:20px">{lines}</div>' + ST.credit(ds["foot"], margin=18))
    return ST.shell(inner, foot=f"Read {_dm(ds['read'])} {ds['read'][:4]}")


def caption(ds, rows, label):
    lines = [ds["title"], ""]
    for i, r in enumerate(rows, 1):
        lines.append(f"{i}. {r['name']}: {_shown(r, ds)}" + (" (reported)" if r.get("reported") else "") + f", {r['note']}")
    pubs = "; ".join(dict.fromkeys(r["source"]["publisher"] for r in rows))
    lines += ["", f"Source: {pubs}. Dates and links:"] + [f"{r['name']}: {r['source']['publisher']}, {r['source']['date']}, {r['source']['url']}" for r in rows]
    lines += ["", ds["foot"], "", "Written by AI from named sources."]
    return "\n".join(lines)


def build(ds, label=None):
    """{'slides': [(name, html)], 'caption', 'headline', 'alts', 'sources'} or raises Unsourced."""
    rows = rows_of(ds)
    label = label or f"{_dm(ds['read'])} {ds['read'][:4]}"
    slides = [("cover", cover(ds, rows, label)), ("list", listing(ds, rows, label)), ("sources", sources(ds, rows, label))]
    alts = [f"{ds['title']}. Number one: {rows[0]['name']}, {_shown(rows[0], ds)}.",
            "; ".join(f"{i}. {r['name']} {_shown(r, ds)}" for i, r in enumerate(rows, 1)) + ".",
            "Sources: " + "; ".join(f"{r['name']}, {r['source']['publisher']} {r['source']['date']}" for r in rows) + "."]
    return {"slides": slides, "caption": caption(ds, rows, label), "headline": ds["title"], "alts": alts,
            "sources": [r["source"] for r in rows], "topic": ds["kicker"]}
