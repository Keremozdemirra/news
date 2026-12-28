"""Evergreen explainers (E040): one page per official series the desk already fetches for /numbers/, at /explain/<slug>/.

Each page says what the number is, how its publisher measures it, its latest value and recent path from state/markets.json,
links the publisher's own page, and lists BoardRead's articles that name it. Nothing here is fetched: a series the build
has no data for still gets its page, without the value. Every "how it is measured" sentence was read on the linked
publisher page on 2026-11-30.
"""
import re
from html import escape as E

from . import cite, markets

READ = "2026-11-30"
READ_LONG = "30 Nov 2026"  # the same day, for the citation line
ECB_REF = "https://www.ecb.europa.eu/stats/policy_and_exchange_rates/euro_reference_exchange_rates/html/index.en.html"
ECB_KEY = "https://www.ecb.europa.eu/stats/policy_and_exchange_rates/key_ecb_interest_rates/html/index.en.html"
UST_METHOD = "https://home.treasury.gov/policy-issues/financing-the-government/interest-rate-statistics/treasury-yield-curve-methodology"
WB = "https://www.worldbank.org/en/research/commodity-markets"
EIA = "https://www.eia.gov/dnav/"
UST_HOW = ("The US Treasury publishes a par yield curve each trading day. Its inputs are indicative bid-side price quotes for the most "
           "recently auctioned bills, notes and bonds, collected by the Federal Reserve Bank of New York at or near 3:30 PM New York "
           "time. The rates are usually out by 6:00 PM Eastern Time.")
WB_HOW = ("The World Bank publishes these prices once a month in its commodity price data, the Pink Sheet. Each figure is the "
          "average for a month, so it moves more slowly than a daily price and is never today's price.")

# slug: (question, series key or "dfr" / "curve", the words that make an article about it, how it is measured, (source name, url))
EXPLAINERS = {
    "euro-dollar": ("What is the euro-dollar rate?", "eurusd", ("EUR/USD", "euro"),
                    "The figure here is the ECB's euro reference rate. The ECB updates its reference rates around 16:00 CET every "
                    "working day, except on TARGET closing days, after a concertation between central banks around 14:10 CET. "
                    "The ECB publishes them for information only and discourages using them for transactions.",
                    ("ECB, euro foreign exchange reference rates", ECB_REF)),
    "ecb-deposit-rate": ("What is the ECB deposit facility rate?", "dfr", ("ECB", "European Central Bank", "deposit rate"),
                         "The deposit facility rate is what banks earn on overnight deposits with the Eurosystem. The ECB's "
                         "Governing Council sets it. In March 2024 the Governing Council decided to keep steering its monetary policy "
                         "through this rate. The main refinancing rate and the marginal lending rate are set above it.",
                         ("ECB, official interest rates", ECB_KEY)),
    "us-10-year-yield": ("What is the US 10-year Treasury yield?", "ust10", ("10-year", "Treasury yield", "Treasuries"),
                         UST_HOW, ("US Treasury, yield curve methodology", UST_METHOD)),
    "us-yield-curve": ("What is the US Treasury yield curve?", "curve", ("yield curve", "2-year", "Treasury yields"),
                       UST_HOW + " The curve joins those yields from one month to thirty years.",
                       ("US Treasury, yield curve methodology", UST_METHOD)),
    "brent-crude": ("What is Brent crude?", "brent", ("Brent", "oil price", "crude"),
                    "The figure is the Europe Brent spot price FOB, in dollars per barrel, from the US Energy Information "
                    "Administration, which names Thomson Reuters as its data source.",
                    ("EIA, Europe Brent spot price FOB", EIA + "pet/hist/RBRTED.htm")),
    "wti-crude": ("What is WTI crude?", "wti", ("WTI", "West Texas"),
                  "The figure is the Cushing, Oklahoma WTI spot price FOB, in dollars per barrel, from the US Energy Information "
                  "Administration.", ("EIA, Cushing OK WTI spot price FOB", EIA + "pet/hist/RWTCD.htm")),
    "natural-gas": ("What is the Henry Hub natural gas price?", "henryhub", ("natural gas", "Henry Hub", "LNG"),
                    "The figure is the Henry Hub natural gas spot price, in dollars per million British thermal units (MMBtu), "
                    "from the US Energy Information Administration.",
                    ("EIA, Henry Hub natural gas spot price", EIA + "ng/hist/RNGWHHDD.htm")),
    "us-gasoline": ("What does gasoline cost in the US?", "gasoline", ("gasoline", "petrol", "fuel prices"),
                    "The figure is the US retail price of regular gasoline, all formulations, in dollars per gallon, published "
                    "weekly by the US Energy Information Administration.",
                    ("EIA, US regular gasoline retail price", EIA + "pet/hist/LeafHandler.ashx?n=PET&s=EMM_EPMR_PTE_NUS_DPG&f=W")),
    "gold-price": ("What is the price of gold?", "gold", ("gold", "bullion"), WB_HOW, ("World Bank, commodity markets", WB)),
    "copper-price": ("What is the price of copper?", "copper", ("copper",), WB_HOW, ("World Bank, commodity markets", WB)),
}


def about(slug, p):
    """True when the article's headline, summary or report uses one of the explainer's words as a whole word."""
    text = " ".join([p["headlines"][0], p.get("dek") or "", p.get("body") or ""])
    return any(re.search(rf"(?<![\w/-]){re.escape(w)}(?![\w/-])", text, re.I if w.islower() else 0) for w in EXPLAINERS[slug][2])


def for_story(p):
    """The slugs of the explainers an article is about, at most two, in EXPLAINERS order."""
    return [s for s in EXPLAINERS if about(s, p)][:2]


def with_data(m):
    """The slugs whose series the build holds a figure for, in EXPLAINERS order."""
    m = m or {}
    has = lambda k: bool((m.get("dfr") or {}).get("value") is not None if k == "dfr" else m.get("curve") if k == "curve"  # noqa: E731
                         else m.get("series", {}).get(k))
    return [s for s, v in EXPLAINERS.items() if has(v[1])]


def value_html(key, m):
    """The latest value, its date and its recent path, or a line saying the build has no figure."""
    if key == "dfr":
        d = (m or {}).get("dfr") or {}
        if d.get("value") is None:
            return '<p class="meta">No current figure in this build.</p>'
        return (f'<p class="mv"><b>{d["value"]:.2f}%</b></p><p class="meta">In force since {E(markets.dmy(d["since"]))}. '
                f'{E(markets.SRC_ECB)}</p>' if d.get("since") else f'<p class="mv"><b>{d["value"]:.2f}%</b></p>')
    if key == "curve":
        svg = markets.curve_svg(m, 640, 300, 13) if (m or {}).get("curve") else ""
        if not svg:
            return '<p class="meta">No current figure in this build.</p>'
        cur = m["curve"][-1]
        spread = (cur.get("10YEAR") or 0) - (cur.get("2YEAR") or 0)
        return (f'<div class="cvbig">{svg}</div><p class="meta">{E(markets.dmy(cur["date"]))}: the 10-year yield is '
                f'{abs(spread):.2f} points {"above" if spread >= 0 else "below"} the 2-year. {E(markets.SRC_UST)}</p>')
    s = markets.stat(m, key)
    if not s:
        return '<p class="meta">No current figure in this build.</p>'
    label, v, d, ch, pct, pts = s
    unit = markets.SERIES[key][1]
    monthly = markets.SERIES[key][3] == "wb"
    return (f'<p class="mv"><b>{E(markets.fmt(key, v))}</b>{f"<small>{E(markets.after(unit))}</small>" if markets.after(unit) else ""} '
            f'{markets.change_html(key, ch, pct)}</p>{markets.chart(pts, 640, 160, 90, monthly=monthly)}'
            f'<p class="meta">{E(markets.dlabel(key, d))}. {E(markets.SRC_OF[markets.SERIES[key][3]])}</p>')


def page(slug, m, rows, base="", site=""):
    q, key, _, how, (src_name, src_url) = EXPLAINERS[slug]
    what = markets.SERIES[key][4] if key in markets.SERIES else ""
    news = [p for p in rows if about(slug, p)][:6]
    items = "".join(f'<li><a href="{base}/s/{p["id"]}/">{E(p["headlines"][0])}</a></li>' for p in news)
    others = "".join(f'<li><a href="{base}/explain/{s}/">{E(EXPLAINERS[s][0])}</a></li>' for s in EXPLAINERS if s != slug)
    anchor = f"#{key}" if key in markets.SERIES else ""
    return (f'<div class="pagehead"><h1>{E(q)}</h1>' + (f"<p>{E(what)}</p>" if what else "") + "</div>"
            f'<div class="prose explain"><h2>Where it stands</h2>{value_html(key, m)}'
            f'<h2>How it is measured</h2><p>{E(how)}</p>'
            f'<p class="src">Source: <a href="{E(src_url)}" rel="noopener">{E(src_name)}</a>, read {READ}. '
            f'All the series: <a href="{base}/numbers/{anchor}">the numbers</a>.</p>'
            + (f"<h2>In the news</h2><ul>{items}</ul>" if items else "")
            + cite.block(q, f"{site}/explain/{slug}/" if site else "", f"Read {READ_LONG}", src_name)
            + f"<h2>Other explainers</h2><ul>{others}</ul></div>")


def index(base=""):
    rows = "".join(f'<li><a href="{base}/explain/{s}/">{E(q)}</a></li>' for s, (q, *_r) in EXPLAINERS.items())
    return ('<div class="pagehead"><h1>Explainers</h1><p>The official numbers behind the news: what each one is and who publishes it.</p></div>'
            f'<div class="prose"><ul class="explain-list">{rows}</ul></div>')


def links_html(slugs, base=""):
    """The line under an article: the explainers it touches."""
    if not slugs:
        return ""
    return ('<p class="explains">Explainer: ' + ", ".join(f'<a href="{base}/explain/{s}/">{E(EXPLAINERS[s][0])}</a>' for s in slugs) + "</p>")
