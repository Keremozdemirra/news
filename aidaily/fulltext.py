"""The text of an article's own public page, read for facts the writer may use (WP14, 2026-12-02).

Why: the writer saw only each feed's title and one summary line (about 40 words). On 2 Dec 2026 (08:55 UTC run) 1 of 15
stories came out written ("Dek and report are empty", "report too thin", "no dek"), and 10 of 301 articles had the 60 own
words an indexable page needs. The owner granted LIMITED permission on 2 Dec 2026, a legal decision he took knowingly:
the desk may read the publicly readable page of an article, and only under these conditions, each enforced below:

  1. Eligible() only when the publisher's TDM status is on record as READ and NOT reserved (state/tdm.json, tdm.py). A domain
     with no record, or one whose reservation could not be read, counts as reserved here, whatever tdm.reserved_domains()
     says. A public-sector source (tdm.is_official, when tdm.py has it) may be read when its status was unreadable.
  2. robots.txt of the host must allow the desk's user agent for the path; a robots.txt that cannot be read (401, 403, 5xx,
     no answer) forbids. It is read by Robots below, not by urllib.robotparser (which, before Python 3.14, ignores * and $
     in paths and which the CI runner's 3.12 would use). A group that disallows the path to an AI crawler (AI_AGENTS, which
     include Anthropic's, since the text goes to Claude) or a Content-Signal of ai-input=no is a reservation: the page is not read. X-Robots-Tag and meta robots values noai, noimageai and tdm-reservation, and the tdm-reservation
     header and meta tag (tdm.from_page), reserve the page: its text is dropped.
  3. One plain GET with the honest feed User-Agent: no cookies, no JavaScript, no login, no spoofed headers. Redirects are
     followed by hand and every hop must itself pass 1 and 2. A timeout, a byte cap, text/html only. A page that shows a
     paywall, or yields fewer than MIN_WORDS words of article, is unreadable: no archive, AMP or cache is ever tried.
  4. The article's own paragraphs only (html.parser), at most MAX_WORDS_SOURCE words per page and MAX_WORDS_STORY per story:
     the lead of a news story carries its facts (inverted pyramid) and a writer prompt of 15 stories stays near 20k tokens.
  5. The text is input for facts. copy.py keeps it inside source_text(), so every copy gate that stops the writer repeating
     a source (copied_run, strip_copied, headline_copied) judges it too.
  6. The text is never committed, published or logged. It lives in memory and in out/fulltext/ (git-ignored; tested);
     state/fulltext.json holds a hash of the URL, the host, the outcome, a word count and a hash of the text.
  7. Politeness: one fetch per URL per run, HOST_DELAY seconds between fetches to a host (more when robots.txt asks), at most
     MAX_FETCHES pages and DEADLINE seconds per run, and a host that answers 429 or 503 is left alone for the rest of the run.
  8. growth.fulltext in desk.json switches the whole thing; it ships off. Off or unreadable, the writer has the feed summary.
"""
import hashlib
import json
import re
import time
import urllib.error
import urllib.request
from datetime import timedelta
from html.parser import HTMLParser
from pathlib import Path
from statistics import median
from urllib.parse import unquote, urljoin, urlsplit

from . import desk, feeds, tdm

MIN_WORDS = 120          # fewer article words than this is a stub, a teaser or a paywall's first paragraph: unreadable
MAX_WORDS_SOURCE = 700   # facts sit in the first paragraphs; more only costs prompt tokens and widens what could be copied
MAX_WORDS_STORY = 1400   # lead plus other newsrooms' pages
MAX_URLS_PER_STORY = 3
MAX_FETCHES = 40         # pages per run, robots.txt not counted
MAX_BYTES = 1_500_000
TIMEOUT = 15
HOST_DELAY = 3.0
MAX_CRAWL_DELAY = 10.0
ROBOTS_GAP = 1.0
DEADLINE = 150.0         # seconds of fetching per run
READ_SECONDS = 30.0      # wall clock for one page: the socket timeout bounds one wait, not a server that drips bytes
STALE_DAYS = 21          # a tdm.json record older than this (three RECHECK_DAYS) no longer proves "not reserved"
RETRY_HOURS = 24         # a URL that failed is not asked again for this long, across runs and the half-hourly workflow
MAX_REDIRECTS = 3
CACHE_TTL_H = 48
KEEP_DAYS = 14
KEEP_ENTRIES = 2000

CACHE_DIR = desk.HERE / "out" / "fulltext"  # `out/` is in .gitignore; test_fulltext asserts it with git check-ignore


def path():
    return desk.STATE / "fulltext.json"


# ---------------------------------------------------------------- extraction

VOID = frozenset("area base br col embed hr img input link meta param source track wbr".split())
SKIP_TAGS = frozenset("script style noscript template svg iframe nav header footer aside form figure figcaption button select "
                      "dialog menu blockquote picture video audio object".split())
BOILER = re.compile(r"(?:^|[\s_-])(?:related|comments?|share|sharing|social|newsletter|promo|promoted|advert\w*|ads?|sidebar|"
                    r"breadcrumbs?|captions?|byline|tags|subscribe|signup|recommend\w*|trending|footer|cookie\w*|consent|"
                    r"read-?more|more-stories|most-popular|outbrain|taboola|toolbar)(?:$|[\s_-])", re.I)
BODY_HINT = re.compile(r"(?:article|story|post|entry)[-_ ]?(?:body|content|text)|articlebody", re.I)
LINE_JUNK = re.compile(r"all rights reserved|©|sign up for|subscribe to|read more:|click here|follow us on|advertisement|"
                       r"cookie|privacy policy|terms of (?:use|service)|newsletter", re.I)
PAYWALL_LD = re.compile(r"""["']isAccessibleForFree["']\s*:\s*(?:false|["']false["'])""", re.I)
PAYWALL_CLASS = re.compile(r"""class=["'][^"']*(?:paywall|subscriber-only|subscribers-only|premium-content|metered-content)""", re.I)
PAYWALL_TEXT = re.compile(r"subscribe to continue reading|subscribe to read|to continue reading,? (?:please )?(?:sign|log|subscribe)|"
                          r"(?:this|the rest of this) (?:article|story|content) is (?:only )?(?:available )?for (?:paid )?"
                          r"(?:subscribers|members)|(?:sign|log) in to continue reading|already a subscriber\?|"
                          r"unlock this (?:article|story)|become a (?:paid )?subscriber to (?:read|continue)", re.I)
AI_TOKENS = re.compile(r"(?<![a-z-])(?:noai|noimageai|tdm-reservation)(?![a-z-])", re.I)
ROBOTS_META = {"robots", "googlebot", "bingbot", "googlebot-news", "ccbot", "gptbot", "claudebot", "anthropic-ai", "*"}


class Page(HTMLParser):
    """Collects the page's paragraphs outside navigation, captions, related links and comment blocks, and its meta tags."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.stack = []        # [tag, skipped, container]
        self.skip = 0
        self.container = 0
        self.buf = None
        self.inside, self.outside = [], []
        self.metas = []        # (name, content)

    def handle_starttag(self, tag, attrs):
        a = {k: (v or "") for k, v in attrs}
        if tag == "meta":
            self.metas.append((a.get("name", "").lower(), a.get("content", "")))
            return
        if tag in VOID:
            return
        if tag == "p":
            self._close_p()
        label = f"{a.get('class', '')} {a.get('id', '')}"
        skipped = tag in SKIP_TAGS or bool(BOILER.search(label)) or a.get("aria-hidden") == "true" or "hidden" in a
        container = tag == "article" or tag == "main" or a.get("role") == "main" or a.get("itemprop") == "articleBody" \
            or bool(BODY_HINT.search(label))
        self.stack.append([tag, skipped, container])
        self.skip += skipped
        self.container += container
        if tag == "p" and not self.skip:
            self.buf = []

    def handle_endtag(self, tag):
        if tag in VOID:
            return
        for i in range(len(self.stack) - 1, -1, -1):
            if self.stack[i][0] == tag:
                for t, skipped, container in reversed(self.stack[i:]):
                    if t == "p":
                        self._close_p()
                    self.skip -= skipped
                    self.container -= container
                del self.stack[i:]
                return

    def handle_data(self, data):
        if self.buf is not None and not self.skip:
            self.buf.append(data)

    def _close_p(self):
        if self.buf is None:
            return
        text = re.sub(r"\s+", " ", "".join(self.buf)).strip()
        self.buf = None
        if PAYWALL_TEXT.search(text):  # seen before the junk filter, which would drop a "subscribe to ..." line unseen
            self.metas.append(("x-paywall-text", "1"))
        if len(text.split()) >= 6 and not LINE_JUNK.search(text):
            (self.inside if self.container else self.outside).append(text)


def extract(html_text):
    """(paragraphs, meta tags) of a page's own article text. The paragraphs inside an article container when they make up a
    readable article, else every paragraph outside the skipped blocks; repeated paragraphs once."""
    p = Page()
    try:
        p.feed(html_text or "")
        p.close()
    except Exception:  # noqa: BLE001  html.parser rarely raises; a page it cannot read is an unreadable page
        return [], p.metas
    p._close_p()
    pick = p.inside if sum(len(x.split()) for x in p.inside) >= MIN_WORDS else p.outside
    seen, out = set(), []
    for x in pick:
        if x not in seen:
            seen.add(x)
            out.append(x)
    return out, p.metas


def cap_words(paragraphs, limit=MAX_WORDS_SOURCE):
    """The paragraphs joined, cut to `limit` words."""
    out, n = [], 0
    for x in paragraphs:
        w = x.split()
        if n + len(w) > limit:
            out.append(" ".join(w[:limit - n]))
            break
        out.append(x)
        n += len(w)
    return "\n".join(out)


def paywalled(html_text, metas):
    """True when the page marks itself as not freely accessible (structured data, a paywall class) or says so in a paragraph."""
    head = html_text[:400_000]
    return bool(PAYWALL_LD.search(head) or PAYWALL_CLASS.search(head) or ("x-paywall-text", "1") in metas)


def ai_reserved(headers, metas):
    """How the page reserves AI or text-and-data-mining use ("x-robots-tag", "meta robots", "tdm"), or ""."""
    for k, v in (headers or {}).items():
        if k.lower() == "x-robots-tag" and AI_TOKENS.search(str(v)):
            return "x-robots-tag"
    for name, content in metas:
        if name in ROBOTS_META and AI_TOKENS.search(content):
            return "meta robots"
    return "tdm" if tdm.from_page("", headers) or any(n == "tdm-reservation" and c.strip() == "1" for n, c in metas) else ""


# ---------------------------------------------------------------- eligibility and robots.txt

def _record(d, state):
    parts = d.split(".")
    for i in range(len(parts) - 1):
        r = state.get(".".join(parts[i:]))
        if r is not None:
            return r
    return None


def eligibility(url, state=None, now=None):
    """("", ) when the publisher's page may be read, else the reason: "reserved", "unknown" (no record, not readable or a
    record too old to trust) or "scheme". A reservation never ages out; a "not reserved" finding does (STALE_DAYS)."""
    if urlsplit(url or "").scheme not in ("http", "https"):
        return "scheme"
    state = tdm.load() if state is None else state
    if tdm.is_reserved(url, tdm.reserved_domains(state)):
        return "reserved"
    d = tdm.domain(url)
    rec = _record(d, state)
    official = getattr(tdm, "is_official", lambda _d: False)(d)
    if rec is None:
        return "" if official else "unknown"
    if rec.get("reserved"):
        return "reserved"
    if official:
        return ""
    checked = desk._stamp(rec.get("checked", ""))
    if rec.get("readable") is True and checked and (now or desk.now()) - checked <= timedelta(days=STALE_DAYS):
        return ""
    return "unknown"


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):
        return None


def _headers(msg):
    """A header block as {name: value}. A repeated header keeps every value, joined by ", ": servers send one X-Robots-Tag
    per bot, and dict(msg.items()) kept only the last, so an earlier "noai" was lost (review, 2 Dec 2026)."""
    out = {}
    for k, v in (msg.items() if msg is not None else []):
        out[k] = f"{out[k]}, {v}" if k in out else v
    return out


def http_get(url, timeout=TIMEOUT, limit=MAX_BYTES, total=READ_SECONDS):
    """(status, headers, body bytes, content type) of one GET. No cookies (no processor), no redirects, nothing but the
    User-Agent and Accept headers. (0, {}, b"", "") when nothing answered or the body took longer than `total` seconds."""
    req = urllib.request.Request(url, headers={"User-Agent": feeds.UA, "Accept": "text/html,application/xhtml+xml;q=0.9"})
    opener = urllib.request.build_opener(NoRedirect, urllib.request.HTTPSHandler(context=feeds.CTX))
    end = time.monotonic() + total
    try:
        with opener.open(req, timeout=timeout) as r:
            body = bytearray()
            while len(body) < limit:
                chunk = r.read1(min(65536, limit - len(body)))
                if not chunk:
                    break
                body += chunk
                if time.monotonic() > end:
                    return 0, {}, b"", ""
            return r.status, _headers(r.headers), bytes(body), r.headers.get("Content-Type", "")
    except urllib.error.HTTPError as e:
        return e.code, _headers(e.headers), b"", ""
    except Exception:  # noqa: BLE001
        return 0, {}, b"", ""


# AI crawlers whose robots.txt group, when it disallows the path, reserves the page against AI use. Anthropic's come first:
# the text goes to Claude, so a publisher that told ClaudeBot or anthropic-ai to stay out has said no to this use (review
# 2 Dec 2026: bbc.co.uk, npr.org, techcrunch.com, theguardian.com and arstechnica.com all do, and were measured readable).
AI_AGENTS = ("anthropic-ai", "claudebot", "claude-web", "claude-user", "claude-searchbot", "gptbot", "chatgpt-user", "oai-searchbot",
             "ccbot", "google-extended", "perplexitybot", "bytespider", "cohere-ai")


class Robots:
    """robots.txt as RFC 9309 reads it: the group for the product token (else *), the longest matching rule wins, Allow wins a
    tie, * and $ work in paths. Written here because urllib.robotparser does not do wildcards before Python 3.14."""

    def __init__(self, lines):
        self.groups = []   # {"agents": [lowercase tokens], "rules": [(allow, pattern)], "delay": float or None, "signals": {}}
        cur, open_group = None, False
        for raw in lines:
            line = raw.split("#", 1)[0].strip()
            if ":" not in line:
                continue
            field, value = (x.strip() for x in line.split(":", 1))
            field = field.lower()
            if field == "user-agent":
                if cur is None or not open_group:
                    cur = {"agents": [], "rules": [], "delay": None, "signals": {}}
                    self.groups.append(cur)
                cur["agents"].append(value.lower())
                open_group = True
                continue
            if cur is None:
                continue
            open_group = False
            if field in ("allow", "disallow"):
                if value:
                    cur["rules"].append((field == "allow", value))
            elif field == "crawl-delay":
                try:
                    cur["delay"] = float(value)
                except ValueError:
                    pass
            elif field == "content-signal":
                for part in value.split(","):
                    k, _, v = part.partition("=")
                    if v.strip():
                        cur["signals"][k.strip().lower()] = v.strip().lower()

    def _groups(self, agent, star=True):
        product = agent.split("/")[0].strip().lower()
        own = [g for g in self.groups if any(a and a != "*" and a in product for a in g["agents"])]
        return own or ([g for g in self.groups if "*" in g["agents"]] if star else [])

    @staticmethod
    def _match(pattern, target):
        end = pattern.endswith("$")
        rx = ".*".join(re.escape(x) for x in (pattern[:-1] if end else pattern).split("*"))
        return re.match(rx + (r"\Z" if end else ""), target) is not None

    def can_fetch(self, agent, url, star=True):
        sp = urlsplit(url)
        target = unquote((sp.path or "/") + (f"?{sp.query}" if sp.query else ""))
        best = None   # (length, allow)
        for g in self._groups(agent, star):
            for allow, pat in g["rules"]:
                if self._match(unquote(pat), target) and (best is None or (len(pat), allow) > best):
                    best = (len(pat), allow)
        return best is None or best[1]

    def ai_disallowed(self, url):
        """The AI crawler robots.txt shuts out of this path, or "". Only a group written for that crawler counts (the * group
        is the desk's own rule); a Content-Signal of ai-input=no in the desk's or the * group counts too."""
        for name in AI_AGENTS:
            if any(name in g["agents"] for g in self.groups) and not self.can_fetch(name, url, star=False):
                return name
        for g in self._groups(feeds.UA):
            if g["signals"].get("ai-input") == "no":
                return "content-signal"
        return ""

    def crawl_delay(self, agent):
        for g in self._groups(agent):
            if g["delay"] is not None:
                return g["delay"]
        return None


class Session:
    """One run's politeness state: robots.txt per host, the last fetch per host, hosts to leave alone, results per URL."""

    def __init__(self, get=http_get, sleep=time.sleep, clock=time.monotonic, state=None):
        self.get, self.sleep, self.clock = get, sleep, clock
        self.state = state
        self.robots, self.last, self.blocked, self.results = {}, {}, set(), {}
        self.fetches = 0
        self.started = clock()

    def wait(self, host, delay=HOST_DELAY):
        gap = self.last.get(host)
        if gap is not None:
            left = delay - (self.clock() - gap)
            if left > 0:
                self.sleep(left)
        self.last[host] = self.clock()

    def rules(self, url):
        """The host's robots.txt as a parser, or None when it cannot be read (which forbids)."""
        s = urlsplit(url)
        key = f"{s.scheme}://{s.netloc}"
        if key not in self.robots:
            self.wait(s.netloc)
            status, _h, body, _c = self.get(f"{key}/robots.txt", TIMEOUT, 500_000)
            self.last[s.netloc] = self.clock() - (HOST_DELAY - ROBOTS_GAP)  # the page follows robots.txt after ROBOTS_GAP seconds
            if status == 200:
                self.robots[key] = Robots(body.decode("utf-8", "replace").splitlines())
            elif status in (404, 410):
                self.robots[key] = Robots([])
            else:
                self.robots[key] = None
        return self.robots[key]

    def verdict(self, url):
        """"" when robots.txt lets the desk read the path, "robots" when it does not (or cannot be read), "reserved-robots-ai"
        when it shuts an AI crawler out of the path or signals ai-input=no."""
        rp = self.rules(url)
        if rp is None or not rp.can_fetch(feeds.UA, url):
            return "robots"
        return "reserved-robots-ai" if rp.ai_disallowed(url) else ""

    def allowed(self, url):
        return self.verdict(url) == ""

    def delay(self, url):
        rp = self.robots.get(f"{urlsplit(url).scheme}://{urlsplit(url).netloc}")
        got = rp.crawl_delay(feeds.UA) if rp else None
        return min(max(float(got), HOST_DELAY), MAX_CRAWL_DELAY) if got else HOST_DELAY


def decode(body, ctype):
    """The page as text in the charset it declares (header, then a meta tag in the first 2 kB), utf-8 when none or unknown."""
    m = re.search(r"charset=([\w.:-]+)", ctype or "", re.I) or re.search(rb"<meta[^>]+charset=[\"']?([\w.:-]+)", body[:2048], re.I)
    name = m.group(1) if m and isinstance(m.group(1), str) else (m.group(1).decode("ascii", "ignore") if m else "utf-8")
    try:
        return body.decode(name, "replace")
    except LookupError:
        return body.decode("utf-8", "replace")


def read(url, s):
    """(outcome, text) for one URL. outcome is "ok" or why not; text is "" unless "ok". Never raises, never logs text."""
    if url in s.results:
        return s.results[url]
    res = s.results[url] = _read(url, s)
    return res


def _read(url, s):
    if s.fetches >= MAX_FETCHES or s.clock() - s.started > DEADLINE:
        return "cap", ""
    hop = url
    for _ in range(MAX_REDIRECTS + 1):
        host = urlsplit(hop).netloc
        why = eligibility(hop, s.state)
        if why:
            return ("not-eligible-" + why) if hop == url else "redirect-away", ""
        if host in s.blocked:
            return "backoff", ""
        why = s.verdict(hop)
        if why:
            return why, ""
        s.wait(host, s.delay(hop))
        s.fetches += 1
        status, headers, body, ctype = s.get(hop, TIMEOUT, MAX_BYTES)
        if status in (429, 503):
            s.blocked.add(host)
            return "backoff", ""
        if status in (301, 302, 303, 307, 308):
            loc = {k.lower(): v for k, v in headers.items()}.get("location", "")
            hop = urljoin(hop, loc) if loc else ""
            if not hop:
                return "http-redirect", ""
            continue
        if status != 200:
            return f"http-{status}", ""
        break
    else:
        return "redirect-limit", ""
    if "html" not in (ctype or "").lower():
        return "not-html", ""
    html_text = decode(body, ctype)
    paragraphs, metas = extract(html_text)
    how = ai_reserved(headers, metas)
    if how:
        return f"reserved-{how}", ""
    if paywalled(html_text, metas):
        return "paywall", ""
    if sum(len(x.split()) for x in paragraphs) < MIN_WORDS:
        return "thin", ""
    return "ok", cap_words(paragraphs)


# ---------------------------------------------------------------- the run: gather, cache, look up

SESSION = None
TEXT = {}   # url -> text, this process only


def _key(url):
    return hashlib.sha256(url.encode()).hexdigest()[:20]


def _store(url, text):
    TEXT[url] = text
    try:
        CACHE_DIR.mkdir(parents=True, exist_ok=True)
        (CACHE_DIR / f"{_key(url)}.txt").write_text(text, encoding="utf-8")
    except OSError:
        pass


def cached(url):
    """The text read for this URL earlier in the run, from memory or from out/fulltext/ (a later step is another process)."""
    if url in TEXT:
        return TEXT[url]
    f = CACHE_DIR / f"{_key(url)}.txt"
    try:
        if time.time() - f.stat().st_mtime < CACHE_TTL_H * 3600:
            TEXT[url] = f.read_text(encoding="utf-8")
            return TEXT[url]
    except OSError:
        pass
    return ""


def urls_of(story):
    out = []
    for u in [story.get("url", "")] + [r.get("url", "") for r in story.get("reports") or []]:
        if u and u not in out:
            out.append(u)
    return out[:MAX_URLS_PER_STORY]


def pages_for(story):
    """[(outlet, url, text)] read for this story, lead first, within MAX_WORDS_STORY words. Empty when the switch is off. A
    cached text is shown only while its publisher is still eligible: the files outlive the run that made them by CACHE_TTL_H."""
    from . import copy
    if not copy.switch("fulltext"):
        return []
    outlets = {story.get("url", ""): story.get("source", "")}
    outlets.update({r.get("url", ""): r.get("outlet", "") for r in story.get("reports") or []})
    out, left, state = [], MAX_WORDS_STORY, tdm.load()
    for u in urls_of(story):
        t = cached(u)
        if not t or left <= 0 or eligibility(u, state):
            continue
        t = cap_words(t.split("\n"), left)
        left -= len(t.split())
        out.append((outlets.get(u, ""), u, t))
    return out


def text_for(story):
    """All the article text read for a story, as one string ("" when none)."""
    return "\n".join(t for _o, _u, t in pages_for(story))


def gather(stories, session=None, t=None, log=print):
    """Reads the pages of the stories' lead and report URLs (copy.switch("fulltext") on). Never raises: a failure leaves the
    writer with the feed summaries. Returns {outcome: count}. State keeps hashes, hosts, outcomes and word counts only."""
    from . import copy
    if not copy.switch("fulltext") or not stories:
        return {}
    global SESSION
    try:
        # one Session per process: prepare, the sport lane and the business lane each call gather, and a Session per call
        # restarted the host delay, the robots cache, the page cap and the deadline (review, 2 Dec 2026)
        s = session or SESSION or Session(state=tdm.load())
        SESSION = s
        t = t or desk.now()
        rows, counts = [], {}
        prior = desk._load(path(), {"urls": {}}).get("urls") or {}
        for story in stories:
            for u in urls_of(story):
                if u in s.results:
                    continue
                if cached(u):
                    s.results[u] = ("cached", "")
                    counts["cached"] = counts.get("cached", 0) + 1
                    continue
                before = prior.get(_key(u)) or {}
                seen = desk._stamp(before.get("at", ""))
                if before.get("outcome") not in (None, "ok", "cap") and seen and t - seen < timedelta(hours=RETRY_HOURS):
                    s.results[u] = ("recent-" + before["outcome"], "")
                    counts["recent-failure"] = counts.get("recent-failure", 0) + 1
                    continue
                outcome, text = read(u, s)
                counts[outcome] = counts.get(outcome, 0) + 1
                if text:
                    _store(u, text)
                rows.append((u, outcome, text))
        _save(rows, counts, t)
        log("fulltext: " + ", ".join(f"{n} {k}" for k, n in sorted(counts.items(), key=lambda x: (-x[1], x[0]))) if counts
            else "fulltext: nothing to read")
        return counts
    except Exception as e:  # noqa: BLE001  an extra: the run goes on with the feed summaries
        log(f"fulltext: skipped: {type(e).__name__}")
        return {}


def _save(rows, counts, t):
    st = desk._load(path(), {"urls": {}, "runs": []})
    stamp = t.isoformat(timespec="seconds")
    for u, outcome, text in rows:
        st["urls"][_key(u)] = {"host": tdm.domain(u), "outcome": outcome, "words": len(text.split()),
                               "sha": hashlib.sha256(text.encode()).hexdigest()[:16] if text else "", "at": stamp}
    cut = (t - timedelta(days=KEEP_DAYS)).isoformat(timespec="seconds")
    urls = {k: v for k, v in st["urls"].items() if v.get("at", "") >= cut}
    st["urls"] = dict(sorted(urls.items(), key=lambda kv: kv[1]["at"])[-KEEP_ENTRIES:])
    st["runs"] = (st.get("runs") or [])[-99:] + [{"at": stamp, "outcomes": counts}]
    desk._save(path(), st)


def stats(results):
    """Median words and share readable from [(host, outcome, words)], per host and overall: the live measurement's summary."""
    per = {}
    for host, outcome, words in results:
        p = per.setdefault(host, {"tried": 0, "ok": 0, "words": []})
        p["tried"] += 1
        if outcome == "ok":
            p["ok"] += 1
            p["words"].append(words)
    return {h: {"tried": p["tried"], "ok": p["ok"], "median_words": int(median(p["words"])) if p["words"] else 0}
            for h, p in sorted(per.items())}


def reset():
    """For tests: forget this process's session and texts."""
    global SESSION
    SESSION = None
    TEXT.clear()
