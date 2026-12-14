"""The weekly insights loop: pull per-post numbers from every connected platform, find what works, and feed it back
into ranking and timing within guard rails. Standard library only.

  pull      Instagram (reach, saves, shares, profile visits, follows), Threads (views, likes, replies, reposts,
            quotes, shares), Facebook (reactions, comments, shares, impressions where Meta still serves them),
            Bluesky (likes, reposts, quotes, replies; the public AppView, no login) and Telegram (views and
            subscribers read from the channel's own public page t.me/s/<channel>, no bot token). Each result lands in
            post.json under "metrics"/<platform>, with the time it was read. A platform without secrets is skipped.
  early     every publish run: each Instagram post at 24 h and 72 h (reach, follows, profile activity, Reels watch
            time) into state/insights/checkpoints.json, once the token holds the insights permission (checkpoints()).
  analyse   one number per post and platform (the platform's own engagement measure), divided by that platform's
            median over the window, so a Threads post and a Telegram post can be compared: 1.0 is a typical post.
            Grouped by topic, rank category, format, visual (photo or text card), tier and UTC hour.
  feed back state/weights.json (rank category weights read by desk.pick), state/learned.json (Telegram digest hour,
            quiet hours for web-tier social posts, a hold on the Instagram volume ramp), state/followers.json
            (shown on the site), state/insights/<ISO week>.json (everything above, before and after).

Guard rails, each a constant below: nothing changes below MIN_N posts in a group; every lift is shrunk towards 1
by n / (n + SHRINK); weights stay inside WEIGHT_RANGE and move at most WEIGHT_STEP a week; the digest hour stays in
DIGEST_WINDOW and moves one hour a week; quiet hours are capped at MAX_QUIET and never hold a breaking story; the
volume ramp can be held, never cut. A person reads the weekly file; nothing here posts or deletes.
"""
import json
import os
import re
import statistics
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from datetime import date, datetime, timedelta

from . import desk
from .feeds import CTX

WINDOW_DAYS = 30
MIN_N = 30           # posts a group needs before it may change anything (was 5: differences of one view steered the ranking)
SHRINK = 10          # lift is pulled toward 1 by n / (n + SHRINK)
WEIGHT_RANGE = (0.8, 1.25)
WEIGHT_STEP = 0.1    # most a weight moves in one week
SIGNAL = 0.15        # a shrunk lift this far from 1 is reported as a signal
DIGEST_WINDOW = (17, 21)
MAX_QUIET = 6
QUIET_BELOW = 0.7
HOLD_RATIO = 0.8     # last 7 days' Instagram send rate under 80% of the 8-30 day median holds the ramp
HOLD_MIN_N = 10
REREAD_DAYS = 7      # posts older than this keep the numbers already stored; only never-measured ones are read
COUNT_MIN_HOURS = 48  # count-based numbers (no audience size) are compared only once a post has had two days
LEARNED_DAYS = 14    # learned values older than this are ignored and the shipped defaults apply
QUIET_KEEP_DAYS = 14  # a quiet hour stays at least this long, so the schedule does not flip week to week
COUNT_BASED = ("bluesky", "telegram")
UA = "boardread-desk/1.0 (+https://boardread.news/about/)"


class Source:
    """One platform's reader. fetch(post) -> dict of raw numbers or None; followers() -> int or None."""
    name = ""

    def __init__(self, opener=urllib.request.urlopen):
        self.opener = opener

    def get(self, url, params=None, label=""):
        full = url + ("?" + urllib.parse.urlencode(params, doseq=True) if params else "")
        req = urllib.request.Request(full, headers={"User-Agent": UA})
        from . import metaguard
        try:
            metaguard.guard(full)  # a read of Meta's numbers is as blocked as a post while the app is
        except metaguard.MetaBlocked as e:
            raise RuntimeError(f"{label or self.name}: {e}") from None
        try:
            with self.opener(req, timeout=30, context=CTX) as r:
                data = r.read()
                metaguard.record_usage(full, getattr(r, "headers", None))
                return data
        except urllib.error.HTTPError as e:
            detail = _meta_error(e)
            if metaguard.is_meta(full):
                metaguard.note(detail)
            raise RuntimeError(f"{label or self.name}: HTTP {e.code}{detail}") from None
        except urllib.error.URLError as e:
            raise RuntimeError(f"{label or self.name}: {e.reason}") from None

    def get_json(self, url, params=None, label=""):
        return json.loads(self.get(url, params, label))


def _meta_error(e):
    """" · code 100 · <Meta's message>" from a Graph error body, so a 400 says which field or permission it was;
    scrubbed of secrets like every printed line. Empty when the body is not Meta's error shape."""
    try:
        err = json.loads(e.read() or b"{}").get("error") or {}
    except (ValueError, OSError, AttributeError):
        return ""
    if not isinstance(err, dict) or not err:
        return ""
    from . import redact
    code = f" · code {err.get('code')}" + (f"/{err['error_subcode']}" if err.get("error_subcode") else "")
    return redact.scrub(f"{code} · {str(err.get('message', ''))[:160]}")


def _metric_rows(rows):
    """Meta insights answer either values[0].value or total_value.value per metric."""
    out = {}
    for r in rows or []:
        if r.get("values"):
            out[r["name"]] = r["values"][0].get("value")
        elif "total_value" in r:
            out[r["name"]] = (r["total_value"] or {}).get("value")
    return out


# Metrics per media product type, from developers.facebook.com/docs/instagram-platform/reference/instagram-media/insights
# (page dated 2026-09-11, read 2026-12-01): follows and profile_visits exist for FEED and STORY only, not REELS;
# impressions is deprecated for media created after 2024-07-02 and plays/video_views are gone, so none of them is asked.
FEED_METRICS = ("reach", "saved", "shares", "likes", "comments", "views", "profile_visits", "follows")
REELS_METRICS = ("reach", "saved", "shares", "likes", "comments", "views")


def is_reel(post):
    return bool(post.get("video")) or post.get("kind") == "reel"


def metrics_for(post, wanted=None):
    """The metrics Meta offers for this post's media type, in the order of `wanted` when given."""
    allowed = REELS_METRICS if is_reel(post) else FEED_METRICS
    if wanted is None:
        return allowed
    return tuple(m for m in wanted if m in allowed or m not in FEED_METRICS)


class InsightsRefused(RuntimeError):
    """The token cannot read insights at all (Meta error #10 / #200 on every metric): a permission to grant, not a
    metric name to fix. Raised once, with what to grant, instead of one fallback call per metric per post."""


def refusal_hint(err):
    from .instagram import HOST
    scope = ("instagram_manage_insights (Instagram API with Unified/Facebook Login, graph.facebook.com)"
             if "graph.facebook.com" in HOST else
             "instagram_business_manage_insights (Instagram API with Instagram Login, graph.instagram.com)")
    return (f"instagram insights refused on {HOST}: the token needs {scope}, and the Instagram account must be a "
            f"professional account; a token made for the other host fails with a different code ({str(err)[:120]})")


class Instagram(Source):
    name = "instagram"
    METRICS = FEED_METRICS

    def __init__(self, client=None, opener=urllib.request.urlopen):
        super().__init__(opener)
        if client is None:
            if not desk.configured():
                raise LookupError("IG_TOKEN, IG_USER_ID")
            from .instagram import Client
            client = Client()
        self.client = client
        self.refused = None

    def fetch(self, post):
        """One call with every metric Meta offers for the media type, comma-joined; only when Instagram refuses that
        call for a reason other than permission (a metric renamed) does it fall back to one call per metric. A block
        answer is raised untouched, so pull() can hand it to desk.note_block and stop; a permission refusal is
        remembered, so the remaining posts of the run are not asked at all."""
        if not post.get("media_id"):
            return None
        if self.refused:
            raise self.refused
        from .instagram import IGError
        metrics = metrics_for(post)
        try:
            rows = self.client.call("GET", f"{post['media_id']}/insights", {"metric": ",".join(metrics)}).get("data", [])
            got = _metric_rows(rows)
        except IGError as e:
            if desk.BLOCKED.search(str(e)):
                raise
            if PERMISSION.search(str(e)):
                self.refused = InsightsRefused(refusal_hint(e))
                raise self.refused from None
            raw = self.client.media_insights(post["media_id"], metrics=metrics)
            got = {k: v for k, v in raw.items() if k != "_errors"}
            if not got and raw.get("_errors"):
                # every metric refused: say why, never an empty row that looks like zero
                raise RuntimeError(f"instagram insights refused: {raw['_errors'][0]}")
        return got or None

    def followers(self):
        return (self.client.followers() or {}).get("followers_count")


class Threads(Source):
    name = "threads"
    METRICS = "views,likes,replies,reposts,quotes,shares"

    def __init__(self, opener=urllib.request.urlopen):
        super().__init__(opener)
        self.token, self.user = os.environ.get("THREADS_TOKEN", ""), os.environ.get("THREADS_USER_ID", "")
        if not (self.token and self.user):
            raise LookupError("THREADS_TOKEN, THREADS_USER_ID")
        self.host = os.environ.get("THREADS_API_HOST", "https://graph.threads.com/v1.0")

    def fetch(self, post):
        slot = (post.get("platforms") or {}).get("threads") or {}
        if not slot.get("id"):
            return None
        got = self.get_json(f"{self.host}/{slot['id']}/insights", {"metric": self.METRICS, "access_token": self.token})
        rows = _metric_rows(got.get("data"))
        if rows and "replies" in rows:
            # Threads counts the desk's own source reply under the post as a reply: every post read 1 (2026-12-01), so
            # 34 "replies" on 33 posts were all ours. What is stored is the replies of other people.
            own = own_replies(post, "threads")
            rows["replies"] = max(0, (rows["replies"] or 0) - own)
            rows["own_replies"] = own
        return rows or None

    def followers(self):
        got = self.get_json(f"{self.host}/{self.user}/threads_insights", {"metric": "followers_count", "access_token": self.token})
        return _metric_rows(got.get("data")).get("followers_count")


# post_impressions_unique is gone ("must be a valid insights metric", v27.0, 2026-11-30); Meta's views metric took
# its place. Without read_insights on the token Meta answers it with an empty list, not an error.
REACH_METRICS = "post_total_media_view_unique"


class Facebook(Source):
    name = "facebook"

    def __init__(self, opener=urllib.request.urlopen):
        super().__init__(opener)
        self.token, self.page = os.environ.get("FB_PAGE_TOKEN", ""), os.environ.get("FB_PAGE_ID", "")
        if not (self.token and self.page):
            raise LookupError("FB_PAGE_TOKEN, FB_PAGE_ID")
        self.base = f"{os.environ.get('FB_API_HOST', 'https://graph.facebook.com')}/{os.environ.get('FB_API_VERSION', 'v27.0')}"
        self._resolved = False
        self.notes = []  # why a number is missing, once per kind: printed with the weekly table

    def _note(self, text):
        if text not in self.notes:
            self.notes.append(text)

    def _resolve(self):
        """The Page id and Page token as the publishing client reads them from the stored token: FB_PAGE_ID may be a
        placeholder, and every read with it failed (11 x HTTP 400 in the first daily table, 2026-11-27)."""
        if self._resolved:
            return
        from . import platforms as P
        c = P.Facebook(opener=self.opener)
        self.token, self.page = c.page_token(), c.page_id()
        self._resolved = True

    def fetch(self, post):
        self._resolve()
        slot = (post.get("platforms") or {}).get("facebook") or {}
        if not slot.get("id"):
            return None
        # each read alone: comment and reaction counts need pages_read_user_content, which the Page token does not
        # hold (HTTP 400, code 10, 2026-11-30), and that one refusal used to lose the shares and the reach with it.
        # Counts are read as node fields with summary(total_count) (developers.facebook.com/docs/graph-api/reference/
        # v27.0/object/reactions, read 2026-12-01); a photo or video node has no `shares` field, and Meta answers
        # "(#100) nonexisting field" for it: that is a node type without the number, not an error to report.
        out = {}
        for key, exprs in (("shares", ("shares",)),
                           ("comments", ("comments.summary(total_count).limit(0)",)),
                           ("reactions", ("reactions.summary(total_count).limit(0)", "likes.summary(total_count).limit(0)"))):
            for expr in exprs:
                try:
                    got = self.get_json(f"{self.base}/{slot['id']}", {"fields": expr, "access_token": self.token})
                except RuntimeError as e:
                    if "nonexisting field" in str(e):
                        continue  # try the next spelling; none of them left means this node does not offer it
                    self._note(f"{key}: " + ("needs pages_read_user_content on the token" if "code 10 " in str(e) else str(e)))
                    break
                field = expr.split(".")[0]
                node = got.get(field) or {}
                out[key] = node.get("count", 0) if field == "shares" else (node.get("summary") or {}).get("total_count", 0)
                break
        try:
            rows = self.get_json(f"{self.base}/{slot['id']}/insights", {"metric": REACH_METRICS, "access_token": self.token})
            reach = _metric_rows(rows.get("data")).get(REACH_METRICS)
            if reach is not None:
                out["reach"] = reach
            elif not rows.get("data"):
                self._note("reach: Meta returned no insights (the token needs read_insights)")
        except RuntimeError as e:
            if "nonexisting field (insights)" not in str(e):  # a video node has no insights edge
                self._note(f"reach: {e}")
        if not out:
            raise RuntimeError(self.notes[0] if self.notes else "facebook: nothing readable")
        return out

    def followers(self):
        """followers_count, falling back to fan_count (page likes). A Page that has posted for days and reads 0 on both
        is a failed read, not an audience of none: the daily table showed Facebook 0 on every day of 27 Nov - 1 Dec
        while the public page counted people talking about it, so 0 is raised as an error and stored as unknown."""
        self._resolve()
        got = self.get_json(f"{self.base}/{self.page}", {"fields": "followers_count,fan_count", "access_token": self.token})
        n = next((got[k] for k in ("followers_count", "fan_count") if isinstance(got.get(k), int) and got[k] > 0), None)
        if n is None:
            raise RuntimeError(f"facebook followers: Meta answered {json.dumps({k: got.get(k) for k in ('followers_count', 'fan_count')})}"
                               " for the Page, which cannot be right for a Page that posts; the Page token may lack pages_read_engagement")
        return n


class Bluesky(Source):
    """The public AppView answers post counts and profiles without a login (docs.bsky.app, app.bsky.feed.getPosts:
    up to 25 URIs a call)."""
    name = "bluesky"
    HOST = "https://public.api.bsky.app/xrpc"

    def __init__(self, opener=urllib.request.urlopen):
        super().__init__(opener)
        self.handle = os.environ.get("BSKY_HANDLE", "").strip().lstrip("@") or None
        self.cache = {}

    def prefetch(self, posts):
        uris = [((p.get("platforms") or {}).get("bluesky") or {}).get("id") for p in posts]
        uris = [u for u in uris if u and u.startswith("at://")]
        for i in range(0, len(uris), 25):
            got = self.get_json(f"{self.HOST}/app.bsky.feed.getPosts", {"uris": uris[i:i + 25]})
            for p in got.get("posts", []):
                self.cache[p["uri"]] = {"likes": p.get("likeCount", 0), "reposts": p.get("repostCount", 0),
                                        "quotes": p.get("quoteCount", 0), "replies": p.get("replyCount", 0)}

    def fetch(self, post):
        return self.cache.get(((post.get("platforms") or {}).get("bluesky") or {}).get("id"))

    def followers(self):
        if not self.handle:
            return None
        return self.get_json(f"{self.HOST}/app.bsky.actor.getProfile", {"actor": self.handle}).get("followersCount")


POST_ID = re.compile(r'^[^"/]+/(\d+)"')
VIEWS = re.compile(r'tgme_widget_message_views">([\d.,]+[KMk]?)<')


def page_views(html):
    """{message id: views} from one t.me/s page; each message block starts at its data-post attribute, so a block
    without a counter (a service message) never borrows the next block's number."""
    out = {}
    for block in html.split('data-post="')[1:]:
        mid, views = POST_ID.match(block), VIEWS.search(block)
        if mid and views:
            out[int(mid.group(1))] = _count(views.group(1))
    return out


def _count(text):
    text = text.replace(",", "")
    mult = {"K": 1_000, "k": 1_000, "M": 1_000_000}.get(text[-1:], 1)
    return int(float(text.rstrip("KMk")) * mult)


SUBSCRIBERS = re.compile(r'counter_value">([\d.,]+[KMk]?)</span>\s*<span class="counter_type">subscribers')


class Telegram(Source):
    """The Bot API does not return view counts of channel posts, so views and the subscriber count are read from the
    channel's own public web preview (https://t.me/s/<channel>), the same numbers anyone sees. No bot token is used.
    Pages go back until they reach the oldest Telegram post in the window, at most PAGES; if the cap stops them
    first, `short` says so and the report labels the shorter window."""
    name = "telegram"
    PAGES = 40

    def __init__(self, opener=urllib.request.urlopen):
        super().__init__(opener)
        self.chat = os.environ.get("TG_CHANNEL", "")
        # the public page needs the username: TG_CHANNEL when it is one, else the t.me link in desk.json accounts
        link = next((a["url"] for a in desk.CONFIG.get("accounts", []) if a["name"] == "Telegram" and a.get("url")), "")
        self.username = self.chat[1:] if self.chat.startswith("@") else link.rstrip("/").rsplit("/", 1)[-1]
        if not self.username:
            raise LookupError("a public channel username (TG_CHANNEL=@name or the Telegram url in desk.json)")
        self.views, self.subscribers, self.short = {}, None, False

    def prefetch(self, posts):
        ids = [int(s["id"]) for s in (((p.get("platforms") or {}).get("telegram") or {}) for p in posts) if str(s.get("id", "")).isdigit()]
        oldest = min(ids, default=None)
        before = ""
        for _ in range(self.PAGES):
            html = self.get(f"https://t.me/s/{self.username}", {"before": before} if before else None, "telegram page").decode("utf-8", "replace")
            if self.subscribers is None:
                m = SUBSCRIBERS.search(html)
                self.subscribers = _count(m.group(1)) if m else None
            found = page_views(html)
            if not found:
                return
            self.views.update(found)
            before = str(min(found))
            if min(found) <= 1 or oldest is None or min(found) <= oldest:
                return
        self.short = True

    def fetch(self, post):
        slot = (post.get("platforms") or {}).get("telegram") or {}
        mid = int(slot["id"]) if str(slot.get("id", "")).isdigit() else None
        return {"views": self.views[mid]} if mid in self.views else None

    def followers(self):
        if self.subscribers is None:
            html = self.get(f"https://t.me/s/{self.username}", None, "telegram page").decode("utf-8", "replace")
            m = SUBSCRIBERS.search(html)
            self.subscribers = _count(m.group(1)) if m else None
        return self.subscribers


class YouTubeStats(Source):
    """Public view, like and comment counts of the channel's Shorts, and the subscriber count, from the YouTube Data
    API with a plain API key (YT_API_KEY): videos.list and channels.list read public statistics and need no OAuth, so the
    upload-only token stays upload-only and nothing here can write to the channel. A key without quota or without the
    API enabled fails with HTTP 403, which the report shows. Not in SOURCES: it reads state/shorts.json, not post.json."""
    name = "youtube"
    HOST = "https://www.googleapis.com/youtube/v3"

    def __init__(self, opener=urllib.request.urlopen):
        super().__init__(opener)
        self.key = os.environ.get("YT_API_KEY", "")
        if not self.key:
            raise LookupError("YT_API_KEY")
        link = next((a["url"] for a in desk.CONFIG.get("accounts", []) if a["name"] == "YouTube" and a.get("url")), "")
        self.handle = link.rstrip("/").rsplit("/", 1)[-1].lstrip("@")

    def videos(self, ids):
        """{video id: {views, likes, comments}} for up to 50 ids a call."""
        out = {}
        ids = list(dict.fromkeys(i for i in ids if i))
        for i in range(0, len(ids), 50):
            got = self.get_json(f"{self.HOST}/videos", {"part": "statistics", "id": ",".join(ids[i:i + 50]), "key": self.key}, "youtube videos")
            for v in got.get("items", []):
                st = v.get("statistics") or {}
                out[v["id"]] = {k: int(st[src]) for k, src in (("views", "viewCount"), ("likes", "likeCount"), ("comments", "commentCount")) if src in st}
        return out

    def followers(self):
        """subscriberCount, or None when the channel hides it."""
        got = self.get_json(f"{self.HOST}/channels", {"part": "statistics", "forHandle": self.handle, "key": self.key}, "youtube channel")
        st = ((got.get("items") or [{}])[0]).get("statistics") or {}
        return None if st.get("hiddenSubscriberCount") or "subscriberCount" not in st else int(st["subscriberCount"])


FEED_NS = {"atom": "http://www.w3.org/2005/Atom", "yt": "http://www.youtube.com/xml/schemas/2015",
           "media": "http://search.yahoo.com/mrss/"}


def feed_views(xml):
    """{video id: {"views": n}} from a YouTube Atom feed. An entry without a readable count is left out, never 0."""
    out = {}
    for entry in ET.fromstring(xml).findall("atom:entry", FEED_NS):
        vid = entry.findtext("yt:videoId", "", FEED_NS)
        stats = entry.find("media:group/media:community/media:statistics", FEED_NS)
        views = stats.get("views", "") if stats is not None else ""
        if vid and views.isdigit():
            out[vid] = {"views": int(views)}
    return out


class YouTubeFeed(Source):
    """View counts of the channel's 15 newest Shorts from the public Atom feed of its Shorts playlist (UUSH plus the
    channel id after UC): no key, no Data API units, one GET. Read only when YT_API_KEY is missing or refused. On
    2026-12-11 the player data showed 0 for two Shorts while this feed showed 328 and 866, so the feed is the public
    count used. A Short that has left the 15 is absent from the result."""
    name = "youtube feed"
    URL = "https://www.youtube.com/feeds/videos.xml"

    def __init__(self, opener=urllib.request.urlopen):
        super().__init__(opener)
        cid = next((a.get("channel_id", "") for a in desk.CONFIG.get("accounts", []) if a["name"] == "YouTube"), "")
        if not cid.startswith("UC"):
            raise LookupError("the YouTube channel_id in desk.json accounts")
        self.playlist = "UUSH" + cid[2:]

    def videos(self):
        return feed_views(self.get(self.URL, {"playlist_id": self.playlist}, "youtube feed"))


SOURCES = {"instagram": Instagram, "threads": Threads, "facebook": Facebook, "bluesky": Bluesky, "telegram": Telegram}
LABELS = {"instagram": "Instagram", "threads": "Threads", "facebook": "Facebook", "bluesky": "Bluesky", "telegram": "Telegram"}


# ------------------------------------------------------------------ one number per post and platform

def value(platform, m):
    """The platform's own engagement measure, or None when the post is too small to say anything.
    Rates where the platform gives an audience size (sends and saves per reach on Instagram, the research's top
    signal), counts where it does not (Bluesky has no views; Telegram's views are the reach)."""
    if not m:
        return None
    g = lambda k: m.get(k) or 0  # noqa: E731
    if platform == "instagram":
        return (g("shares") + g("saved")) / g("reach") if g("reach") >= 50 else None
    if platform == "threads":
        return (g("replies") + g("reposts") + g("quotes") + g("shares")) / g("views") if g("views") >= 50 else None
    if platform == "facebook":
        act = g("shares") + g("comments") + g("reactions")
        return act / g("reach") if g("reach") >= 50 else float(act)  # a count: see counted()
    if platform == "bluesky":
        return g("likes") + 2 * (g("reposts") + g("quotes")) + g("replies")
    if platform == "telegram":
        return float(g("views")) if g("views") else None
    return None


def own_replies(post, name):
    """Replies under this post that the desk wrote itself: Threads gets a source reply under every post (platforms.py
    Threads.publish stores its id under platforms.threads.reply). No other platform gets one."""
    if name == "threads":
        return 1 if ((((post.get("platforms") or {}).get("threads") or {}).get("reply")) or {}).get("id") else 0
    return 0


def clean(post, name, m):
    """The platform numbers without the desk's own replies. Numbers read since 2 Dec 2026 are stored clean and say so
    ("own_replies" in them); older stored ones still hold our reply inside "replies" and are corrected here, once."""
    if not m or "own_replies" in m or "replies" not in m:
        return m
    n = own_replies(post, name)
    return {**m, "replies": max(0, (m.get("replies") or 0) - n)} if n else m


def visual(p):
    return "photo" if p.get("photo_file") else "text card"


def fmt(p):
    if p.get("kind"):
        return p["kind"]
    shape = (p.get("video") or {}).get("shape")
    if shape:  # the video card A/B: desk.json video.format alternates the two shapes until these rows decide
        return "video reel" if shape == "reel" else "video carousel"
    n = len(p.get("cards") or [])
    return "web only" if p.get("status") == "web" else ("carousel" if n > 1 else "single image")


def hour(p):
    return desk._stamp(p.get("published", "")).hour


DIMENSIONS = {
    "topic": lambda p: p.get("topic") or "unknown",
    "category": lambda p: (p.get("categories") or ["unknown"])[0],
    "format": fmt,
    "visual": visual,
    "series": lambda p: "europe" if p.get("region") == "europe" else "other",  # E098: the Europe lane against the rest
    "tier": lambda p: "instagram" if p.get("status") == "published" else "web",
    "hour_utc": lambda p: f"{hour(p) // 3 * 3:02d}-{hour(p) // 3 * 3 + 3:02d}",
}


def counted(name, m):
    """True when the platform's number is a running count with no audience size, which keeps growing for days."""
    return name in COUNT_BASED or (name == "facebook" and (m.get("reach") or 0) < 50)


def usable(p, name, m):
    """The post's value on a platform, or None. Counts are compared only once the post is COUNT_MIN_HOURS old,
    so a fresh post's half-grown count is never read as a weak one."""
    if not m:
        return None
    if counted(name, m):
        at = desk._stamp(p.get("published", ""))
        if not at or desk.now() - at < timedelta(hours=COUNT_MIN_HOURS):
            return None
    return value(name, clean(p, name, m))


def lifts(rows):
    """[(post, {platform: lift})]: each value over its platform's median in the window; posts with no usable value drop out."""
    per = {}
    for p in rows:
        for name, m in (p.get("metrics") or {}).items():
            v = usable(p, name, m)
            if v is not None:
                per.setdefault(name, []).append(v)
    med = {k: statistics.median(v) for k, v in per.items() if v and statistics.median(v) > 0}
    out = []
    for p in rows:
        got = {}
        for name, m in (p.get("metrics") or {}).items():
            v = usable(p, name, m)
            if v is not None and name in med:
                got[name] = v / med[name]
        if got:
            out.append((p, got))
    return out


def shrunk(mean, n):
    return 1 + (mean - 1) * n / (n + SHRINK)


def analyse(rows, only=None):
    """{dimension: {group: {"n", "lift"}}}; lift is the mean per-post lift (platforms averaged), shrunk toward 1."""
    out = {}
    for p, got in lifts(rows):
        sel = {k: v for k, v in got.items() if not only or k in only}
        if not sel:
            continue
        x = sum(sel.values()) / len(sel)
        for dim, key in DIMENSIONS.items():
            try:
                g = key(p)
            except (AttributeError, TypeError, ValueError):
                continue
            out.setdefault(dim, {}).setdefault(g, []).append(x)
    return {d: {g: {"n": len(v), "lift": round(shrunk(sum(v) / len(v), len(v)), 3)} for g, v in sorted(groups.items())}
            for d, groups in out.items()}


def signals(table):
    """Lines a person can read: groups with enough posts whose lift is clearly above or below a typical post."""
    lines = []
    for dim, groups in table.items():
        for g, s in groups.items():
            if s["n"] >= MIN_N and abs(s["lift"] - 1) >= SIGNAL:
                lines.append(f"{dim} {g}: {'+' if s['lift'] > 1 else ''}{round((s['lift'] - 1) * 100)}% vs a typical post (n={s['n']})")
    return sorted(lines)


# ------------------------------------------------------------------ feedback, guarded

def clamp(x, lo, hi):
    return max(lo, min(hi, x))


def next_weights(table, previous):
    """Rank category weights for desk.pick. A category under MIN_N has no weight: one set on thinner data (state/weights.json
    held statement 0.938 and news 0.967 from five and six posts, written 2026-11-30 under MIN_N=5) is dropped, not kept.
    The others follow the shrunk lift, inside WEIGHT_RANGE, at most WEIGHT_STEP from last week."""
    out = {}
    for cat, s in (table.get("category") or {}).items():
        if s["n"] < MIN_N:
            continue
        old = previous.get(cat, 1.0)
        out[cat] = round(clamp(clamp(s["lift"], *WEIGHT_RANGE), old - WEIGHT_STEP, old + WEIGHT_STEP), 3)
    return out


def trusted_weights(state=None):
    """state/weights.json as desk.pick may use it: only categories the newest weekly report counted MIN_N posts or more
    for, whatever threshold wrote the file. No report, or a report without the table: no weights. The file is rewritten
    by the next weekly run; until then a weight built on five posts must not steer the ranking."""
    state = state or desk.STATE
    reports = sorted((state / "insights").glob("*-W*.json"))
    table = ((desk._load(reports[-1], {}) if reports else {}).get("all") or {}).get("category") or {}
    return {c: w for c, w in desk._load(state / "weights.json", {}).items() if (table.get(c) or {}).get("n", 0) >= MIN_N}


def next_digest_hour(rows, current):
    """Telegram views by publishing hour inside DIGEST_WINDOW: move one hour toward the best hour when it beats the
    current one by SIGNAL with MIN_N posts on both sides. Else stay."""
    by = {}
    for p, got in lifts(rows):
        if "telegram" in got:
            by.setdefault(hour(p), []).append(got["telegram"])
    lo, hi = DIGEST_WINDOW
    cand = {h: shrunk(sum(v) / len(v), len(v)) for h, v in by.items() if lo <= h <= hi and len(v) >= MIN_N}
    if not cand or current not in cand:
        return current
    best = max(cand, key=cand.get)
    if best == current or cand[best] - cand[current] < SIGNAL:
        return current
    return current + (1 if best > current else -1)


def next_quiet_hours(rows, previous=None, today=None):
    """UTC hours where Threads and Bluesky posts do clearly worse (shrunk lift under QUIET_BELOW, MIN_N posts):
    web-tier posts wait for the next hour. Breaking posts are left out of the scoring, since they never wait.
    A quiet hour, once set, stays QUIET_KEEP_DAYS. At most MAX_QUIET hours, the worst first.
    previous: {hour (str): date set}. Returns the same shape."""
    today = today or desk.now().date()
    kept = {h: d for h, d in (previous or {}).items()
            if (today - date.fromisoformat(d[:10])).days < QUIET_KEEP_DAYS}
    by = {}
    for p, got in lifts(rows):
        if (p.get("score") or 0) >= desk.CONFIG["breaking_score"]:
            continue
        v = [got[k] for k in ("threads", "bluesky") if k in got]
        if v:
            by.setdefault(hour(p), []).append(sum(v) / len(v))
    bad = {h: shrunk(sum(v) / len(v), len(v)) for h, v in by.items() if len(v) >= MIN_N}
    bad = {h: x for h, x in bad.items() if x < QUIET_BELOW}
    out = dict(kept)
    for h in sorted(bad, key=bad.get):
        if len(out) >= MAX_QUIET:
            break
        out.setdefault(str(h), today.isoformat())
    return dict(sorted(out.items(), key=lambda kv: int(kv[0])))


def ramp_hold(rows, today):
    """True when the last seven days' median Instagram send rate fell under HOLD_RATIO of the 8-30 day median,
    with HOLD_MIN_N posts on each side: more posts are only added while per-post sends hold."""
    recent, before = [], []
    for p in rows:
        v = value("instagram", (p.get("metrics") or {}).get("instagram"))
        if v is None:
            continue
        (recent if today - desk._stamp(p["published"]) <= timedelta(days=7) else before).append(v)
    if len(recent) < HOLD_MIN_N or len(before) < HOLD_MIN_N or statistics.median(before) == 0:
        return False
    return statistics.median(recent) < HOLD_RATIO * statistics.median(before)


def learned():
    return desk._load(desk.STATE / "learned.json", {})


def learned_value(key, default):
    """A learned value, or the default when it is missing or the file is older than LEARNED_DAYS (a weekly run that
    stopped must not leave a stale schedule in force)."""
    got = learned()
    at = desk._stamp(got.get("updated") or "")
    if not at or desk.now() - at > timedelta(days=LEARNED_DAYS):
        return default
    v = got.get(key)
    if key == "quiet_hours" and isinstance(v, dict):
        v = [int(h) for h in v]
    return default if v is None else v


# ------------------------------------------------------------------ the weekly run

def window_posts(days=WINDOW_DAYS):
    cut = desk.now() - timedelta(days=days)
    out = []
    for p, path in desk.posts():
        if p.get("status") not in ("published", "web") or p.get("kind") == "story" or not p.get("published"):
            continue
        if desk._stamp(p["published"]) < cut:
            continue
        out.append((p, path))
    return out


def open_sources(factories=None):
    got, missing = {}, {}
    for name, cls in (factories or SOURCES).items():
        if name == "instagram" and desk.cooldown_until():
            missing[name] = f"cooldown until {desk.cooldown_until():%Y-%m-%d %H:%M} UTC"
            continue
        try:
            got[name] = cls()
        except LookupError as e:
            missing[name] = f"not connected ({e})"
    return got, missing


def due(p, name):
    """Read again: posts up to REREAD_DAYS old, and older ones never measured on this platform."""
    if not ((p.get("metrics") or {}).get(name)):
        return True
    at = desk._stamp(p.get("published", ""))
    return bool(at) and desk.now() - at <= timedelta(days=REREAD_DAYS)


def pull(rows, sources):
    """Read every due post on every source; errors are counted per source and never stop the others. Instagram is
    checked against the desk's cooldown before every call, and a block answer goes to desk.note_block and stops
    Instagram for this run, the same rule the publishing flow follows."""
    errors, refused = {}, set()
    for name, src in sources.items():
        todo = [(p, path) for p, path in rows if due(p, name)]
        try:
            if hasattr(src, "prefetch") and todo:
                src.prefetch([p for p, _ in todo])
        except Exception as e:  # noqa: BLE001
            errors.setdefault(name, []).append(str(e)[:200])
            continue
        for p, path in todo:
            if name == "instagram" and desk.cooldown_until():
                errors.setdefault(name, []).append("stopped: Instagram cooldown")
                break
            try:
                m = src.fetch(p)
            except Exception as e:  # noqa: BLE001
                errors.setdefault(name, []).append(str(e)[:200])
                if isinstance(e, InsightsRefused):
                    refused.add(name)  # one answer for every post: the permission is missing, so one line, not one per post
                    break
                if name == "instagram" and desk.note_block(e):
                    break
                continue
            if m:
                p.setdefault("metrics", {})[name] = {**m, "at": desk.now().isoformat(timespec="seconds")}
                if name == "instagram":
                    p["insights"] = {k: v for k, v in m.items()}  # the site's "most shared" reads this
                desk._save(path, p)
    return {k: {"count": len(v), "first": v[0], **({"refused": True} if k in refused else {})} for k, v in errors.items()}


def run(factories=None):
    rows = window_posts()
    sources, missing = open_sources(factories)
    errors = pull(rows, sources)
    posts_ = [p for p, _ in rows]

    followers = {}
    for name, src in sources.items():
        try:
            n = src.followers()
            if n is not None:
                followers[LABELS[name]] = n
        except Exception as e:  # noqa: BLE001
            errors.setdefault(name, {"count": 0, "first": str(e)[:200]})["count"] += 1

    table = analyse(posts_)
    per_platform = {name: analyse(posts_, only={name}) for name in SOURCES}
    old_weights = desk._load(desk.STATE / "weights.json", {})
    weights = next_weights(table, old_weights)
    old = learned()
    from .desk import DIGEST_HOUR
    new = {"digest_hour": next_digest_hour(posts_, old.get("digest_hour", DIGEST_HOUR)),
           "quiet_hours": next_quiet_hours(posts_, old.get("quiet_hours") if isinstance(old.get("quiet_hours"), dict) else {}),
           "ramp_hold": ramp_hold(posts_, desk.now()),
           "updated": desk.now().isoformat(timespec="seconds")}

    desk._save(desk.STATE / "weights.json", weights)
    desk._save(desk.STATE / "learned.json", new)
    if followers:
        desk._save(desk.STATE / "followers.json", {**desk._load(desk.STATE / "followers.json", {}), **followers})
    week = desk.now().strftime("%G-W%V")
    report = {"week": week, "window_days": WINDOW_DAYS, "posts": len(posts_), "measured": len(lifts(posts_)),
              "account": {"followers_count": followers.get("Instagram")} if followers.get("Instagram") else {},
              "followers": followers, "missing": missing, "errors": errors,
              "notes": (["telegram: views cover a shorter window than 30 days (page cap reached)"]
                        if getattr(sources.get("telegram"), "short", False) else [])
                       + [f"{name}: {n}" for name, src in sources.items() for n in getattr(src, "notes", [])],
              "signals": signals(table), "all": table, "by_platform": {k: v for k, v in per_platform.items() if v},
              "weights": {"before": old_weights, "after": weights},
              "learned": {"before": {k: old.get(k) for k in ("digest_hour", "quiet_hours", "ramp_hold")}, "after": new},
              "guard_rails": {"min_n": MIN_N, "shrink": SHRINK, "weight_range": WEIGHT_RANGE, "weight_step": WEIGHT_STEP,
                              "digest_window": DIGEST_WINDOW, "max_quiet": MAX_QUIET, "hold_ratio": HOLD_RATIO}}
    start = desk._load(desk.STATE / "pace.json", {}).get("pacing_start")
    if start:  # reach per post before and after the pacing change (2026-11-30), two weeks either side
        report["pace"] = {"start": start, "by_platform": pace_compare(posts_, start)}
    desk._save(desk.STATE / "insights" / f"{week}.json", report)
    print(f"insights {week}: {len(posts_)} posts, {report['measured']} measured on {', '.join(sources) or 'no platform'}")
    for line in report["signals"]:
        print("  " + line)
    for k, v in errors.items():
        print(f"  {k}: {v['count']} error(s), first: {v['first']}")
    for n in report["notes"]:
        print(f"  note: {n}")
    return report


# what each platform counts as reach on a post: Instagram's reach, Threads' views, Facebook's reach (impressions where
# Meta no longer serves reach), Telegram's views. Bluesky gives no reach: its likes, reposts, quotes and replies stand in.
REACH = {"instagram": ("reach",), "threads": ("views",), "facebook": ("reach", "impressions"), "telegram": ("views",)}


def reach_of(platform, m):
    if not m:
        return None
    if platform == "bluesky":
        n = sum(m.get(k) or 0 for k in ("likes", "reposts", "quotes", "replies"))
        return float(n)
    for k in REACH.get(platform, ()):
        if m.get(k):
            return float(m[k])
    return None


def pace_compare(posts_, start, days=14):
    """Median reach per post and platform over the `days` before the pacing change and the `days` from it, with the
    post counts: {platform: {"before": {"n", "median"}, "after": {...}}}. state/pace.json "pacing_start" is the day."""
    s = datetime.fromisoformat(start + "T00:00:00+00:00") if len(start) == 10 else datetime.fromisoformat(start)
    out = {}
    for name in ("instagram", "threads", "facebook", "telegram", "bluesky"):
        sides = {"before": [], "after": []}
        for p in posts_:
            when = desk._stamp(((p.get("platforms") or {}).get(name) or {}).get("at") or "") if name != "instagram" \
                else desk._stamp(p.get("published", ""))
            r = reach_of(name, (p.get("metrics") or {}).get(name))
            if not when or r is None:
                continue
            if s - timedelta(days=days) <= when < s:
                sides["before"].append(r)
            elif s <= when < s + timedelta(days=days):
                sides["after"].append(r)
        if sides["before"] or sides["after"]:
            out[name] = {k: {"n": len(v), "median": statistics.median(v) if v else None} for k, v in sides.items()}
    return out


def lift_text(s):
    """A group's lift for a table: the number once MIN_N posts stand behind it, else "insufficient data"."""
    return f"{s['lift']:.2f}" if s["n"] >= MIN_N else f"insufficient data (under {MIN_N} posts)"


def summary_md(report):
    """The weekly file as a short Markdown block, for the GitHub step summary."""
    lines = [f"### Insights {report['week']}", "",
             f"{report['posts']} posts in the last {report['window_days']} days, {report['measured']} with numbers.", ""]
    if report["followers"]:
        lines += ["| Platform | Followers |", "|---|---|"] + [f"| {k} | {v} |" for k, v in sorted(report["followers"].items())] + [""]
    ig = (report.get("errors") or {}).get("instagram") or {}
    if ig.get("refused"):
        lines += ["**Instagram: no data.** Insights are refused: IG_TOKEN needs instagram_manage_insights (graph.facebook.com) or "
                  "instagram_business_manage_insights (graph.instagram.com) on a professional account. No reach, saves or shares "
                  "exist for the main channel, so the tables below hold no Instagram numbers.", ""]
    lines += ["**Signals**", ""] + ([f"- {x}" for x in report["signals"]] or [f"- none yet (fewer than {MIN_N} posts per group)"]) + [""]
    groups = [(dim, g, s_) for dim, gs in sorted((report.get("all") or {}).items()) if dim != "hour_utc" for g, s_ in gs.items()]
    if groups:
        lines += ["**Groups**", "", "| Dimension | Group | Posts | Lift |", "|---|---|---|---|"]
        lines += [f"| {dim} | {g} | {s_['n']} | {lift_text(s_)} |" for dim, g, s_ in groups] + [""]
    w = report["weights"]
    changed = {k: (w["before"].get(k, 1.0), v) for k, v in w["after"].items() if w["before"].get(k, 1.0) != v}
    lines += ["**Weight changes**", ""] + ([f"- {k}: {a} -> {b}" for k, (a, b) in sorted(changed.items())] or ["- none"]) + [""]
    lines += [f"Learned: {json.dumps(report['learned']['after'])}"] + [f"Note: {n}" for n in report.get("notes", [])]
    if report.get("pace"):
        lines += ["", f"**Reach per post, two weeks before and after the pacing change of {report['pace']['start']}**", "",
                  "| Platform | Before (n, median) | After (n, median) |", "|---|---|---|"]
        for name, v in report["pace"]["by_platform"].items():
            cell = lambda x: (f"{x['n']}, insufficient data" if x["n"] < MIN_N else f"{x['n']}, {x['median']:.0f}") if x["median"] is not None else f"{x['n']}, -"  # noqa: E731
            lines.append(f"| {name}{' (engagement)' if name == 'bluesky' else ''} | {cell(v['before'])} | {cell(v['after'])} |")
    if report["missing"]:
        lines += ["", "Not connected: " + ", ".join(sorted(report["missing"]))]
    return "\n".join(lines) + "\n"



# the per-platform daily table (Kerem, 2026-11-27): one row per platform per day, from the read access we already have

VIEW_KEYS = ("views", "reach", "impressions", "post_impressions_unique")
LIKE_KEYS = ("likes", "like_count", "reactions")
COMMENT_KEYS = ("comments", "replies", "comments_count")
SHARE_KEYS = ("shares", "reposts", "quotes")


def _first(m, keys):
    return next((m[k] for k in keys if isinstance(m.get(k), (int, float))), None)


def day_table(rows, followers, day, shorts_state=None, youtube=None):
    """{platform: {posts, views, likes, comments, shares, followers}} for the posts published on `day` (UTC date)."""
    out = {}
    for name in SOURCES:
        sent, bare = [], 0
        for p in rows:
            if name == "instagram":
                ok = p.get("media_id") and (p.get("published") or "").startswith(day)
            else:
                slot = (p.get("platforms") or {}).get(name) or {}
                ok = slot.get("id") and not slot.get("removed") and (slot.get("at") or "").startswith(day)
            if ok:
                sent.append(clean(p, name, (p.get("metrics") or {}).get(name)) or {})
                # an image post whose card shows no photo: Instagram sends the card as it is; the text platforms send
                # it as text unless it was the day's exempt top story (desk.photo_less_text)
                if desk.card_photo_less(p) and (name == "instagram" or not desk.photo_less_text(p)):
                    bare += 1
        row = {"posts": len(sent), "followers": followers.get(name), "photo_less": bare,
               "photo_less_share": round(bare / len(sent), 2) if sent else None}
        for label, keys in (("views", VIEW_KEYS), ("likes", LIKE_KEYS), ("comments", COMMENT_KEYS), ("shares", SHARE_KEYS)):
            vals = [v for v in (_first(m, keys) for m in sent) if v is not None]
            row[label] = sum(vals) if vals else None
        out[name] = row
    st = shorts_state if shorts_state is not None else desk._load(desk.STATE / "shorts.json", {})
    made = [v for v in (st.get("attempted") or {}).values() if (v.get("at") or "").startswith(day) and v.get("video_id")]
    # the YouTube token is upload-only by design: no views or followers until a read scope is granted
    out["youtube"] = {"posts": len(made), "narrated": sum(1 for v in made if v.get("narrated")), "views": None,
                      "likes": None, "comments": None, "shares": None, "followers": followers.get("youtube")}
    stats = [youtube[v["video_id"]] for v in made if youtube and v["video_id"] in youtube]
    for label in ("views", "likes", "comments"):  # the day's Shorts as they stand now, not what they got that day
        vals = [s_[label] for s_ in stats if label in s_]
        out["youtube"][label] = sum(vals) if vals else None
    return out


PERMISSION = re.compile(r"\(#10\)|\(#200\)|does not have permission|permission", re.I)
INSIGHT_SCOPES = ("instagram_manage_insights", "instagram_business_manage_insights")


def scope_note(src):
    """Why Instagram insights are empty, in words Kerem can act on. The token reads its own scopes from debug_token;
    when that call fails too, the note still names the scope to add."""
    need = "the token needs the instagram_manage_insights permission (Business Suite system user: Generate token with it ticked)"
    try:
        scopes = src.client.token_scopes() if src is not None else None
    except Exception:  # noqa: BLE001
        scopes = None
    if scopes is None:
        return need
    if any(x in scopes for x in INSIGHT_SCOPES):
        return "the token carries an insights scope but Instagram still refuses: check the system user's access to the Instagram account"
    return f"{need}; scopes on the token now: {', '.join(sorted(scopes)) or 'none listed'}"


def youtube_stats(factories=None):
    """({video id: stats}, extra): the Shorts in state/shorts.json read through YouTubeStats. extra holds the subscriber
    count under "followers", the failure under "youtube" and where the views came from under "source" ("api" or "feed").
    Without YT_API_KEY, or when videos.list fails, views come from the public Shorts feed while growth.yt_feed_stats
    is on; the feed has no subscriber count. Each number carries "source"."""
    make = factories or {}
    try:
        src = make.get("youtube", YouTubeStats)()
    except LookupError:
        src = None
    if src is None and not desk.growth("yt_feed_stats"):
        return {}, {}
    ids = [v.get("video_id") for v in (desk._load(desk.STATE / "shorts.json", {}).get("attempted") or {}).values()]
    out, extra, failed = {}, {}, []
    # each read alone: a failing videos.list (quota, a deleted video) must not hide the subscriber count, nor the reverse
    if src is not None:
        try:
            out = {k: {**v, "source": "api"} for k, v in src.videos(ids).items()}
            extra["source"] = "api"
        except Exception as e:  # noqa: BLE001
            failed.append(str(e)[:200])
        try:
            extra["followers"] = src.followers()
        except Exception as e:  # noqa: BLE001
            failed.append(str(e)[:200])
    if "source" not in extra and desk.growth("yt_feed_stats"):
        # failed is not cleared: the refused key stays in the day's errors until someone replaces it
        try:
            got = make.get("youtube_feed", YouTubeFeed)().videos()
            out = {k: {**v, "source": "feed"} for k, v in got.items() if k in ids}
            extra["source"] = "feed"
        except Exception as e:  # noqa: BLE001
            failed.append(str(e)[:200])
    if failed:
        extra["youtube"] = {"count": len(failed), "first": failed[0]}
    return out, extra


def newsletter_subscribers():
    """({"subscribers": n, "pending": m}, error): the Buttondown list size, read when BUTTONDOWN_API_KEY is in this
    run's environment (the key sends email, so only the workflows that already hold it read the list; the daily table
    of the publish workflow records it once that workflow is given the key). ({}, "") without a key: not measured, not
    an error. The count is the one revenue-side number the desk has; nothing else on the site measures an audience."""
    key = os.environ.get("BUTTONDOWN_API_KEY", "").strip()
    if not key:
        return {}, ""
    from . import newsletter
    try:
        return newsletter.subscriber_counts(key), ""
    except Exception as e:  # noqa: BLE001
        return {}, str(e).replace(key, "<secret>")[:200]


def daily(factories=None, day=None):
    """Read today's posts on every connected platform and write the day's row to state/metrics.json (90 days kept).
    Site clicks are not counted: the site keeps no analytics by design (its privacy page). Returns the day's table."""
    day = day or f"{desk.now():%Y-%m-%d}"
    rows = window_posts(days=2)
    sources, missing = open_sources(factories)
    errors = pull(rows, sources)
    followers = {}
    for name, src in sources.items():
        try:
            followers[name] = src.followers()
        except Exception as e:  # noqa: BLE001
            errors.setdefault(name, {"count": 0, "first": str(e)[:200]})["count"] += 1
    youtube, yt_err = youtube_stats()
    if "youtube" in yt_err:
        errors["youtube"] = yt_err["youtube"]
    if yt_err.get("followers") is not None:  # a hidden count or a failed read stays unknown: no key, no zero
        followers["youtube"] = yt_err["followers"]
    table = day_table([p for p, _ in rows], followers, day, youtube=youtube)
    if yt_err.get("source"):
        table["youtube"]["source"] = yt_err["source"]
    notes = {}
    ig = errors.get("instagram") or {}
    if ig and (ig.get("refused") or PERMISSION.search(ig["first"])):
        notes["instagram"] = scope_note(sources.get("instagram"))
    subscribers, sub_err = newsletter_subscribers()
    path = desk.STATE / "metrics.json"
    data = desk._load(path, {"days": {}})
    data["days"][day] = {"at": desk.now().isoformat(timespec="seconds"), "platforms": table,
                         "photo_repeat_share": desk.photo_repeat_share(day),
                         **({"missing": missing} if missing else {}), **({"errors": errors} if errors else {}),
                         **({"notes": notes} if notes else {}), **({"newsletter": subscribers} if subscribers else {})}
    if sub_err:
        data["days"][day].setdefault("errors", {})["newsletter"] = {"count": 1, "first": sub_err}
    data["days"] = dict(sorted(data["days"].items())[-90:])
    data["shorts"] = shorts_views(data.get("shorts") or {}, youtube)
    desk._save(path, data)
    return table


SHORT_AGE_HOURS = 48  # Shorts are compared at the same age: their views 48 hours after upload
# (key, from hours, until hours). The row is read once a day (desk.METRICS_HOUR), so a checkpoint is the first read
# after its age and "read" keeps the real age. 24 h and 72 h stop 36 h after their age so that a first read of an old
# Short is not stored as its early count; 48 h and 7 d keep their first rule, under which state/metrics.json was written.
SHORT_CHECKPOINTS = (("views_24h", 24, 60), ("views_48h", SHORT_AGE_HOURS, None), ("views_72h", 72, 108),
                     ("views_7d", 7 * 24, None))


def shorts_views(log, youtube, st=None):
    """{video id: {at, views_24h, views_48h, views_72h, views_7d, read, per_day}}: each Short's views at those ages,
    with the daily cap it went out under, so the average per Short at 2 a day and at 4 a day can be compared (Kerem
    asked for 4 on 2026-11-30; the research said 1). read[key] is {hours, source}: the age at the read and "api" or
    "feed". Swipe-away needs the YouTube Analytics scope and is not read."""
    st = st if st is not None else desk._load(desk.STATE / "shorts.json", {})
    for v in (st.get("attempted") or {}).values():
        vid, at = v.get("video_id"), v.get("at", "")
        # a 0 is unread, not a count: player data held two Shorts at 0 while the feed showed 328 and 866 (2026-12-11)
        if not vid or not at or vid not in (youtube or {}) or not youtube[vid].get("views"):
            continue
        age = desk.now() - datetime.fromisoformat(at)
        row = log.setdefault(vid, {"at": at, "per_day": 4 if at >= "2026-11-30" else 2})
        # E131: the Short's own traits next to its views, so the teardown's rules can be re-tested on our data
        for k in ("structure", "lane", "recognised", "claim_words", "consequence", "hook_cover"):
            if k in v:
                row[k] = v[k]
        if v.get("title"):
            row["title_chars"] = len(v["title"])
        hours = age.total_seconds() / 3600
        for key, start, until in SHORT_CHECKPOINTS:
            if key not in row and hours >= start and (until is None or hours < until):
                row[key] = youtube[vid]["views"]
                row.setdefault("read", {})[key] = {"hours": int(hours), "source": youtube[vid].get("source", "api")}
        if not any(key in row for key, _, _ in SHORT_CHECKPOINTS):
            log.pop(vid)
    return log


def shorts_average(log):
    """{per_day: (count, average views at 48 h)}."""
    out = {}
    for r in log.values():
        if "views_48h" not in r:
            continue
        n, total = out.get(r["per_day"], (0, 0))
        out[r["per_day"]] = (n + 1, total + r["views_48h"])
    return {k: (n, round(t / n)) for k, (n, t) in out.items()}


# Each Instagram post read at 24 h and 72 h after publishing: the early numbers that say what a post did before the
# weekly read blends them. Needs the insights permission on IG_TOKEN; until Meta grants it every read is refused, so a
# refusal pauses the reads for REFUSED_PAUSE and they start by themselves once the permission is there.
CHECKPOINTS = (24, 72)
CHECKPOINT_WINDOW = 24     # hours after a checkpoint in which it may still be read (age is recorded with the numbers)
CHECKPOINT_METRICS = ("reach", "views", "saved", "shares", "likes", "comments", "total_interactions", "follows",
                      "profile_visits", "profile_activity")
REEL_METRICS = ("ig_reels_avg_watch_time", "ig_reels_video_view_total_time")
CHECKPOINT_READS = 3       # posts read per publish run: each costs one or two Graph calls from the shared budget
CHECKPOINT_KEEP_DAYS = 30
REFUSED_PAUSE = timedelta(hours=6)
PERMISSION = re.compile(r"\(#10\)|\"code\":\s*10\b|\(#200\)|permission", re.I)


def _checkpoint_file():
    return desk.STATE / "insights" / "checkpoints.json"


def checkpoints(client=None, limit=CHECKPOINT_READS):
    """Read the Instagram posts that crossed 24 h or 72 h and have no numbers for it yet; returns how many were read.
    Stored per post in state/insights/checkpoints.json: {"posts": {id: {"24h": {metrics, at, age_h}}}, "refused": ...}."""
    if os.environ.get("DESK_PUBLISH") != "1" or not desk.configured() or desk.cooldown_until():
        return 0  # the publish workflow only, like the daily counter
    state = desk._load(_checkpoint_file(), {"posts": {}})
    t = desk.now()
    refused = desk._stamp((state.get("refused") or {}).get("at", ""))
    if refused and t - refused < REFUSED_PAUSE:
        return 0
    todo = []
    for p, _ in desk.posts():
        at = desk._stamp(p.get("published", "")) if p.get("media_id") and p.get("status") == "published" else None
        if not at or p.get("kind") == "story":
            continue
        age = (t - at).total_seconds() / 3600
        have = state["posts"].get(p["id"], {})
        for h in CHECKPOINTS:
            if h <= age < h + CHECKPOINT_WINDOW and f"{h}h" not in have:
                todo.append((age - h, p, h, age))
    if not todo:
        return 0
    if client is None:
        from .instagram import Client
        client = Client()
    from .instagram import IGError
    read = 0
    for _, p, h, age in sorted(todo, key=lambda r: -r[0])[:limit]:  # the one closest to leaving its window first
        try:
            rows = client.call("GET", f"{p['media_id']}/insights", {"metric": ",".join(metrics_for(p, CHECKPOINT_METRICS))}).get("data", [])
            got = _metric_rows(rows)
        except IGError as e:
            if desk.note_block(e):
                break
            if PERMISSION.search(str(e)):
                state["refused"] = {"at": t.isoformat(timespec="seconds"), "why": str(e)[:200]}
                print(f"checkpoints: insights refused, next try after {REFUSED_PAUSE.total_seconds() / 3600:.0f}h ({str(e)[:120]})")
                break
            raw = client.media_insights(p["media_id"], metrics=metrics_for(p, CHECKPOINT_METRICS))  # one metric this media lacks
            got = {k: v for k, v in raw.items() if k != "_errors"}
        blocked = False
        if is_reel(p):
            try:
                got.update(_metric_rows(client.call("GET", f"{p['media_id']}/insights", {"metric": ",".join(REEL_METRICS)}).get("data", [])))
            except IGError as e:
                blocked = desk.note_block(e)  # the main numbers are still kept; the reel ones are simply absent
        if got:
            state["posts"].setdefault(p["id"], {})[f"{h}h"] = {**got, "at": t.isoformat(timespec="seconds"), "age_h": round(age, 1)}
            state.pop("refused", None)
            read += 1
        if blocked:
            break
    cut = t - timedelta(days=CHECKPOINT_KEEP_DAYS)
    state["posts"] = {k: v for k, v in state["posts"].items()
                      if any((desk._stamp(r.get("at", "")) or t) > cut for r in v.values())}
    desk._save(_checkpoint_file(), state)
    if read:
        print(f"checkpoints: {read} post(s) read")
    return read
