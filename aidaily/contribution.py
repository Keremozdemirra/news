"""What BoardRead adds to a story beyond the newsrooms' report (owner's rule of 1 Dec 2026: every social post carries one,
a story with none stays on the site). YouTube, Meta, X, MSN and Google all rank down a plain rewrite.

Four kinds, best first, each one checkable by a reader and none of them written by a model without a check:

  primary  a figure from a primary source (SEC filing, central bank, statistics office) with its link: the first row of
           the post's enrich context that passes enrich.audit.
  data     the official series the story is about (state/markets.json: ECB, US Treasury, EIA, World Bank), its reading on
           or before the post's day and the reading a month before, with the publisher named and linked.
  archive  BoardRead's own earlier report on the same subject and thread: same company or person, at least two words of
           the story in common beyond the name, a different event (desk.same_story), public on the site, 3 hours to 14 days
           older. How many such reports the week holds is counted from the queue, never estimated.
  why      the checked "what it means" line (copy.check_so_what), kept only when a second pass finds a fact in it that
           the headline and dek do not hold: a number or a name, and that the report or the line's own check grounds.
           A line that only rewords the headline does not count.

The figure a card prints big ("figure") is the newsrooms' number, not ours, and is not a contribution.

best() picks one item for the social text: {"type", "label", "text", "source", "url"}. desk stores it on the post as
"contribution"; postcheck.contribution() names its type. Standard library only."""
import re
from datetime import date, datetime, timedelta, timezone

from . import copy as C

LABELS = {"filing": "From the filing", "stat": "Official figure", "release": "From the release",
          "data": "BoardRead check", "archive": "Earlier on BoardRead", "why": "Why it matters"}
ORDER = ("primary", "data", "archive", "why")
NAMES = {"primary": "primary source", "data": "official data", "archive": "archive", "why": "why it matters"}

ARCHIVE_MIN_HOURS = 3
ARCHIVE_MAX_DAYS = 14
ARCHIVE_SHARED = 2   # words of the story, beyond the subject's name, that the earlier report must share
WEEK = 7


def _head(p):
    return ((p.get("headlines") or [p.get("headline") or p.get("title") or ""])[0]) or ""


def _when(p):
    try:
        d = datetime.fromisoformat(p.get("created") or "")
    except ValueError:
        return None
    return d if d.tzinfo else None


def _day(d):
    return f"{d.day} {d:%b}"


def _sentence(text):
    """The text with one closing full stop: an earlier headline ending in a question keeps its "?" (not "?."), and a
    source named "U.S. Treasury Dept." gets no second stop."""
    text = (text or "").strip()
    return text if re.search(r"[.!?…][\"'”’)]?$", text) else f"{text}."


# ---------------------------------------------------------------------------------------------------------------
# (a) primary source

FILER = re.compile(r"^((?:[A-Z][\w&.-]*\s?)+?)(?:'s|’s)?\s+(?:reported|said|filed|shows|disclosed|net|revenue|had)\b")


# a story a company's filing can add to: its results, its numbers, the filing itself, a deal or a share move. A hearing, a
# lawsuit or a profile of the chief executive is not one: the Huang hearings post carried Nvidia's quarterly revenue
# (audit 2026-12-02)
FILING_STORY = re.compile(
    r"\b(?:results?|earnings|revenues?|sales|profits?|loss(?:es)?|income|margins?|quarter(?:ly)?|annual|fiscal|guidance|forecasts?|"
    r"outlook|cash flow|dividends?|buybacks?|impairment|writedown|write-down|restat\w+|filings?|filed|10-?[KQ]|8-?K|SEC|"
    r"beats?|misses?|shares|stock|stocks|valuation|debt|bonds?|raises?|acquires?|acquisition|merger|takeover|buys?|stake)\b")


def filer_named(row, post):
    """A filing row is about the company the story names: the filer's name stands whole in the headline or dek, or is
    the story's company, and the story is one a filing can add to (FILING_STORY). enrich once matched "Post Office" to
    Post Holdings' 10-K (2026-12-01-0628-2)."""
    if row.get("kind") != "filing":
        return True
    if not FILING_STORY.search(f"{_head(post)} {post.get('dek') or post.get('summary') or ''}"):
        return False
    m = FILER.match((row.get("text") or "").strip())
    if not m:
        return False
    name = m.group(1).strip()
    seen = f"{_head(post)} {post.get('dek') or ''}"
    return name.lower() == (post.get("company") or "").strip().lower() or bool(re.search(rf"(?<!\w){re.escape(name)}(?!\w)", seen))


# A quarterly figure is "the latest" for about a quarter after the period it covers: by 105 days after it ended nearly every
# company has reported the next one. Nvidia's quarter ended Jul 26 sat under three posts of 1 Dec 2026 (128 days later) after its
# newer quarter had been reported (audit 2026-12-02). enrich.FRESH_DAYS["sec"] (460) is the window for finding a figure at all;
# this is the window for calling it current.
FILING_MAX_DAYS = 105
_PERIOD_ENDED = re.compile(r"\b(?:quarter|year|period|months) ended ([A-Z][a-z]{2,8}\.? \d{1,2}, \d{4})")


def filing_period(row):
    """The last day of the period a filing row covers, as a date, or None: the row's own period, else the date in its text
    ("for the quarter ended Jul 26, 2026"), else the period its SEC evidence line ends on."""
    from . import enrich
    per = (row.get("period") or "")[:10]
    if not per:
        m = _PERIOD_ENDED.search(row.get("text") or "")
        if m:
            for fmt in ("%b %d, %Y", "%B %d, %Y", "%b. %d, %Y"):
                try:
                    return datetime.strptime(m.group(1), fmt).date()
                except ValueError:
                    pass
        m = enrich.SEC_END.search(row.get("evidence") or "")
        per = m.group(1) if m else ""
    try:
        return date.fromisoformat(per) if per else None
    except ValueError:
        return None


def filing_stale(row, ref=None):
    """True for a filing row whose period ended more than FILING_MAX_DAYS before `ref` (the post's day; default now), or whose
    period cannot be read: a figure of unknown date is not "the latest"."""
    per = filing_period(row)
    if per is None:
        return True
    day = (ref or datetime.now(timezone.utc)).date()
    return (day - per).days > FILING_MAX_DAYS


def primary(post):
    """The first enrich context row that names and links its primary source, passes enrich.audit and is about the
    story's own subject. A market wrap ("Nasdaq edges higher") is about the index, not the exchange operator's 10-Q."""
    from . import desk, enrich
    rows = post.get("context") or []
    ref = _when(post)
    wrap = desk._wrap({"headline": _head(post)})
    for r in rows:
        if not isinstance(r, dict) or not (r.get("text") or "").strip():
            continue
        if enrich.audit([r], ref) or not filer_named(r, post) or (wrap and r.get("kind") == "filing"):
            continue
        if r.get("kind") == "filing" and filing_stale(r, ref):
            continue
        return {"type": "primary", "label": LABELS.get(r.get("kind"), "From the source"), "text": r["text"].strip(),
                "source": r.get("label", ""), "url": r.get("url", "")}
    return None


# ---------------------------------------------------------------------------------------------------------------
# (c) official series

# series key: (pattern on the headline and dek, how the reading is said, publisher, publisher's page). Tighter than
# explainers.EXPLAINERS on purpose: "gold" there finds a gold medal, "euro" finds Euro 2028.
EIA = "https://www.eia.gov/dnav/"
SERIES = {
    # not "palm oil prices": Brent is not their price
    "brent": (r"(?<!palm )(?<!olive )(?<!vegetable )\b(?:oil prices?|crude|Brent|OPEC\+?)\b", "Brent crude was {v} a barrel on {d}",
              "EIA", EIA + "pet/hist/RBRTED.htm"),
    "wti": (r"\b(?:WTI|West Texas)\b", "WTI crude was {v} a barrel on {d}", "EIA", EIA + "pet/hist/RWTCD.htm"),
    "henryhub": (r"\bHenry Hub\b|\bU\.?S\.? natural gas\b", "US natural gas at Henry Hub was {v} per MMBtu on {d}",
                 "EIA", EIA + "ng/hist/RNGWHHDD.htm"),
    "gasoline": (r"\bgasoline\b", "US regular gasoline averaged {v} a gallon in the week to {d}",
                 "EIA", EIA + "pet/hist/LeafHandler.ashx?n=PET&s=EMM_EPMR_PTE_NUS_DPG&f=W"),
    "ust10": (r"\bTreasury yields?\b|\bTreasuries\b|\b10-year (?:Treasury|yield|note)\b|\bUS bond yields?\b",
              "The 10-year Treasury yield was {v} on {d}", "US Treasury",
              "https://home.treasury.gov/resource-center/data-chart-center/interest-rates"),
    "gold": (r"\bgold prices?\b|\bprice of gold\b|\bbullion\b", "Gold averaged {v} an ounce in {d}",
             "World Bank", "https://www.worldbank.org/en/research/commodity-markets"),
    "copper": (r"\bcopper\b", "Copper averaged {v} a tonne in {d}",
               "World Bank", "https://www.worldbank.org/en/research/commodity-markets"),
    "usdjpy": (r"\byen\b", "One US dollar bought {v} yen on {d}", "ECB reference rates",
               "https://www.ecb.europa.eu/stats/policy_and_exchange_rates/euro_reference_exchange_rates/html/index.en.html"),
    "usdcny": (r"\byuan\b|\brenminbi\b", "One US dollar bought {v} yuan on {d}", "ECB reference rates",
               "https://www.ecb.europa.eu/stats/policy_and_exchange_rates/euro_reference_exchange_rates/html/index.en.html"),
    "eurusd": (r"\beuro\b(?=.*\bdollar\b)|\bdollar\b(?=.*\beuro\b)", "One euro bought {v} on {d}", "ECB reference rates",
               "https://www.ecb.europa.eu/stats/policy_and_exchange_rates/euro_reference_exchange_rates/html/index.en.html"),
    # the Turkish lira only: the Lebanese and Syrian pounds are also called lira
    "eurtry": (r"(?<!Lebanese )(?<!Syrian )\blira\b", "One euro bought {v} lira on {d}", "ECB reference rates",
               "https://www.ecb.europa.eu/stats/policy_and_exchange_rates/euro_reference_exchange_rates/html/index.en.html"),
}
ECB = r"\bECB\b|\bEuropean Central Bank\b"
ECB_URL = "https://www.ecb.europa.eu/stats/policy_and_exchange_rates/key_ecb_interest_rates/html/index.en.html"
MONTHLY = {"gold", "copper"}
FRESH = {"gasoline": 10, "gold": 75, "copper": 75}  # days a reading stays current; the rest are daily series: 7
NON_DATA_TOPICS = {"Sport"}


def _fmt(key, v):
    if key in ("usdjpy", "usdcny", "eurtry"):
        return f"{v:.2f}"
    if key == "eurusd":
        return f"${v:.4f}"
    if key == "ust10":
        return f"{v:.2f}%"
    nd = 0 if key in MONTHLY else 3 if key == "gasoline" else 2
    return f"${v:,.{nd}f}"


def _readings(pts, upto):
    return [(d, v) for d, v in pts or [] if d <= upto.isoformat()]


def data(post, markets):
    """The official reading of the series the headline or dek names, with the reading about a month earlier."""
    if not markets or post.get("topic") in NON_DATA_TOPICS:
        return None
    text = f"{_head(post)} {post.get('dek') or ''}"
    when = _when(post)
    # the desk's day is UTC; date.today() is the machine's, a day ahead in Europe from 23:00 UTC
    today = when.date() if when else datetime.now(timezone.utc).date()
    dfr = markets.get("dfr") or {}
    if re.search(ECB, text) and dfr.get("value") is not None and dfr.get("since") and dfr["since"] <= today.isoformat():
        since = date.fromisoformat(dfr["since"])
        return {"type": "data", "label": LABELS["data"], "source": "ECB", "url": ECB_URL,
                "text": f"The ECB deposit rate has been {dfr['value']:.2f}% since {since.day} {since:%b %Y}."}
    for key, (pat, say, src, url) in SERIES.items():
        if not re.search(pat, text, re.I):
            continue
        pts = _readings((markets.get("series") or {}).get(key), today)
        if not pts:
            continue
        d, v = pts[-1]
        d = date.fromisoformat(d)
        if (today - d).days > FRESH.get(key, 7):
            continue
        when_txt = f"{d:%B %Y}" if key in MONTHLY else f"{d.day} {d:%b %Y}"
        line = say.format(v=_fmt(key, v), d=when_txt)
        before = [(x, y) for x, y in pts if date.fromisoformat(x) <= d - timedelta(days=28)]
        if key in MONTHLY and len(pts) > 1:
            pd, pv = pts[-2]
            line += f", against {_fmt(key, pv)} in {date.fromisoformat(pd):%B}"
        elif before and (d - date.fromisoformat(before[-1][0])).days <= 40:
            line += f", against {_fmt(key, before[-1][1])} a month earlier"
        return {"type": "data", "label": LABELS["data"], "text": f"{line}.", "source": src, "url": url}
    return None


# ---------------------------------------------------------------------------------------------------------------
# (b) BoardRead's own archive

def _subjects(p):
    return {x.strip() for x in (p.get("company"), p.get("person")) if x and x.strip()}


def _thread_stems(p, names):
    drop = C._stems(" ".join(names))
    return C._stems(f"{_head(p)} {p.get('dek') or ''}") - drop


def public(p):
    """On the site now: published or site-only, never held, vetoed, withdrawn by corrections or a story format."""
    return p.get("status") in ("published", "web") and not p.get("kind") and not p.get("retracted")


def _ordinal(n):
    return f"{n}{'th' if 10 <= n % 100 <= 20 else {1: 'st', 2: 'nd', 3: 'rd'}.get(n % 10, 'th')}"


def _names_in(name, text):
    """The subject's name stands in the text: the whole name, or for a person's full name its last word."""
    last = name.split()[-1] if " " in name else name
    return any(re.search(rf"(?<!\w){re.escape(n)}(?!\w)", text or "", re.I) for n in {name, last} if len(n) >= 3)


def report_count(name, when, earlier, exclude=""):
    """How many reports BoardRead's public record holds on `name` in the seven days before `when`: every public post that
    carries the name as its company or person or in its headline, counted from the records and never from the thread alone.
    "3rd report on Nvidia in seven days" was printed over 13 Nvidia headlines (2026-12-01-2058-1)."""
    n = 0
    for q in earlier:
        qt = _when(q)
        if q.get("id") == exclude or not qt or not public(q) or not timedelta(0) < when - qt <= timedelta(days=WEEK):
            continue
        if name in _subjects(q) or _names_in(name, f"{_head(q)}"):
            n += 1
    return n


def archive(post, earlier):
    """BoardRead's latest earlier report in the same thread, and how many the week holds."""
    from . import desk
    names, when = _subjects(post), _when(post)
    if not names or not when:
        return None
    mine = _thread_stems(post, names)
    hits = []
    for q in earlier:
        qt = _when(q)
        if q is post or q.get("id") == post.get("id") or not qt or not public(q):
            continue
        if not timedelta(hours=ARCHIVE_MIN_HOURS) <= when - qt <= timedelta(days=ARCHIVE_MAX_DAYS):
            continue
        shared = names & _subjects(q)
        if not shared or len(mine & _thread_stems(q, names | _subjects(q))) < ARCHIVE_SHARED:
            continue
        # the earlier headline or dek says the name: a company field alone is a tag the writer may have set for another reason
        if not any(_names_in(n, f"{_head(q)} {q.get('dek') or ''}") for n in shared):
            continue
        # same_story reads "headline"; a post keeps its headlines in a list
        if desk.same_story({**post, "headline": _head(post)}, {**q, "headline": _head(q)}):
            continue
        hits.append((qt, q, sorted(shared)[0]))
    if not hits:
        return None
    hits.sort(key=lambda x: x[0])
    qt, q, name = hits[-1]
    count = report_count(name, when, earlier, exclude=post.get("id", ""))
    lead = f"BoardRead's {_ordinal(count + 1)} report on {name} in seven days. " if count >= 2 else ""
    return {"type": "archive", "label": LABELS["archive"], "source": "BoardRead", "url": desk.story_url(q["id"]),
            "ref": q["id"], "text": f"{lead}On {_day(qt)}: {_sentence(_head(q))}"}


_LEAD = re.compile(r"^BoardRead's (\d+)(?:st|nd|rd|th) report on (.+?) in seven days\. ")


def archive_line(c, post):
    """The stored "Earlier on BoardRead" text as it may be printed now, or "" when it may not: the report it points to is no
    longer public, and a count in its lead is the count of the records today ("3rd report on Nvidia" over 13 headlines)."""
    text = c.get("text", "")
    when, earlier = _when(post), archive_posts()
    ref = next((q for q in earlier if q.get("id") == c.get("ref")), None)
    if c.get("ref") and ref is not None and not public(ref):
        return ""
    m = _LEAD.match(text)
    if m and when:
        count = report_count(m.group(2), when, earlier, exclude=post.get("id", ""))
        rest = text[m.end():]
        text = f"BoardRead's {_ordinal(count + 1)} report on {m.group(2)} in seven days. {rest}" if count >= 2 else rest
    return text


# ---------------------------------------------------------------------------------------------------------------
# (d) why it matters, second pass

CAPWORD = re.compile(r"(?<![.!?]\s)(?<!^)\b([A-Z][A-Za-z&'-]+)")


def _names(text):
    return {w.lower() for w in CAPWORD.findall(text or "")}


def new_fact(line, post):
    """The number or name in `line` that the headline and dek do not hold and the report (or the line's own source
    check, for a number) does; "" when the line only rewords what the reader already has."""
    known = f"{_head(post)} {post.get('dek') or ''}"
    body = post.get("body") or ""
    for n in sorted(C._numbers(line) - C._numbers(known)):
        return n  # numbers in the line passed copy.check_so_what against the sources
    kn = {w.lower() for w in re.findall(r"[A-Za-z&'-]+", known)}
    for w in sorted(_names(line) - kn):
        if re.search(rf"\b{re.escape(w)}\b", body, re.I):
            return w
    return ""


def why(post):
    line = (post.get("consequence") or post.get("so_what") or "").strip()
    # a post queued since the second pass reads the line carries its verdict; only "yes" counts
    if post.get("so_what_pass", "yes") != "yes":
        return None
    if not line or C.repeats(line, f"{_head(post)} {post.get('dek') or ''}", share=0.7) or not new_fact(line, post):
        return None
    return {"type": "why", "label": LABELS["why"], "text": line, "source": "", "url": ""}


# ---------------------------------------------------------------------------------------------------------------

def candidates(post, markets=None, earlier=()):
    out = []
    for kind in ORDER:
        try:
            got = (primary(post) if kind == "primary" else data(post, markets) if kind == "data"
                   else archive(post, earlier) if kind == "archive" else why(post))
        except Exception:  # noqa: BLE001  a broken source costs its own kind only
            got = None
        if got:
            out.append(got)
    return out


def best(post, markets=None, earlier=()):
    got = candidates(post, markets, earlier)
    return got[0] if got else None


def stored(post):
    """The contribution desk stored on the post, when it is whole: a type, a label, a sentence and, but for the "why"
    line, a named source."""
    c = post.get("contribution")
    if not isinstance(c, dict) or c.get("type") not in ORDER or not (c.get("text") or "").strip() or not c.get("label"):
        return None
    if c["type"] != "why" and not (c.get("source") and c.get("url")):
        return None
    return c


def of(post):
    """The contribution a post carries: the one desk stored, or for a post queued before desk stored one (it has no
    "contribution" key at all), the best one its own fields, the official series and the archive give now. A post
    whose stored value is empty or broken carries none."""
    if "contribution" in post:
        return stored(post)
    return best(post, markets_data(), archive_posts())


def line(post, with_source=True):
    """"Label: sentence" for a caption or a text post, or ""."""
    c = of(post)
    if not c:
        return ""
    # a filing figure stored before filer_named asked what the story is about (a hearing under quarterly revenue): not printed
    if c.get("label") == LABELS["filing"] and _head(post) and not FILING_STORY.search(f"{_head(post)} {post.get('dek') or ''}"):
        return ""
    # a figure of an old period: not printed (the Jul-26 Nvidia quarter on 1 Dec, filing_stale)
    if c.get("label") == LABELS["filing"] and _when(post) and filing_stale({"text": c["text"], "period": c.get("period", "")}, _when(post)):
        return ""
    text = c["text"].strip()
    if c.get("type") == "archive":
        text = archive_line(c, post).strip()
        if not text:
            return ""
    src = c.get("source") or ""
    if with_source and c["type"] in ("primary", "data") and src and src.split(" (")[0].lower() not in text.lower():
        text = f"{_sentence(text)} Source: {_sentence(src)}"
    return f"{c['label']}: {text}"


_CACHE = {}


def markets_data():
    """state/markets.json, read once a process; {} without it."""
    if "m" not in _CACHE:
        from . import desk, markets
        _CACHE["m"] = desk._load(markets.file(), {}) or {}
    return _CACHE["m"]


def archive_posts():
    """The queue's posts, read once a process: archive() keeps the public ones in its own window."""
    if "a" not in _CACHE:
        from . import desk
        _CACHE["a"] = [p for p, _ in desk.posts()]
    return _CACHE["a"]


def reset():
    """Forget the cached markets file and archive (a run that queued posts, a test)."""
    _CACHE.clear()
