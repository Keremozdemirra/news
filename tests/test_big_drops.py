"""A big story the pick drops is named (2 Dec 2026: Warren Buffett's death, the lead of every newsroom, was dropped by 13
daily runs in eight hours and only the run logs said so)."""
import json
import unittest
from datetime import timedelta
from unittest import mock

from aidaily import desk, liveness

from test_desk import Tmp


def story(n=5, score=8.5, **kw):
    s = {"url": "https://example.com/buffett", "outlets": [f"Newsroom {i}" for i in range(n)], "score": score,
         "dek": "Berkshire Hathaway confirmed his death on Tuesday.", "person": "Warren Buffett", "company": "Berkshire Hathaway"}
    s.update(kw)
    return s


class Noted(Tmp):
    def test_a_widely_carried_or_high_ranked_drop_is_recorded(self):
        desk._note_big_drops([("skip topic", "Warren Buffett dies at 96, Berkshire Hathaway says", story()),
                              ("report too thin (0 sentences)", "Small firm names a new finance chief", story(n=1, url="https://example.com/b")),
                              ("skip topic", "A top-ranked story from one newsroom", story(n=1, score=10.4, url="https://example.com/c")),
                              ("repeat", "A story already posted", story(n=9, url="https://example.com/d"))])
        got = json.loads((desk.STATE / "big-drops.json").read_text())
        self.assertEqual(sorted(got), ["https://example.com/buffett", "https://example.com/c"])
        self.assertEqual((got["https://example.com/buffett"]["newsrooms"], got["https://example.com/buffett"]["why"]), (5, "skip topic"))

    def test_feed_sections_of_one_newsroom_do_not_make_a_story_big(self):
        desk._note_big_drops([("skip topic", "One newsroom, four feeds",
                               story(outlets=["TechCrunch AI", "TechCrunch Main", "TechCrunch Venture", "TechCrunch"], score=8.0))])
        self.assertFalse((desk.STATE / "big-drops.json").exists())

    def test_a_drop_older_than_a_day_leaves_the_file(self):
        t = desk.now()
        desk._save(desk.STATE / "big-drops.json", {"https://old": {"at": (t - timedelta(hours=30)).isoformat(), "headline": "Old"}})
        desk._note_big_drops([("skip topic", "Warren Buffett dies at 96", story())])
        self.assertEqual(list(json.loads((desk.STATE / "big-drops.json").read_text())), ["https://example.com/buffett"])


class Alarm(Tmp):
    def rows(self):
        return [p for p, _ in desk.posts()]

    def test_named_until_a_post_on_the_event_is_out(self):
        t = desk.now()
        desk._note_big_drops([("skip topic", "Warren Buffett dies at 96, Berkshire Hathaway says", story()),
                              ("skip topic", "Investor Warren Buffett dies at age 96", story(n=7, url="https://example.com/2"))])
        got = liveness.big_story_dropped(self.rows(), t)
        self.assertEqual([k for k, _ in got], ["big-story-dropped"])
        self.assertEqual(got[0][1].count("Buffett"), 1)   # one line for the event, the widest-carried headline
        self.assertIn("Investor Warren Buffett dies at age 96 (7 newsrooms, dropped as: skip topic)", got[0][1])
        # an unrelated post changes nothing; a post on the event (here the tributes, filed under another section) clears it
        self.write_post("x", headlines=["Nvidia raises its revenue forecast"], topic="Tech", status="published", urls=["x"])
        self.assertTrue(liveness.big_story_dropped(self.rows(), t))
        self.write_post("y", headlines=["Business leaders pay tribute to Warren Buffett"], topic="Business", status="web", urls=["y"])
        self.assertEqual(liveness.big_story_dropped(self.rows(), t), [])

    def test_a_held_post_does_not_clear_it_and_the_alarm_ends_after_six_hours(self):
        t = desk.now()
        desk._note_big_drops([("skip topic", "Warren Buffett dies at 96, Berkshire Hathaway says", story())])
        self.write_post("h", headlines=["Tim Cook leads tributes to Warren Buffett"], topic="Business", status="held", urls=["h"])
        self.assertTrue(liveness.big_story_dropped(self.rows(), t))
        self.assertEqual(liveness.big_story_dropped(self.rows(), t + timedelta(hours=liveness.BIG_DROP_HOURS, minutes=1)), [])

    def test_it_reaches_the_alarm_list(self):
        desk._note_big_drops([("skip topic", "Warren Buffett dies at 96, Berkshire Hathaway says", story())])
        with mock.patch.object(liveness, "silent_platforms", lambda r, t: []), mock.patch.object(liveness, "silent_stories", lambda r, t: []):
            self.assertIn("big-story-dropped", [k for k, _ in liveness.problems(desk.now(), self.rows())])


if __name__ == "__main__":
    unittest.main()
