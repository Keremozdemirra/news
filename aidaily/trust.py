"""/trust/ (desk.json growth "trust_page"): the desk's own accuracy record, computed on every build from files in this repository
(queue/*/post.json and corrections.json) and nothing else. No figure is estimated; a metric with fewer cases than MIN_CASES
says "too few cases" instead of a number. Each metric has a one-line definition on the page, and /trust/trust.json holds the
same numbers for machines."""
import html
import json
import re
import statistics
from datetime import datetime, timedelta, timezone

from . import desk, outlets

MIN_STORIES = 20  # a rate per 100 stories needs at least this many stories under it
MIN_CASES = 5  # a median or a share needs at least this many cases
WINDOWS = (7, 30)

# One hold reason of a post (queue/<id>/post.json "held") belongs to the first check whose pattern it matches.
HOLD_CHECKS = (
    ("E004", "Headline claims a figure, cause or deal the text does not carry", r"^(?:site page held back: headline: )?headline (number|cause|claims)"),
    ("headline_gap", "Report does not support the headline, or the dek is about another story",
     r"does not support the headline|^dek is about|^dek and half|report does not match|^report sentence is about|leaning on a sentence|source line ran into"),
    ("thin report", "Fewer than the required sentences or words beyond the dek", r"^report too thin|still no dek"),
    ("visual gate", "Text off the canvas, overlapping text or an empty band on a card", r"^visual gate"),
    ("photo checks", "No photo, no credit, or a photo or scene that does not fit the story",
     r"^no photo|^photo|^scene|photo file names|^logo for|^ticker "),
    ("text gap", "A sentence with a word missing", r"has a gap where a word is missing|^headline stops in the middle"),
    ("topic filters", "A skipped topic, or violence-centred wording", r"^skipped topic|^centred on deaths|website-only topic|^Culture label|is not one of the nine"),
    ("repeat event", "The same event or market session already ran", r"^same event|^same market session"),
    ("stock phrase", "A stock phrase in the copy", r"^stock phrase"),
)


def enabled():
    return desk.growth("trust_page")


def footer_link(base):
    return f'<li><a href="{base}/trust/">Trust record</a></li>' if enabled() else ""


def corrections_note(base):
    return (f'<p>Accuracy figures, computed from the same record: <a href="{base}/trust/">the trust dashboard</a>.</p>' if enabled() else "")


def _dt(s):
    d = datetime.fromisoformat(s)
    return d.astimezone(timezone.utc) if d.tzinfo else d.replace(tzinfo=timezone.utc)


def _safe_dt(s):
    try:
        return _dt(s)
    except (TypeError, ValueError):
        return None


def classify(reason):
    for code, _, pat in HOLD_CHECKS:
        if re.search(pat, reason or ""):
            return code
    return "other"


def _median_hours(vals):
    return round(statistics.median(vals), 1)


def compute(published, all_posts, corrections, now, indexable=None):
    """published: the posts live on the site; all_posts: every post in the queue; corrections: {article id: [entries]};
    indexable: optional predicate for E005. Returns the metrics as plain data; a value of None means "too few cases"."""
    flat = [c for v in corrections.values() for c in v if isinstance(c, dict) and c.get("time") and _safe_dt(c["time"])]
    fixes = [c for c in flat if not c.get("withdrawn")]
    pub_at = {p["id"]: _safe_dt(p.get("published")) for p in published if p.get("id")}
    out = {"generated": now.isoformat(timespec="seconds"), "windows": {}}
    for days in WINDOWS:
        since = now - timedelta(days=days)
        stories = [p for p in published if (pub_at.get(p["id"]) or since) > since and pub_at.get(p["id"])]
        n_fix = sum(1 for c in fixes if _dt(c["time"]) > since)
        w = {"stories": len(stories), "corrections": n_fix,
             "per_100": round(100 * n_fix / len(stories), 1) if len(stories) >= MIN_STORIES else None}
        counts = [len(outlets.newsrooms(p)) for p in stories]
        w["median_sources"] = statistics.median(counts) if len(counts) >= MIN_CASES else None
        w["primary_share"] = round(100 * sum(1 for p in stories if p.get("context")) / len(stories), 1) if len(stories) >= MIN_CASES else None
        w["primary_count"] = sum(1 for p in stories if p.get("context"))
        gaps = [(_dt(c["time"]) - pub_at[c["id"]]).total_seconds() / 3600 for c in fixes
                if _dt(c["time"]) > since and pub_at.get(c["id"]) and _dt(c["time"]) >= pub_at[c["id"]]]
        w["time_to_correction_hours"] = _median_hours(gaps) if len(gaps) >= MIN_CASES else None
        w["time_cases"] = len(gaps)
        out["windows"][str(days)] = w
    since = now - timedelta(days=30)
    cands = [p for p in all_posts if p.get("headlines") and p.get("kind") not in ("story", "data") and p.get("created")
             and (_safe_dt(p["created"]) or since) > since]
    out["candidates"] = len(cands)
    held = {}
    for p in cands:
        for code in {classify(r) for r in p.get("held") or []}:
            held[code] = held.get(code, 0) + 1
    out["any_hold"] = sum(1 for p in cands if p.get("held"))
    out["held"] = {code: held.get(code, 0) for code, _, _ in HOLD_CHECKS}
    out["held"]["other"] = held.get("other", 0)
    live30 = [p for p in published if pub_at.get(p["id"]) and pub_at[p["id"]] > since]
    out["live30"] = len(live30)
    out["not_indexed"] = sum(1 for p in live30 if not indexable(p)) if indexable else None
    out["recent"] = [{"id": c["id"], "time": c["time"], "withdrawn": bool(c.get("withdrawn")), "right": c.get("right", ""), "wrong": c.get("wrong", "")}
                     for c in sorted(flat, key=lambda c: _dt(c["time"]), reverse=True)[:10]]
    out["withdrawals"] = sum(1 for c in flat if c.get("withdrawn"))
    return out


E = html.escape


def _num(v, unit="", digits=None):
    return "too few cases" if v is None else f"{v:g}{unit}"


def _share(n, total, floor=MIN_CASES):
    return "too few cases" if total < floor else f"{round(100 * n / total, 1):g}% ({n} of {total})"


def body(m, base, titles):
    """The page: one definition line under each metric, the held-by-check table and the last 10 corrections."""
    w7, w30 = m["windows"]["7"], m["windows"]["30"]

    def rate(w):
        if w["per_100"] is None:
            return f'too few cases <span class="tn">({w["stories"]} stories; at least {MIN_STORIES} needed)</span>'
        return f'{w["per_100"]:g} <span class="tn">({w["corrections"]} corrections, {w["stories"]} stories)</span>'

    def card(title, v7, v30, definition):
        return (f'<div class="tcard"><h2>{title}</h2><dl><div><dt>Last 7 days</dt><dd>{v7}</dd></div>'
                f'<div><dt>Last 30 days</dt><dd>{v30}</dd></div></dl><p class="tdef">{definition}</p></div>')

    cards = [
        card("Corrections per 100 published stories", rate(w7), rate(w30),
             "Corrections made in the period, divided by stories published in the period, times 100. Withdrawals are counted separately."),
        card("Median sources per story", _num(w7["median_sources"]), _num(w30["median_sources"]),
             "Distinct newsrooms named under each story (aggregators and social accounts do not count), median over the stories published in the period."),
        card("Stories with a primary source",
             _share(w7["primary_count"], w7["stories"]), _share(w30["primary_count"], w30["stories"]),
             "Stories carrying a filing or an official dataset in a &ldquo;By the numbers&rdquo; section, among stories published in the period."),
        card("Median time from publication to correction",
             _num(w7["time_to_correction_hours"], " hours") if w7["time_to_correction_hours"] is not None else f'too few cases <span class="tn">({w7["time_cases"]} corrections; at least {MIN_CASES} needed)</span>',
             _num(w30["time_to_correction_hours"], " hours") if w30["time_to_correction_hours"] is not None else f'too few cases <span class="tn">({w30["time_cases"]} corrections; at least {MIN_CASES} needed)</span>',
             "Hours from an article's publication to the time of each correction made in the period; withdrawals do not count."),
    ]
    n = m["candidates"]
    rows = "".join(f'<tr><th scope="row">{E(code)}</th><td>{E(desc)}</td><td>{_share(m["held"][code], n)}</td></tr>' for code, desc, _ in HOLD_CHECKS)
    rows += f'<tr><th scope="row">other</th><td>A hold reason that no named check claims</td><td>{_share(m["held"]["other"], n)}</td></tr>'
    rows += (f'<tr><th scope="row">E005</th><td>Published stories kept out of search: too few newsrooms or own words, or no business angle</td>'
             f'<td>{_share(m["not_indexed"], m["live30"]) if m["not_indexed"] is not None else "not computed"}</td></tr>')
    rows += ('<tr><th scope="row">gate_facts</th><td>Primary-source figures dropped before copy (wrong period, repeats)</td>'
             '<td>Not recorded per story, so no share is shown</td></tr>')
    held_tbl = (f'<table class="ttable"><caption class="sr">Share of candidate stories held, by check</caption><thead><tr><th scope="col">Check</th><th scope="col">What it stops</th>'
                f'<th scope="col">Share of the last 30 days</th></tr></thead><tbody>{rows}</tbody></table>')
    held_tbl += (f'<p class="tdef">Share of candidate stories (every story that reached the queue in the last 30 days: {n}) that a check held back. '
                 f'A story held by two checks counts under both, so the rows can add up to more than the total held ({m["any_hold"]}). '
                 f'A story whose text did not survive a check before it was queued is not in the queue and is not counted.</p>')
    last = "".join(
        f'<li><time datetime="{E(c["time"])}">{_dt(c["time"]).strftime("%-d %b %Y, %H:%M UTC")}</time> '
        f'<a href="{base}/s/{E(c["id"])}/">{E(titles.get(c["id"]) or c["id"])}</a> '
        f'<span>{"Withdrawn. " if c["withdrawn"] else ""}{E(c["right"] if c["withdrawn"] else "Now: " + c["right"])}</span></li>'
        for c in m["recent"])
    last = f'<ol class="timeline tlast">{last}</ol>' if last else "<p>No corrections yet.</p>"
    return (f'<div class="pagehead"><h1>Trust record</h1><p>How accurate the desk is, measured from its own files. Updated on every build, '
            f'last {_dt(m["generated"]).strftime("%-d %b %Y, %H:%M UTC")}.</p></div>'
            f'<div class="prose trust"><p>Every figure is computed from this repository&rsquo;s story and corrections files, never estimated. '
            f'Where fewer than {MIN_CASES} cases stand behind a figure (or {MIN_STORIES} stories behind a rate), it says &ldquo;too few cases&rdquo;. '
            f'Machine-readable: <a href="{base}/trust/trust.json">trust.json</a>. See also <a href="{base}/corrections/">Corrections</a> and '
            f'<a href="{base}/standards/">Standards</a>.</p>'
            f'<div class="tgrid">{"".join(cards)}</div>'
            f'<h2>Stories held by each check</h2>{held_tbl}'
            f'<h2>The last 10 corrections</h2><p class="tdef">Newest first, with withdrawals marked. {m["withdrawals"]} withdrawal{"s" * (m["withdrawals"] != 1)} in all.</p>{last}</div>')


def pages(published, base, indexable=None):
    """[(path, title, body, description, indexed, lastmod)] plus the data file, which the caller writes next to the page."""
    if not enabled():
        return []
    now = desk.now()
    rows = [p for p, _ in desk.posts()]
    try:
        corr = json.loads((desk.HERE / "corrections.json").read_text())
    except (OSError, ValueError):
        corr = []
    by_id = {}
    for c in corr if isinstance(corr, list) else []:
        if isinstance(c, dict) and c.get("id"):
            by_id.setdefault(c["id"], []).append(c)
    m = compute(published, rows, by_id, now, indexable)
    titles = {p["id"]: (p.get("headlines") or [""])[0] for p in rows if p.get("id")}
    return [("/trust/", "Trust record · BoardRead", body(m, base, titles),
             "Corrections, sources and held stories: the desk's accuracy record, computed from its own files.", True, now.isoformat(timespec="seconds")),
            ("/trust/trust.json", None, json.dumps(m, indent=1), None, False, None)]
