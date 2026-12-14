"""/rankings/: the data behind the ranking carousels, as pages. One page per ranking (a stable address to cite) and an index.

The rows are the carousels' own (formats/ranking.py): the 30-day moves of the series the desk fetches (state/markets.json)
and the private AI valuations file. Every row shows its publisher, the date of that source and a link, and a ranking
with fewer than MIN_ROWS fully sourced rows is not published (the same rule as the carousel). Nothing here is written
by a model. Each page ends with a "Cite this" block (cite.py)."""
from datetime import date, datetime, timezone
from html import escape as E

from . import cite
from . import site as S
from .formats import ranking as R
from .formats import sourcing as SRC

INDEX_DESC = "The rankings BoardRead posts, with every figure's publisher, source date and link."


def _day(iso):
    d = date.fromisoformat(iso)
    return f"{d.day} {d:%b %Y}"


def datasets(m, today=None):
    """[(slug, dataset, rows)] for every ranking that holds enough sourced rows; the others are left out."""
    today = today or datetime.now(timezone.utc).date()
    out = []
    for make in (lambda: R.valuations(), lambda: R.moves(m, today)):
        try:
            ds = make()
            out.append((ds["key"], ds, R.rows_of(ds)))
        except (SRC.Unsourced, OSError, ValueError, KeyError):
            continue
    return out


def _figure(r, ds):
    return R._shown(r, ds)


def _row(r, ds, i):
    s = r["source"]
    flag = " <em>reported; the company has not confirmed it</em>" if r.get("reported") else ""
    return (f'<li><span class="rk-name">{E(r["name"])}</span> <b class="rk-fig">{E(_figure(r, ds))}</b>{flag}'
            f'<span class="rk-note">{E(r["note"])}</span>'
            f'<span class="rk-src">Source: <a href="{E(s["url"])}" rel="noopener">{E(s["publisher"])}</a>, {E(_day(s["date"]))}</span></li>')


def page(slug, ds, rows):
    left = ""
    if ds.get("excluded"):
        x = ds["excluded"][0]
        s = x["source"]
        left = (f'<p class="rk-left">Left out: {E(x["name"])}, {E(x["why"])} '
                f'(<a href="{E(s["url"])}" rel="noopener">{E(s["publisher"])}</a>, {E(_day(s["date"]))}).</p>')
    pubs = "; ".join(dict.fromkeys(r["source"]["publisher"] for r in rows))
    return (S.pagehead(ds["title"], f"{len(rows)} entries. Each figure has its publisher, the date of that source and a link.")
            + f'<div class="prose rankings"><p class="meta">Read {E(_day(ds["read"]))}.</p>'
              f'<ol class="rk">{"".join(_row(r, ds, i) for i, r in enumerate(rows, 1))}</ol>{left}'
              f'<p>{E(ds["foot"])}</p>'
              f'<p class="src">Every figure is the one its source names. Standards: '
              f'<a href="{S.BASE}/standards/">editorial standards</a>. All rankings: <a href="{S.BASE}/rankings/">Rankings</a>.</p>'
              + cite.block(ds["title"], f"{S.SITE}/rankings/{slug}/", f"Read {_day(ds['read'])}", pubs)
              + "</div>")


def index(items):
    li = "".join(f'<li><a href="{S.BASE}/rankings/{slug}/">{E(ds["title"])}</a>'
                 f'<span class="rk-note">Number one: {E(rows[0]["name"])}, {E(_figure(rows[0], ds))}. Read {E(_day(ds["read"]))}.</span></li>'
                 for slug, ds, rows in items)
    return (S.pagehead("Rankings", "The lists BoardRead posts as carousels, with the source of every figure.")
            + f'<div class="prose rankings"><ul class="rk-list">{li}</ul>'
              f'<p>See also the <a href="{S.BASE}/explain/">explainers</a>.</p></div>')


def build(out, sm, m):
    """Writes /rankings/ and one page per ranking; appends them to the sitemap list sm as (url, lastmod)."""
    items = datasets(m)
    if not items:
        return 0
    from . import pagecards
    for slug, ds, rows in items:
        # the card: the title and the first three rows; the day the figures were read, unless the title already carries it
        read = _day(ds["read"])
        pagecards.register(f"/rankings/{slug}/", ds["title"], "" if read in ds["title"] else f"Figures read {read}",
                           rows=[(r["name"], _figure(r, ds)) for r in rows])
        S.put(out, f"/rankings/{slug}/", S.page(f"{ds['title']} · BoardRead", page(slug, ds, rows),
                                                f"{ds['title']}. {len(rows)} entries with their sources.", f"/rankings/{slug}/"))
        sm.append((f"{S.SITE}/rankings/{slug}/", ds["read"]))
    S.put(out, "/rankings/", S.page("Rankings · BoardRead", index(items), INDEX_DESC, "/rankings/"))
    sm.append((S.SITE + "/rankings/", max(ds["read"] for _, ds, _ in items)))
    return len(items)
