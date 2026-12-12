import unittest
from datetime import datetime, timezone
from unittest import mock

from aidaily import desk
from aidaily import voiceplan as VP

UTC = timezone.utc


def at(h):
    return datetime(2026, 12, 8, h, 0, tzinfo=UTC)


BIG = {"id": "big", "topic": "Politics", "score": 9.5, "person": "A Senator", "headlines": ["Senator resigns after attack on policy"],
       "dek": "She told the Senate \"this is not the way to govern a country\" on Tuesday.", "body": "x" * 500 + " $3 billion and 20% more.", "company": ""}
MID = {"id": "mid", "topic": "Business", "score": 7.0, "headlines": ["Company opens shop"], "dek": "A shop opened.", "body": "Short.", "company": "Acme"}
NICHE = {"id": "niche", "topic": "Culture", "score": 6.0, "headlines": ["A festival begins"], "dek": "It begins.", "body": ""}


class Score(unittest.TestCase):
    def test_a_big_political_story_told_through_a_person_outscores_a_niche_one(self):
        big, parts = VP.score(BIG, 6)
        self.assertGreater(big, VP.score(MID, 6)[0])
        self.assertGreater(VP.score(MID, 6)[0], VP.score(NICHE, 6)[0])
        for name in ("importance", "breaking", "people", "quotes", "complexity", "audience"):
            self.assertIn(name, parts)                               # every reason is in the record

    def test_one_picture_held_long_is_penalised(self):
        self.assertLess(VP.score(BIG, 1)[0], VP.score(BIG, 6)[0] - 2)
        self.assertLess(VP.score(BIG, 2)[0], VP.score(BIG, 6)[0])
        self.assertEqual(VP.score(BIG, 6)[0], VP.score(BIG, None)[0])


class Decide(unittest.TestCase):
    def setUp(self):
        p = mock.patch.object(VP, "cap", return_value=2)
        p.start()
        self.addCleanup(p.stop)
        # the selector's own rules, with the owner's spend switch off; the switch has its own test below
        g = mock.patch.dict(desk.CONFIG, {"growth": {**desk.CONFIG.get("growth", {}), "shorts_voice_spend": False}})
        g.start()
        self.addCleanup(g.stop)

    def test_with_the_spend_switch_every_short_takes_the_voice_until_the_day_cap(self):
        """Owner, 11 Dec 2026: use the paid voice to the end of the credits, the free narration after."""
        with mock.patch.dict(desk.CONFIG, {"growth": {**desk.CONFIG.get("growth", {}), "shorts_voice_spend": True}}):
            self.assertTrue(VP.decide(NICHE, 6, 0, at(10), [BIG, MID, NICHE])["voiced"])
            self.assertFalse(VP.decide(NICHE, 6, 2, at(10), [BIG])["voiced"])     # cap 2 here: used up

    def test_the_top_story_of_the_day_takes_a_voice_and_a_low_one_goes_silent(self):
        pool = [BIG, MID, NICHE]
        self.assertTrue(VP.decide(BIG, 6, 0, at(10), pool)["voiced"])
        low = VP.decide(NICHE, 6, 0, at(10), pool)
        self.assertFalse(low["voiced"])
        self.assertIn("threshold", low["why"])

    def test_the_voice_is_kept_for_the_bigger_story_still_to_come(self):
        pool = [BIG, dict(BIG, id="big2", score=9.0), dict(BIG, id="big3", score=8.8)]
        mid_big = dict(BIG, id="mid-big", score=8.5)
        d = VP.decide(mid_big, 6, 0, at(9), pool + [mid_big])
        self.assertFalse(d["voiced"])                                 # three bigger stories for two voices
        self.assertIn("bigger", d["why"])

    def test_the_threshold_rises_with_each_voice_used(self):
        a = VP.decide(BIG, 6, 0, at(10), [BIG])
        b = VP.decide(BIG, 6, 1, at(10), [BIG])
        self.assertGreater(b["threshold"], a["threshold"])
        self.assertEqual(a["threshold"], VP.BASE)
        self.assertEqual(b["threshold"], VP.BASE + VP.RISE)

    def test_the_second_voice_needs_a_bigger_story_than_the_first(self):
        story = dict(BIG, score=7.2, dek="She spoke on Tuesday.", headlines=["Senator resigns"])
        s = VP.score(story, 6)[0]
        self.assertLess(s, VP.BASE + VP.RISE)
        self.assertGreaterEqual(s, VP.BASE)
        self.assertTrue(VP.decide(story, 6, 0, at(10), [story])["voiced"])
        self.assertFalse(VP.decide(story, 6, 1, at(10), [story])["voiced"])

    def test_after_the_day_s_voices_are_used_everything_is_silent(self):
        d = VP.decide(BIG, 6, 2, at(10), [BIG])
        self.assertFalse(d["voiced"])
        self.assertIn("used", d["why"])

    def test_end_of_day_with_voices_left_the_next_good_story_takes_one(self):
        good = dict(BIG, id="good", score=8.0, topic="Business", company="Acme", person="", dek="A thing.", headlines=["Company opens shop"], body="y" * 300)
        pool = [BIG, good]
        self.assertFalse(VP.decide(good, 6, 0, at(12), pool)["voiced"])         # midday: under the threshold
        late = VP.decide(good, 6, 0, at(19), pool)
        self.assertTrue(late["voiced"], late)
        self.assertEqual(late["threshold"], VP.FLOOR)
        self.assertTrue(late["late"])

    def test_late_but_a_poor_story_still_goes_silent(self):
        self.assertFalse(VP.decide(NICHE, 1, 0, at(20), [NICHE])["voiced"])      # one picture held long: under even the floor

    def test_the_record_explains_itself(self):
        d = VP.decide(BIG, 6, 0, at(10), [BIG])
        for k in ("voiced", "score", "parts", "threshold", "left", "rank", "why"):
            self.assertIn(k, d)


class Pool(unittest.TestCase):
    def test_today_s_candidates_exclude_sport_and_old_stories(self):
        rows = [dict(BIG, status="published", published="2026-12-08T07:00:00+00:00"), dict(MID, status="web", published="2026-12-08T08:00:00+00:00"),
                dict(NICHE, id="sp", topic="Sport", status="published", published="2026-12-08T08:00:00+00:00"),
                dict(NICHE, id="old", status="published", published="2026-12-05T08:00:00+00:00")]
        with mock.patch.object(desk, "posts", return_value=[(p, None) for p in rows]):
            self.assertEqual([p["id"] for p in VP.pool(at(12))], ["big", "mid"])


if __name__ == "__main__":
    unittest.main()
