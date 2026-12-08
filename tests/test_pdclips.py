import unittest

from aidaily import broll, pdclips


class Tier(unittest.TestCase):
    def test_every_listed_clip_passes_the_rules_and_names_its_licence_and_source(self):
        import json
        for c in json.loads(pdclips.DATA.read_text())["clips"]:
            self.assertEqual(pdclips.problems(c), [], c["id"])
            self.assertTrue(c["terms"].startswith("https://www.nasa.gov/"))
            self.assertIn("not subject to copyright", c["licence"])
            self.assertFalse(c["people"])

    def test_a_clip_with_a_person_a_company_source_or_no_licence_is_refused(self):
        ok = pdclips.clips(on=True)[0]
        self.assertTrue(pdclips.problems(dict(ok, people=True)))
        self.assertTrue(pdclips.problems(dict(ok, source="spacex")))
        self.assertTrue(pdclips.problems({k: v for k, v in ok.items() if k != "licence"}))
        self.assertTrue(pdclips.problems(dict(ok, url="http://images-assets.nasa.gov/x.mp4")))

    def test_the_switch_turns_the_tier_off(self):
        self.assertEqual(pdclips.clips(on=False), [])
        self.assertTrue(pdclips.clips(on=True))

    def test_the_library_gains_the_tier_and_a_storm_headline_gets_real_footage(self):
        ids = {c["id"] for c in broll.load()["clips"]}
        self.assertTrue({"iss-hurricane-erin", "gpm-hurricane-season"} <= ids)
        clip = broll.pick("Hurricane Erin batters the Carolinas as flooding spreads", seed="x")
        self.assertEqual(clip["source"], "nasa")
        self.assertRegex(broll.credit(clip), r"^Archive footage from before this event\. Video: NASA.*, public domain, via NASA$")
        self.assertIsNone(broll.pick("Stocks finish their strongest Thanksgiving week since 2008"))
        self.assertIsNone(broll.pick("Hurricane batters Jamaica as flooding spreads"))   # a storm with no name the clip carries: no clip

    def test_a_headline_about_a_chinese_station_gets_no_nasa_footage(self):
        self.assertIsNone(broll.pick("Pakistan's astronaut returns to Earth from China's space station"))


if __name__ == "__main__":
    unittest.main()
