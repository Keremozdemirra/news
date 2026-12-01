"""Release-day comparison feed: three countries side by side, from the statistics office's own release.

A data feed only. This module decides *whether* a macro release landed and *what the numbers are*; it draws nothing.
The card renderers read state/release-cards.json and lay out a tile from one entry (the feed is the contract):

  {"cards": [{"key": "hicp-2026-10", "indicator": "hicp", "title": "Inflation, October 2026",
              "subtitle": "Annual rate, harmonised index (HICP)", "unit": "%", "period": "2026-10",
              "period_label": "October 2026", "released": "2026-11-18",
              "countries": [{"code": "DE", "name": "Germany", "value": 2.9, "previous": 3.3, "change": -0.4}, ...],
              "source": {"name": "Eurostat", "dataset": "prc_hicp_minr", "url": "<databrowser page>"},
              "tag": "#inflation", "created": "<UTC>"}],
   "seen": {"hicp": "2026-10"}}

A consumer marks an entry posted in its own state (key is stable); this module never rewrites a card it has made.

Release day is read from the data, not from a hand-kept calendar: Eurostat stamps every dataset with the moment it was
last updated, and a card is made when a dataset updated in the last WINDOW_HOURS carries, for all three countries, a
period newer than the one already carded. A revision of an old period, or a dataset touched for another reason, makes
nothing. Figures are Eurostat's (reuse with attribution, Decision 2011/833/EU) and shown with the source and date.
"""
import json
from datetime import datetime, timedelta, timezone

from . import desk, feeds

WINDOW_HOURS = 20
KEEP_DAYS = 7
COUNTRIES = (("DE", "Germany"), ("FR", "France"), ("IT", "Italy"))
API = "https://ec.europa.eu/eurostat/api/dissemination/statistics/1.0/data/{ds}?{q}&lastTimePeriod=2&format=JSON&lang=EN"
PAGE = "https://ec.europa.eu/eurostat/databrowser/view/{ds}/default/table?lang=en"
INDICATORS = (
    {"id": "hicp", "name": "Inflation", "subtitle": "Annual rate, harmonised index (HICP)", "unit": "%", "tag": "#inflation",
     "dataset": "prc_hicp_minr", "query": "coicop18=TOTAL&unit=RCH_A"},
    {"id": "unemployment", "name": "Unemployment", "subtitle": "Share of the labour force, seasonally adjusted", "unit": "%",
     "tag": "#unemployment", "dataset": "une_rt_m", "query": "s_adj=SA&age=TOTAL&sex=T&unit=PC_ACT"},
    {"id": "gdp", "name": "GDP growth", "subtitle": "Change on the previous quarter, seasonally and calendar adjusted", "unit": "%",
     "tag": "#gdp", "dataset": "namq_10_gdp", "query": "s_adj=SCA&na_item=B1GQ&unit=CLV_PCH_PRE"},
)
MONTHS = ("January February March April May June July August September October November December").split()


def period_label(p):
    """'2026-10' -> 'October 2026'; '2026-Q3' -> 'Q3 2026'."""
    year, rest = p.split("-", 1)
    return f"{rest} {year}" if rest.startswith("Q") else f"{MONTHS[int(rest) - 1]} {year}"


def _get(url):
    return json.loads(feeds.http_get(url, timeout=30))


def parse(doc, geos):
    """{"updated": datetime (UTC), "series": {geo: {period: value}}} from a JSON-stat answer; a missing value is absent."""
    ids, size = doc["id"], doc["size"]
    stride, step = {}, 1
    for dim, n in zip(reversed(ids), reversed(size)):
        stride[dim] = step
        step *= n
    cats = {d: sorted(doc["dimension"][d]["category"]["index"].items(), key=lambda kv: kv[1]) for d in ("geo", "time")}
    series = {g: {} for g in geos}
    for geo, gi in cats["geo"]:
        if geo not in series:
            continue
        for period, ti in cats["time"]:
            v = doc.get("value", {}).get(str(gi * stride["geo"] + ti * stride["time"]))
            if v is not None:
                series[geo][period] = v
    return {"updated": datetime.strptime(doc["updated"], "%Y-%m-%dT%H:%M:%S%z").astimezone(timezone.utc), "series": series}


def card_for(ind, got, seen, now):
    """The card for one indicator, or None: dataset not updated inside the window, a country missing the period, or a
    period no newer than the last one carded."""
    if now - got["updated"] > timedelta(hours=WINDOW_HOURS):
        return None
    codes = [c for c, _ in COUNTRIES]
    common = set.intersection(*(set(got["series"][c]) for c in codes))
    if not common:
        return None
    period = max(common)
    if seen.get(ind["id"], "") >= period:
        return None
    rows = []
    for code, name in COUNTRIES:
        s = got["series"][code]
        before = [p for p in sorted(s) if p < period]
        prev = s[before[-1]] if before else None
        rows.append({"code": code, "name": name, "value": s[period], "previous": prev,
                     "change": None if prev is None else round(s[period] - prev, 2)})
    return {"key": f"{ind['id']}-{period}", "indicator": ind["id"], "title": f"{ind['name']}, {period_label(period)}",
            "subtitle": ind["subtitle"], "unit": ind["unit"], "period": period, "period_label": period_label(period),
            "released": got["updated"].date().isoformat(), "countries": rows,
            "source": {"name": "Eurostat", "dataset": ind["dataset"], "url": PAGE.format(ds=ind["dataset"]),
                       # Eurostat copyright notice (read 2026-11-30): modifications to the data must be stated to the reader
                       "note": "Change on the previous period calculated by BoardRead from Eurostat data."},
            "tag": ind["tag"], "created": now.isoformat(timespec="seconds")}


def run(now=None, fetch=_get, path=None):
    """Looks at each indicator, appends the new cards to the feed and returns them. One dead API stops only its own
    indicator."""
    now = now or desk.now()
    path = path or desk.STATE / "release-cards.json"
    state = desk._load(path, {"cards": [], "seen": {}})
    cut = (now - timedelta(days=KEEP_DAYS)).isoformat()
    cards = [c for c in state.get("cards", []) if c.get("created", "") >= cut]
    seen, made = dict(state.get("seen", {})), []
    geos = "&".join(f"geo={c}" for c, _ in COUNTRIES)
    for ind in INDICATORS:
        try:
            got = parse(fetch(API.format(ds=ind["dataset"], q=f"{geos}&{ind['query']}")), [c for c, _ in COUNTRIES])
            card = card_for(ind, got, seen, now)
        except Exception as e:  # noqa: BLE001  one statistics API down never stops the others
            print(f"releases: {ind['id']}: {type(e).__name__}: {str(e)[:120]}")
            continue
        if card:
            cards.append(card)
            seen[ind["id"]] = card["period"]
            made.append(card)
    if made or cards != state.get("cards"):
        desk._save(path, {"cards": cards, "seen": seen})
    return made
