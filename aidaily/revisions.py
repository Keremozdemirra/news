"""Revision Receipts: the first print of a US figure and every later vintage of it, from ALFRED.

ALFRED is the St. Louis Fed's archive of FRED series as they stood on each past release date (a "vintage"). Four series are
tracked: nonfarm payrolls (PAYEMS), the seasonally adjusted CPI (CPIAUCSL), real GDP growth (A191RL1Q225SBEA) and retail
and food services sales (RSAFS). Nothing here needs a key: ALFRED serves two public, keyless addresses, the list of a
series' vintage dates (the download page's selector) and one vintage as CSV (alfredgraph.csv?id=..&vintage_date=..).

Three things come out of it, all behind desk.json growth.revisions:

  run()         called from the hourly desk run; reads any new vintage, updates state/revisions.json (levels exactly as
                ALFRED prints them, one entry per change) and records an event for a vintage that arrived in the last
                EVENT_DAYS days: the receipt to post, with its claim sentence, lines and caption.
  build()       called from the site build; writes /revisions/ and /revisions/<series>/ (one-line definition, summary and
                the full vintage table) and, with Chrome, the receipt cards of recent events and the weekly card.
  card_html()   the receipt, 1080x1350 or 1080x1920, a "REVISED" stamp over the lines, the old figures struck through.

What a "figure" is. The headline number is derived from ALFRED's levels of the same vintage, never mixed across vintages:
payrolls = this month's level minus last month's (thousands of jobs); CPI and retail sales = the month-on-month percent
change, to one decimal; GDP = the growth rate ALFRED holds. A revision of last month's level therefore also moves this
month's headline, as it does in the agencies' own releases. The vintage tables show the levels beside the headline.

The vintage date is the day a figure reached ALFRED, which for these series is the release day; this module does not claim
it is the agency's official timestamp.
"""
import html
import json
import re
import shutil
from datetime import date, datetime, timedelta, timezone
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

from . import desk, feeds

EVENT_DAYS = 4         # a vintage this recent gets a receipt; older ones only update the tables
EVENT_KEEP_DAYS = 45   # receipts older than this leave the feed
MINUS = "−"
LIST_URL = "https://alfred.stlouisfed.org/series/downloaddata?seid={sid}"
CSV_URL = "https://alfred.stlouisfed.org/graph/alfredgraph.csv?id={sid}&cosd={cosd}&vintage_date={v}"
SERIES_URL = "https://alfred.stlouisfed.org/series?seid={sid}"
CREDIT = "ALFRED, Federal Reserve Bank of St. Louis"

# slug -> the series. freq M/Q is the period; n the periods shown; kind says how the headline is derived from the levels.
SERIES = {
    "payrolls": {"id": "PAYEMS", "name": "US nonfarm payrolls", "short": "payrolls", "be": "were", "freq": "M", "n": 13, "kind": "diff",
                 "agency": "U.S. Bureau of Labor Statistics", "release": "Employment Situation",
                 "headline": "Monthly change in jobs, thousands", "levels": "Jobs, thousands, seasonally adjusted",
                 "define": "A payroll revision is a change to a month's job count after its first print: the BLS revises "
                           "the monthly estimates in later reports and benchmarks the series to a fuller count."},
    "cpi": {"id": "CPIAUCSL", "name": "US CPI", "short": "CPI", "be": "was", "freq": "M", "n": 13, "kind": "pct",
            "agency": "U.S. Bureau of Labor Statistics", "release": "Consumer Price Index",
            "headline": "Month-on-month change, percent, seasonally adjusted", "levels": "Index 1982-84 = 100, seasonally adjusted",
            "define": "The seasonally adjusted CPI is revised once a year, when the BLS recalculates its seasonal factors for the "
                      "previous five years; the unadjusted index is not revised."},
    "gdp": {"id": "A191RL1Q225SBEA", "name": "US real GDP growth", "short": "GDP growth", "be": "was", "freq": "Q", "n": 8, "kind": "level",
            "agency": "U.S. Bureau of Economic Analysis", "release": "Gross Domestic Product",
            "headline": "Real GDP, percent change from the previous quarter, annual rate", "levels": "Percent, annual rate",
            "define": "GDP growth is revised in steps: the BEA publishes an advance estimate and replaces it with later "
                      "estimates and annual updates."},
    "retail-sales": {"id": "RSAFS", "name": "US retail sales", "short": "retail sales", "be": "were", "freq": "M", "n": 13, "kind": "pct",
                     "agency": "U.S. Census Bureau", "release": "Advance Monthly Retail Trade",
                     "headline": "Month-on-month change, percent, seasonally adjusted", "levels": "Millions of dollars, seasonally adjusted",
                     "define": "The Census Bureau publishes retail and food services sales as an advance estimate and replaces it "
                               "with a preliminary and then a revised estimate."},
}
DEFINITION = ("A revision is a change to a published figure after its first print; a vintage is the figure as it stood on one "
              "release date.")
MONTHS = ("January February March April May June July August September October November December").split()


# ----------------------------------------------------------------------------------------------------------- dates

def _d(s):
    return date.fromisoformat(s)


def _step(day, freq, k):
    """The first day of the period k periods after `day` (k may be negative)."""
    m = day.year * 12 + day.month - 1 + k * (3 if freq == "Q" else 1)
    return date(m // 12, m % 12 + 1, 1)


def window_start(now, freq, n):
    """First day of the oldest period shown: n periods ending with the latest period that can already have a print."""
    today = now.date() if isinstance(now, datetime) else now
    cur = date(today.year, (today.month - 1) // 3 * 3 + 1, 1) if freq == "Q" else today.replace(day=1)
    return _step(cur, freq, -n)


def obs_label(obs, freq):
    d = _d(obs)
    return f"Q{(d.month - 1) // 3 + 1} {d.year}" if freq == "Q" else f"{MONTHS[d.month - 1]} {d.year}"


def day_label(v):
    d = _d(v)
    return f"{MONTHS[d.month - 1][:3]} {d.day}, {d.year}"


# ------------------------------------------------------------------------------------------------- ALFRED parsing

def parse_vintages(page):
    """The vintage dates of a series from ALFRED's download page: the options of its vintage selector."""
    return sorted(set(re.findall(r'<option[^>]*value="(\d{4}-\d\d-\d\d)"', page)))


def parse_csv(text, sid):
    """{observation date: value as ALFRED prints it} from one vintage's CSV. Missing values ('.') are left out."""
    rows = text.strip().splitlines()
    if not rows or not rows[0].startswith("observation_date,") or sid not in rows[0]:
        raise ValueError(f"not an ALFRED CSV for {sid}: {rows[:1]}")
    out = {}
    for line in rows[1:]:
        k, _, v = line.partition(",")
        if re.fullmatch(r"\d{4}-\d\d-\d\d", k) and re.fullmatch(r"-?\d+(\.\d+)?", v.strip()):
            out[k] = v.strip()
    return out


def _get(url):
    return feeds.http_get(url, timeout=30).decode("utf-8", "replace")


# ------------------------------------------------------------------------------------------------------ the state

def update(sd, slug, get, now):
    """Reads every vintage of the series that is new since the last run. sd is the series' state:
    {"obs": {date: [[vintage, value], ...]}, "last": last vintage read}. Only a change of value is stored. Returns the new
    vintage dates, oldest first. One failed vintage stops the series there, so the next run resumes from it."""
    cfg = SERIES[slug]
    start = window_start(now, cfg["freq"], cfg["n"])
    base = _step(start, cfg["freq"], -1) if cfg["kind"] != "level" else start
    first_possible = _step(start, cfg["freq"], 1).isoformat()  # the oldest period cannot have a print before its period ends
    listed = parse_vintages(get(LIST_URL.format(sid=cfg["id"])))
    todo = [v for v in listed if v >= first_possible and v > sd.get("last", "") and v <= now.date().isoformat()]
    got = []
    for v in todo:
        rows = parse_csv(get(CSV_URL.format(sid=cfg["id"], cosd=base.isoformat(), v=v)), cfg["id"])
        for obs, val in rows.items():
            if obs < base.isoformat():
                continue
            hist = sd.setdefault("obs", {}).setdefault(obs, [])
            if not hist or hist[-1][1] != val:
                hist.append([v, val])
        sd["last"] = v
        got.append(v)
    sd["obs"] = {o: h for o, h in sd.get("obs", {}).items() if o >= base.isoformat()}
    sd["vintages"] = sorted(set(sd.get("vintages", [])) | set(got))
    return got


# --------------------------------------------------------------------------------------- the figures of an observation

def _asof(hist, v):
    """The value in force on vintage v: the last stored change at or before it, else None."""
    val = None
    for when, x in hist or []:
        if when <= v:
            val = x
    return val


def headline(kind, level, prev):
    """The headline figure from one vintage's levels, as a Decimal rounded the way it is shown; None when it cannot be made."""
    if level is None:
        return None
    L = Decimal(level)
    if kind == "level":
        return L.quantize(Decimal("0.1"), ROUND_HALF_UP)
    if prev is None:
        return None
    P = Decimal(prev)
    if kind == "diff":
        return L - P
    return ((L / P - 1) * 100).quantize(Decimal("0.1"), ROUND_HALF_UP)


def prev_obs(obs, freq):
    return _step(_d(obs), freq, -1).isoformat()


def lines(sd, slug, obs):
    """Every vintage at which something about the observation changed, oldest first:
    [{"vintage", "level", "prev_level", "value" (headline Decimal), "moved" (headline differs from the line before)}].
    The first print is the first vintage that holds the observation."""
    cfg = SERIES[slug]
    hist = sd.get("obs", {}).get(obs)
    if not hist:
        return []
    ph = sd["obs"].get(prev_obs(obs, cfg["freq"])) if cfg["kind"] != "level" else None
    vs = sorted({v for v, _ in hist} | ({v for v, _ in ph if v > hist[0][0]} if ph else set()))
    out, last = [], None
    for v in vs:
        lv, pv = _asof(hist, v), _asof(ph, v)
        val = headline(cfg["kind"], lv, pv)
        if val is None:
            continue
        out.append({"vintage": v, "level": lv, "prev_level": pv, "value": val, "moved": last is None or val != last})
        last = val
    return out


def shown_obs(sd, slug, now):
    start = window_start(now, SERIES[slug]["freq"], SERIES[slug]["n"]).isoformat()
    return sorted(o for o in sd.get("obs", {}) if o >= start)


def fmt(kind, val):
    """A headline figure as printed on a card: signed, with its unit."""
    s = f"{abs(val):,}" if kind == "diff" else f"{abs(val):.1f}"
    unit = "K" if kind == "diff" else "%"
    return f"{'+' if val > 0 else MINUS if val < 0 else ''}{s}{unit}"


def fmt_net(kind, val):
    """A difference of two headline figures in plain units: jobs for payrolls, percentage points otherwise."""
    s = f"{abs(val):,}" if kind == "diff" else f"{abs(val):.1f}"
    unit = "K jobs" if kind == "diff" else " percentage points"
    return f"{'+' if val > 0 else MINUS if val < 0 else ''}{s}{unit}"


def fmt_net_short(kind, val):
    s = f"{abs(val):,}" if kind == "diff" else f"{abs(val):.1f}"
    unit = "K" if kind == "diff" else " pp"
    return f"{'+' if val > 0 else MINUS if val < 0 else ''}{s}{unit}"


def fmt_level(slug, level):
    if level is None:
        return ""
    d = Decimal(level)
    return f"{d:,.0f}" if SERIES[slug]["kind"] == "diff" or slug == "retail-sales" else (f"{d:.3f}" if slug == "cpi" else f"{d:.1f}")


def relative(first, net):
    """One sentence on the size of the net revision against the first print."""
    if net == 0:
        return "The latest vintage equals the first print."
    if first == 0:
        return "The first print was zero."
    return f"The net revision is {round(abs(net) / abs(first) * 100)}% of the first print."


def moved_lines(sd, slug, obs):
    return [x for x in lines(sd, slug, obs) if x["moved"]]


def claim(slug, obs, ls):
    """The sentence a card opens on: what was revised, from what to what. 30 to 95 characters or a shorter form."""
    cfg = SERIES[slug]
    k, per = cfg["kind"], obs_label(obs, cfg["freq"])
    a, b = fmt(k, ls[0]["value"]), fmt(k, ls[-1]["value"])
    if len(ls) == 1:
        return f"{per} {cfg['short']} first printed at {a}."
    for text in (f"{per} {cfg['short']} {cfg['be']} revised from {a} to {b}.", f"{per} {cfg['short']}: {a}, revised to {b}.",
                 f"{cfg['short'].capitalize()} for {per} went from {a} to {b}."):
        if 30 <= len(text) <= 95:
            return text
    return text


def make_event(sd, slug, obs, v, now):
    """The receipt of one observation as it stands at vintage v (later vintages are left out)."""
    cfg = SERIES[slug]
    k = cfg["kind"]
    ls = [x for x in moved_lines(sd, slug, obs) if x["vintage"] <= v]
    if not ls:
        return None
    first, last = ls[0], ls[-1]
    net = last["value"] - first["value"]
    items = []
    for i, x in enumerate(ls):
        items.append({"label": "1st print" if i == 0 else f"Revision {i}", "vintage": x["vintage"], "vintage_label": day_label(x["vintage"]),
                      "value": fmt(k, x["value"]), "change": "" if i == 0 else fmt_net_short(k, x["value"] - ls[i - 1]["value"]),
                      "level": x["level"]})
    stamp = "REVISED" if len(ls) > 1 else "FIRST PRINT"
    text = claim(slug, obs, ls)
    caption = (f"{text} First print {day_label(first['vintage'])}"
               + (f", latest vintage {day_label(last['vintage'])}. Net change {fmt_net(k, net)}. {relative(first['value'], net)}" if len(ls) > 1 else ".")
               + f" Source: {CREDIT} ({cfg['id']}); vintage dates are the days ALFRED first held each figure. "
               f"All vintages: https://boardread.news/revisions/{slug}/")
    return {"key": f"{slug}-{obs}-{v}", "series": slug, "series_id": cfg["id"], "name": cfg["name"], "short": cfg["short"], "obs": obs,
            "obs_label": obs_label(obs, cfg["freq"]), "vintage": v, "stamp": stamp, "claim": text, "lines": items,
            "net": fmt_net(k, net) if len(ls) > 1 else "", "net_short": fmt_net_short(k, net) if len(ls) > 1 else "", "relative": relative(first["value"], net) if len(ls) > 1 else "",
            "headline": cfg["headline"], "caption": caption, "url": f"https://boardread.news/revisions/{slug}/",
            "source": {"name": CREDIT, "url": SERIES_URL.format(sid=cfg["id"])}, "created": now.isoformat(timespec="seconds")}


def event_for(sd, slug, v, now):
    """The receipt for the vintage v of a series, or None. A vintage that revised earlier figures gets the observation whose
    headline moved most in that vintage; one that revised nothing gets the first print of the new observation."""
    best, newest = None, None
    for obs in sorted(sd.get("obs", {})):
        ls = lines(sd, slug, obs)
        if not ls or (obs < window_start(now, SERIES[slug]["freq"], SERIES[slug]["n"]).isoformat()):
            continue
        mv = [x for x in ls if x["moved"]]
        for i, x in enumerate(mv):
            if x["vintage"] != v:
                continue
            if i == 0:
                newest = obs
            else:
                step = abs(x["value"] - mv[i - 1]["value"])
                if best is None or step >= best[0]:
                    best = (step, obs)
    pick = best[1] if best else newest
    return make_event(sd, slug, pick, v, now) if pick else None


# ----------------------------------------------------------------------------------------------------------- weekly

def weekly(state, now, days=7):
    """The biggest revisions of the last `days` days: observations whose headline moved at a vintage in that time, ranked by
    the size of the net revision against the first print, one per series."""
    cut = (now - timedelta(days=days)).date().isoformat()
    today = now.date().isoformat()
    out = []
    for slug, sd in state.get("series", {}).items():
        cands = []
        for obs in shown_obs(sd, slug, now):
            mv = [x for x in moved_lines(sd, slug, obs) if x["vintage"] <= today]
            if len(mv) < 2 or not any(cut < x["vintage"] <= today for x in mv[1:]):
                continue
            net = mv[-1]["value"] - mv[0]["value"]
            if net == 0:
                continue
            rel = abs(net) / abs(mv[0]["value"]) if mv[0]["value"] != 0 else Decimal(0)
            cands.append((rel, abs(net), obs, mv, net))
        if cands:
            rel, _, obs, mv, net = max(cands, key=lambda c: (c[0], c[1], c[2]))
            k = SERIES[slug]["kind"]
            out.append({"series": slug, "name": SERIES[slug]["short"], "obs": obs, "obs_label": obs_label(obs, SERIES[slug]["freq"]),
                        "first": fmt(k, mv[0]["value"]), "latest": fmt(k, mv[-1]["value"]), "net": fmt_net_short(k, net),
                        "net_long": fmt_net(k, net), "relative": relative(mv[0]["value"], net), "first_vintage": mv[0]["vintage"],
                        "latest_vintage": mv[-1]["vintage"], "rel": float(rel)})
    out.sort(key=lambda x: -x["rel"])
    return {"from": cut, "to": today, "items": out}


# ----------------------------------------------------------------------------------------------------------- the run

def _state(path):
    s = desk._load(path, {})
    s.setdefault("series", {})
    s.setdefault("events", [])
    return s


def run(now=None, get=_get, path=None, every_hours=2):
    """Reads new vintages, records the receipts of the fresh ones. Returns the new events. One series failing leaves the
    others alone and keeps its own state where it was. The desk run is hourly; ALFRED is read at most every `every_hours`."""
    now = now or desk.now()
    path = path or desk.STATE / "revisions.json"
    state = _state(path)
    if every_hours and state.get("updated") and now - datetime.fromisoformat(state["updated"]) < timedelta(hours=every_hours):
        return []
    made, fresh_cut = [], (now - timedelta(days=EVENT_DAYS)).date().isoformat()
    seen = {e["key"] for e in state["events"]}
    for slug in SERIES:
        sd = json.loads(json.dumps(state["series"].get(slug, {})))  # a copy: a failed read must not leave half of it behind
        try:
            got = update(sd, slug, get, now)
        except Exception as e:  # noqa: BLE001  one dead page never stops the other series
            print(f"revisions: {slug}: {type(e).__name__}: {str(e)[:120]}")
            continue
        state["series"][slug] = sd
        for v in got:
            if v < fresh_cut:
                continue
            ev = event_for(sd, slug, v, now)
            if ev and ev["key"] not in seen:
                state["events"].append(ev)
                made.append(ev)
                seen.add(ev["key"])
    keep = (now - timedelta(days=EVENT_KEEP_DAYS)).date().isoformat()
    state["events"] = [e for e in state["events"] if e["vintage"] >= keep]
    state["updated"] = now.isoformat(timespec="seconds")
    if state != _state(path) or not path.exists():
        desk._save(path, state)
    return made


# ----------------------------------------------------------------------------------------------------------- the card

ASSETS = Path(__file__).resolve().parent.parent / "assets-site"
INK, PAPER, GREY, RULE = "#121212", "#FFFFFF", "#5A5A5A", "#C9C9C9"
SIZES = {"1350": (1080, 1350, 90, 90, 100, 90), "1920": (1080, 1920, 250, 400, 90, 130)}  # w, h, top, bottom, left, right
MAX_LINES = 5


def cap(s):
    return s[:1].upper() + s[1:]


def e(s):
    return html.escape(str(s), quote=True)


def _faces():
    return "".join(f"@font-face{{font-family:'Libre Franklin';font-weight:{w};src:url('file://{ASSETS / 'fonts' / f'LibreFranklin-{w}.woff2'}') format('woff2')}}"
                   for w in (400, 600, 800))


def _rows(items, latest_bold=True):
    """Receipt lines; when there are more than MAX_LINES the middle ones are folded into one line that says how many."""
    shown = items
    gap = 0
    if len(items) > MAX_LINES:
        gap = len(items) - (MAX_LINES - 1)
        shown = items[:1] + items[-(MAX_LINES - 2):]
    out = []
    for i, it in enumerate(shown):
        if gap and i == 1:
            out.append(f'<div class="fold">{gap} more revision{"s" if gap > 1 else ""}</div>')
        last = it is items[-1]
        cls = "r now" if last and len(items) > 1 else "r old" if len(items) > 1 else "r"
        out.append(f'<div class="{cls}"><span class="lb">{e(it["label"])}<small>{e(it["vintage_label"])}</small></span><i></i>'
                   f'<b class="v">{e(it["value"])}</b><span class="d">{e(it["change"])}</span></div>')
    return "".join(out)


def card_html(ev, size="1350"):
    """The receipt as a page of 1080x1350 or 1080x1920. The claim sits on the dark ground, the lines on a white slip with a torn
    edge; earlier figures are struck through, the latest is bold, the stamp lies across the header."""
    w, h, top, bottom, left, right = SIZES[size]
    n = len(ev["claim"])
    fs = 66 if n <= 48 else 58 if n <= 70 else 52
    net_row = ""
    if len(ev["lines"]) > 1:
        net_row = (f'<div class="net"><span>Net change</span><i></i><b>{e(ev["net_short"])}</b></div>'
                   f'<p class="rel">{e(ev["relative"])}</p>')
    return f"""<!doctype html><meta charset="utf-8"><style>{_faces()}
*{{box-sizing:border-box;margin:0}}body{{width:{w}px;height:{h}px;background:{INK};color:{PAPER};font-family:'Libre Franklin',Arial,sans-serif;overflow:hidden;position:relative}}
.col{{position:absolute;left:{left}px;right:{right}px;top:{top}px;bottom:{bottom}px;display:flex;flex-direction:column}}
.kick{{font-weight:600;font-size:28px;letter-spacing:.14em;text-transform:uppercase;color:#C9C9C9}}
h1{{font-weight:800;font-size:{fs}px;line-height:1.08;letter-spacing:-.03em;margin:18px 0 40px;text-wrap:balance}}
.slip{{position:relative;background:{PAPER};color:{INK};padding:44px 48px 52px;margin-bottom:26px}}
.slip:after{{content:"";position:absolute;left:0;right:0;bottom:-19px;height:20px;background:url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' width='32' height='20'%3E%3Cpath d='M0 0H32L16 20Z' fill='white'/%3E%3C/svg%3E") repeat-x}}
.slip .s{{font-weight:800;font-size:42px;letter-spacing:-.02em}}
.slip .u{{font-weight:400;font-size:30px;color:{GREY};margin-top:6px;padding-bottom:44px}}
.hr{{border-top:3px dashed {RULE};margin:30px 0}}
.r{{display:flex;align-items:baseline;gap:14px;padding:12px 0;font-variant-numeric:tabular-nums}}
.r i,.net i{{flex:1;border-bottom:3px dotted {RULE};transform:translateY(-8px)}}
.lb{{font-weight:600;font-size:36px;white-space:nowrap}}.lb small{{display:block;font-weight:400;font-size:26px;color:{GREY};margin-top:2px}}
.v{{font-weight:800;font-size:46px;letter-spacing:-.02em}}.d{{font-weight:600;font-size:30px;color:{GREY};min-width:150px;text-align:right}}
.r.old .v{{text-decoration:line-through;text-decoration-thickness:4px;color:{GREY};font-weight:600}}
.r.now .v{{font-size:58px}}
.fold{{font-size:26px;color:{GREY};padding:6px 0 6px 0;font-weight:600}}
.net{{display:flex;align-items:baseline;gap:14px;font-variant-numeric:tabular-nums}}.net span{{font-weight:800;font-size:34px;letter-spacing:.1em;text-transform:uppercase}}.net b{{font-weight:800;font-size:60px;letter-spacing:-.02em}}
.rel{{font-size:30px;color:{GREY};margin-top:10px;font-weight:400}}
.stamp{{position:absolute;right:40px;top:98px;border:8px solid {INK};border-radius:12px;padding:6px 22px 2px;font-weight:800;font-size:{66 if ev["stamp"] == "REVISED" else 50}px;
letter-spacing:.08em;transform:rotate(-8deg);color:{INK};opacity:.92;background:rgba(255,255,255,.55)}}
.tight{{padding-top:34px;padding-bottom:36px}}.tight .stamp{{top:62px}}.tight .u{{padding-bottom:40px}}.tight .hr{{margin:18px 0}}.tight .r{{padding:5px 0}}.tight .lb{{font-size:32px}}.tight .lb small{{font-size:23px}}.tight .v{{font-size:40px}}.tight .r.now .v{{font-size:50px}}.tight .d{{font-size:27px}}.tight .net b{{font-size:52px}}.tight .rel{{font-size:27px;margin-top:4px}}
.src{{margin-top:auto;font-size:26px;line-height:1.35;color:#C9C9C9}}
.ft{{display:flex;justify-content:space-between;align-items:baseline;margin-top:20px;font-size:30px;font-weight:600}}.ft .w{{font-weight:800;font-size:40px;letter-spacing:-.055em}}
</style><body><div class="col"><div class="kick">Revision receipt</div><h1>{e(ev["claim"])}</h1>
<div class="slip{" tight" if len(ev["lines"]) >= 4 else ""}"><div class="stamp">{e(ev["stamp"])}</div><div class="s">{e(ev["name"])}</div><div class="u">{e(ev["obs_label"])}</div>
<div class="hr"></div>{_rows(ev["lines"])}<div class="hr"></div>{net_row or '<p class="rel">Later vintages will be added to this receipt.</p>'}</div>
<div class="src">Source: {e(CREDIT)}, series {e(ev["series_id"])}. Each date is the day ALFRED first held that figure.{" pp = percentage points." if " pp" in ev["net_short"] else ""}</div>
<div class="ft"><span class="w">boardread.</span><span>boardread.news/revisions/{e(ev["series"])}/</span></div></div></body>"""


def weekly_card_html(wk, size="1350"):
    w, h, top, bottom, left, right = SIZES[size]
    rows = "".join(f'<div class="wr"><div class="a"><b>{e(cap(it["name"]))}</b><small>{e(it["obs_label"])}</small></div>'
                   f'<div class="b"><s>{e(it["first"])}</s> <b>{e(it["latest"])}</b></div><div class="c">{e(it["net"])}</div></div>'
                   for it in wk["items"][:4])
    span = f"{day_label(wk['from'])} to {day_label(wk['to'])}"
    return f"""<!doctype html><meta charset="utf-8"><style>{_faces()}
*{{box-sizing:border-box;margin:0}}body{{width:{w}px;height:{h}px;background:{INK};color:{PAPER};font-family:'Libre Franklin',Arial,sans-serif;overflow:hidden;position:relative}}
.col{{position:absolute;left:{left}px;right:{right}px;top:{top}px;bottom:{bottom}px;display:flex;flex-direction:column}}
.kick{{font-weight:600;font-size:28px;letter-spacing:.14em;text-transform:uppercase;color:#C9C9C9}}
h1{{font-weight:800;font-size:76px;line-height:1.02;letter-spacing:-.035em;margin:18px 0 40px}}
.slip{{position:relative;background:{PAPER};color:{INK};padding:40px 48px 44px;margin-bottom:26px}}
.slip:after{{content:"";position:absolute;left:0;right:0;bottom:-19px;height:20px;background:url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' width='32' height='20'%3E%3Cpath d='M0 0H32L16 20Z' fill='white'/%3E%3C/svg%3E") repeat-x}}
.wr{{display:grid;grid-template-columns:1fr auto auto;gap:24px;align-items:baseline;padding:20px 0;border-top:3px dashed {RULE};font-variant-numeric:tabular-nums}}
.wr:first-child{{border-top:0}}.wr .a b{{display:block;font-weight:800;font-size:42px;letter-spacing:-.02em}}.wr small{{font-size:26px;color:{GREY};font-weight:400}}
.wr .b{{font-size:38px;font-weight:600;color:{GREY};white-space:nowrap}}.wr .b b{{color:{INK};font-weight:800;font-size:46px}}.wr .c{{font-weight:800;font-size:40px;min-width:150px;text-align:right}}
.cap{{font-size:26px;color:{GREY};margin-top:14px}}
.src{{margin-top:auto;font-size:26px;line-height:1.35;color:#C9C9C9}}
.ft{{display:flex;justify-content:space-between;align-items:baseline;margin-top:20px;font-size:30px;font-weight:600}}.ft .w{{font-weight:800;font-size:40px;letter-spacing:-.055em}}
</style><body><div class="col"><div class="kick">Revision receipts</div><h1>The biggest revisions of the week.</h1>
<div class="slip">{rows}<p class="cap">Revisions published {e(span)}. First print struck through, latest vintage in bold; the right column is the net change.</p></div>
<div class="src">Source: {e(CREDIT)}. Ranked by the net revision as a share of the first print, one observation per series.</div>
<div class="ft"><span class="w">boardread.</span><span>boardread.news/revisions/</span></div></div></body>"""


def chrome_ok():
    from . import render as R
    return Path(R.CHROME).exists() or bool(shutil.which(R.CHROME))


def render_card(page, png, size):
    from . import render as R
    w, h = SIZES[size][:2]
    R.shoot(page, png, w, h)


# ------------------------------------------------------------------------------------------------------- the site

STYLE = """<style>
.rv{max-width:880px}.rv .def{font:500 19px/1.5 var(--f);margin:6px 0 28px}
.rv table{width:100%;border-collapse:collapse;font:400 16px/1.35 var(--f);font-variant-numeric:tabular-nums;margin:12px 0 34px}
.rv th{font-weight:600;text-align:left;padding:8px 10px;border-bottom:2px solid var(--ink)}
.rv td{padding:8px 10px;border-bottom:1px solid var(--rule);vertical-align:top}
.rv th.n,.rv td.n{text-align:right}.rv td.old{color:var(--soft);text-decoration:line-through}
.rv .rvl{font-weight:700}.rv h2{font:800 26px/1.2 var(--f);letter-spacing:-.02em;margin:34px 0 6px}
.rv .note{color:var(--soft);font:400 15px/1.5 var(--f);max-width:44rem}.rv .tw{overflow-x:auto}
.rv .cards{display:flex;gap:20px;flex-wrap:wrap;margin:16px 0 30px}.rv .cards img{width:300px;height:auto;border:1px solid var(--rule)}
.rv .idx{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:20px;margin:18px 0 30px}
.rv .idx a{display:block;border-top:2px solid var(--ink);padding-top:12px}.rv .idx b{font:800 22px/1.2 var(--f)}.rv .idx span{display:block;color:var(--soft);font:400 16px/1.45 var(--f);margin-top:4px}
@media(max-width:700px){.rv .idx{grid-template-columns:1fr}.rv table{font-size:14px}.rv th,.rv td{padding:7px 6px}.rv .def{font-size:17px}}
</style>"""


def _vintage_table(sd, slug, obs_list):
    cfg = SERIES[slug]
    k = cfg["kind"]
    rows = []
    for obs in reversed(obs_list):
        ls = lines(sd, slug, obs)
        if not ls:
            continue
        mv = [x for x in ls if x["moved"]]
        net = fmt_net_short(k, ls[-1]["value"] - ls[0]["value"]) if len(ls) > 1 else ""
        for i, x in enumerate(ls):
            prev = ls[i - 1] if i else None
            label = "1st print" if i == 0 else f"Revision {sum(1 for y in ls[:i + 1] if y['moved']) - 1}" if x["moved"] else "Level revised"
            ch = fmt_net_short(k, x["value"] - prev["value"]) if prev and x["moved"] else ""
            cls = "old" if i < len(ls) - 1 and len(ls) > 1 else "rvl"
            rows.append(f'<tr><td>{e(obs_label(obs, cfg["freq"])) if i == 0 else ""}</td><td>{e(label)}</td><td>{e(day_label(x["vintage"]))}</td>'
                        f'<td class="n">{e(fmt_level(slug, x["level"]))}</td><td class="n {cls}">{e(fmt(k, x["value"]))}</td><td class="n">{e(ch)}</td>'
                        f'<td class="n">{e(net) if i == len(ls) - 1 else ""}</td></tr>')
    head = ("<tr><th>Period</th><th>Vintage</th><th>Date in ALFRED</th><th class=\"n\">Level</th><th class=\"n\">Headline</th>"
            "<th class=\"n\">Change vs line above</th><th class=\"n\">Net change</th></tr>")
    return f'<div class="tw"><table><caption class="note" style="text-align:left;caption-side:top">Every vintage of the last {len(obs_list)} periods, newest period first.</caption><thead>{head}</thead><tbody>{"".join(rows)}</tbody></table></div>'


def _summary_table(sd, slug, obs_list):
    cfg = SERIES[slug]
    k = cfg["kind"]
    rows = []
    for obs in reversed(obs_list):
        ls = lines(sd, slug, obs)
        if not ls:
            continue
        mv = [x for x in ls if x["moved"]]
        net = ls[-1]["value"] - ls[0]["value"]
        rows.append(f'<tr><td>{e(obs_label(obs, cfg["freq"]))}</td><td class="n">{e(fmt(k, ls[0]["value"]))}</td><td class="n rvl">{e(fmt(k, ls[-1]["value"]))}</td>'
                    f'<td class="n">{e(fmt_net_short(k, net)) if len(ls) > 1 else ""}</td><td class="n">{len(mv) - 1}</td></tr>')
    return ('<div class="tw"><table><thead><tr><th>Period</th><th class="n">First print</th><th class="n">Latest</th><th class="n">Net change</th>'
            f'<th class="n">Revisions</th></tr></thead><tbody>{"".join(rows)}</tbody></table></div>')


def series_page(state, slug, now, cards):
    from . import site as S
    cfg = SERIES[slug]
    sd = state["series"][slug]
    obs_list = shown_obs(sd, slug, now)
    k = cfg["kind"]
    imgs = "".join(f'<a href="{S.BASE}/revisions/{slug}/{e_["key"]}-1080x1350.png"><img src="{S.BASE}/revisions/{slug}/{e_["key"]}-1080x1350.png" '
                   f'alt="Receipt: {e(e_["claim"])}" loading="lazy" width="300" height="375"></a>' for e_ in cards)
    how = {"diff": "The headline is this month's level minus last month's level, both as of the same vintage.",
           "pct": "The headline is the month-on-month percent change between two levels as of the same vintage, rounded to one decimal.",
           "level": "The headline is the growth rate ALFRED holds for the vintage."}[k]
    body = (f'<div class="rv">{S.pagehead(cfg["name"] + ": first print and every revision", "")}<p class="def">{e(cfg["define"])}</p>'
            f'<p class="note">{e(DEFINITION)} Series {e(cfg["id"])}, {e(cfg["levels"])}. Release: {e(cfg["release"])}, {e(cfg["agency"])}. {e(how)} '
            f'Source: <a href="{e(SERIES_URL.format(sid=cfg["id"]))}">{e(CREDIT)}</a>. The date on a line is the day ALFRED first held that figure.</p>'
            f'{f"<h2>Receipts</h2><div class=cards>{imgs}</div>" if imgs else ""}'
            f'<h2>First print against latest</h2>{_summary_table(sd, slug, obs_list)}'
            f'<h2>Every vintage</h2>{_vintage_table(sd, slug, obs_list)}'
            f'<p class="note"><a href="{S.BASE}/revisions/">All revision receipts</a></p></div>')
    return STYLE + body


def index_page(state, now, wk, has_weekly_card):
    from . import site as S
    tiles = []
    for slug, cfg in SERIES.items():
        sd = state["series"].get(slug)
        if not sd:
            continue
        obs_list = shown_obs(sd, slug, now)
        big = None
        for obs in obs_list:
            ls = lines(sd, slug, obs)
            if len(ls) > 1:
                net = ls[-1]["value"] - ls[0]["value"]
                if big is None or abs(net) / (abs(ls[0]["value"]) or Decimal(1)) > big[0]:
                    big = (abs(net) / (abs(ls[0]["value"]) or Decimal(1)), obs, ls)
        sub = ""
        if big:
            ls = big[2]
            sub = f'Biggest in the table: {obs_label(big[1], cfg["freq"])}, {fmt(cfg["kind"], ls[0]["value"])} first, {fmt(cfg["kind"], ls[-1]["value"])} now.'
        tiles.append(f'<a href="{S.BASE}/revisions/{slug}/"><b>{e(cfg["name"])}</b><span>{e(cfg["define"])}</span><span>{e(sub)}</span></a>')
    week = ""
    if wk["items"]:
        li = "".join(f'<tr><td>{e(cap(it["name"]))}, {e(it["obs_label"])}</td><td class="n">{e(it["first"])}</td><td class="n rvl">{e(it["latest"])}</td>'
                     f'<td class="n">{e(it["net"])}</td><td>{e(it["relative"])}</td></tr>' for it in wk["items"])
        img = (f'<div class="cards"><a href="{S.BASE}/revisions/weekly-1080x1350.png"><img src="{S.BASE}/revisions/weekly-1080x1350.png" '
               f'alt="The biggest revisions of the week" width="300" height="375"></a></div>') if has_weekly_card else ""
        week = (f'<h2>Biggest revisions, {e(day_label(wk["from"]))} to {e(day_label(wk["to"]))}</h2><div class="tw"><table><thead><tr><th>Figure</th>'
                f'<th class="n">First print</th><th class="n">Latest</th><th class="n">Net change</th><th>Against the first print</th></tr></thead><tbody>{li}</tbody></table></div>{img}')
    else:
        week = '<h2>Biggest revisions this week</h2><p class="note">No tracked figure was revised in the last seven days.</p>'
    return (STYLE + f'<div class="rv">{S.pagehead("Revision receipts", "The first print of a US figure and every later vintage of it.")}'
            f'<p class="def">{e(DEFINITION)}</p><div class="idx">{"".join(tiles)}</div>{week}'
            f'<p class="note">Source: {e(CREDIT)}. Headlines are derived from the levels of one vintage; each page says how.</p></div>')


def build(out, sm, now=None):
    """Writes /revisions/ and /revisions/<series>/ from state/revisions.json, plus receipt cards when Chrome is there.
    Without state, or with the switch off, nothing is written."""
    import os

    from . import site as S
    out = Path(out)
    state = _state(desk.STATE / "revisions.json")
    now = now or desk.now()
    if not state["series"]:
        return
    cards_ok = not os.environ.get("DESK_SITE_OFFLINE") and chrome_ok()
    wk = weekly(state, now)
    has_week = False
    if cards_ok and wk["items"]:
        try:
            (out / "revisions").mkdir(parents=True, exist_ok=True)
            render_card(weekly_card_html(wk), out / "revisions" / "weekly-1080x1350.png", "1350")
            has_week = True
        except Exception as ex:  # noqa: BLE001  a card that fails to draw never fails the build
            print(f"revisions: weekly card: {type(ex).__name__}: {str(ex)[:100]}")
    for slug in SERIES:
        if slug not in state["series"]:
            continue
        evs = sorted((x for x in state["events"] if x["series"] == slug), key=lambda x: x["vintage"], reverse=True)[:3]
        shown = []
        for ev in evs:
            if not cards_ok:
                break
            try:
                (out / "revisions" / slug).mkdir(parents=True, exist_ok=True)
                for size in ("1350", "1920"):
                    render_card(card_html(ev, size), out / "revisions" / slug / f"{ev['key']}-1080x{size}.png", size)
                shown.append(ev)
            except Exception as ex:  # noqa: BLE001
                print(f"revisions: card {ev['key']}: {type(ex).__name__}: {str(ex)[:100]}")
        cfg = SERIES[slug]
        S.put(out, f"/revisions/{slug}/", S.page(f"{cfg['name']} revisions · boardread.", series_page(state, slug, now, shown),
                                                 f"{cfg['name']}: the first print and every later vintage, from ALFRED.", f"/revisions/{slug}/"))
        sm.append((f"{S.SITE}/revisions/{slug}/", f"{state['series'][slug].get('last', '')}T00:00:00Z" if state["series"][slug].get("last") else ""))
    S.put(out, "/revisions/", S.page("Revision receipts · boardread.", index_page(state, now, wk, has_week),
                                     "The first print of US payrolls, CPI, GDP and retail sales, and every later revision.", "/revisions/"))
    sm.append((f"{S.SITE}/revisions/", ""))
