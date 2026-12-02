import json
import os
import unittest
from datetime import timedelta
from unittest import mock

os.environ.setdefault("DESK_SITE_OFFLINE", "1")
from aidaily import desk, hooks, insights, platforms, shorts, site
from test_desk import Tmp


class Fake:
    def __init__(self, body):
        self.body = body

    def __call__(self, req, timeout=0, context=None):
        self.url = req.full_url
        return self

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def read(self):
        return json.dumps(self.body).encode()


class YouTubeStats(unittest.TestCase):
    def test_statistics_need_a_key_and_read_public_counts(self):
        with mock.patch.dict(os.environ, {"YT_API_KEY": ""}):
            with self.assertRaises(LookupError):
                insights.YouTubeStats()
        op = Fake({"items": [{"id": "a", "statistics": {"viewCount": "1240", "likeCount": "9"}}]})
        with mock.patch.dict(os.environ, {"YT_API_KEY": "k"}):
            got = insights.YouTubeStats(opener=op).videos(["a", "a", ""])
        self.assertEqual(got, {"a": {"views": 1240, "likes": 9}})
        self.assertIn("key=k", op.url)

    def test_hidden_subscriber_count_is_none(self):
        op = Fake({"items": [{"statistics": {"hiddenSubscriberCount": True}}]})
        with mock.patch.dict(os.environ, {"YT_API_KEY": "k"}):
            self.assertIsNone(insights.YouTubeStats(opener=op).followers())

    def test_day_table_sums_the_days_shorts(self):
        st = {"attempted": {"x": {"at": "2026-11-28T10:00:00+00:00", "video_id": "a"},
                            "y": {"at": "2026-11-28T12:00:00+00:00", "video_id": "b"},
                            "z": {"at": "2026-11-27T12:00:00+00:00", "video_id": "c"}}}
        t = insights.day_table([], {"youtube": 5}, "2026-11-28", shorts_state=st,
                               youtube={"a": {"views": 38}, "b": {"views": 52, "likes": 1}, "c": {"views": 999}})
        self.assertEqual((t["youtube"]["views"], t["youtube"]["likes"], t["youtube"]["followers"]), (90, 1, 5))
        t = insights.day_table([], {}, "2026-11-28", shorts_state=st)
        self.assertIsNone(t["youtube"]["views"])


class Scopes(unittest.TestCase):
    def test_note_names_the_missing_permission_and_what_the_token_holds(self):
        src = mock.Mock()
        src.client.token_scopes.return_value = ["instagram_basic", "instagram_content_publish"]
        note = insights.scope_note(src)
        self.assertIn("instagram_manage_insights", note)
        self.assertIn("instagram_content_publish", note)

    def test_note_survives_a_failed_debug_token(self):
        src = mock.Mock()
        src.client.token_scopes.side_effect = RuntimeError("boom")
        self.assertIn("instagram_manage_insights", insights.scope_note(src))

    def test_permission_error_is_recognised(self):
        self.assertTrue(insights.PERMISSION.search("(#10) Application does not have permission for this action"))
        self.assertFalse(insights.PERMISSION.search("HTTP 500"))


class Hooks(unittest.TestCase):
    def test_a_name_alone_is_not_a_hook(self):
        head = "Israel says Palestinian Authority must reform before talks"
        self.assertTrue(hooks.names_only("PALESTINIAN AUTHORITY", head))
        self.assertFalse(hooks.names_only("MUST REFORM", head))
        self.assertFalse(hooks.names_only("29 SEATS", "GPS wins 29 seats"))
        self.assertTrue(any("only a name" in p for p in hooks.gate("PALESTINIAN AUTHORITY", "It must reform.", head, head)))


class ShortsRules(Tmp):
    def test_story_in_a_brief_is_never_a_single_and_back(self):
        st = {"attempted": {"brief-1": {"at": "t", "headline": "3 stories", "stories": ["a"], "story_headlines": ["Falklands tribunal"]}}}
        ids, heads = shorts.used_stories(st)
        self.assertIn("a", ids)
        self.assertIn(shorts._norm("Falklands tribunal"), heads)

    def test_black_only_for_breaking(self):
        self.assertFalse(shorts.plain_ok({"score": 8}))
        self.assertTrue(shorts.plain_ok({"score": 20}))


class Surfaces(unittest.TestCase):
    def test_join_prompt_is_the_email_form_alone(self):
        """2 Dec 2026: the channels sat here and again in the footer's Follow column ("neden 2 kere var")."""
        h = site.join_prompt()
        self.assertNotIn("t.me", h)
        self.assertIn("Subscribe", h)
        self.assertIn("Weekdays at 17:30 UTC", h)
        self.assertNotIn("Join on Telegram", h)

    def test_threads_question_is_retired(self):
        """E076, 2026-11-30: the generic question closer is off."""
        self.assertEqual([p for p in ({"id": f"q{i}", "topic": "Markets"} for i in range(20)) if platforms.threads_question(p)], [])

    @mock.patch.dict(desk.CONFIG, {"growth": {**desk.CONFIG.get("growth", {}), "threads_question": True}})
    def test_threads_question_is_plain_and_every_second_post(self):
        posts = [{"id": f"2026-11-29-{i}", "topic": "Markets"} for i in range(20)]
        asked = [p for p in posts if platforms.threads_question(p)]
        self.assertTrue(0 < len(asked) < 20)
        self.assertTrue(all(platforms.threads_question(p).endswith("?") for p in asked))
        self.assertEqual(platforms.threads_question({"id": "x", "topic": "Culture"}), "")


if __name__ == "__main__":
    unittest.main()
