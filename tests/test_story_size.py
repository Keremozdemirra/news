"""When a slot is scarce the bigger story takes it (29 Dec 2026). Size is the score plus the checker's weight, as on the
front page (views.weight_points); a post without a weight is ranked by its score alone."""
import os
import unittest
from unittest import mock

from aidaily import desk, qa
from test_channel_mix import DELAYS, SECRETS, ago
from test_desk import Tmp

SLOTS = {"platform_slots_utc": {"bluesky": [0], "threads": [0], "telegram": [0]},
         "platform_topics": {}, "platform_min_score": {}, "social_spacing_minutes": 0, "subject_repeat_hours": {}}


class StorySize(Tmp):
    def setUp(self):
        super().setUp()
        for p in (mock.patch.dict(os.environ, SECRETS), mock.patch.object(qa, "enabled", return_value=False),
                  mock.patch.dict(desk.CONFIG, {**SLOTS, "platforms": {"bluesky": True}, "mirror_delay_minutes": DELAYS})):
            p.start()
            self.addCleanup(p.stop)
        sent = self.sent = []

        class FakeClient:
            def post(self, post):
                sent.append(("bluesky", post["id"]))
                return {"id": post["id"], "url": "", "format": "photo"}
        self.fact = {"bluesky": FakeClient}

    def ig(self, pid, minutes, **kw):
        return self.write_post(pid, status="published", published=ago(minutes), tier="instagram", **kw)

    def web(self, pid, minutes, **kw):
        return self.write_post(pid, status="web", tier="web", published=ago(minutes), created=ago(minutes), **kw)

    def run_both(self):
        desk.mirror_social(self.fact)
        desk.web_social(self.fact)
        return [i for _, i in self.sent]

    def test_a_bigger_story_on_the_site_takes_the_slot_from_a_smaller_instagram_post(self):
        self.ig("small", 90, score=8.9)
        self.web("big", 30, score=10.9)
        self.assertEqual(self.run_both(), ["big"])

    def test_the_instagram_post_keeps_its_slot_against_a_smaller_or_equal_story(self):
        self.ig("first", 90, score=9.5)
        self.web("other", 30, score=9.5)
        self.assertEqual(self.run_both(), ["first"])

    def test_the_weight_decides_between_close_scores(self):
        self.web("routine", 30, score=9.2)
        self.web("war", 30, score=8.9, weight=9)
        self.assertEqual(self.run_both(), ["war"])

    def test_the_weight_counts_between_instagram_and_the_site(self):
        self.ig("routine", 90, score=9.2, weight=1)
        self.web("war", 30, score=8.9)
        self.assertEqual(self.run_both(), ["war"])

    def test_no_weight_is_neutral(self):
        self.assertEqual(desk.story_size({"score": 9.1}), desk.story_size({"score": 9.1, "weight": 3}))
        self.assertEqual(desk.story_size({"score": 9.1, "weight": "10"}), 9.1)

    def test_a_story_the_platform_cannot_take_holds_no_slot(self):
        self.ig("small", 90, score=8.9)
        self.web("stuck", 30, score=10.9, platforms={"bluesky": {"check_error": "timeout", "checks": 1}})
        desk.mirror_social(self.fact)
        self.assertEqual(self.sent, [("bluesky", "small")])

    def test_the_rival_is_the_post_the_web_step_would_send(self):
        self.ig("small", 90, score=8.9)
        self.web("next", 30, score=9.5)
        self.web("stuck", 30, score=10.9, platforms={"bluesky": {"check_error": "timeout", "checks": 1}})
        desk.mirror_social(self.fact)
        self.assertEqual(self.sent, [("bluesky", "small")])

    def test_an_old_story_is_not_sent_however_heavy(self):
        self.web("yesterday", 13 * 60, score=14, weight=10)
        self.assertEqual(self.run_both(), [])

if __name__ == "__main__":
    unittest.main()
