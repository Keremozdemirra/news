"""The second way into "big" (29 Dec 2026): the checker's weight and the newsrooms on record, for a story the score
undercounts. A big story goes to every channel that takes news, past the score floors and the topic lanes; it is judged and
checked like any other."""
import os
import unittest
from unittest import mock

from aidaily import bigstory, desk, platforms, qa
from test_channel_mix import SECRETS, ago
from test_desk import Tmp

BIG = {"score": 10.5, "sources": 4, "minutes": 30, "per_day": 2, "from": "2026-01-01", "weight": 6, "newsrooms": 4,
       "weight_from": "2026-01-01"}
FOUR = ["Financial Times", "Bloomberg", "CBC News", "Yle"]
MISSILE = {"score": 8.0, "weight": 6, "sources": FOUR, "topic": "World"}


class ByWeight(Tmp):
    def setUp(self):
        super().setUp()
        p = mock.patch.dict(desk.CONFIG, {"big_story": BIG, "platform_topics": {"bluesky": ["Business"], "telegram": ["Business"]},
                                         "platform_slots_utc": {}})
        p.start()
        self.addCleanup(p.stop)

    def big(self, **kw):
        return bigstory.is_big({**MISSILE, "created": ago(10), **kw})

    def test_weight_and_four_newsrooms_make_a_story_big(self):
        self.assertTrue(self.big())

    def test_both_are_needed(self):
        self.assertFalse(self.big(weight=5))
        self.assertFalse(self.big(sources=FOUR[:3]))
        self.assertFalse(self.big(sources=FOUR[:3] + ["The Financial Times", "Financial Times"]))

    def test_a_story_without_a_weight_is_judged_by_the_score_route_alone(self):
        for w in (None, "9", True):
            self.assertFalse(self.big(weight=w))

    def test_it_does_not_reach_back(self):
        with mock.patch.dict(desk.CONFIG, {"big_story": {**BIG, "weight_from": "2999-01-01"}}):
            self.assertFalse(self.big())

    def test_sport_takes_no_place(self):
        self.assertFalse(self.big(topic="Sport"))

    def test_the_two_a_day_are_shared_with_the_score_route(self):
        for i in (1, 2):
            self.write_post(f"earlier{i}", status="web", created=ago(100 * i), **MISSILE)
        self.assertFalse(bigstory.has_place({**MISSILE, "id": "third", "created": ago(1)}))

    def post(self, **kw):
        return desk._load(self.write_post("missile", status="web", tier="web", created=ago(30), published=ago(30), photo_kind="person",
                                          gate_version=desk.gate_version(), **{**MISSILE, **kw}), {})

    def test_it_passes_every_floor_and_the_topic_lanes(self):
        p = self.post()
        with mock.patch.dict(os.environ, SECRETS), mock.patch.object(qa, "enabled", return_value=False):
            for name in ("threads", "bluesky", "telegram"):
                self.assertEqual(desk.platform_skip(p, name), "", name)
            self.assertEqual(platforms.facebook_skip(p), "")
            self.assertIn("missile", [q["id"] for q, _ in desk.feed_fill_candidates()])

    def test_an_ordinary_story_keeps_the_lanes_and_floors(self):
        p = self.post(weight=4)
        self.assertIn("outside", desk.platform_skip(p, "bluesky"))
        # the Page takes lower scores once it is owed a post, which depends on the hour the tests run
        with mock.patch.object(desk, "facebook_owed", return_value=False):
            self.assertEqual(platforms.facebook_skip(p), "below facebook_min_score")

    def test_the_judge_looks_at_it_and_no_send_goes_before(self):
        p = self.post()
        with mock.patch.object(qa, "enabled", return_value=True), mock.patch.object(qa, "dry", return_value=False), \
                mock.patch.object(qa, "_from", return_value=""):
            self.assertEqual(qa.block(p), "qa gate: not judged yet")
            self.assertTrue(qa.needs_review(p))


if __name__ == "__main__":
    unittest.main()
