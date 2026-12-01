"""Filing Redline (G5, 2026-11-30): what a company added to or dropped from the risk factors of its latest 10-K or 10-Q,
against the same item of the prior comparable filing, at sentence level.

What it says is a change in the company's own language, nothing more: a sentence with no near-match in the other
filing. It never says why the language changed and never implies that anything was wrong. Excerpts are verbatim
clauses of at most 15 words, each checked against the filing text before it is kept.

Behind desk.json growth.redline (off). Standard library only. Files:
  fetch  EDGAR with a declared User-Agent (a contact URL, no personal data) at no more than 5 requests a second
  parse  Item 1A of a filing as plain text, split into sentences
  diff   novelty of every sentence against the other filing; boilerplate is the part that has a near-match
  render the carousel, the Short and the site page of one filing (see render_* below)
The result of one filing is one JSON file under state/redline/; the site build reads those and nothing else.
"""
import difflib
import html
import json
import os
import re
import ssl
import time
import urllib.error
import urllib.request
from datetime import date, datetime, timedelta
from html.parser import HTMLParser
from pathlib import Path

from . import feeds

HERE = Path(__file__).resolve().parent.parent
STATE = HERE / "state" / "redline"

# SEC asks every automated client to declare itself and caps it at 10 requests a second. The declaration is the
# public site, not a person: SEC answered 403 to the repository URL and 200 to this one (2026-11-30).
SITE = os.environ.get("DESK_SITE_URL", "https://boardread.news")
UA = f"Boardread Filing Redline (+{SITE}/about/)"
MIN_GAP = 0.2  # seconds between requests: 5 a second, half the SEC cap
MAX_BYTES = 40_000_000
TICKERS_URL = "https://www.sec.gov/files/company_tickers.json"

# The S&P 100 as listed on 2026-09-21 (en.wikipedia.org/wiki/S%26P_100, citing iShares S&P 100 ETF, OEF). The base set;
# the companies the site covers are added on top of it by covered().
SP100 = ("AAPL ABBV ABT ACN ADBE AMAT AMD AMGN AMT AMZN ANET AVGO AXP BA BAC BKNG BLK BMY BNY C CAT CMCSA COF COP COST CRM CSCO "
         "CVS CVX DE DELL DHR DIS DUK EMR FDX GD GE GEV GILD GM GOOG GOOGL GS HD IBM INTC INTU ISRG JNJ JPM KO LIN LLY LMT LOW "
         "LRCX MA MCD MDLZ MDT META MMM MO MRK MS MSFT MU NEE NFLX NOW NVDA ORCL PANW PEP PFE PG PLTR PM QCOM RTX SBUX SCHW "
         "SNDK SO T TMO TMUS TSLA TXN UBER UNH UNP UPS USB V VZ WFC WMT XOM").split()

MIN_YEARS = 3          # a company with less filing history than this is skipped
SIM_SAME = 0.55        # a sentence whose best match in the other filing is this close (Dice on its words) is carried over
PARTNER_SIM = 0.35    # a closest sentence this similar is shown as the earlier wording; below it the other side reads "no matching sentence"
MIN_NOVELTY = 0.5      # below this a sentence is a rewording, not a new or dropped risk
MIN_WORDS, MAX_EXCERPT = 8, 15
TOP = 3
MIN_ITEM_CHARS = 4000  # a 10-Q whose Item 1A only points at the 10-K has nothing to compare
LABEL = "A change in the company's own filing language. It does not say why, and it implies nothing about the company."


# ---------------------------------------------------------------------------------------------------------------
# fetch

class Edgar:
    """get(url) -> bytes with a declared User-Agent, a gap between requests and one retry on 429/5xx."""

    def __init__(self, get=None, sleep=time.sleep, clock=time.monotonic):
        self._get, self.sleep, self.clock, self.last = get or self._http, sleep, clock, 0.0
        self.requests = 0

    @staticmethod
    def _http(url):
        req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept-Encoding": "identity", "Accept": "*/*"})
        tls = ssl.create_default_context(cafile=os.environ["SSL_CERT_FILE"]) if os.environ.get("SSL_CERT_FILE") else feeds.CTX
        with urllib.request.urlopen(req, timeout=60, context=tls) as r:
            return r.read(MAX_BYTES)

    def get(self, url):
        for attempt in (1, 2):
            wait = MIN_GAP - (self.clock() - self.last)
            if wait > 0:
                self.sleep(wait)
            self.last = self.clock()
            self.requests += 1
            try:
                return self._get(url)
            except urllib.error.HTTPError as e:
                if attempt == 2 or e.code not in (429, 500, 502, 503, 504):
                    raise
                self.sleep(5)

    def json(self, url):
        return json.loads(self.get(url))


def tickers(edgar):
    """{TICKER: (cik, name)} from SEC's own list."""
    return {r["ticker"]: (int(r["cik_str"]), r["title"]) for r in edgar.json(TICKERS_URL).values()}


def filings(sub):
    """The 10-K and 10-Q rows of a submissions document, newest first."""
    rec = sub["filings"]["recent"]
    rows = [dict(form=rec["form"][i], filed=rec["filingDate"][i], report=rec["reportDate"][i], accn=rec["accessionNumber"][i],
                 doc=rec["primaryDocument"][i]) for i in range(len(rec["form"])) if rec["form"][i] in ("10-K", "10-Q")]
    return sorted(rows, key=lambda r: r["filed"], reverse=True)


def years_of_filings(sub):
    """Whole years between the oldest and the newest filing SEC lists for the company. The recent block is about a
    thousand filings or a year, whichever is more, so a long file list ("files") already means more than three years."""
    rec = sub["filings"]["recent"]["filingDate"]
    if not rec:
        return 0
    if sub["filings"].get("files"):
        return 99
    return (date.fromisoformat(max(rec)) - date.fromisoformat(min(rec))).days // 365


def prior_of(row, rows):
    """The comparable earlier filing: the previous 10-K for a 10-K; for a 10-Q the 10-Q of the same quarter a year before
    (period end within 20 days of one year earlier)."""
    mine = date.fromisoformat(row["report"])
    for r in rows:
        if r["form"] != row["form"] or r["filed"] >= row["filed"] or r["accn"] == row["accn"]:
            continue
        gap = (mine - date.fromisoformat(r["report"])).days
        if (row["form"] == "10-K" and 330 <= gap <= 400) or (row["form"] == "10-Q" and 345 <= gap <= 385):
            return r
    return None


def doc_url(cik, row):
    return f"https://www.sec.gov/Archives/edgar/data/{cik}/{row['accn'].replace('-', '')}/{row['doc']}"


def index_url(cik, row):
    return f"https://www.sec.gov/Archives/edgar/data/{cik}/{row['accn'].replace('-', '')}/{row['accn']}-index.htm"


# ---------------------------------------------------------------------------------------------------------------
# parse

BLOCK = {"p", "div", "br", "tr", "li", "ul", "ol", "table", "h1", "h2", "h3", "h4", "h5", "h6", "section", "article", "hr"}
SKIP = {"script", "style", "head", "title"}
INLINE = {"span", "b", "strong", "i", "em", "font", "u", "a"}
BOLD_STYLE = re.compile(r"font-weight:\s*(bold|[6-9]00)", re.I)
BOLD_CLASS = re.compile(r"\.([\w-]+)\s*\{[^}]*font-weight:\s*(?:bold|[6-9]00)", re.I)


class Line(str):
    """A line of the filing; head is True when the whole line is set in bold (a risk factor's heading)."""
    head = False


class _Text(HTMLParser):
    """HTML to lines of text: one line per block, the cells of a row on one line. The inline-XBRL header (hidden facts)
    is dropped. Text in bold is tracked, so a heading can be told from the paragraph under it."""

    def __init__(self, bold_classes=()):
        super().__init__(convert_charrefs=True)
        self.segs, self.skip, self.stack, self.bold_classes = [], 0, [], set(bold_classes)
        self.lines = []

    def flush(self):
        text = "".join(t for t, _ in self.segs)
        if text.strip():
            bold = sum(len(t.strip()) for t, b in self.segs if b)
            ln = Line(re.sub(r"[ \t\r\f\v]+", " ", text.replace("\xa0", " ").replace("\u200b", "")).strip())
            ln.head = bold >= 0.9 * len(text.strip())
            self.lines.append(ln)
        self.segs = []

    def handle_starttag(self, tag, attrs):
        if tag in SKIP or tag == "ix:header":
            self.skip += 1
        a = dict(attrs)
        if tag in INLINE:
            self.stack.append(tag in ("b", "strong") or bool(BOLD_STYLE.search(a.get("style") or ""))
                              or bool(self.bold_classes & set((a.get("class") or "").split())))
        if tag in BLOCK:
            self.flush()
        elif tag in ("td", "th"):
            self.segs.append((" ", False))

    def handle_startendtag(self, tag, attrs):
        if tag in BLOCK:
            self.flush()

    def handle_endtag(self, tag):
        if tag in SKIP or tag == "ix:header":
            self.skip = max(0, self.skip - 1)
        if tag in INLINE and self.stack:
            self.stack.pop()
        if tag in BLOCK:
            self.flush()
        elif tag in ("td", "th"):
            self.segs.append((" ", False))

    def handle_data(self, data):
        if not self.skip:
            self.segs.append((data, any(self.stack)))


def plain(markup):
    p = _Text(m.group(1) for m in BOLD_CLASS.finditer(markup))
    p.feed(markup)
    p.flush()
    return p.lines


START = re.compile(r"^item\s*1a\b\.?\s*[-–—:.]?\s*(risk\s+factors)?\b", re.I)
END = re.compile(r"^item\s*(1b|1c|2|3|4)\b\.?", re.I)
PAGE = re.compile(r"^(table of contents|page \d+|\d{1,3}|.{0,60}\|\s*\d{4}\s+form\s+10-[kq].{0,20}|.{0,60}form\s+10-[kq]\s*\|?\s*\d{0,3})$", re.I)


def item_1a(lines):
    """The lines of Item 1A: the longest span from an "Item 1A" line to the next item heading. The table of contents
    has the same two headings a few lines apart, so the longest span is the item itself. [] when there is none."""
    best = []
    for i, ln in enumerate(lines):
        if not START.match(ln) or (not re.match(r"^item\s*1a\.?\s*[-–—:.]?\s*risk\s+factors", ln, re.I)
                                   and not (len(ln) < 12 and i + 1 < len(lines) and re.match(r"^risk\s+factors", lines[i + 1], re.I))):
            continue
        j = i + 1
        while j < len(lines) and not (END.match(lines[j]) and not re.search(r"\bof this\b", lines[j], re.I)):
            j += 1
        if j - i > len(best):
            best = lines[i:j]
    return [ln for ln in best[1:] if not PAGE.match(ln)]


ABBREV_END = re.compile(r"(?:^|\s)(?:U\.S|U\.K|E\.U|Inc|Corp|Co|Ltd|No|Nos|vs|etc|e\.g|i\.e|St|Mr|Ms|Dr|Jr|Sr|L\.P|S\.A|N\.V|Fig|Art|Sec)\.$")
SPLIT = re.compile(r"(?<=[.!?])\s+(?=[A-Z“\"(])")


def sentences(lines):
    """(sentences, headings): the item's sentences in order and, for each, the bold heading line above it ("" before the
    first). A line without a final stop is one unit. A split after an abbreviation ("Inc.") is glued back. Fragments under
    MIN_WORDS words are dropped: page furniture, list stubs."""
    out, heads, head = [], [], ""
    for ln in lines:
        if getattr(ln, "head", False) and len(ln.split()) <= 60:
            head = str(ln)
        glue = False
        for s in SPLIT.split(ln):
            if glue and out:
                out[-1] += " " + s
            else:
                out.append(s.strip())
                heads.append(head)
            glue = bool(ABBREV_END.search(out[-1]))
    keep = [i for i, s in enumerate(out) if len(s.split()) >= MIN_WORDS]
    return [out[i] for i in keep], [heads[i] for i in keep]


# ---------------------------------------------------------------------------------------------------------------
# diff

STOP = set("""a an the and or of to in on for with by at as from is are was were be been being it its this that these those their
our we us may might could would should can will shall not no any all such other more most also than then which who whom
whose if when while where there here has have had do does did into over under about against between through during
before after above below up down out off further once each both few some only own same so too very just
including include includes included related relating among within without upon per via if""".split())
MONTHS = set("january february march april may june july august september october november december".split())
WORD = re.compile(r"[a-z][a-z'-]*[a-z]|[a-z]", re.I)


def words(s):
    return [w.lower().strip("'-") for w in WORD.findall(s)]


def content(s):
    """The words that carry the meaning: no function words, no months, no numbers (a changed figure or year is not new
    language), a crude stem so "regulations" and "regulation" are one word."""
    return {re.sub(r"(ing|ed|es|s)$", "", w) if len(w) > 5 else w for w in words(s) if w not in STOP and w not in MONTHS}


def dice(a, b):
    return 2 * len(a & b) / (len(a) + len(b)) if a and b else 0.0


class Corpus:
    """The sentences of one filing with an inverted index, so the closest sentence is found without comparing all pairs."""

    def __init__(self, sents):
        self.sents = sents
        self.sets = [content(s) for s in sents]
        self.vocab = set().union(*self.sets) if self.sets else set()
        self.index = {}
        for i, st in enumerate(self.sets):
            for w in st:
                self.index.setdefault(w, []).append(i)

    def nearest(self, s):
        """(similarity, index) of the sentence most like `s`: candidates share the most words, the best of the top eight by
        word-order ratio. (0, -1) when nothing shares a word."""
        mine = content(s)
        votes = {}
        for w in mine:
            ids = self.index.get(w, ())
            if len(ids) > 400:  # a word in a third of the sentences says nothing about which is closest
                continue
            for i in ids:
                votes[i] = votes.get(i, 0) + 1
        best = (0.0, -1)
        for i, _ in sorted(votes.items(), key=lambda kv: -kv[1])[:8]:
            sim = max(dice(mine, self.sets[i]), difflib.SequenceMatcher(None, words(s), words(self.sents[i]), autojunk=False).ratio())
            if sim > best[0]:
                best = (sim, i)
        return best


def novelty(s, sim, other):
    """0..1: how little of the sentence the other filing has. Half the distance to the closest sentence, half the share
    of its meaning-words that appear nowhere in the other item."""
    mine = content(s)
    unseen = len(mine - other.vocab) / len(mine) if mine else 0.0
    return 0.5 * (1 - sim) + 0.5 * unseen


ANAPHORA = {"such", "these", "those", "this", "that", "they", "it", "its", "their", "them"}  # a clause that opens on one cannot stand alone


def changed_clause(s, other, limit=MAX_EXCERPT):
    """(clause, cut_left, cut_right): the run of at most `limit` consecutive words of the sentence, exactly as printed in the
    filing, that holds the most words the other item lacks. Ties go to a run that starts at the sentence start or after a
    comma and ends at a comma or the sentence end, then to the longer one."""
    toks = s.split()
    if len(toks) <= limit:
        return s, False, False
    new = [1 if (content(t) and not (content(t) & other.vocab)) else 0 for t in toks]
    best = None
    for i in range(len(toks) - 3):
        for n in range(4, min(limit, len(toks) - i) + 1):
            j = i + n
            score = 10 * sum(new[i:j]) - (15 if toks[i].lower().strip(",") in ANAPHORA and i else 0) \
                + (3 if i == 0 or toks[i - 1].endswith((",", ";", ":")) else 0) \
                + (3 if j == len(toks) or toks[j - 1].endswith((",", ";", ":", ".")) else 0) + n / 100
            if best is None or score > best[0]:
                best = (score, i, j)
    _, i, j = best
    return " ".join(toks[i:j]), i > 0, j < len(toks)


# the cautionary preamble and cross-references every risk section carries: a reworded one is not a new risk
BOILERPLATE = re.compile(r"complete listing|representation as to whether|beliefs and opinions|forward-looking|safe harbor|"
                         r"should be read in conjunction|not (?:the )?only risks|not exhaustive|additional risks|"
                         r"incorporated (?:herein )?by reference|\b(?:see|refer to) (?:part|item|note)|previously disclosed in our",
                         re.I)


def clean_clause(text):
    return text.strip(" ,;:")


def diff(old_lines, new_lines):
    """The redline of two Item 1A texts. Each candidate: side ("added" or "dropped"), pos, sentence, heading (the bold line
    above it), novelty, the changed clause with its cuts, and partner (the closest sentence of the other filing, when
    there is one near enough to read as the earlier wording)."""
    old_s, old_h = sentences(old_lines)
    new_s, new_h = sentences(new_lines)
    if not old_s or not new_s:
        return None
    old_c, new_c = Corpus(old_s), Corpus(new_s)
    out, carried = [], 0
    for side, src, heads, here, other in (("added", new_s, new_h, new_c, old_c), ("dropped", old_s, old_h, old_c, new_c)):
        for k, s in enumerate(src):
            sim, j = other.nearest(s)
            if side == "added" and sim >= SIM_SAME:
                carried += 1
            nov = novelty(s, sim, other)
            if sim >= SIM_SAME or nov < MIN_NOVELTY:
                continue
            clause, cl, cr = changed_clause(s, other)
            partner = None
            if j >= 0 and sim >= PARTNER_SIM:
                pclause, pl, pr = changed_clause(other.sents[j], here)
                partner = dict(sentence=other.sents[j], similarity=round(sim, 2), clause=pclause, cut_left=pl, cut_right=pr)
            out.append(dict(side=side, pos=k, sentence=s, heading=heads[k], novelty=round(nov, 3), clause=clause, cut_left=cl,
                            cut_right=cr, partner=partner))
    return dict(old_sentences=len(old_s), new_sentences=len(new_s), carried=round(carried / len(new_s), 3), candidates=out)


def pick(candidates, top=TOP):
    """The top novel changes: highest novelty first, no boilerplate, and no two from the same stretch of the item or about
    the same words (a new risk of five sentences is one change). A second pass fills any place left with a change under a
    heading already used."""
    ranked = sorted((c for c in candidates if not BOILERPLATE.search(c["sentence"])), key=lambda c: (-c["novelty"], c["pos"]))
    chosen = []
    for distinct in (True, False):
        for c in ranked:
            if len(chosen) == top:
                break
            if c in chosen or any(c["side"] == d["side"] and (abs(c["pos"] - d["pos"]) <= 4 or dice(content(c["sentence"]), content(d["sentence"])) > 0.25
                                                            or (distinct and c["heading"] == d["heading"])) for d in chosen):
                continue
            chosen.append(c)
    return sorted(chosen, key=lambda c: -c["novelty"])


def shown(c, part=None):
    """A clause as printed: with an ellipsis where the sentence goes on."""
    p = part or c
    return ("… " if p["cut_left"] else "") + clean_clause(p["clause"]) + (" …" if p["cut_right"] else "")


def verify(change, haystack_new, haystack_old):
    """Every printed clause is a verbatim run of the filing it is attributed to (whitespace as in the plain text)."""
    norm = lambda t: re.sub(r"\s+", " ", t)
    src_new, src_old = norm(haystack_new), norm(haystack_old)
    mine, other = (src_new, src_old) if change["side"] == "added" else (src_old, src_new)
    ok = norm(change["clause"]) in mine and len(change["clause"].split()) <= MAX_EXCERPT
    if change.get("partner"):
        ok = ok and norm(change["partner"]["clause"]) in other and len(change["partner"]["clause"].split()) <= MAX_EXCERPT
    return ok


# ---------------------------------------------------------------------------------------------------------------
# one filing: analyse, name the topic, keep the record

NAMES = {"JPMORGAN CHASE & CO": "JPMorgan Chase", "NVIDIA CORP": "Nvidia", "INTERNATIONAL BUSINESS MACHINES CORP": "IBM",
         "ADVANCED MICRO DEVICES INC": "AMD", "AT&T INC.": "AT&T", "CVS HEALTH CORP": "CVS Health", "UNITED PARCEL SERVICE INC": "UPS",
         "WALMART INC.": "Walmart", "COCA COLA CO": "Coca-Cola", "3M CO": "3M", "ALPHABET INC.": "Alphabet", "META PLATFORMS, INC.": "Meta",
         "VISA INC.": "Visa", "WALT DISNEY CO": "Disney", "MASTERCARD INC": "Mastercard", "BANK OF AMERICA CORP /DE/": "Bank of America"}
SUFFIX = re.compile(r",?\s+(?:inc|corp|corporation|co|company|ltd|plc|n\.v|llc|holdings|/de/|/new/)\.?(?:\s+/\w+/)?$", re.I)


def short_name(title):
    if title.upper() in NAMES:
        return NAMES[title.upper()]
    name = SUFFIX.sub("", SUFFIX.sub("", title.strip()))
    return name.title() if name.isupper() else name


def slug_of(ticker, row):
    return f"{ticker.lower()}-{row['form'].lower()}-{row['filed']}"


def day_text(iso):
    d = date.fromisoformat(iso)
    return f"{d.day} {d.strftime('%b %Y')}"


TOPIC_PROMPT = """A change was found in a company's SEC filing: a sentence of its risk factors that is {side} compared with the
earlier filing. Name what the sentence is about in 2 to 6 words, as a plain noun phrase, so that it completes "The company
{verb} risk-factor language about ___". Use only words that appear in the HEADING or the SENTENCE below. It must read naturally after "about" and
reuse the filing's own wording (for example "AI agents acting without authorization"). Describe the subject only: no
verdict, no cause, no hint of fault or wrongdoing, no question.

HEADING: {heading}
SENTENCE: {sentence}

Return JSON only: {{"topic": "..."}}"""
HINT = re.compile(r"\b(fraud|illegal|unlawful|misconduct|scandal|conceal\w*|hid\w*|cover[- ]?up|wrongdoing|violat\w*|lawsuit\w* against|failure|failing|shock\w*|crisis)\b", re.I)


def topic_gate(topic, change):
    """Problems with a topic phrase: 2 to 6 words, only words of the heading or the sentence, no hint of fault."""
    t = re.sub(r"[\s\"]+$|^[\s\"]+", "", topic or "")
    ws = t.split()
    problems = []
    if not 2 <= len(ws) <= 6:
        problems.append("2 to 6 words")
    text = change["heading"] + " " + change["sentence"]
    have = content(text) | ({"ai"} if "artificial intelligence" in text.lower() else set())
    stray = [w for w in content(t) if w not in have]
    if stray:
        problems.append("words not in the filing text: " + ", ".join(sorted(stray)))
    if HINT.search(t) or re.search(r"[?!]", t):
        problems.append("hints at fault or is not plain")
    return problems


def topic_of(change, ask):
    """The topic phrase for the cover, or "" when the model is not available or fails the gate three times."""
    if not ask:
        return ""
    problems = []
    for _ in range(3):
        try:
            reply = ask(TOPIC_PROMPT.format(side=change["side"], verb="added" if change["side"] == "added" else "dropped",
                                            heading=change["heading"] or "(none)", sentence=change["sentence"])
                        + (f"\nYour last answer was refused: {'; '.join(problems)}. Try again.\n" if problems else ""))
            topic = json.loads(re.search(r"\{.*\}", reply, re.S).group(0))["topic"].strip().rstrip(".")
        except Exception:
            continue
        problems = topic_gate(topic, change)
        if not problems:
            # a phrase that follows "about" starts in lower case unless its first word is a name or an acronym
            return topic[0].lower() + topic[1:] if len(topic) > 1 and topic[1].islower() else topic
    return ""


def claim_of(company, change, topic):
    if not topic:
        return f"{company} changed the wording of its risk factors"
    # "risk-factor language", not "a risk": most changes are one sentence inside a risk factor the company already had
    return f"{company} {'added' if change['side'] == 'added' else 'dropped'} risk-factor language about {topic}"


def analyse(edgar, ticker, cik, name, row, rows, ask=None, cache=None):
    """The record of one filing against its prior comparable one. status "ok" carries the changes; "skipped" carries why."""
    rec = dict(ticker=ticker, cik=cik, company=short_name(name), form=row["form"], filed=row["filed"], period=row["report"],
               accn=row["accn"], url=index_url(cik, row), slug=slug_of(ticker, row), label=LABEL)
    prior = prior_of(row, rows)
    if not prior:
        return dict(rec, status="skipped", reason="no comparable earlier filing")
    rec["prior"] = dict(form=prior["form"], filed=prior["filed"], period=prior["report"], accn=prior["accn"], url=index_url(cik, prior))
    texts = {}
    for key, r in (("new", row), ("old", prior)):
        raw = (cache or {}).get(r["accn"]) or edgar.get(doc_url(cik, r))
        if cache is not None:
            cache[r["accn"]] = raw
        texts[key] = item_1a(plain(raw.decode("utf-8", "replace")))
    new_chars, old_chars = sum(map(len, texts["new"])), sum(map(len, texts["old"]))
    if min(new_chars, old_chars) < MIN_ITEM_CHARS:
        return dict(rec, status="skipped", reason="Item 1A only refers to the annual report", item_chars=[old_chars, new_chars])
    d = diff(texts["old"], texts["new"])
    if not d:
        return dict(rec, status="skipped", reason="no sentences in Item 1A")
    # the sentences as printed, joined, are the haystack every clause is checked against
    new_text, old_text = "\n".join(map(str, texts["new"])), "\n".join(map(str, texts["old"]))
    changes = [c for c in pick(d["candidates"]) if verify(c, new_text, old_text)]
    rec.update(item_chars=[old_chars, new_chars], sentences=[d["old_sentences"], d["new_sentences"]], carried=d["carried"],
               candidates=len(d["candidates"]))
    if not changes:
        return dict(rec, status="skipped", reason="only boilerplate changed")
    topic = topic_of(changes[0], ask)
    rec.update(status="ok", topic=topic, claim=claim_of(rec["company"], changes[0], topic), changes=[dict(
        side=c["side"], heading=c["heading"], novelty=c["novelty"], text=shown(c), partner=shown(c["partner"]) if c["partner"] else "",
        sentence=c["sentence"], partner_sentence=c["partner"]["sentence"] if c["partner"] else "") for c in changes])
    return rec


def save(rec, root=None):
    root = Path(root or STATE)
    root.mkdir(parents=True, exist_ok=True)
    path = root / f"{rec['slug']}.json"
    path.write_text(json.dumps(rec, indent=1, ensure_ascii=False) + "\n")
    return path


def load_all(root=None):
    out = []
    for f in sorted(Path(root or STATE).glob("*.json")):
        try:
            rec = json.loads(f.read_text())
        except ValueError:
            continue
        if rec.get("status") == "ok":
            out.append(rec)
    return sorted(out, key=lambda r: (r["filed"], r["slug"]), reverse=True)


def covered(posts, tix):
    """Tickers of the companies the site covers: registrants that its published stories name, found with the same
    matcher the enrichment uses. `tix` is SEC's ticker list."""
    from . import enrich
    rows = [{"ticker": t, "title": n, "cik_str": c} for t, (c, n) in tix.items()]
    found = set()
    for p in posts:
        r = enrich.match_registrant({"title": (p.get("headlines") or [p.get("title", "")])[0], "summary": p.get("dek", "")}, rows)
        if r:
            found.add(r["ticker"])
    return found


def scan(edgar, symbols, since, ask=None, root=None, log=print):
    """New 10-K and 10-Q filings of `symbols` filed on or after `since` (ISO date) and not yet recorded; returns the records."""
    tix = tickers(edgar)
    done = {f.stem for f in Path(root or STATE).glob("*.json")} if Path(root or STATE).exists() else set()
    out = []
    for t in symbols:
        if t not in tix:
            log(f"{t}: not in SEC's ticker list")
            continue
        cik, name = tix[t]
        sub = edgar.json(f"https://data.sec.gov/submissions/CIK{cik:010d}.json")
        rows = filings(sub)
        if years_of_filings(sub) < MIN_YEARS:
            log(f"{t}: under {MIN_YEARS} years of filings")
            continue
        for row in [r for r in rows if r["filed"] >= since and slug_of(t, r) not in done]:
            rec = analyse(edgar, t, cik, name, row, rows, ask)
            save(rec, root)
            log(f"{t} {row['form']} {row['filed']}: {rec['status']}" + (f" ({rec['reason']})" if rec["status"] != "ok" else f" {rec['claim']}"))
            out.append(rec)
    return out


# ---------------------------------------------------------------------------------------------------------------
# the carousel (1080x1350), the Short (1080x1920, no voice) and the site page of one filing

INK, PAPER, GREY, DIM = "#121212", "#ffffff", "#9aa0a8", "#c9c9c9"
CAPTION_TAIL = "A change in the company's filing language only. BoardRead does not say why the wording changed."


def _e(s):
    return html.escape(s, quote=True)


def _frame(body, w, h, pad=84):
    from . import templates as T
    return T.head().replace("<body>", f'<body style="margin:0;background:{INK}">') + (
        f'<div style="position:relative;width:{w}px;height:{h}px;overflow:hidden;color:{PAPER};padding:{pad}px;'
        f"font-family:'Libre Franklin',sans-serif;display:flex;flex-direction:column\">{body}</div></body></html>")


def _kick(text):
    return f'<div style="font-size:28px;font-weight:700;letter-spacing:6px;color:{GREY};text-transform:uppercase">{_e(text)}</div>'


def _fit(text, big, small, per_line):
    """A font size from the length of the text, so a long claim and a short one both fill their box."""
    n = len(text)
    return max(small, min(big, int(big * per_line / max(n, per_line))))


def _claim_html(rec, key=""):
    said, claim = _e(rec["claim"]), rec["claim"]
    if key and key in claim:
        i = claim.index(key)
        said = (_e(claim[:i]) + f'<span style="background:{PAPER};color:{INK};padding:0 .12em;box-decoration-break:clone;'
                f'-webkit-box-decoration-break:clone">{_e(key)}</span>' + _e(claim[i + len(key):]))
    return said.replace("risk-factor", '<span style="white-space:nowrap">risk-factor</span>')


def cover_slide(rec, w=1080, h=1350, short=False):
    px = _fit(rec["claim"], 112 if not short else 124, 66, 46 if not short else 30)
    body = (_kick(f"Filing Redline · {rec['form']}")
            + f'<div style="flex:1;display:flex;flex-direction:column;justify-content:center"><div style="font-size:{px}px;font-weight:800;'
              f'line-height:1.04;letter-spacing:-0.025em;text-wrap:balance">{_claim_html(rec, rec.get("topic", ""))}</div>'
              f'<div style="margin-top:44px;font-size:38px;font-weight:500;color:{DIM}">Filed {day_text(rec["filed"])}, compared with '
              f'the {rec["prior"]["form"]} filed {day_text(rec["prior"]["filed"])}.</div></div>'
            + f'<div style="font-size:30px;line-height:1.35;color:{GREY};border-top:3px solid {PAPER};padding-top:24px">'
              f'{_e(LABEL)}</div>')
    return _frame(body, w, h, 84 if not short else 110)


def _clause(text, struck=False, size=58, none=""):
    if not text:
        return f'<div style="font-size:40px;font-weight:500;color:{GREY};font-style:italic">{_e(none)}</div>'
    style = (f"color:{GREY};text-decoration:line-through;text-decoration-thickness:4px;text-decoration-color:{PAPER}"
             if struck else f"color:{PAPER};font-weight:700")
    return f'<div style="font-size:{size}px;line-height:1.16;letter-spacing:-0.01em;{style}">{_e(text)}</div>'


def change_sides(rec, c):
    """(before text, after text, before note when there is no text, after note): what the earlier and the later filing say."""
    if c["side"] == "added":
        return c["partner"], c["text"], "No close match in the earlier filing.", ""
    return c["text"], c["partner"], "", "No close match in the later filing."


def change_slide(rec, i, w=1080, h=1350, stage=2, short=False):
    """stage 1: only the earlier wording; stage 2: the earlier struck through and the later under it (the carousel is stage 2)."""
    c = rec["changes"][i]
    before, after, nb, na = change_sides(rec, c)
    size = 60 if not short else 66
    head = c["heading"] if len(c["heading"]) <= 120 else c["heading"][:117].rsplit(" ", 1)[0] + " …"
    sec = (f'<div style="margin-top:20px;font-size:28px;line-height:1.3;color:{GREY}">Under the risk factor: {_e(head)}</div>'
           if c["heading"] else "")
    block = lambda title, inner, dim=False: (f'<div style="margin-top:46px"><div style="font-size:28px;font-weight:700;letter-spacing:5px;'
                                              f'color:{GREY if dim else PAPER};text-transform:uppercase;margin-bottom:16px">{_e(title)}</div>{inner}</div>')
    old = block(f"Before · {rec['prior']['form']} filed {day_text(rec['prior']['filed'])}",
                _clause(before, struck=stage == 2 and bool(before), size=size, none=nb), dim=True)
    new = block(f"Now · {rec['form']} filed {day_text(rec['filed'])}", _clause(after, size=size, none=na)) if stage == 2 else ""
    if stage == 1 and not before:  # an addition has no earlier wording to show alone: the first beat shows the heading only
        old = ""
    body = (_kick(f"Change {i + 1} of {len(rec['changes'])} · {c['side']}") + sec
            + f'<div style="flex:1;display:flex;flex-direction:column;justify-content:center">{old}{new}</div>'
            + f'<div style="font-size:26px;line-height:1.35;color:{GREY}">{_e(rec["company"])}, Item 1A Risk Factors. Verbatim clause of at most {MAX_EXCERPT} words.</div>')
    return _frame(body, w, h, 84 if not short else 110)


def end_slide(rec, w=1080, h=1350, short=False):
    """The filing and its date. The link itself is on the page and in the caption: an image link cannot be followed."""
    body = (_kick("The filing")
            + f'<div style="flex:1;display:flex;flex-direction:column;justify-content:center">'
              f'<div style="font-size:84px;font-weight:800;line-height:1.04;letter-spacing:-0.02em">{_e(rec["company"])}<br>{_e(rec["form"])}<br>'
              f'filed {_e(day_text(rec["filed"]))}</div>'
              f'<div style="margin-top:44px;font-size:36px;line-height:1.35;color:{DIM}">Period ended {_e(day_text(rec["period"]))}. Compared with the '
              f'{_e(rec["prior"]["form"])} filed {_e(day_text(rec["prior"]["filed"]))}.</div>'
              f'<div style="margin-top:36px;font-size:34px;line-height:1.3;font-weight:700">sec.gov EDGAR, accession {_e(rec["accn"])}</div></div>'
            + f'<div style="font-size:28px;line-height:1.4;color:{GREY};border-top:3px solid {PAPER};padding-top:24px">{_e(CAPTION_TAIL)}<br>'
              f'Filing link and full redline: {_e(SITE.replace("https://", ""))}/redline/{_e(rec["slug"])}/</div>')
    return _frame(body, w, h, 84 if not short else 110)


def carousel_pages(rec):
    return [cover_slide(rec)] + [change_slide(rec, i) for i in range(len(rec["changes"]))] + [end_slide(rec)]


def short_beats(rec):
    """[(html, seconds)]: the claim on frame 0, then each change (the earlier wording, then struck through with the later one
    under it), then the filing. No voice."""
    W, H = 1080, 1920
    beats = [(cover_slide(rec, W, H, short=True), 3.4)]
    for i, c in enumerate(rec["changes"]):
        before, after, *_ = change_sides(rec, c)
        if before:
            beats.append((change_slide(rec, i, W, H, stage=1, short=True), 2.4))
        beats.append((change_slide(rec, i, W, H, stage=2, short=True), 3.6))
    beats.append((end_slide(rec, W, H, short=True), 3.2))
    return beats


def _shoot(page, png, w, h):
    """render.shoot(), tolerating headless Chrome's exit status 2 when its crash reporter cannot take a lock (another Chrome is
    running): the screenshot is written all the same, so a non-empty file is the result."""
    import subprocess
    from . import render as RD
    png = Path(png)
    png.unlink(missing_ok=True)
    try:
        RD.shoot(page, png, w, h)
    except subprocess.CalledProcessError:
        if not (png.exists() and png.stat().st_size > 1000):
            raise


def render(rec, out_dir):
    """Write the carousel slides (PNG), the Short (MP4) and the caption of one record under out_dir; returns the paths."""
    import shutil
    import subprocess
    import tempfile
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    paths = []
    for n, page in enumerate(carousel_pages(rec), 1):
        png = out / f"{rec['slug']}-slide{n}.png"
        _shoot(page, png, 1080, 1350)
        paths.append(png)
    mp4 = out / f"{rec['slug']}-short.mp4"
    with tempfile.TemporaryDirectory() as tmp:
        cmd = ["ffmpeg", "-y", "-loglevel", "error"]
        listing = []
        for k, (page, secs) in enumerate(short_beats(rec)):
            png = Path(tmp) / f"b{k}.png"
            _shoot(page, png, 1080, 1920)
            listing += [f"file '{png}'", f"duration {secs}"]
        listing.append(f"file '{png}'")  # the concat demuxer ignores the last duration without a final repeat
        (Path(tmp) / "list.txt").write_text("\n".join(listing))
        subprocess.run(cmd + ["-f", "concat", "-safe", "0", "-i", str(Path(tmp) / "list.txt"), "-f", "lavfi", "-i",
                              "anullsrc=r=48000:cl=stereo", "-shortest", "-r", "30", "-c:v", "libx264", "-preset", "slow", "-crf", "18",
                              "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "128k", "-movflags", "+faststart", str(mp4)],
                       check=True, capture_output=True, timeout=300)
    paths.append(mp4)
    cap = out / f"{rec['slug']}-caption.txt"
    cap.write_text(caption(rec))
    return paths + [cap]


def caption(rec):
    lines = [rec["claim"] + ".", "", f"{rec['company']}'s {rec['form']} filed {day_text(rec['filed'])}, Item 1A Risk Factors, compared with the "
             f"{rec['prior']['form']} filed {day_text(rec['prior']['filed'])}.", "", CAPTION_TAIL, f"Filing: {rec['url']}",
             f"Full redline: {SITE}/redline/{rec['slug']}/"]
    return "\n".join(lines) + "\n"


# ---- the site page

def page_body(rec):
    from . import site as S
    blocks = []
    for i, c in enumerate(rec["changes"]):
        before, after, nb, na = change_sides(rec, c)
        strike = f'<del class="rl-old">{_e(before)}</del>' if before else f'<p class="rl-none">{_e(nb)}</p>'
        now = f'<ins class="rl-new">{_e(after)}</ins>' if after else f'<p class="rl-none">{_e(na)}</p>'
        blocks.append(f'<section class="rl-change"><h2>Change {i + 1} · {_e(c["side"])}</h2>'
                      + (f'<p class="mt">Under the risk factor: {_e(c["heading"])}</p>' if c["heading"] else "")
                      + f'<p><b>Before</b> · {_e(rec["prior"]["form"])} filed {_e(day_text(rec["prior"]["filed"]))}</p><p>{strike}</p>'
                        f'<p><b>Now</b> · {_e(rec["form"])} filed {_e(day_text(rec["filed"]))}</p><p>{now}</p></section>')
    style = ("<style>.rl-old{color:#6b7078;text-decoration:line-through}.rl-new{font-weight:700;text-decoration:none}"
             ".rl-change{margin:2em 0;padding-top:1em;border-top:2px solid currentColor}.rl-none{font-style:italic;color:#6b7078}</style>")
    meta = (f'<p>{_e(rec["company"])}, form {_e(rec["form"])}, filed {_e(day_text(rec["filed"]))} for the period ended {_e(day_text(rec["period"]))}. '
            f'Item 1A, Risk Factors, compared with the {_e(rec["prior"]["form"])} filed {_e(day_text(rec["prior"]["filed"]))}.</p>')
    links = (f'<p>Filings on EDGAR: <a href="{_e(rec["url"])}" rel="noopener">{_e(rec["form"])} of {_e(day_text(rec["filed"]))}</a> and '
             f'<a href="{_e(rec["prior"]["url"])}" rel="noopener">{_e(rec["prior"]["form"])} of {_e(day_text(rec["prior"]["filed"]))}</a>.</p>')
    how = (f'<p class="mt">How this was made: both Item 1A texts were split into sentences. A sentence counts as new or dropped when the other '
           f'filing has no near-match for it; reworded boilerplate and changed figures are ignored. The three most different are shown, as a verbatim '
           f'clause of at most {MAX_EXCERPT} words. {_e(LABEL)}</p>')
    return style + S.pagehead(rec["claim"], f"{rec['company']} {rec['form']}, filed {day_text(rec['filed'])}") + f'<div class="prose">{meta}{"".join(blocks)}{links}{how}</div>'


def build_site(out, sm, recs=None):
    """/redline/ and one page per filing, from the records in state/redline/. Called by sitepages.build when growth.redline is on."""
    from . import site as S
    recs = load_all() if recs is None else recs
    if not recs:
        return
    for rec in recs:
        path = f"/redline/{rec['slug']}/"
        S.put(out, path, S.page(f"{rec['claim']} · boardread.", page_body(rec),
                                f"{rec['company']}'s {rec['form']} of {day_text(rec['filed'])}: the clauses added to or dropped from its risk factors, in the company's own words.",
                                path, active=""))
        sm.append((S.SITE + path, rec["filed"]))
    items = "".join(f'<li><a href="{S.BASE}/redline/{r["slug"]}/">{_e(r["claim"])}</a> <span class="mt">{_e(r["form"])}, {_e(day_text(r["filed"]))}</span></li>'
                    for r in recs)
    S.put(out, "/redline/", S.page("Filing Redline · boardread.", S.pagehead("Filing Redline", "What companies added to or dropped from the risk factors of their latest filing.")
                                   + f'<div class="prose"><ul>{items}</ul><p class="mt">{_e(LABEL)}</p></div>',
                                   "What companies added to or dropped from the risk factors of their latest 10-K or 10-Q.", "/redline/"))
    sm.append((S.SITE + "/redline/", recs[0]["filed"]))


if __name__ == "__main__":
    import argparse
    import subprocess
    ap = argparse.ArgumentParser(description="Filing Redline: scan EDGAR for new 10-K and 10-Q filings and write the records")
    ap.add_argument("tickers", nargs="*", help="default: the S&P 100 base set")
    ap.add_argument("--since", default=(date.today() - timedelta(days=7)).isoformat())
    ap.add_argument("--model", action="store_true", help="name the cover topic with the model (copy.ask_text)")
    ap.add_argument("--render", metavar="DIR", help="also render the carousel, the Short and the caption of each new record")
    a = ap.parse_args()
    from . import copy
    if not copy.switch("redline"):
        raise SystemExit("growth.redline is off in desk.json")
    recs = scan(Edgar(), a.tickers or SP100, a.since, ask=copy.ask_text if a.model else None)
    for rec in recs:
        if a.render and rec["status"] == "ok":
            render(rec, a.render)
