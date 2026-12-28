"""Last Time: "highest since March 2008", found by the machine and checked against the series itself.

Switch: desk.json growth.last_time (ships off). Once a UTC day the job reads the long FRED and Eurostat series below,
takes each series' newest reading and looks back for the most recent earlier reading that was equal or more extreme.
A card is made only when that earlier date is 5 or more years back, or when nothing in the series' own history was as
extreme (a record, and only in a series that has at least MIN_HISTORY_YEARS of history). At most one card a day; the
same series at most once in 14 days; the same reading never twice.

Correctness rules, each enforced in code and covered by tests/test_lasttime.py:
  - Native frequency and unit: nothing is resampled. A daily series is compared daily, a monthly one monthly. Values are
    Decimals read from the publisher's own text, compared exactly (4.10 equals 4.1), never through floats.
  - One kind of number: FRED's series page states units, seasonal adjustment and frequency, Eurostat's answer states its
    filters; both are checked against what this module expects, and a mismatch (a seasonally adjusted series that turns
    out unadjusted, a second unit) refuses the series instead of comparing different things.
  - Latest vintage: FRED and Eurostat serve the current vintage, so an earlier reading may have been revised since it was
    first published. Every caption says so and names the day the data was fetched.
  - A gap in the record (a month the statistics office did not publish) is named in the caption, and a series whose
    newest reading is older than its window is not used.
  - The caption names the series ID, the data's own updated date and the publisher.

FRED is read the way enrich.py reads it: the public fredgraph.csv download and the public series page, no key.
Eurostat: the dissemination API, no key (reuse with attribution, Decision 2011/833/EU).
Nothing here posts; the card feed state/lasttime-cards.json is the contract, as state/release-cards.json is for releases.py.
"""
import json
import re
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal

from . import desk, feeds
from . import templates as T

MIN_GAP_YEARS = 5.0
MIN_HISTORY_YEARS = 15.0         # a record counts only in a series with this much history behind it
SERIES_COOLDOWN_DAYS = 14
DAILY_CAP = 1
KEEP_DAYS = 60
MONTHS = ("January February March April May June July August September October November December").split()
FRED_CSV = "https://fred.stlouisfed.org/graph/fredgraph.csv?id={id}"
FRED_PAGE = "https://fred.stlouisfed.org/series/{id}"
EUROSTAT = "https://ec.europa.eu/eurostat/api/dissemination/statistics/1.0/data/{ds}?{q}&format=JSON&lang=EN"
EUROSTAT_PAGE = "https://ec.europa.eu/eurostat/databrowser/view/{ds}/default/table?lang=en"

# How old the newest reading's date may be, by native frequency, before the series says nothing about "now". A month or a
# quarter is dated by its first day and the office publishes weeks after it ends, so these allow for that lag.
STALE_DAYS = {"daily": 10, "weekly": 21, "monthly": 100, "quarterly": 200}

ADJ_WORDS = {"SA": "seasonally adjusted", "NSA": "not seasonally adjusted", "SAAR": "seasonally adjusted annual rate",
             "NA": "not adjusted"}


def S(key, source, code, name, subject, unit, dec, freq, adj, agency, **kw):
    """One series. unit: "%", "$", "$/gal", "$/bbl", "count". dec: decimals shown. adj: SA, NSA, SAAR or NA."""
    return {"key": key, "source": source, "code": code, "name": name, "subject": subject, "unit": unit, "dec": dec,
            "freq": freq, "adj": adj, "agency": agency, **kw}


SERIES = (
    S("unrate", "fred", "UNRATE", "Unemployment rate", "The U.S. unemployment rate", "%", 1, "monthly", "SA",
      "U.S. Bureau of Labor Statistics", units="Percent"),
    S("cpi", "fred", "CPIAUCNS", "Consumer price inflation", "U.S. consumer price inflation", "%", 1, "monthly", "NSA",
      "U.S. Bureau of Labor Statistics", units="Index", transform="yoy",
      note="Annual rate calculated by BoardRead from the published CPI-U index (all items, not seasonally adjusted)."),
    S("mortgage30", "fred", "MORTGAGE30US", "30-year mortgage rate", "The 30-year U.S. mortgage rate", "%", 2, "weekly", "NSA",
      "Freddie Mac", units="Percent",
      hold="Freddie Mac's content terms for a derived chart are unconfirmed (PMMS data may be syndicated automatically; "
           "altering its content is barred): a lawyer's question before it runs"),
    S("dgs10", "fred", "DGS10", "10-year Treasury yield", "The 10-year Treasury yield", "%", 2, "daily", "NSA",
      "Board of Governors of the Federal Reserve System", units="Percent"),
    S("dgs2", "fred", "DGS2", "2-year Treasury yield", "The 2-year Treasury yield", "%", 2, "daily", "NSA",
      "Board of Governors of the Federal Reserve System", units="Percent"),
    S("fedfunds", "fred", "FEDFUNDS", "Federal funds rate", "The effective federal funds rate", "%", 2, "monthly", "NSA",
      "Board of Governors of the Federal Reserve System", units="Percent", note="Monthly average of daily rates."),
    S("gasoline", "fred", "GASREGW", "Gasoline price", "The average U.S. gasoline price", "$/gal", 3, "weekly", "NSA",
      "U.S. Energy Information Administration", units="Dollars per Gallon"),
    S("brent", "fred", "DCOILBRENTEU", "Brent crude oil", "Brent crude oil", "$/bbl", 2, "daily", "NSA",
      "U.S. Energy Information Administration", units="Dollars per Barrel"),
    S("claims", "fred", "ICSA", "Initial jobless claims", "U.S. initial jobless claims", "count", 0, "weekly", "SA",
      "U.S. Employment and Training Administration", units="Number"),
    S("gdp", "fred", "A191RL1Q225SBEA", "Real GDP growth", "U.S. real GDP growth", "%", 1, "quarterly", "SAAR",
      "U.S. Bureau of Economic Analysis", units="Percent Change from Preceding Period",
      note="Quarterly rate at an annual rate."),
    S("dspic", "fred", "DSPIC96", "Real disposable income", "U.S. real disposable income", "bn$", 2, "monthly", "SAAR",
      "U.S. Bureau of Economic Analysis", units="Billions of Chained 2017 Dollars",
      note="Billions of chained 2017 dollars at a seasonally adjusted annual rate; revised often."),
    S("mspus", "fred", "MSPUS", "Median home sale price", "U.S. median house sale price", "$", 0, "quarterly", "NSA",
      "U.S. Census Bureau and HUD", units="Dollars"),
    S("psavert", "fred", "PSAVERT", "Personal saving rate", "The U.S. personal saving rate", "%", 1, "monthly", "SAAR",
      "U.S. Bureau of Economic Analysis", units="Percent"),
    S("civpart", "fred", "CIVPART", "Labor force participation", "The U.S. labor force participation rate", "%", 1, "monthly", "SA",
      "U.S. Bureau of Labor Statistics", units="Percent"),
    S("u6", "fred", "U6RATE", "Broad unemployment (U-6)", "The U.S. U-6 unemployment rate", "%", 1, "monthly", "SA",
      "U.S. Bureau of Labor Statistics", units="Percent"),
    S("jolts", "fred", "JTSJOL", "Job openings", "U.S. job openings", "thousand", 0, "monthly", "SA",
      "U.S. Bureau of Labor Statistics", units="Level in Thousands"),
    S("houst", "fred", "HOUST", "Housing starts", "U.S. housing starts", "thousand", 0, "monthly", "SAAR",
      "U.S. Census Bureau", units="Thousands of Units", note="Thousands of units at a seasonally adjusted annual rate."),
    S("usd_eur", "fred", "DEXUSEU", "Dollars per euro", "The euro", "$", 4, "daily", "NSA",
      "Board of Governors of the Federal Reserve System", units="U.S. Dollars to One Euro"),
    S("jpy_usd", "fred", "DEXJPUS", "Yen per dollar", "The dollar", "yen", 2, "daily", "NSA",
      "Board of Governors of the Federal Reserve System", units="Japanese Yen to One U.S. Dollar"),
    S("wti", "fred", "DCOILWTICO", "WTI crude oil", "WTI crude oil", "$/bbl", 2, "daily", "NSA",
      "U.S. Energy Information Administration", units="Dollars per Barrel"),
    S("diesel", "fred", "GASDESW", "Diesel price", "The average U.S. diesel price", "$/gal", 3, "weekly", "NSA",
      "U.S. Energy Information Administration", units="Dollars per Gallon"),
    S("eur_hicp", "eurostat", "prc_hicp_minr", "Euro area inflation", "Euro area inflation", "%", 1, "monthly", "NSA",
      "Eurostat", query="geo=EA&coicop18=TOTAL&unit=RCH_A", expect={"geo": "EA", "coicop18": "TOTAL", "unit": "RCH_A"},
      note="HICP, annual rate of change, euro area as composed in each month."),
    S("eur_unrate", "eurostat", "une_rt_m", "Euro area unemployment", "Euro area unemployment", "%", 1, "monthly", "SA",
      "Eurostat", query="geo=EA21&s_adj=SA&age=TOTAL&sex=T&unit=PC_ACT",
      expect={"geo": "EA21", "s_adj": "SA", "age": "TOTAL", "sex": "T", "unit": "PC_ACT"},
      note="Share of the labour force, seasonally adjusted, the 21 current euro area members throughout."),
)
BY_KEY = {s["key"]: s for s in SERIES}
# Chips on the second slide: what else stood at the earlier month, read from the same sources.
CHIP_NAMES = {"fedfunds": "Fed funds rate", "unrate": "Unemployment", "cpi": "Inflation", "eur_hicp": "Euro area inflation",
              "eur_unrate": "Euro area unemployment"}
CHIPS = {"fred": ("fedfunds", "unrate", "cpi"), "eurostat": ("eur_hicp", "eur_unrate")}


class MetaMismatch(ValueError):
    """The publisher's own description of a series is not what this module compares: refuse, never guess."""


# ---------------------------------------------------------------------------------------------------------------
# parsing

def d_(s):
    return datetime.strptime(s, "%Y-%m-%d").date()


def parse_fred_csv(text):
    """[(date, Decimal)] ascending from fredgraph.csv. FRED writes a missing value as "." or nothing; those rows are
    dropped, never read as zero."""
    out = []
    for line in text.splitlines()[1:]:
        parts = line.strip().split(",")
        if len(parts) < 2 or parts[1].strip() in (".", ""):
            continue
        try:
            out.append((d_(parts[0]), Decimal(parts[1].strip())))
        except (ValueError, ArithmeticError):
            continue
    return sorted(out)


FRED_META = re.compile(r"([A-Za-z][^|]*?),\s*(Not Seasonally Adjusted|Seasonally Adjusted Annual Rate|Seasonally Adjusted|Not Applicable)"
                       r"\s*\|\s*([A-Za-z-]+)(?:[^|]*?)\s*Updated:\s*([A-Z][a-z]{2} \d{1,2}, \d{4})")
FRED_ADJ = {"Seasonally Adjusted": "SA", "Not Seasonally Adjusted": "NSA", "Seasonally Adjusted Annual Rate": "SAAR",
            "Not Applicable": "NA"}


def parse_fred_page(html_text):
    """{"units", "adj", "freq", "updated" (date)} from a FRED series page's header line, e.g.
    "Percent, Seasonally Adjusted | Monthly Updated: Nov 6, 2026". Raises MetaMismatch when the line is not found."""
    t = re.sub(r"<script.*?</script>|<style.*?</style>", " ", html_text, flags=re.S)
    t = re.sub(r"<[^>]+>", " ", t)
    t = re.sub(r"&nbsp;", " ", re.sub(r"\s+", " ", t))
    m = FRED_META.search(t)
    if not m:
        raise MetaMismatch("FRED series page has no units / adjustment / frequency line")
    return {"units": m.group(1).strip(), "adj": FRED_ADJ[m.group(2)], "freq": m.group(3).lower(),
            "updated": datetime.strptime(m.group(4), "%b %d, %Y").date()}


def check_meta(spec, meta):
    """Raise MetaMismatch unless the publisher's description agrees with the spec on frequency, adjustment and units."""
    if meta["freq"] != spec["freq"]:
        raise MetaMismatch(f"{spec['code']}: frequency {meta['freq']}, expected {spec['freq']}")
    if meta["adj"] != spec["adj"]:
        raise MetaMismatch(f"{spec['code']}: adjustment {meta['adj']}, expected {spec['adj']}")
    want = spec.get("units")
    if want and want.lower() not in meta["units"].lower():
        raise MetaMismatch(f"{spec['code']}: units {meta['units']!r}, expected {want!r}")
    return meta


def _eurostat_date(label):
    if "-Q" in label:
        y, q = label.split("-Q")
        return date(int(y), 3 * (int(q) - 1) + 1, 1)
    y, m = label.split("-")[:2]
    return date(int(y), int(m), 1)


def parse_eurostat(doc, expect):
    """(observations, meta) from a JSON-stat 2 answer. Every dimension other than time must hold exactly the one
    category the spec asked for, otherwise two different series would be mixed into one line."""
    ids, size = doc["id"], doc["size"]
    cats = {}
    for dim in ids:
        idx = doc["dimension"][dim]["category"]["index"]
        cats[dim] = sorted(idx, key=lambda k: idx[k]) if isinstance(idx, dict) else list(idx)
    for dim, want in expect.items():
        if cats.get(dim) != [want]:
            raise MetaMismatch(f"eurostat {dim}: got {cats.get(dim)}, expected [{want!r}]")
    for dim in ids:
        if dim != "time" and len(cats[dim]) != 1:
            raise MetaMismatch(f"eurostat {dim}: {len(cats[dim])} categories in one series")
    values, status = doc.get("value", {}), doc.get("status", {})
    if isinstance(values, list):
        values = {str(i): v for i, v in enumerate(values) if v is not None}
    obs, flags = [], {}
    for i, label in enumerate(cats["time"]):
        v = values.get(str(i))
        if v is None:
            continue
        dt = _eurostat_date(label)
        obs.append((dt, Decimal(str(v))))
        if status.get(str(i)):
            flags[dt] = status[str(i)]
    updated = datetime.strptime(doc["updated"], "%Y-%m-%dT%H:%M:%S%z").astimezone(timezone.utc).date()
    return sorted(obs), {"updated": updated, "flags": flags}


def yoy(obs):
    """The 12-month change in per cent, to one decimal, from a monthly index: only where the same month a year earlier
    exists (a month the office did not publish leaves no rate, never a bridged one)."""
    by = dict(obs)
    out = []
    for dt, v in obs:
        base = by.get(date(dt.year - 1, dt.month, dt.day))
        if base:
            out.append((dt, ((v / base - 1) * 100).quantize(Decimal("0.1"))))
    return out


# ---------------------------------------------------------------------------------------------------------------
# the comparison

def gap_years(a, b):
    return abs((b - a).days) / 365.25


def at_least_years(a, b, n):
    """True when b is n or more calendar years after a (5 years from 29 Feb 2020 is 28 Feb 2025). Day counts divided by
    365.25 would call exactly five years "4.9993"."""
    try:
        edge = a.replace(year=a.year + n)
    except ValueError:        # 29 February
        edge = a.replace(year=a.year + n, day=28)
    return b >= edge


def period_step(freq):
    return {"monthly": 1, "quarterly": 3}.get(freq)


def missing_periods(obs, freq, start, end):
    """Months or quarters between start and end (inclusive) for which the series has no reading. Daily and weekly
    series are not checked: markets close and weeks end on different days."""
    step = period_step(freq)
    if not step:
        return []
    have = {(d.year, d.month) for d, _ in obs}
    y, m = start.year, start.month
    out = []
    while (y, m) <= (end.year, end.month):
        if (y, m) not in have:
            out.append(date(y, m, 1))
        m += step
        while m > 12:
            m, y = m - 12, y + 1
    return out


def compare(obs, direction, freq="monthly"):
    """Where does the newest reading stand against the series' own past?
    obs: ascending [(date, Decimal)], missing values already absent. direction: "high" or "low".
    Returns {"direction", "current": (d, v), "earlier": (d, v) or None, "tie": bool, "gap_years": float or None,
             "record": bool, "history_start": date, "history_years": float, "missing": [date, ...]}.
    "earlier" is the most recent reading BEFORE the newest that is equal or more extreme; a tie counts, so a recent
    equal reading ends the search at once and no card follows."""
    if direction not in ("high", "low"):
        raise ValueError(direction)
    if len(obs) < 2:
        raise ValueError("not enough readings")
    cur_d, cur_v = obs[-1]
    earlier = None
    for d, v in reversed(obs[:-1]):
        if (v >= cur_v) if direction == "high" else (v <= cur_v):
            earlier = (d, v)
            break
    start = obs[0][0]
    res = {"direction": direction, "current": (cur_d, cur_v), "earlier": earlier, "tie": bool(earlier and earlier[1] == cur_v),
           "gap_years": gap_years(earlier[0], cur_d) if earlier else None, "record": earlier is None,
           "history_start": start, "history_years": gap_years(start, cur_d), "missing": []}
    if earlier:
        res["missing"] = missing_periods(obs, freq, earlier[0], cur_d)
    return res


def qualifies(res):
    """True for a card: the earlier date is MIN_GAP_YEARS or more back, or the reading is a record in a long history."""
    if res["record"]:
        return at_least_years(res["history_start"], res["current"][0], int(MIN_HISTORY_YEARS))
    return at_least_years(res["earlier"][0], res["current"][0], int(MIN_GAP_YEARS))


def best(obs, freq):
    """The qualifying comparison with the bigger look-back (a record first), or None. A reading is "highest" or
    "lowest" never both: the other direction finds the previous reading at once."""
    found = [r for r in (compare(obs, "high", freq), compare(obs, "low", freq)) if qualifies(r)]
    if not found:
        return None
    return sorted(found, key=lambda r: (r["record"], r["gap_years"] or 0), reverse=True)[0]


# ---------------------------------------------------------------------------------------------------------------
# words

def month_year(d, freq="monthly"):
    if freq == "quarterly":
        return f"Q{(d.month - 1) // 3 + 1} {d.year}"
    return f"{MONTHS[d.month - 1]} {d.year}"


def day_label(d):
    return f"{d.day} {MONTHS[d.month - 1][:3]} {d.year}"


def when_label(d, freq):
    """The reading's own date at its native frequency: a day for daily and weekly series, a month or quarter otherwise."""
    return day_label(d) if freq in ("daily", "weekly") else month_year(d, freq)


def fmt(spec, v):
    """The value as the series is published: its unit and its decimals, thousands separated."""
    v = Decimal(v)
    n = f"{v:,.{spec['dec']}f}"
    if spec["unit"] == "bn$":  # billions of dollars, said in trillions once they are one
        return f"${v / 1000:,.2f} trillion" if v >= 1000 else f"${n} billion"
    return {"%": f"{n}%", "$": f"${n}", "$/gal": f"${n}", "$/bbl": f"${n}", "count": n, "thousand": f"{n} thousand",
            "yen": f"{n} yen"}[spec["unit"]]


def claim(spec, res):
    """The one sentence on frame 0. Strict: "<subject> is 6.8%, its highest since March 2008". A tie says so, and a
    record says only that it is one; the caption gives the year the series begins."""
    word = "highest" if res["direction"] == "high" else "lowest"
    val = fmt(spec, res["current"][1])
    subj = spec["subject"]
    if res["record"]:
        return f"{subj} is {val}, a record {res['direction']}"
    when = month_year(res["earlier"][0], spec["freq"])
    if res["tie"]:
        return f"{subj} is {val}, tying its {word} since {when}"
    return f"{subj} is {val}, its {word} since {when}"


def claim_problems(text):
    """The frame-0 rules of E067 (a full sentence, 4 to 14 words, 30 to 95 characters, no !, no ?) that a data sentence can break."""
    words = text.split()
    bad = []
    if not 4 <= len(words) <= 14:
        bad.append(f"{len(words)} words")
    if not 30 <= len(text) <= 95:
        bad.append(f"{len(text)} characters")
    if re.search(r"[!?]", text):
        bad.append("question or exclamation")
    return bad


# ---------------------------------------------------------------------------------------------------------------
# reading a series

def _get(url):
    """The desk's own fetch, then curl: python.org builds on a Mac cannot verify the Eurostat certificate chain (markets.py takes the
    same second route)."""
    try:
        return feeds.http_get(url, timeout=40)
    except OSError:
        import subprocess
        return subprocess.run(["curl", "-sL", "--fail", "-m", "40", "-A", feeds.UA, url], check=True, capture_output=True).stdout


def load(spec, fetch=_get, today=None):
    """One series as the publisher serves it now: {"spec", "obs", "updated", "fetched", "source_url", "flags"}.
    Raises MetaMismatch when the publisher's description is not the one the spec expects."""
    today = today or desk.now().date()
    if spec["source"] == "fred":
        meta = check_meta(spec, parse_fred_page(fetch(FRED_PAGE.format(id=spec["code"])).decode("utf-8", "replace")))
        obs = parse_fred_csv(fetch(FRED_CSV.format(id=spec["code"])).decode("utf-8", "replace"))
        flags, page = {}, FRED_PAGE.format(id=spec["code"])
    else:
        doc = json.loads(fetch(EUROSTAT.format(ds=spec["code"], q=spec["query"])))
        obs, meta = parse_eurostat(doc, spec["expect"])
        flags, page = meta["flags"], EUROSTAT_PAGE.format(ds=spec["code"])
    if spec.get("transform") == "yoy":
        obs = yoy(obs)
    if len(obs) < 2:
        raise MetaMismatch(f"{spec['code']}: no readings")
    return {"spec": spec, "obs": obs, "updated": meta["updated"], "fetched": today, "source_url": page, "flags": flags}


def fresh(loaded, today):
    """The newest reading is recent enough, for its frequency, to be "now"."""
    last = loaded["obs"][-1][0]
    return today - last <= timedelta(days=STALE_DAYS[loaded["spec"]["freq"]]) and last <= today


def chips_for(loaded_by_key, source, at, own):
    """Up to three readings of other series at the earlier date's month, from the same source: the latest reading
    inside that calendar month (a monthly series has one). Nothing is filled in from memory: a series with no
    reading that month is left out."""
    out = []
    for key in CHIPS[source]:
        if key == own or key not in loaded_by_key:
            continue
        ld = loaded_by_key[key]
        spec = ld["spec"]
        rows = [(d, v) for d, v in ld["obs"] if (d.year, d.month) == (at.year, at.month)]
        if rows and spec["freq"] != "quarterly":
            d, v = rows[-1]
            out.append({"key": key, "name": CHIP_NAMES.get(key, spec["name"]), "value": fmt(spec, v), "date": d.isoformat(), "code": spec["code"]})
    return out[:3]


# ---------------------------------------------------------------------------------------------------------------
# the card

POINTS = 240
MAX_MISSING_SHOWN = 6


def decimate(rows, n=POINTS):
    """At most about n points for a chart, keeping each bucket's lowest and highest reading so a peak is never smoothed
    away, and always the first and the last reading."""
    if len(rows) <= n:
        return list(rows)
    size = -(-len(rows) // (n // 2))
    out = [rows[0]]
    for i in range(0, len(rows), size):
        chunk = rows[i:i + size]
        lo, hi = min(chunk, key=lambda r: r[1]), max(chunk, key=lambda r: r[1])
        out += sorted({lo, hi}, key=lambda r: r[0])
    if out[-1] != rows[-1]:
        out.append(rows[-1])
    return sorted(dict.fromkeys(out), key=lambda r: r[0])


def chart_window(obs, res):
    """The readings a chart shows: back to a fifth of the look-back before the earlier date (at least a year), the whole
    history for a record."""
    if res["record"]:
        return obs
    span = (res["current"][0] - res["earlier"][0]).days
    start = res["earlier"][0] - timedelta(days=max(365, int(span * 0.2)))
    return [r for r in obs if r[0] >= start]


def source_line(spec, loaded):
    """Who publishes it, where it is read, the series ID, the data's updated date, the vintage."""
    upd, got = day_label(loaded["updated"]), day_label(loaded["fetched"])
    adj = ADJ_WORDS[spec["adj"]]
    if spec["source"] == "fred":
        what = f"Source: {spec['agency']}, via FRED (Federal Reserve Bank of St. Louis), series {spec['code']}, {spec['freq']}, {adj}. "
        what += f"FRED updated this series on {upd}. "
    else:
        what = f"Source: Eurostat, dataset {spec['code']}, {spec['freq']}, {adj}. Eurostat updated the dataset on {upd}. "
    return (what + f"Fetched {got} as the latest vintage: readings from earlier dates may have been revised since they were first "
            "published, and this comparison uses the figures as they stand now.")


def caption(card):
    """The post's caption, built from the card alone: the claim, both readings with their dates, a gap in the record if any,
    the source with series ID and dates."""
    unit = "high" if card["direction"] == "high" else "low"
    lines = [card["claim"] + ".", ""]
    cur = f"Latest reading: {card['obs_label']} ({card['value_text']})."
    if card["record"]:
        lines.append(f"{cur} No earlier reading in this series, which starts in {card['history_start'][:4]}, was this {unit}.")
    else:
        lines.append(f"{cur} The most recent earlier reading this {unit} or {'higher' if unit == 'high' else 'lower'} was "
                     f"{card['earlier_label']} ({card['earlier_text']}).")
    if card["missing"]:
        more = f" and {card['missing_more']} more" if card.get("missing_more") else ""
        lines.append("No reading was published for " + ", ".join(card["missing"]) + more + ", so the comparison covers the published readings only.")
    if card.get("note"):
        lines.append(card["note"])
    if card["chips"]:
        lines.append(f"In {month_year(d_(card['earlier_date']))}: " + "; ".join(f"{c['name']} {c['value']}" for c in card["chips"]) + ".")
    lines += ["", card["source_text"], "", "#economy #data"]
    return "\n".join(lines)


def build_card(loaded, res, chips, now):
    spec = loaded["spec"]
    cur_d, cur_v = res["current"]
    card = {
        "key": f"{spec['key']}-{cur_d.isoformat()}", "series": spec["key"], "code": spec["code"], "name": spec["name"],
        "publisher": spec["agency"], "source": spec["source"], "freq": spec["freq"], "adj": spec["adj"], "unit": spec["unit"],
        "direction": res["direction"], "record": res["record"], "tie": res["tie"],
        "obs_date": cur_d.isoformat(), "obs_label": when_label(cur_d, spec["freq"]), "value": str(cur_v), "value_text": fmt(spec, cur_v),
        "history_start": res["history_start"].isoformat(),
        "earlier_date": res["earlier"][0].isoformat() if res["earlier"] else None,
        "earlier_label": when_label(res["earlier"][0], spec["freq"]) if res["earlier"] else None,
        "earlier_value": str(res["earlier"][1]) if res["earlier"] else None,
        "earlier_text": fmt(spec, res["earlier"][1]) if res["earlier"] else None,
        "gap_years": round(res["gap_years"], 1) if res["gap_years"] is not None else None,
        "missing": [when_label(d, spec["freq"]) for d in res["missing"][:MAX_MISSING_SHOWN]],
        "missing_more": max(0, len(res["missing"]) - MAX_MISSING_SHOWN),
        "updated": loaded["updated"].isoformat(), "fetched": loaded["fetched"].isoformat(), "source_url": loaded["source_url"],
        "note": spec.get("note", ""), "chips": chips,
        "points": [[d.isoformat(), float(v)] for d, v in decimate(chart_window(loaded["obs"], res))],
        "claim": claim(spec, res), "source_text": source_line(spec, loaded),
        "created": now.isoformat(timespec="seconds"),
    }
    card["caption"] = caption(card)
    return card


def candidates(loaded_all, today):
    """Qualifying comparisons over every loaded series: [(rank, key, loaded, res)], best first. A series with a
    series-break flag inside the look-back, or a stale newest reading, is not a candidate."""
    out = []
    for key, ld in loaded_all.items():
        spec = ld["spec"]
        if not fresh(ld, today):
            continue
        res = best(ld["obs"], spec["freq"])
        if not res:
            continue
        lo = res["earlier"][0] if res["earlier"] else res["history_start"]
        if any(f and "b" in f and d >= lo for d, f in ld["flags"].items()):
            continue
        problems = claim_problems(claim(spec, res))
        if problems:
            continue
        out.append(((res["record"], res["gap_years"] or 0), key, ld, res))
    return sorted(out, key=lambda r: r[0], reverse=True)


def allowed(state, key, obs_iso, now):
    """The caps: one card a UTC day, the same series not again for 14 days, the same reading never twice."""
    day = now.date().isoformat()
    if sum(1 for c in state["cards"] if c["created"][:10] == day) >= DAILY_CAP:
        return False, "daily cap"
    seen = state["seen"].get(key)
    if seen and (seen["obs"] == obs_iso or seen["at"] > (now - timedelta(days=SERIES_COOLDOWN_DAYS)).isoformat()):
        return False, "series cooled down"
    return True, ""


def run(now=None, fetch=_get, path=None, series=SERIES):
    """Reads every series, queues at most one card, returns it (or None). One dead source stops only its own series."""
    now = now or desk.now()
    path = path or desk.STATE / "lasttime-cards.json"
    state = desk._load(path, {"cards": [], "seen": {}, "last_run": ""})
    state.setdefault("seen", {})
    cut = (now - timedelta(days=KEEP_DAYS)).isoformat()
    state["cards"] = [c for c in state.get("cards", []) if c["created"] >= cut]
    state["last_run"] = now.date().isoformat()
    loaded = {}
    for spec in series:
        if spec.get("hold"):
            continue
        try:
            loaded[spec["key"]] = load(spec, fetch, now.date())
        except Exception as e:  # noqa: BLE001  one publisher down, or a series that no longer matches, never stops the others
            print(f"lasttime: {spec['key']}: {type(e).__name__}: {str(e)[:120]}")
    made = None
    for _, key, ld, res in candidates(loaded, now.date()):
        ok, why = allowed(state, key, ld["obs"][-1][0].isoformat(), now)
        if not ok:
            if why == "daily cap":
                break
            continue
        spec = ld["spec"]
        # a quarter has no single month to read the other series at, so a quarterly card carries no chips
        chips = [] if spec["freq"] == "quarterly" or res["record"] else chips_for(loaded, spec["source"], res["earlier"][0], key)
        made = build_card(ld, res, chips, now)
        state["cards"].append(made)
        state["seen"][key] = {"obs": made["obs_date"], "at": now.isoformat(timespec="seconds")}
        break
    desk._save(path, state)
    return made


def due(now=None, path=None):
    """True once per UTC day, from growth.last_time_hour (UTC, default 3) on: the job is nightly, not hourly."""
    now = now or desk.now()
    path = path or desk.STATE / "lasttime-cards.json"
    state = desk._load(path, {"last_run": ""})
    hour = int(desk.CONFIG.get("growth", {}).get("last_time_hour", 3))
    return now.hour >= hour and state.get("last_run", "") < now.date().isoformat()


# ---------------------------------------------------------------------------------------------------------------
# drawing: one geometry for the Short's layers, the Instagram slides and the site block

W, H = 1080, 1920
LEFT, RIGHT = 120, 880
BG = T.FIELD
HILITE = T.TEXT      # the one highlighted phrase on frame 0: the system has no accent, so it is underlined in ink
GREY_ON_DARK = T.GREY  # the name is from the dark Short; the ground is the field now and this is the secondary text on it


def geom(card, pw, ph, inset=20):
    """Pixel positions inside a pw x ph plot: the line, the newest reading, the earlier one and the level between. The
    series runs from `inset` to pw - inset, so the dot on the newest reading and the ring on the earlier one (14 px and
    their strokes) stay inside the plot: at its edges they reached into the card's margin."""
    rows = [(d_(d), v) for d, v in card["points"]]
    t0, t1 = rows[0][0].toordinal(), rows[-1][0].toordinal()
    vals = [v for _, v in rows]
    lo, hi = min(vals), max(vals)
    pad = (hi - lo) * 0.10 or 1.0
    lo, hi = lo - pad, hi + pad

    def xy(d, v):
        return (round(inset + (d.toordinal() - t0) / max(t1 - t0, 1) * (pw - 2 * inset), 1), round(ph - (float(v) - lo) / (hi - lo) * ph, 1))
    pts = [xy(d, v) for d, v in rows]
    cur = xy(d_(card["obs_date"]), float(card["value"]))
    if card["earlier_date"]:
        ear = xy(d_(card["earlier_date"]), float(card["earlier_value"]))
    else:  # a record: the marker sits where the series begins
        ear = xy(d_(card["history_start"]), rows[0][1])
        ear = (float(inset), ear[1])
    return {"pts": pts, "cur": cur, "ear": ear, "lo": lo, "hi": hi, "rows": rows}


def marker_label(card):
    if card["record"]:
        return f"Series starts {card['history_start'][:4]}"
    return card["earlier_label"] if card["freq"] in ("daily", "weekly") else card["earlier_label"]


def chart_parts(card, pw, ph, ink=T.TEXT, grid=T.LINE, muted=GREY_ON_DARK, accent=HILITE, line_w=7, font=26, ring=BG):
    """{"line", "marker", "level"}: three SVGs of the same pw x ph box. line: three hairlines and the series with a dot on
    the newest reading. marker: the vertical line, a ring on the earlier reading, its date and value above the plot.
    level: the dashed line from the earlier reading across to the newest."""
    g = geom(card, pw, ph)
    poly = " ".join(f"{x},{y}" for x, y in g["pts"])
    lines = "".join(f'<line x1="0" y1="{ph * f:.0f}" x2="{pw}" y2="{ph * f:.0f}" stroke="{grid}" stroke-width="2"/>' for f in (0.0, 0.5, 1.0))
    head = f'<svg width="{pw}" height="{ph}" viewBox="0 0 {pw} {ph}" style="position:absolute;left:0;top:0;overflow:visible">'
    cx, cy = g["cur"]
    ex, ey = g["ear"]
    line = (head + lines + f'<polyline points="{poly}" fill="none" stroke="{ink}" stroke-width="{line_w}" stroke-linejoin="round" '
            f'stroke-linecap="round"/><circle cx="{cx}" cy="{cy}" r="{line_w * 2}" fill="{accent}"/></svg>')
    lab, val = marker_label(card), (card["earlier_text"] or "")
    # the label is centred on the marker and pulled inside the plot's width
    anchor = "start" if ex < pw * 0.18 else "middle"
    tx = ex + (6 if anchor == "start" else 0)
    marker = (head + f'<line x1="{ex}" y1="-6" x2="{ex}" y2="{ph}" stroke="{accent}" stroke-width="3"/>'
              f'<circle cx="{ex}" cy="{ey}" r="{line_w * 2}" fill="{ring}" stroke="{accent}" stroke-width="{line_w - 1}"/>'
              f'<text x="{tx}" y="-{font * 1.45:.0f}" fill="{accent}" font-size="{font}" font-weight="800" text-anchor="{anchor}" '
              f'font-family="Libre Franklin, sans-serif">{T.e(lab)}</text>'
              + (f'<text x="{tx}" y="-{font * 0.45:.0f}" fill="{muted}" font-size="{font - 2}" font-weight="500" text-anchor="{anchor}" '
                 f'font-family="Libre Franklin, sans-serif">{T.e(val)}</text>' if val else "") + '</svg>')
    level = (head + f'<line x1="{ex}" y1="{cy}" x2="{cx}" y2="{cy}" stroke="{accent}" stroke-width="3" stroke-dasharray="4 10" '
             f'stroke-linecap="round"/></svg>')
    return {"line": line, "marker": marker, "level": level, "geom": g}


def _hl(text, phrase, color=HILITE):
    """The claim as card text with `phrase` (the earlier date) set apart by an underline in `color`, the ink of its ground."""
    if phrase and phrase in text:
        a, b = text.split(phrase, 1)
        return (T.t(a) + f'<span style="color:{color};text-decoration:underline;text-decoration-thickness:5px;text-underline-offset:9px">'
                f'{T.t(phrase)}</span>' + T.t(b))
    return T.t(text)


def earlier_phrase(card):
    return f"record {card['direction']}" if card["record"] else month_year(d_(card["earlier_date"]), card["freq"])


# --- the Short ---------------------------------------------------------------------------------------------------

PLOT = (LEFT, 870, RIGHT - LEFT, 360)         # x, y, w, h of the plot on the 1080x1920 frame
CHIP_Y, CHIP_H = 1300, 112
SECONDS = 12.0


def _wrap_page(inner, bg=True):
    from . import reelcard as RC
    return RC._wrap(f'{f"<div style=position:absolute;inset:0;background:{BG}></div>" if bg else ""}{inner}')


def base_html(card):
    """Frame 0: the wordmark row, the claim as one sentence with the earlier date highlighted, the empty plot's bounds
    (dates under it) and the source line. Everything else arrives over it."""
    from . import reelcard as RC
    px, py, pw, ph = PLOT
    first = day_label(d_(card["points"][0][0])) if card["freq"] in ("daily", "weekly") else month_year(d_(card["points"][0][0]), card["freq"])
    claim_html = (f'<div class="hd" data-fit data-max="100" data-min="58" data-lines="5" data-room="440" data-lh="1.07" style="font-size:100px;font-weight:800;'
                  f'line-height:1.07;letter-spacing:{T.HEAD_TRACK};text-wrap:pretty;overflow-wrap:normal">{_hl(card["claim"], earlier_phrase(card))}</div>')
    inner = (f'<div style="position:absolute;left:{LEFT}px;width:{RIGHT - LEFT}px;top:250px">{RC._wordmark()}</div>'
             f'<div style="position:absolute;left:{LEFT}px;width:{RIGHT - LEFT}px;top:330px;height:440px;display:flex;'
             f'flex-direction:column;justify-content:flex-start">{claim_html}</div>'
             f'<div class="num" style="position:absolute;left:{px}px;width:{pw}px;top:{py + ph + 14}px;display:flex;justify-content:space-between;'
             f'font-size:26px;font-weight:700;color:{GREY_ON_DARK}"><span>{T.e(first)}</span><span style="color:{T.TEXT}">{T.e(card["obs_label"])}</span></div>'
             f'<div data-bleed style="position:absolute;left:0;right:0;top:{CHIP_Y + CHIP_H + 4}px;height:3px;background:{T.TEXT}"></div>'
             f'<div data-credit style="position:absolute;left:{LEFT}px;width:{RIGHT - LEFT}px;top:{CHIP_Y + CHIP_H + 22}px;font-size:22px;'
             f'font-weight:500;line-height:1.3;color:{GREY_ON_DARK}">{T.e(short_source(card))}</div>')
    return _wrap_page(inner)


def short_source(card):
    who = "FRED" if card["source"] == "fred" else "Eurostat"
    return (f"{card['publisher']}, via {who}, series {card['code']}. Updated {day_label(d_(card['updated']))}. "
            f"Latest vintage, fetched {day_label(d_(card['fetched']))}.") if card["source"] == "fred" else (
            f"Eurostat dataset {card['code']}. Updated {day_label(d_(card['updated']))}. Latest vintage, fetched {day_label(d_(card['fetched']))}.")


def svg_layer(svg, x, y):
    """A transparent full-frame page holding one chart SVG at (x, y)."""
    return _wrap_page(f'<div style="position:absolute;left:{x}px;top:{y}px">{svg}</div>', bg=False)


def chip_html(chip, i=0):
    return _wrap_page(
        f'<div style="position:absolute;left:{LEFT + i * 260}px;top:{CHIP_Y}px;width:240px;height:{CHIP_H}px;border-top:3px solid {HILITE};padding-top:12px">'
        f'<div style="font-size:24px;font-weight:700;color:{GREY_ON_DARK};line-height:1.15">{T.e(chip["name"])}</div>'
        f'<div class="num serif" style="margin-top:6px;font-size:54px;font-weight:600;letter-spacing:-0.02em;line-height:1">{T.e(chip["value"])}</div></div>',
        bg=False)


def chips_header(card):
    return ""


def shoot(html_text, png, w, h):
    """The page as a PNG on a transparent ground (cardvideo.shoot_layer's way), but a Chrome that writes the picture and
    then stalls in teardown on a loaded machine (exit 2 after the watchdog) still counts: the file is what is judged."""
    import subprocess
    import tempfile
    from pathlib import Path
    from . import render as R
    png = Path(png)
    with tempfile.NamedTemporaryFile("w", suffix=".html", delete=False) as f:
        f.write(html_text)
    try:
        for attempt in (1, 2):
            png.unlink(missing_ok=True)
            with tempfile.TemporaryDirectory() as profile:
                try:
                    subprocess.run([R.CHROME, "--headless=new", "--use-mock-keychain", "--mute-audio", "--disable-gpu", "--hide-scrollbars", "--disable-crash-reporter",
                                    "--disable-breakpad", f"--user-data-dir={profile}", f"--window-size={w},{h}",
                                    "--default-background-color=00000000", "--virtual-time-budget=6000", f"--screenshot={png}",
                                    f"file://{f.name}"], capture_output=True, timeout=120)
                except subprocess.TimeoutExpired:
                    pass
            if png.exists() and png.stat().st_size > 1000:
                return png
        raise RuntimeError("Chrome wrote no picture")
    finally:
        Path(f.name).unlink(missing_ok=True)


def build_short(job, out_mp4):
    """The Short: frame 0 is the claim; the line draws left to right; a marker jumps back to the earlier reading; a dashed
    level line joins it to now; the other readings of that month arrive one by one; the site, then frame 0 again."""
    import subprocess
    import tempfile
    from pathlib import Path
    from . import audio
    from . import cardvideo as CV
    from . import reelcard as RC
    card = job["card"]
    px, py, pw, ph = PLOT
    parts = chart_parts(card, pw, ph)
    g = parts["geom"]
    dx = g["cur"][0] - g["ear"][0]
    chips = card["chips"][:3]
    end = RC.layer({"end_line": "More numbers:"}, "plain", "end")
    out_mp4 = Path(out_mp4)
    out_mp4.parent.mkdir(parents=True, exist_ok=True)
    total = SECONDS
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        shots = {"base": base_html(card), "line": svg_layer(parts["line"], px, py), "marker": svg_layer(parts["marker"], px, py),
                 "level": svg_layer(parts["level"], px, py), "end": end}
        for i, c in enumerate(chips):
            shots[f"chip{i}"] = chip_html(c, i)
        from . import gate as G
        problems = []
        for name, html_ in shots.items():
            if name not in ("end", "line", "marker", "level"):    # the frame's text: nothing in the app's zones, nothing clipped
                problems += [f"{name}: {p}" for p in G.layout_problems(G.measure(html_, "reel"), "reel")]
        if problems:
            raise CV.GateFail("; ".join(problems)[:500])
        for name, html_ in shots.items():
            shoot(html_, tmp / f"{name}.png", W, H)
        names = ["base", "line", "marker", "level"] + [f"chip{i}" for i in range(len(chips))] + ["end", "base"]
        cmd = ["ffmpeg", "-y", "-loglevel", "error"]
        for n in names:
            cmd += ["-loop", "1", "-framerate", str(CV.FPS), "-t", f"{total}", "-i", str(tmp / f"{n}.png")]
        # the curtain hides the line to the right of the drawing point; flat ground, so it leaves no seam
        cmd += ["-f", "lavfi", "-t", f"{total}", "-i", f"color=c={BG}:s={pw + 40}x{ph + 40}:r={CV.FPS}"]
        cur_i = len(names)
        bed = audio.track(tmp / "sound.wav", total, None)
        cmd += ["-i", str(bed)]
        t_draw, d_draw, t_jump, d_jump, t_lvl = 0.7, 2.8, 4.0, 0.6, 4.7
        ease = lambda t0, d: f"(3*pow(min(max((t-{t0})/{d},0),1),2)-2*pow(min(max((t-{t0})/{d},0),1),3))"  # noqa: E731
        f = ["[0:v]format=rgba[v0]"]
        f.append("[1:v]format=rgba[l1];[v0][l1]overlay=0:0:format=auto[v1]")
        f.append(f"[{cur_i}:v]format=rgba[cur];[v1][cur]overlay=x='{px - 4}+{pw + 28}*{ease(t_draw, d_draw)}':y={py - 30}:format=auto:eval=frame[v2]")
        # the marker: invisible until it jumps, then slides from the newest reading back to the earlier one
        f.append(f"[2:v]format=rgba,fade=t=in:st={t_jump}:d=0.15:alpha=1[m];"
                 f"[v2][m]overlay=x='{dx:.1f}*pow(1-min(max((t-{t_jump})/{d_jump},0),1),3)':y=0:format=auto:eval=frame[v3]")
        f.append(f"[3:v]format=rgba,fade=t=in:st={t_lvl}:d=0.4:alpha=1[lv];[v3][lv]overlay=0:0:format=auto[v4]")
        last, k = "v4", 4
        for i in range(len(chips)):
            t_in = 5.2 + 0.45 * i
            f.append(f"[{k}:v]format=rgba,fade=t=in:st={t_in:.2f}:d=0.4:alpha=1[c{i}];[{last}][c{i}]overlay=0:0:format=auto[w{i}]")
            last, k = f"w{i}", k + 1
        t_end = total - 3.1
        f.append(f"[{k}:v]format=rgba,fade=t=in:st={t_end:.2f}:d=0.5:alpha=1[e];[{last}][e]overlay=0:0:format=auto[ve]")
        f.append(f"[{k + 1}:v]format=rgba,fade=t=in:st={total - 0.6:.2f}:d=0.6:alpha=1[b];[ve][b]overlay=0:0:format=auto[vb]")
        f.append("[vb]scale=out_color_matrix=bt709:out_range=tv:flags=lanczos,format=yuv420p[v]")
        cmd += ["-filter_complex", ";".join(f), "-map", "[v]", "-map", f"{cur_i + 1}:a", "-t", f"{total}", "-r", str(CV.FPS)] + CV.ENCODE + [str(out_mp4)]
        subprocess.run(cmd, check=True, capture_output=True, text=True, timeout=900)
        CV.gate_frame(out_mp4, at=7.0)
    return out_mp4


# --- Instagram: the cover and two slides --------------------------------------------------------------------------

def cover_words(card):
    word = "Highest" if card["direction"] == "high" else "Lowest"
    if card["record"]:
        return f"Record {card['direction']}", f"data from {card['history_start'][:4]}"
    if card["tie"]:
        return "Level with", earlier_phrase(card)
    return f"{word} since", earlier_phrase(card)


def paper_chart(card, pw, ph):
    """The three chart SVGs stacked in one box, in ink on paper; room above for the marker's label."""
    parts = chart_parts(card, pw, ph, ink=T.TEXT, grid=T.LINE, muted=T.GREY, accent=T.TEXT, line_w=7, font=30, ring=T.FIELD)
    return (f'<div style="position:relative;width:{pw}px;height:{ph}px;margin-top:100px;flex:none">{parts["line"]}{parts["level"]}{parts["marker"]}</div>')


def axis_row(card):
    first = card["points"][0][0]
    f = day_label(d_(first)) if card["freq"] in ("daily", "weekly") else month_year(d_(first), card["freq"])
    return (f'<div class="num" style="margin-top:22px;display:flex;justify-content:space-between;font-size:28px;font-weight:700;color:{T.GREY}">'
            f'<span>{T.e(f)}</span><span style="color:{T.TEXT}">{T.e(card["obs_label"])}</span></div>')


def credit(card, size=24):
    return (f'<div data-credit style="margin-top:22px;font-size:{size}px;line-height:1.35;color:{T.GREY}">'
            f'{T.e(short_source(card))}</div>')


def kicker(card):
    return f"Last time · {card['code']} · {day_label(d_(card['fetched']))}"


def slide_cover(card):
    l1, l2 = cover_words(card)
    inner = (f'<div style="margin-top:40px;font-size:40px;font-weight:700;line-height:1.15;color:{T.GREY}">{T.t(card["name"])}</div>'
             # the two cover lines are one headline the browser sizes to the slide (templates._page runs the fit): at fixed
             # sizes a long month pushed the foot off the card
             f'<h1 class="hd" data-text data-fill data-max="150" data-lines="3" style="margin:14px 0 0;font-size:112px;font-weight:800;'
             f'line-height:1;letter-spacing:{T.HEAD_TRACK}">{T.t(l1)}<br>{T.t(l2)}</h1>'
             f'<div class="num serif" style="margin-top:28px;font-size:66px;font-weight:600;letter-spacing:-0.02em">{T.t(card["value_text"])}'
             f'<span style="font-family:{T.SANS};font-size:34px;font-weight:600;color:{T.GREY};letter-spacing:0"> {T.t(card["obs_label"])}</span></div>'
             + paper_chart(card, 936, 280) + axis_row(card) + credit(card, 22))
    return T._paper(kicker(card), inner)


def slide_chart(card):
    inner = (f'<div class="hd" style="margin-top:40px;font-size:68px;font-weight:800;line-height:1.07;letter-spacing:{T.HEAD_TRACK};text-wrap:pretty">'
             f'{_hl(card["claim"], earlier_phrase(card), T.TEXT)}</div>'
             + paper_chart(card, 936, 560) + axis_row(card) + credit(card, 24))
    return T._paper(kicker(card), inner)


def slide_context(card):
    pairs = [(c["name"], c["value"]) for c in card["chips"]]
    when = "" if card["record"] else month_year(d_(card["earlier_date"]), card["freq"])
    head = f"What else stood at {when}" if pairs else "The two readings"
    if not pairs:   # a quarterly or record card has no other series to read at that date: show the comparison itself
        pairs = [(f"Latest, {card['obs_label']}", card["value_text"])]
        pairs += [(f"{'Last this ' + ('high' if card['direction'] == 'high' else 'low')}, {card['earlier_label']}", card["earlier_text"])] if card["earlier_date"] \
            else [("Series starts", card["history_start"][:4])]
    big = len(pairs) < 3   # fewer rows: set them larger so the slide has no empty band (the visual gate's 15 %)
    pad, lab, val = (70, 46, 84) if big else (34, 42, 60)
    rows = "".join(
        f'<div style="display:flex;justify-content:space-between;align-items:baseline;padding:{pad}px 0;border-bottom:1px solid {T.LINE}">'
        f'<span style="font-size:{lab}px;font-weight:700">{T.t(n)}</span>'
        f'<span class="num serif" style="font-size:{val}px;font-weight:600;letter-spacing:-0.02em">{T.t(v)}</span></div>' for n, v in pairs)
    how = [f"Compared at the series' own frequency ({card['freq']}) and unit, {ADJ_WORDS[card['adj']]}."]
    if card["missing"]:
        how.append("No reading was published for " + ", ".join(card["missing"]) + (f" and {card['missing_more']} more" if card.get("missing_more") else "") + ".")
    how.append(f"Latest vintage, fetched {day_label(d_(card['fetched']))}: earlier readings may have been revised since first published.")
    if card.get("note"):
        how.append(card["note"])
    inner = (f'<div class="hd" style="margin-top:48px;font-size:80px;font-weight:800;line-height:1.05;letter-spacing:{T.HEAD_TRACK}">{T.t(head)}</div>'
             f'<div style="margin-top:30px">{rows}</div>'
             f'<div style="margin-top:52px;font-size:{38 if big else 34}px;line-height:1.38;color:{T.GREY}">{T.t(" ".join(how))}</div>' + credit(card, 26))
    return T._paper(kicker(card), inner)


def ig_caption(card):
    from . import desk as D
    text = card["caption"]
    line = "Chart drawn and written by AI from the series named above." if D.growth("caption_ai_line") else ""
    return text.replace("\n\n#economy #data", (f"\n\n{line}" if line else "") + f"\n\nMore numbers: {D.brand_domain()}/numbers/\n\n#economy #data #{card['series']}")


def ig_alts(card):
    return [f"Line chart of {card['name']} with the reading from {card['earlier_label'] or card['history_start'][:4]} marked: {card['claim']}.",
            f"The same chart in full, from {day_label(d_(card['points'][0][0]))} to {card['obs_label']}.",
            "Other readings from the earlier month: " + "; ".join(f"{c['name']} {c['value']}" for c in card["chips"]) + "." if card["chips"]
            else "How the comparison was made and where the data comes from."]


def render_instagram(card, outdir):
    """The cover and two slides as 1080x1350 JPEGs in outdir; returns their paths and any visual-gate problems."""
    from pathlib import Path
    from . import render as R
    outdir = Path(outdir)
    outdir.mkdir(parents=True, exist_ok=True)
    held, files = [], []
    for name, html_ in (("cover", slide_cover(card)), ("chart", slide_chart(card)), ("context", slide_context(card))):
        png = outdir / f"{name}.png"
        R.shoot(html_, png, 1080, 1350)
        held += [f"visual gate, {name} slide: {x}" for x in desk._gate(html_, png, None, "", "")]
        R.jpeg(png)
        png.unlink(missing_ok=True)
        files.append(f"{name}.jpg")
    return files, held


def queue_instagram(card, now=None):
    """Queue the carousel (queue/<day>-lasttime) the way desk.data_carousel does, under the same guards: paused, cooling
    down, no room in the day's feed cap, schedule full. Returns the post.json path or None; a card that could not be queued
    now stays unqueued and is tried again on the next run."""
    from datetime import timedelta as td
    now = now or desk.now()
    pid = f"{now:%Y-%m-%d}-lasttime"
    if (desk.QUEUE / pid / "post.json").exists():
        return desk.QUEUE / pid / "post.json"
    if desk.paused() or desk.cooldown_until():
        return None
    pending = sum(1 for p, _ in desk.posts() if p.get("status") == "queued" and p.get("kind") != "story")
    if desk.daily_cap() - desk.published_last_24h() - pending < 2 or desk.feed_room() < 1:
        return None
    last = desk._last_slot()
    when = max(now, last + td(minutes=desk.CONFIG["spacing_minutes"] + desk.extra_minutes(pid))) if last else now
    if when > now + td(hours=desk.CONFIG["max_hours_ahead"]):
        return None
    files, held = render_instagram(card, desk.MEDIA / pid)
    post = {"id": pid, "kind": "data", "batch": pid, "n": 1, "created": now.isoformat(timespec="seconds"), "tier": "instagram",
            "status": "queued", "publish_after": when.isoformat(timespec="seconds"), "cards": files, "caption": ig_caption(card),
            "urls": [], "headlines": [card["claim"]], "topic": "Economy", "series": card["series"], "story": "", "alts": ig_alts(card),
            "lasttime": card["key"]}
    if held:  # the gate held a slide: no safer layout exists for it, so the card goes without the carousel
        post.update(status="held", held=held)
        print(f"{pid}: Last Time carousel held by the visual gate: {'; '.join(held)[:300]}")
    desk._save(desk.QUEUE / pid / "post.json", post)
    print(f"queued {pid}: {card['claim']}")
    return desk.QUEUE / pid / "post.json"


def queue_pending(now=None, path=None):
    """Queue the carousel of the newest card from the last 36 hours that has none, one per run; a card the guards
    turned away is tried again on the next run."""
    now = now or desk.now()
    path = path or desk.STATE / "lasttime-cards.json"
    state = desk._load(path, {"cards": []})
    cut = (now - timedelta(hours=36)).isoformat()
    for card in sorted(state.get("cards", []), key=lambda c: c["created"], reverse=True):
        if card["created"] >= cut and not card.get("ig"):
            made = queue_instagram(card, now)
            if made:
                card["ig"] = made.parent.name
                desk._save(path, state)
            return made
    return None


# --- the Short's job and metadata ----------------------------------------------------------------------------------

def short_job(st, now=None, path=None, max_age_days=2):
    """The newest card of the last two days that no Short has been made from, as shorts.plan_jobs' job, or None."""
    now = now or desk.now()
    path = path or desk.STATE / "lasttime-cards.json"
    cut = (now - timedelta(days=max_age_days)).isoformat()
    for card in sorted(desk._load(path, {"cards": []}).get("cards", []), key=lambda c: c["created"], reverse=True):
        key = f"lasttime-{card['key']}"
        if card["created"] >= cut and key not in st.get("attempted", {}):
            return {"structure": "lasttime", "key": key, "card": card}
    return None


def metadata(job):
    """The YouTube videos resource: the claim as the title, the caption with its series ID and dates as the description."""
    from . import shorts as SH
    card = job["card"]
    url = desk.CONFIG["site_url"] + "/numbers/" + ("?utm_source=youtube&utm_medium=social" if desk.growth("utm") else "")
    body = card["caption"].replace("\n\n#economy #data", "")
    ai = "Chart drawn and written by AI from the series named above." if desk.growth("shorts_ai_line") else ""
    return SH._resource(card["claim"], [f"More numbers: {url}", "", body, *(["", ai] if ai else []), "", "#Shorts #Economy #Data"])


# --- the site ------------------------------------------------------------------------------------------------------

def site_block(path=None, now=None, days=30, limit=4):
    """The "Last time" section of the numbers page: the newest cards, each with its chart, its claim and the series ID,
    updated date and vintage line. "" when there is none or the switch is off."""
    if not desk.growth("last_time"):
        return ""
    now = now or desk.now()
    path = path or desk.STATE / "lasttime-cards.json"
    cut = (now - timedelta(days=days)).isoformat()
    cards = [c for c in desk._load(path, {"cards": []}).get("cards", []) if c["created"] >= cut]
    cards = sorted(cards, key=lambda c: c["created"], reverse=True)[:limit]
    if not cards:
        return ""
    items = ""
    for c in cards:
        parts = chart_parts(c, 520, 150, ink="currentColor", grid="#8884", muted="#888", accent="currentColor", line_w=4, font=22, ring="transparent")
        chart = f'<div style="position:relative;width:520px;max-width:100%;height:150px;margin:44px 0 26px">{parts["line"]}{parts["level"]}{parts["marker"]}</div>'
        items += (f'<article class="lt"><h3>{T.e(c["claim"])}</h3>{chart}'
                  f'<p class="attr">Latest reading {T.e(c["obs_label"])}. {T.e(c["source_text"])} '
                  f'<a href="{T.e(c["source_url"])}">{T.e(c["code"])}</a></p></article>')
    return ('<section class="msec"><h2 class="sh">Last time</h2><p class="olead">When a number last stood this high or this low, '
            'checked against the series itself. Shown only when the earlier reading is five or more years back.</p>' + items + '</section>')


def main(argv=None):
    """python3 -m aidaily.lasttime scan: every series, its newest reading and where it stands, nothing written."""
    import sys
    argv = argv if argv is not None else sys.argv[1:]
    if argv[:1] != ["scan"]:
        print("usage: python3 -m aidaily.lasttime scan")
        return 2
    today = desk.now().date()
    for spec in SERIES:
        try:
            ld = load(spec, _get, today)
        except Exception as e:  # noqa: BLE001
            print(f"{spec['key']:<10} refused: {type(e).__name__}: {str(e)[:100]}")
            continue
        res = best(ld["obs"], spec["freq"])
        cur = ld["obs"][-1]
        state = "stale" if not fresh(ld, today) else ("CARD: " + claim(spec, res) if res else "no card")
        print(f"{spec['key']:<10} {when_label(cur[0], spec['freq']):<14} {fmt(spec, cur[1]):<16} {state}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
