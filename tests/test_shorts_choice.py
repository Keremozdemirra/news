"""Which story becomes the Short (28 Dec 2026). The channel's numbers favour power news, and no Short went out on 24, 26 and 27 December
while stories that name their subject were dropped for a card without a picture."""
import unittest
from unittest import mock

from aidaily import desk, shorts
from test_platforms import Env, post


class Choice(Env):
    def setUp(self):
        super().setUp()
        for p in (mock.patch.object(shorts, "facts", return_value=["x"]), mock.patch("aidaily.videodesk.pick", return_value=None),
                  mock.patch.dict(desk.CONFIG["growth"], {"qa_gate": False, "shorts_own_element": False, "shorts_need_consequence": False})):
            p.start()
            self.addCleanup(p.stop)

    def story(self, id, headline, score=9, **kw):
        self.stored(post(id=id, headlines=[headline], score=score, status="web", tier="web", published=desk.now().isoformat(),
                         created=desk.now().isoformat(), **kw))

    def ids(self):
        return [p["id"] for p in shorts.candidates()]

    def test_power_news_goes_before_a_higher_scored_company_item_and_nothing_is_dropped(self):
        self.story("product", "Acme puts a new phone on sale", score=10, layout="photo", photo_kind="person")
        self.story("war", "Russia fires missiles at the capital", score=8.9, layout="photo", photo_kind="person")
        self.assertEqual(self.ids(), ["war", "product"])

    def test_a_company_deal_is_not_a_strike(self):
        self.assertFalse(shorts.power(post(headlines=["Amazon strikes deal with an AI agent maker"], topic="Business")))
        self.assertTrue(shorts.power(post(headlines=["Israel strikes targets in Lebanon"], topic="Business")))
        self.assertTrue(shorts.power(post(headlines=["A quiet announcement"], topic="Politics")))

    def test_a_card_without_a_picture_stays_a_candidate_when_the_story_names_its_subject(self):
        bare = {"layout": "type", "photo_file": "", "person": "", "company": ""}
        self.story("named", "SoftBank puts its energy listing on hold", **dict(bare, company="SoftBank"))
        self.story("unnamed", "A supplier reports a new fault", **bare)
        self.assertEqual(self.ids(), ["named"])

    def test_any_other_fault_still_keeps_it_out(self):
        self.story("sport", "Russia wins the final", layout="type", photo_file="", topic="Sport", score=9)
        self.assertEqual(self.ids(), [])

    def test_the_windows_are_utc_and_two_lie_in_berlin_14_to_23(self):
        from zoneinfo import ZoneInfo
        inside = 0
        for a, b in desk.CONFIG["growth"]["shorts_windows"]:
            start = desk.datetime(2026, 12, 28, a % 24, tzinfo=desk.timezone.utc).astimezone(ZoneInfo("Europe/Berlin")).hour
            inside += 14 <= start and start + (b - a) <= 23
        self.assertGreaterEqual(inside, 2)


if __name__ == "__main__":
    unittest.main()
