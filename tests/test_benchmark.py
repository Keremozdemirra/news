"""E120 peer benchmark and E084 feed check: public endpoints only, so every test hands the code a fake `get`."""
import json
import tempfile
import unittest
import urllib.error
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

from aidaily import benchmark, desk

DAY = datetime(2026, 11, 30, 7, tzinfo=timezone.utc)


def post(hour, likes=0, reposts=0, replies=0, did="did:plc:peer", handle="peer.test", day=29):
    return {"uri": f"at://{did}/app.bsky.feed.post/{day}{hour}", "author": {"did": did, "handle": handle},
            "record": {"createdAt": f"2026-11-{day:02d}T{hour:02d}:00:00Z"},
            "likeCount": likes, "repostCount": reposts, "replyCount": replies}


class Fake:
    """Answers the endpoints by name; a missing answer is a network failure."""
    def __init__(self, answers):
        self.answers, self.calls = answers, []

    def __call__(self, url, params=None):
        self.calls.append((url, params))
        for key, val in self.answers.items():
            if key in url:
                if isinstance(val, Exception):
                    raise val
                out = val(url, params) if callable(val) else val
                return out if isinstance(out, bytes) else json.dumps(out).encode()
        raise urllib.error.URLError("offline")


class Stats(unittest.TestCase):
    def test_medians_and_a_rate_over_the_span_the_sample_covers(self):
        s = benchmark.post_stats([post(h, likes=h, reposts=1, replies=0) for h in (0, 6, 12, 18)])  # 18 hours
        self.assertEqual((s["posts"], s["median_likes"], s["median_reposts"], s["median_replies"]), (4, 9, 1, 0))
        self.assertEqual(s["per_day"], round(4 / (18 / 24), 2))

    def test_a_burst_is_not_read_as_a_day(self):
        s = benchmark.post_stats([post(1, day=29), post(1, day=29)])
        self.assertEqual(s["per_day"], 48.0)  # two posts in no time: the span floor is one hour

    def test_no_posts_is_unknown_not_zero(self):
        self.assertIsNone(benchmark.post_stats([])["median_likes"])

    def test_counts_as_the_pages_write_them(self):
        got = [benchmark.parse_count(x) for x in ("86\u202f723", "1.2M", "4,700", "36.9K", "2", "n/a")]
        self.assertEqual(got, [86723, 1_200_000, 4700, 36900, 2, None])


class Pages(unittest.TestCase):
    def test_threads_follower_count_is_read_from_the_description_or_is_unknown(self):
        get = Fake({"threads.com/@big": b'<meta content="1.3M Followers \xc2\xb7 5 Threads">',
                    "threads.com/@none": b"<html>login wall</html>"})
        self.assertEqual(benchmark.threads_followers(get, "big"), 1_300_000)
        self.assertEqual(benchmark.threads_followers(get, "none"), "unknown")
        self.assertEqual(benchmark.threads_followers(get, "down"), "unknown")

    def test_telegram_subscribers(self):
        get = Fake({"t.me/ch": b'<div class="tgme_page_extra">86 723 subscribers</div>'})
        self.assertEqual(benchmark.telegram_subscribers(get, "ch"), 86723)
        self.assertEqual(benchmark.telegram_subscribers(get, "gone"), "unknown")


def bsky(posts_by_actor):
    def profile(url, p):
        return {"did": "did:plc:" + p["actor"], "handle": p["actor"], "followersCount": 100, "postsCount": 7}

    def feed(url, p):
        got = posts_by_actor.get(p["actor"].replace("did:plc:", ""))
        if got is None:
            raise urllib.error.HTTPError(url, 400, "bad", {}, None)
        repost = {"post": post(3, likes=999), "reason": {"$type": "reasonRepost"}}
        return {"feed": [repost] + [{"post": x} for x in got]}
    return {"getProfile": profile, "getAuthorFeed": feed}


class Snapshot(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        for p in (mock.patch.object(benchmark, "BLUESKY_PEERS", ["a.test", "gone.test"]),
                  mock.patch.object(benchmark, "THREADS_PEERS", ["pt"]), mock.patch.object(benchmark, "TELEGRAM_PEERS", ["ct"]),
                  mock.patch.object(desk, "STATE", self.root / "state"), mock.patch.object(desk, "HERE", self.root)):
            p.start()
            self.addCleanup(p.stop)

    def get(self):
        answers = bsky({"boardread.news": [post(0), post(12)], "a.test": [post(0, likes=4), post(12, likes=8), post(23, likes=6)]})
        return Fake({**answers, "threads.com": b"2 Followers", "t.me/": b'<div class="tgme_page_extra">3 subscribers</div>'})

    def test_reposts_are_not_the_accounts_own_posts_and_a_dead_peer_is_named(self):
        snap = benchmark.run_benchmark(self.get(), DAY)
        rows = {a["handle"]: a for a in snap["bluesky"]}
        self.assertEqual(rows["a.test"]["posts"], 3)
        self.assertEqual(rows["a.test"]["median_likes"], 6)
        self.assertIn("error", rows["gone.test"])
        self.assertEqual(snap["threads"], {"boardread": 2, "pt": 2})

    def test_second_snapshot_gives_growth_and_the_section_shows_it(self):
        benchmark.run_benchmark(self.get(), DAY)
        later = self.get()
        later.answers["getProfile"] = lambda url, p: {"did": "did:plc:" + p["actor"], "handle": p["actor"], "followersCount": 130}
        benchmark.run_benchmark(later, datetime(2026, 12, 7, tzinfo=timezone.utc))
        text = benchmark.benchmark_section()
        self.assertIn("growth against 2026-11-30", text)
        self.assertIn("| +30 |", text)
        self.assertIn("unknown (", text)  # the dead peer

    def test_nothing_read_keeps_the_last_good_file(self):
        benchmark.run_benchmark(self.get(), DAY)
        before = (desk.STATE / "benchmark.json").read_text()
        benchmark.run_benchmark(Fake({}), datetime(2026, 12, 7, tzinfo=timezone.utc))
        self.assertEqual((desk.STATE / "benchmark.json").read_text(), before)

    def test_the_monday_file_gets_the_sections_once(self):
        benchmark.run_benchmark(self.get(), DAY)
        f = self.root / "reports" / "week-2026-11-30.md"
        self.assertFalse(benchmark.refresh_report(f))  # status.weekly writes the file first
        f.parent.mkdir()
        f.write_text("# Boardread\n\n## Details\n\nx\n")
        benchmark.refresh_report(f)
        benchmark.refresh_report(f)
        self.assertEqual(f.read_text().count("## Peer benchmark"), 1)
        self.assertTrue(f.read_text().startswith("# Boardread"))


class Feeds(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        for p in (mock.patch.object(desk, "STATE", Path(self.tmp.name) / "state"),
                  mock.patch.object(benchmark, "FEEDS", {"One": "https://bsky.app/profile/x.test/feed/aaa",
                                                         "Two": "https://bsky.app/profile/did:plc:zz/feed/bbb"})):
            p.start()
            self.addCleanup(p.stop)

    def get(self, mine):
        seen = []

        def get_feed(url, p):
            seen.append(p["feed"])
            ours = {"post": post(1, did="did:plc:me", handle="boardread.news")}
            return {"feed": [{"post": post(2)}] + ([ours] if mine and "aaa" in p["feed"] else [])}
        return Fake({"resolveHandle": {"did": "did:plc:xx"}, "getProfile": {"did": "did:plc:me"},
                     "getFeedGenerator": {"view": {"likeCount": 5}}, "getFeed": get_feed}), seen

    def test_feed_page_is_resolved_to_its_at_uri(self):
        get, seen = self.get(False)
        benchmark.check_feeds(get, DAY)
        self.assertEqual(seen, ["at://did:plc:xx/app.bsky.feed.generator/aaa", "at://did:plc:zz/app.bsky.feed.generator/bbb"])

    def test_a_boardread_post_in_a_feed_is_logged_per_day(self):
        get, _ = self.get(True)
        line = benchmark.check_feeds(get, DAY)
        self.assertEqual((line["feeds_read"], line["feeds_with_boardread"]), (2, ["One"]))
        benchmark.check_feeds(get, DAY)  # the same day again replaces the line
        state = json.loads((desk.STATE / "feeds.json").read_text())
        self.assertEqual(len(state["log"]), 1)
        self.assertIn("Days logged: 1 of 14", benchmark.feeds_section())
        self.assertIn("| One | 5 | 2 | 1 |", benchmark.feeds_section())

    def test_a_feed_that_fails_is_a_note_and_a_blocked_network_logs_nothing(self):
        get, _ = self.get(False)
        get.answers["getFeed"] = urllib.error.URLError("down")
        self.assertEqual(benchmark.check_feeds(get, DAY)["feeds_read"], 0)
        self.assertFalse((desk.STATE / "feeds.json").exists())
