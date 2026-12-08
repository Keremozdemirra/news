"""Meta's app-level block (aidaily/metaguard.py). Real case, 3 to 8 Dec 2026: every Meta call answered
{"message": "API access blocked.", "code": 200, "error_subcode": 5258005}; the desk kept calling (147 failed Instagram account
reads, 214 failed Facebook calls in one day) and nothing recorded how near Meta's limits it ran."""
import io
import json
import sys
import unittest
import urllib.error
from datetime import timedelta
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_desk import Tmp  # noqa: E402

from aidaily import desk, instagram, liveness, metaguard, platforms  # noqa: E402

BLOCK = json.dumps({"error": {"message": "API access blocked.", "type": "OAuthException", "code": 200,
                              "error_subcode": 5258005, "fbtrace_id": "An1f5Hk0BSYjAxb76tJY1G1"}})
OTHER = json.dumps({"error": {"message": "(#10) Application does not have permission", "code": 10}})


class Resp:
    def __init__(self, data, headers=None):
        self.data, self.headers = data.encode() if isinstance(data, str) else data, headers or {}

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def read(self):
        return self.data


def refusing(body, code=400):
    def opener(req, timeout=None, context=None):
        opener.calls.append(req.full_url)
        raise urllib.error.HTTPError(req.full_url, code, "Bad Request", {}, io.BytesIO(body.encode()))
    opener.calls = []
    return opener


class Block(Tmp):
    def test_the_block_answer_is_recognised_two_ways_and_other_errors_are_not(self):
        self.assertTrue(metaguard.is_block(BLOCK))
        self.assertTrue(metaguard.is_block("HTTP 400: error_subcode 5258005"))
        self.assertTrue(metaguard.is_block('GET x: HTTP 400 · code 200 · API access blocked.'))
        self.assertFalse(metaguard.is_block(OTHER))
        self.assertFalse(metaguard.is_block("API access blocked"))   # the words alone, with no code 200, are not the app block
        self.assertFalse(metaguard.is_block("HTTP 400: Action is blocked"))

    def test_one_instagram_block_answer_stops_every_meta_call_for_six_hours(self):
        ig = instagram.Client(token="tok-abcdef", user_id="1", opener=refusing(BLOCK))
        with self.assertRaises(instagram.IGError):
            ig.own_username()
        until = metaguard.blocked_until()
        self.assertAlmostEqual((until - desk.now()).total_seconds(), 6 * 3600, delta=60)
        saved = json.loads((desk.STATE / "meta-block.json").read_text())
        self.assertEqual(saved["subcode"], 5258005)
        self.assertEqual(saved["blocks"], 1)
        # the second call never leaves the machine, whichever Meta client makes it
        ig2 = instagram.Client(token="tok-abcdef", user_id="1", opener=refusing(BLOCK))
        with self.assertRaises(instagram.IGError) as e:
            ig2.followers()
        self.assertEqual(ig2.opener.calls, [])
        self.assertIn("paused", str(e.exception))
        with mock.patch.dict("os.environ", {"FB_PAGE_TOKEN": "fbtok-1234", "FB_PAGE_ID": "9", "THREADS_TOKEN": "thtok-1234", "THREADS_USER_ID": "me"}):
            for cls in (platforms.Facebook, platforms.Threads):
                c = cls(opener=refusing(BLOCK))
                with self.assertRaises(platforms.PlatformError):
                    c.form("GET", f"{cls.host}/me", {"x": 1}, "probe")
                self.assertEqual(c.opener.calls, [], cls.__name__)

    def test_the_pause_is_not_extended_by_its_own_message_and_other_hosts_still_work(self):
        metaguard.note(BLOCK)
        first = metaguard.blocked_until()
        self.assertFalse(metaguard.note("Meta calls are paused until 2026-12-09 (the app was blocked)"))
        self.assertTrue(metaguard.note(BLOCK))        # a second answer is noted, the pause stays where it is
        self.assertEqual(metaguard.blocked_until(), first)
        self.assertEqual(json.loads((desk.STATE / "meta-block.json").read_text())["blocks"], 1)
        metaguard.guard("https://api.telegram.org/bot1/sendMessage")      # not a Meta host
        metaguard.guard("https://bsky.social/xrpc/x")
        with self.assertRaises(metaguard.MetaBlocked):
            metaguard.guard("https://graph.threads.net/v1.0/refresh_access_token?x=1")

    def test_a_refused_permission_is_not_a_block(self):
        ig = instagram.Client(token="tok-abcdef", user_id="1", opener=refusing(OTHER))
        with self.assertRaises(instagram.IGError):
            ig.own_username()
        self.assertIsNone(metaguard.blocked_until())

    def test_the_pause_ends_by_itself(self):
        metaguard.note(BLOCK)
        later = desk.now() + timedelta(hours=6, minutes=1)
        with mock.patch.object(desk, "now", lambda: later):
            self.assertIsNone(metaguard.blocked_until())

    def test_instagram_facebook_and_threads_all_report_the_cooldown(self):
        self.assertIsNone(desk.cooldown_until())
        metaguard.note(BLOCK)
        until = metaguard.blocked_until()
        self.assertEqual(desk.cooldown_until(), until)
        self.assertEqual(desk.platform_cooldown("facebook"), until)
        self.assertEqual(desk.platform_cooldown("threads"), until)
        self.assertIsNone(desk.platform_cooldown("telegram"))
        self.assertIsNone(desk.platform_cooldown("bluesky"))

    def test_the_health_check_names_the_block(self):
        self.assertEqual(liveness.meta_blocked(desk.now()), [])
        metaguard.note(BLOCK)
        (key, msg), = liveness.meta_blocked(desk.now())
        self.assertEqual(key, "meta-blocked")
        self.assertIn("5258005", msg)
        self.assertIn("fbtrace_id", msg)

    def test_the_threads_refresh_does_not_call_while_the_pause_runs(self):
        from aidaily import tokens
        metaguard.note(BLOCK)
        opener = refusing(BLOCK)
        with self.assertRaises(tokens.TokenError):
            tokens.refresh_threads("thtok-1234", opener)
        self.assertEqual(opener.calls, [])


class Usage(Tmp):
    HEAD = {"X-App-Usage": json.dumps({"call_count": 12, "total_cputime": 3, "total_time": 4}),
            "X-Business-Use-Case-Usage": json.dumps({"1784": [{"type": "instagram", "call_count": 41, "total_cputime": 2,
                                                              "total_time": 5, "estimated_time_to_regain_access": 0}]})}

    def read(self):
        return json.loads((desk.STATE / "meta-usage.json").read_text())

    def test_the_two_usage_headers_are_kept_in_state(self):
        def opener(req, timeout=None, context=None):
            return Resp('{"username": "boardread"}', self.HEAD)
        ig = instagram.Client(token="tok-abcdef", user_id="1", opener=opener)
        ig.own_username()
        got = self.read()
        self.assertEqual(got["app"]["call_count"], 12)
        self.assertEqual(got["buc"]["1784"][0]["call_count"], 41)
        self.assertEqual(got["max_pct"], 41)
        self.assertEqual(len(got["history"]), 1)

    def test_state_is_not_rewritten_on_every_call_but_a_jump_is_written_at_once(self):
        metaguard.record_usage("https://graph.facebook.com/v27.0/x", self.HEAD)
        first = self.read()["updated"]
        metaguard.record_usage("https://graph.facebook.com/v27.0/x", {"X-App-Usage": json.dumps({"call_count": 15})})
        self.assertEqual(self.read()["updated"], first)
        later = desk.now() + timedelta(seconds=5)
        with mock.patch.object(desk, "now", lambda: later):
            metaguard.record_usage("https://graph.facebook.com/v27.0/x", {"X-App-Usage": json.dumps({"call_count": 85})})
        self.assertEqual(self.read()["max_pct"], 85)

    def test_a_host_that_is_not_meta_and_a_missing_header_leave_no_trace(self):
        metaguard.record_usage("https://api.telegram.org/x", self.HEAD)
        metaguard.record_usage("https://graph.facebook.com/x", {})
        metaguard.record_usage("https://graph.facebook.com/x", None)
        self.assertFalse((desk.STATE / "meta-usage.json").exists())

    def test_content_publishing_limit_is_logged_about_once_an_hour(self):
        calls = []

        class IG:
            def quota(self):
                calls.append(1)
                return {"quota_usage": 7, "config": {"quota_total": 100, "quota_duration": 86400}}
        self.assertEqual(metaguard.poll_publishing_limit(IG())["quota_usage"], 7)
        self.assertEqual(self.read()["ig_publishing_limit"]["config"]["quota_total"], 100)
        self.assertIsNone(metaguard.poll_publishing_limit(IG()))
        self.assertEqual(len(calls), 1)
        later = desk.now() + timedelta(minutes=56)
        with mock.patch.object(desk, "now", lambda: later):
            metaguard.poll_publishing_limit(IG())
        self.assertEqual(len(calls), 2)

    def test_a_failing_read_is_stamped_so_it_is_not_retried_every_run(self):
        class IG:
            n = 0

            def quota(self):
                IG.n += 1
                raise RuntimeError("GET x: HTTP 500")
        with mock.patch("sys.stdout", new=io.StringIO()):
            metaguard.poll_publishing_limit(IG())
            metaguard.poll_publishing_limit(IG())
        self.assertEqual(IG.n, 1)

    def test_the_poll_makes_no_call_while_the_pause_runs(self):
        metaguard.note(BLOCK)

        class IG:
            def quota(self):
                raise AssertionError("called")
        self.assertIsNone(metaguard.poll_publishing_limit(IG()))


class Cap(Tmp):
    """Instagram API publishes stay under ig_api_daily_cap (30) until 14 clean days, then story_quota_stop."""
    def seed(self, n, kind=None, start=0):
        for i in range(start, start + n):
            self.write_post(f"p{kind or 'f'}{i}", status="published", published=desk.now().isoformat(timespec="seconds"),
                            **({"kind": "story"} if kind else {}))

    def write_post(self, pid, **kw):
        d = desk.QUEUE / pid
        d.mkdir(parents=True, exist_ok=True)
        (d / "post.json").write_text(json.dumps({"id": pid, "created": desk.now().isoformat(), **kw}))

    def last_block(self, days_ago):
        desk.STATE.mkdir(parents=True, exist_ok=True)
        (desk.STATE / "meta-block.json").write_text(json.dumps({"last_block": (desk.now() - timedelta(days=days_ago)).isoformat()}))

    def test_the_cap_is_30_until_the_account_has_14_clean_days(self):
        with mock.patch.dict(desk.CONFIG, {"ig_api_daily_cap": 30, "ig_api_clean_days": 14, "story_quota_stop": 90}):
            self.assertEqual(metaguard.ig_total_stop(), 30)          # no block recorded: the low cap
            self.last_block(13)
            self.assertEqual(metaguard.ig_total_stop(), 30)
            self.last_block(14)
            self.assertEqual(metaguard.ig_total_stop(), 90)
            self.assertEqual(desk.ig_api_cap(), 90)

    def test_the_cap_is_configurable(self):
        with mock.patch.dict(desk.CONFIG, {"ig_api_daily_cap": 12, "story_quota_stop": 90}):
            self.assertEqual(metaguard.ig_total_stop(), 12)

    def test_feed_posts_and_stories_count_together_and_stories_leave_room_for_the_feed(self):
        with mock.patch.dict(desk.CONFIG, {"ig_api_daily_cap": 30, "story_quota_stop": 90, "ig_api_feed_reserve": 6}):
            self.seed(10)
            self.seed(15, kind="story")
            self.assertEqual(metaguard.ig_total_24h(), 25)
            self.assertFalse(metaguard.ig_over_cap())
            self.assertTrue(metaguard.ig_over_cap(story=True))       # 25 + 6 reserved for the feed reaches 30
            self.assertTrue(desk._over_story_quota())
            self.seed(5, kind="story", start=15)
            self.assertTrue(metaguard.ig_over_cap())                 # 30: the feed stops as well

    def test_a_published_recap_reel_counts(self):
        from aidaily import reel
        with mock.patch.dict(desk.CONFIG, {"ig_api_daily_cap": 2, "story_quota_stop": 90}):
            self.seed(1)
            self.assertFalse(metaguard.ig_over_cap())
            desk._save(desk.STATE / "reel.json", {"published": desk.now().isoformat(timespec="seconds")})
            self.assertEqual(reel._state()["published"][:4], str(desk.now().year))
            self.assertTrue(metaguard.ig_over_cap())


if __name__ == "__main__":
    unittest.main()
