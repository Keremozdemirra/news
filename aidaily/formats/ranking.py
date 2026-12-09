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
from . import fullbleed as FB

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
                    "reference rates, and none is a forecast."}


def valuations(path=None):
    d = json.loads(Path(path or DATA / "valuations.json").read_text())
    d = {**d, "kicker": "Ranking", "lead": "first",
         "foot": "A valuation is the price set in the latest funding round. Reported figures come from press reports "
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


VENUES = {"ecb": {"venue": "European Central Bank", "topic": "Markets"},
          "energy": [{"venue": "New York Mercantile Exchange", "topic": "Markets"}, {"venue": "Forrestal Building", "topic": "Markets"}]}
SAND_HILL = {"venue": "Sand Hill Road", "topic": "Tech"}


def subjects(ds, rows):
    """The photo subjects of a ranking, in order of preference: the dataset's own, else the institution that published the
    leading row (the ECB's building for a euro rate; for an EIA price the exchange where the benchmark trades, WTI and Henry Hub being NYMEX contracts, then the Department of Energy's building), else the street of
    venture funding for a list of priced rounds."""
    if ds.get("subject"):
        return ds["subject"]
    out = []
    for r in rows:
        pub = r["source"]["publisher"]
        key = "ecb" if "ECB" in pub or "European Central Bank" in pub else "energy" if "Energy Information" in pub else ""
        for spec in ([VENUES[key]] if isinstance(VENUES[key], dict) else VENUES[key]) if key else []:
            if spec not in out:
                out.append(spec)
    return out or [SAND_HILL]


def cover(ds, rows, label, pic):
    return FB.cover(pic[0], pic[1], ds["title"], f"{ds['kicker']} \u00b7 {label}")


def listing(ds, rows, label, pic):
    reported = ds.get("lead") != "move"
    size = 44 if len(rows) <= 5 else 38
    body = ""
    for i, r in enumerate(rows, 1):
        flag = " \u00b7 reported" if r.get("reported") else ""
        big = i == 1
        body += (f'<div style="display:grid;grid-template-columns:56px minmax(0,1fr) auto;column-gap:18px;align-items:center;flex:1;padding:6px 0;'
                 f'border-top:1px solid {FB.HAIR}">'
                 f'<span class="num" data-text style="font-size:{size}px;font-weight:800;color:{FB.MUTE}">{i}</span>'
                 f'<div><div data-text style="font-size:{size + (8 if big else 0)}px;font-weight:800;letter-spacing:-0.025em;line-height:1.08">{T.t(r["name"])}</div>'
                 f'<div data-text style="margin-top:4px;font-size:24px;line-height:1.3;color:{FB.DIM};font-weight:500">{T.t(r["note"] + flag)}</div></div>'
                 f'<span class="num" data-text style="font-size:{size + (14 if big else 6)}px;font-weight:800;letter-spacing:-0.03em">{T.t(_shown(r, ds))}</span></div>')
    return FB.stage(pic[0], pic[1], body, "Latest priced round" if reported else "Change over 30 days", clear=400, spread=True)


def sources(ds, rows, label, pic):
    lines = ""
    for r in rows:
        s = r["source"]
        lines += (f'<div style="flex:1;display:flex;flex-direction:column;justify-content:center;padding:6px 0;border-top:1px solid {FB.HAIR}">'
                  f'<div data-text style="font-size:30px;font-weight:800;line-height:1.2">{T.t(r["name"])} <span style="font-weight:500;color:{FB.DIM}">'
                  f'\u00b7 {T.t(s["publisher"])}, {T.t(_dm(s["date"]) + " " + s["date"][:4])}</span></div>'
                  f'<div data-credit style="margin-top:2px;font-size:22px;line-height:1.3;color:{FB.MUTE}">{T.t(S.short_url(s["url"], 62))}</div></div>')
    if ds.get("excluded"):
        x = ds["excluded"][0]
        s = x["source"]
        lines += (f'<div style="flex:1;display:flex;flex-direction:column;justify-content:center;padding:6px 0;border-top:1px solid {FB.HAIR}"><div data-text style="font-size:24px;line-height:1.3;color:{FB.DIM}">Left out: {T.t(x["name"])}, {T.t(x["why"])} '
                  f'({T.t(s["publisher"])}, {T.t(_dm(s["date"]) + " " + s["date"][:4])}).</div></div>')
    lines += f'<div style="flex:1.3;display:flex;flex-direction:column;justify-content:center;border-top:1px solid {FB.HAIR}">' + FB.note(ds["foot"], 26, FB.DIM, 0) + '</div>'
    return FB.stage(pic[0], pic[1], lines, f"Sources \u00b7 read {_dm(ds['read'])} {ds['read'][:4]}", clear=380, spread=True)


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
    pic = FB.pick(subjects(ds, rows), ds["title"], f"{ds['kicker']} \u00b7 {label}")
    _, a, b = FB.photos(subjects(ds, rows), ds["title"], f"{ds['kicker']} \u00b7 {label}", pic, 3)
    slides = [("cover", cover(ds, rows, label, pic)), ("list", listing(ds, rows, label, a)), ("sources", sources(ds, rows, label, b))]
    alts = [f"{ds['title']}. Number one: {rows[0]['name']}, {_shown(rows[0], ds)}.",
            "; ".join(f"{i}. {r['name']} {_shown(r, ds)}" for i, r in enumerate(rows, 1)) + ".",
            "Sources: " + "; ".join(f"{r['name']}, {r['source']['publisher']} {r['source']['date']}" for r in rows) + "."]
    return {"slides": slides, "caption": caption(ds, rows, label), "headline": ds["title"], "alts": alts,
            "sources": [r["source"] for r in rows], "topic": ds["kicker"]}
