"""Nightly watch on the pages our articles were written from: did a source change after we published?

For each article from the last 72 hours, every newsroom page it cites is fetched once and reduced to a fingerprint.
The fingerprint holds no third-party text, only hashes of number-bearing sentences with their numbers blanked ("skeletons")
and the numbers themselves. The next night's fetch is compared with it:

  number changed   a sentence kept its skeleton but its numbers moved, and the old number is one the article states
  correction note  the page gained "correction", "editor's note" or "updated to" wording it did not have before

Only those two flag an article: a number our text repeats, or the publisher saying it corrected itself. A page that cannot
be fetched (paywall, 403, robots.txt) is recorded as unreachable and never flagged. A page on a domain that reserves text
and data mining (tdm.py) is not fetched at all, and one whose own markup declares the reservation is dropped unread. The first night after publication
sets the baseline, so a change in the first hours goes unseen; this is a nightly net, not a live monitor.

Flags go to state/sourcewatch.json and surface through status.problems() as one `source-changed` finding, which the health
issue carries (opened, updated, closed by status.health). A flag is cleared when corrections.json gains an entry for the
article after the flag, or by `python3 -m aidaily sourcewatch --ack POST_ID` when the change was harmless.
"""
import hashlib
import html
import re
import time
import urllib.robotparser
from datetime import timedelta
from urllib.parse import urlsplit

from . import desk, feeds, tdm

HOURS = 72
MAX_URLS = 150
PAUSE = 1.0
KEEP_FLAG_DAYS = 7
SKIP_HOSTS = re.compile(r"news\.google\.|news\.ycombinator\.|producthunt\.|techmeme\.|(?://|\.)(twitter|x)\.com/|reddit\.com")
DROP = re.compile(r"<(script|style|nav|header|footer|form|svg|aside)\b.*?</\1>", re.S | re.I)
PARA = re.compile(r"<p\b[^>]*>(.*?)</p>", re.S | re.I)
TITLE = re.compile(r"""<meta[^>]+property=["']og:title["'][^>]+content=["']([^"']+)|<title[^>]*>(.*?)</title>""", re.S | re.I)
TAG = re.compile(r"<[^>]+>")
NUM = re.compile(r"(?<![\w.])\d[\d,]*(?:\.\d+)?%?")
MARK = re.compile(r"\b(?:corrections?|corrected|editor['’]s note|retract(?:ed|ion)|clarification|updated to (?:say|reflect|correct))\b", re.I)
SENT = re.compile(r"(?<=[.!?])\s+")


def numbers(text):
    """The figures in a text, commas out, years out (a year in a sentence is not a claim that moves)."""
    out = []
    for n in NUM.findall(text):
        n = n.replace(",", "")
        if re.fullmatch(r"(19|20)\d\d", n):
            continue
        out.append(n)
    return out


def skeleton(sentence):
    blank = re.sub(r"\s+", " ", NUM.sub("#", sentence.lower())).strip()
    return hashlib.sha1(blank[:240].encode()).hexdigest()[:8]


def fingerprint(page):
    """What is kept of a page: title skeleton and figures, up to 80 number-bearing sentences as {skeleton: [figures]},
    and how many correction-style phrases it carries. No sentence text."""
    page = DROP.sub(" ", page)
    m = TITLE.search(page)
    title = html.unescape(TAG.sub(" ", (m.group(1) or m.group(2) or "") if m else "")).strip()
    paras = [re.sub(r"\s+", " ", html.unescape(TAG.sub(" ", p))).strip() for p in PARA.findall(page)]
    text = " ".join(paras)
    sents = {}
    for s in (x for x in SENT.split(text) if len(x.split()) >= 6):
        nums = numbers(s)
        if nums and len(sents) < 80:
            sents.setdefault(skeleton(s), nums)
    return {"title": skeleton(title) if title else "", "title_nums": numbers(title), "sents": sents,
            "marks": len(MARK.findall(text)) + len(MARK.findall(title)), "chars": len(text)}


def article_text(post):
    """Everything the article says that a figure could be in, lowercased and comma-free."""
    parts = [post.get("headlines"), post.get("dek"), post.get("body"), post.get("caption"), post.get("context")]
    return re.sub(r"(?<=\d),(?=\d)", "", " ".join(str(p) for p in parts if p))


def compare(old, new, text):
    """[(kind, detail)] for a page whose fingerprint moved in a way that matters to an article carrying `text`."""
    out = []
    stated = lambda n: re.search(rf"(?<![\w.]){re.escape(n.rstrip('%'))}(?![\w.]|\d)", text)  # noqa: E731
    for key, was in old.get("sents", {}).items():
        now_ = new.get("sents", {}).get(key)
        if now_ is not None and now_ != was:
            gone = [n for n in was if n not in now_ and stated(n)]
            if gone:
                out.append(("number changed", f"{', '.join(gone[:3])} -> {', '.join(n for n in now_ if n not in was)[:40] or '?'}"))
    was_t, now_t = old.get("title_nums", []), new.get("title_nums", [])
    if was_t and now_t and was_t != now_t and old.get("title") == new.get("title") and any(stated(n) for n in was_t):
        out.append(("number changed", f"headline {', '.join(was_t)} -> {', '.join(now_t)}"))
    if new.get("marks", 0) > old.get("marks", 0):
        out.append(("correction note", "the page gained correction wording"))
    return out


class Fetcher:
    """Pages, politely: robots.txt first, one request each, a pause between requests."""

    def __init__(self, get=feeds.http_get, sleep=time.sleep):
        self.get, self.sleep, self.robots = get, sleep, {}

    def allowed(self, url):
        host = "{0.scheme}://{0.netloc}".format(urlsplit(url))
        if host not in self.robots:
            rp = urllib.robotparser.RobotFileParser()
            try:
                rp.parse(self.get(host + "/robots.txt", timeout=10).decode("utf-8", "replace").splitlines())
            except Exception:  # noqa: BLE001  no readable robots.txt: allowed, as the standard says
                rp.parse([])
            self.robots[host] = rp
        return self.robots[host].can_fetch(feeds.UA, url)

    def page(self, url):
        """The page's HTML, or None when robots.txt, a paywall or an error keeps it from us."""
        if not self.allowed(url):
            return None
        self.sleep(PAUSE)
        try:
            return self.get(url, timeout=20)[:2_000_000].decode("utf-8", "replace")
        except Exception:  # noqa: BLE001
            return None


def recent_articles(t):
    """{url: [post, ...]} for articles of the last HOURS hours: the newsroom pages each one cites."""
    cut = t - timedelta(hours=HOURS)
    out = {}
    for post, _ in desk.posts():
        made = desk._stamp(post.get("created", ""))
        if post.get("kind") == "story" or post.get("status") in ("deleted", None) or not made or made < cut:
            continue
        for u in post.get("source_urls") or []:
            if u.startswith("http") and not SKIP_HOSTS.search(u):
                out.setdefault(u, []).append(post)
    return out


def corrected_after(post_id, since):
    for c in desk._load(desk.HERE / "corrections.json", []):
        if c.get("id") == post_id and (desk._stamp(c.get("time", "")) or since) >= since:
            return True
    return False


def run(t=None, fetcher=None, path=None, articles=None):
    """One night's pass. Returns the flags added. Never raises on a bad page."""
    t = t or desk.now()
    path = path or desk.STATE / "sourcewatch.json"
    fetcher = fetcher or Fetcher()
    state = desk._load(path, {"urls": {}, "flags": [], "acked": []})
    articles = recent_articles(t) if articles is None else articles
    urls, added = state.get("urls", {}), []
    reservations = tdm.load()
    for url, posts in list(articles.items())[:MAX_URLS]:
        rec = urls.setdefault(url, {"posts": [], "first": t.isoformat(timespec="seconds")})
        rec["posts"] = sorted({p["id"] for p in posts} | set(rec["posts"]))
        rec["last"] = t.isoformat(timespec="seconds")
        if tdm.is_reserved(url, tdm.reserved_domains(reservations)):  # a TDM reservation: not fetched, not fingerprinted
            rec.pop("fp", None)
            rec["reserved"] = True
            continue
        page = fetcher.page(url)
        if page is not None and tdm.note_page(reservations, url, page, {}, t):
            desk._save(tdm.path(), reservations)
            rec.pop("fp", None)
            rec["reserved"] = True
            continue
        if page is None:
            rec["reachable"] = False
            continue
        rec["reachable"] = True
        fp = fingerprint(page)
        if rec.get("fp"):
            for p in posts:
                for kind, detail in compare(rec["fp"], fp, article_text(p)):
                    if not any(f["post"] == p["id"] and f["url"] == url and f["kind"] == kind and f["detail"] == detail
                               for f in state["flags"]):
                        flag = {"post": p["id"], "url": url, "kind": kind, "detail": detail, "at": t.isoformat(timespec="seconds")}
                        state["flags"].append(flag)
                        added.append(flag)
        rec["fp"] = fp
    keep = t - timedelta(hours=HOURS + 24)
    state["urls"] = {u: r for u, r in urls.items() if desk._stamp(r.get("last", "")) and desk._stamp(r["last"]) > keep}
    state["flags"] = [f for f in state["flags"] if t - desk._stamp(f["at"]) < timedelta(days=KEEP_FLAG_DAYS)]
    desk._save(path, state)
    return added


def open_flags(t=None, state=None):
    """Flags still to review: not acknowledged and not followed by a correction to the article."""
    t = t or desk.now()
    state = state if state is not None else desk._load(desk.STATE / "sourcewatch.json", {})
    out = []
    for f in state.get("flags", []):
        at = desk._stamp(f["at"])
        if f["post"] in state.get("acked", []) or t - at > timedelta(days=KEEP_FLAG_DAYS) or corrected_after(f["post"], at):
            continue
        out.append(f)
    return out


def problems(t=None):
    """[("source-changed", message)] for status.problems(): one line for all open flags."""
    try:
        flags = open_flags(t)
    except Exception as e:  # noqa: BLE001  a damaged state file is never a failed health check
        print(f"sourcewatch: {str(e)[:160]}")
        return []
    if not flags:
        return []
    base = desk.CONFIG["site_url"].rstrip("/")
    seen, parts = set(), []
    for f in flags:
        if f["post"] in seen:
            continue
        seen.add(f["post"])
        host = urlsplit(f["url"]).netloc.removeprefix("www.")
        parts.append(f"[{f['post']}]({base}/s/{f['post']}/) ({f['kind']} at {host}: {f['detail']})")
    return [("source-changed", f"A source changed after we published {len(seen)} article(s): " + "; ".join(parts[:5])
             + ". Check the source; if the article is now wrong add an entry to corrections.json, otherwise "
             "`python3 -m aidaily sourcewatch --ack POST_ID`.")]


def ack(post_id, path=None):
    path = path or desk.STATE / "sourcewatch.json"
    state = desk._load(path, {"urls": {}, "flags": [], "acked": []})
    if post_id not in state.setdefault("acked", []):
        state["acked"].append(post_id)
    desk._save(path, state)
