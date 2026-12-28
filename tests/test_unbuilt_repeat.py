import unittest
from datetime import datetime, timezone
from unittest import mock

from aidaily import desk

HEAD = "Google DeepMind adds dedicated cryptanalysis safeguards for Gemini"


def post(url, unrendered=True, headline=HEAD):
    return {"status": "held", "unrendered": unrendered, "urls": [url], "links": [url], "headlines": [headline],
            "created": datetime.now(timezone.utc).isoformat()}


def blocked(rows, url, headline=HEAD):
    with mock.patch.object(desk, "posts", return_value=[(p, None) for p in rows]):
        return any(desk.same_story({"url": url, "links": [url], "headline": headline}, r) for r in desk.repeat_rows(7))


class Unbuilt(unittest.TestCase):
    def test_a_post_never_built_bars_neither_another_newsroom_nor_one_more_try(self):
        rows = [post("https://a.example/1")]
        self.assertFalse(blocked(rows, "https://b.example/2"))
        self.assertFalse(blocked(rows, "https://a.example/1"))

    def test_after_two_tries_the_link_is_refused_and_another_report_still_gets_in(self):
        rows = [post("https://a.example/1"), post("https://a.example/1")]
        self.assertTrue(blocked(rows, "https://a.example/1", "Different words entirely"))
        self.assertFalse(blocked(rows, "https://b.example/2"))

    def test_a_post_held_by_a_gate_on_what_was_built_still_bars_the_story(self):
        self.assertTrue(blocked([post("https://a.example/1", unrendered=False)], "https://b.example/2"))

    def test_the_writer_is_not_told_an_unbuilt_story_was_covered(self):
        with mock.patch.object(desk, "posts", return_value=[(post("https://a.example/1"), None)]):
            self.assertEqual(desk.recent_headlines(), [])


if __name__ == "__main__":
    unittest.main()
