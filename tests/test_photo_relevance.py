"""Wrong photos found in live QA on 2026-11-30: each case is a post that ran with a photo of another country,
sport or subject (qa-2026-11-30/handoff.md item 1)."""
import unittest
from unittest import mock

from aidaily import entities, photopool, relevance, scenes

CASES = [
    # (story text, file, kind, topic)
    ("Spain election survey shows PP and Vox likely to win a majority",
     "Palace of Westminster Victoria Tower Gardens South 2020.jpg", "scene", "Politics"),
    ("Spain's People's Party and Vox beat Sánchez's Socialists in election", "UK Polling Booth 2011.JPG", "scene", "Politics"),
    ("World Athletics names Sawe's London Marathon run its moment of the year",
     "Yemisi Magdalena Ogunleye in 2024 World Athletics Indoor Championships.jpg", "company", "Sport"),
    ("Camille Rast wins Killington World Cup slalom, Shiffrin finishes third", "Soccer goal low angle.jpg", "place", "Sport"),
    ("England beat Australia by seven runs to win T20 series cricket",
     "Public Right of Way Sign, West Berksire, England, United Kingdom.jpg", "company", "Sport"),
    ("Raphinha scores three as Barcelona beat Deportivo 5-1 in the football league",
     "Barcelona Cathedral Interior - Severus of Barcelona by Bartolomé Ordóñez 1519.jpg", "company", "Sport"),
]


class Rejected(unittest.TestCase):
    def test_each_live_case_is_a_reject(self):
        for text, file_, kind, topic in CASES:
            with self.subTest(file=file_):
                self.assertTrue(relevance.problem(file_, text, kind, topic, headline=text))

    def test_a_country_mismatch_is_always_a_reject(self):
        # even for a scene the vetted list holds, and whatever the kind but a person's own photo
        for kind in ("scene", "company", "place"):
            self.assertTrue(relevance.problem("UK Polling Booth 2011.JPG", "Spain votes in a general election", kind, "Politics"))
        self.assertEqual(relevance.problem("UK Polling Booth 2011.JPG", "Britain votes in a general election", "scene", "Politics"), "")


class Accepted(unittest.TestCase):
    def test_matching_photos_pass(self):
        self.assertEqual(relevance.problem("Camp Nou stadium.jpg", "Barcelona beat Deportivo 5-1 in football", "place", "Sport"), "")
        self.assertEqual(relevance.problem("Killington Resort ski slope.jpg", "Rast wins Killington slalom", "place", "Sport"), "")
        self.assertEqual(relevance.problem("Lord's Cricket Ground.jpg", "England beat Australia in the T20 cricket", "company", "Sport"), "")
        self.assertEqual(relevance.problem("Oil refinery at dusk.jpg", "Refinery outage lifts crude", "scene", "Economy"), "")


class Defects(unittest.TestCase):
    """10 Dec 2026: a chipped marble window frame led the site on a House vote to ban Chinese cars."""
    HOUSE = "US House votes to ban Chinese cars for 15 years"

    def test_a_defect_or_works_at_the_place_is_not_the_place(self):
        for f in ("Capitol Building Stone Damage (15401397061).jpg", "Cracked Stone on Capitol Building (13699969694).jpg",
                  "2025 construction Eccles Federal Reserve Building Washington DC 2025-12-17 13-01-38 1.jpg"):
            for kind in ("place", "company"):
                self.assertIn("the story does not mention", relevance.problem(f, self.HOUSE, kind, "Politics", venue="United States Capitol"), f)

    def test_a_story_about_it_keeps_the_photo(self):
        self.assertEqual(relevance.problem("Capitol Building Stone Damage (1).jpg", "Storm damaged the Capitol", "place", "Politics"), "")
        # another kind of damage in the story does not excuse it
        self.assertTrue(relevance.problem("Cracked Stone on Capitol Building.jpg", "Storm damaged the Capitol", "place", "Politics"))

    def test_an_ordinary_view_passes(self):
        for f in ("United States Capitol west front.jpg", "Bank of Canada building (8348999282).jpg", "Palace of Westminster 2012-09-01.jpg"):
            self.assertEqual(entities.defect(f, self.HOUSE), "")

    def test_the_checked_views_come_first_and_pass_every_title_rule(self):
        with mock.patch.object(entities, "venue_entity", return_value=(None, {})):
            for name, want in (("U.S. Capitol", entities.CAPITOL), ("United States Senate", entities.CAPITOL), ("the Federal Reserve", entities.FED)):
                self.assertEqual(entities.candidates(name, venue=True), list(want))
            self.assertEqual(entities.candidates("Texas State Capitol", venue=True), [])
        for f in entities.CAPITOL + entities.FED:
            for rx in (entities.NOT_PHOTO, entities.NATURE, entities.ART, entities.EVENT, entities.CROWD):
                self.assertIsNone(rx.search(f), f)
            self.assertEqual(relevance.problem(f, self.HOUSE, "place", "Politics", venue="United States Capitol"), "", f)

    def test_a_checked_view_passes_when_the_story_names_only_another_country(self):
        story = "Senate questions Nvidia's chief over sales to China"
        for f in entities.CAPITOL:
            self.assertEqual(relevance.problem(f, story, "place", "Politics", venue="United States Senate"), "", f)
        self.assertTrue(relevance.problem(entities.CAPITOL[8], story, "place", "Politics", venue="Great Hall of the People"))

    def test_the_picker_passes_over_it(self):
        bad, good = "Capitol Building Stone Damage (1).jpg", "United States Capitol west front.jpg"
        info = {"width": 3000, "height": 2000, "extmetadata": {"DateTimeOriginal": {"value": "2024-05-01"}}}
        with mock.patch.object(entities, "candidates", return_value=[bad, good]), mock.patch.object(entities, "never_use", return_value=set()), \
                mock.patch.object(entities, "_commons_info", return_value=info), mock.patch.object(entities, "photo_ok", return_value=(True, "Photo: x")), \
                mock.patch.object(entities, "edited_composite", return_value=False), mock.patch.object(entities, "derivative_blocked", return_value=False), \
                mock.patch.object(entities, "shows_person", return_value=False), mock.patch.object(entities, "_strongest", side_effect=lambda p, *_: p[0]), \
                mock.patch.object(entities, "recognisable", return_value=True):
            got = entities.fresh_photo([("United States Capitol", False, None, "venue")], set(), allow=self.HOUSE)
        self.assertEqual(got[2], good)


class Pickers(unittest.TestCase):
    DATA = {"sport": [], "topics": {}, "retired": [], "rules": []}

    def test_scene_picker_skips_a_scene_of_another_country(self):
        data = {"sport": [], "topics": {"Politics": [{"file": "UK Polling Booth 2011.JPG", "alt": "A UK polling booth"}]},
                "retired": [], "rules": []}
        info = {"width": 2000, "url": "x", "thumburl": "x", "extmetadata": {}}
        with mock.patch.object(entities, "_commons_info", return_value=info), mock.patch.object(
                entities, "photo_ok", return_value=(True, "Photo: A, CC0, via Wikimedia Commons")), mock.patch.object(
                entities, "_get", return_value=b"x"), mock.patch("pathlib.Path.write_bytes"), mock.patch.object(
                relevance, "enabled", return_value=True), mock.patch.object(photopool, "enabled", return_value=False):
            got = scenes.photo("Spain's People's Party and Vox win the election", "Politics", set(), data=data, fetch=True)
        self.assertEqual(got[2], "")

    def test_pool_skips_a_photo_of_another_country(self):
        pool = {"beats": {"energy": {"match": r"\b(refiner(?:y|ies)|crude|oil)\b"}},
                "photos": [{"file": "Moscow Oil Refinery, 2012 05.jpg", "path": "energy/m.jpg", "beat": "energy", "kind": "scene",
                            "alt": "A refinery", "photo_meta": {"creator": "A", "licence": "CC0", "file_page": "x", "title": "t"}}]}
        with mock.patch("pathlib.Path.exists", return_value=True), mock.patch.object(relevance, "enabled", return_value=True):
            self.assertEqual(photopool.pick("Nigeria refinery lifts crude oil output", "Economy", set(), data=pool)[2], "")
            self.assertEqual(photopool.pick("Moscow refinery fire lifts crude oil in Russia", "Economy", set(), data=pool)[2],
                             "Moscow Oil Refinery, 2012 05.jpg")


class Industry(unittest.TestCase):
    """Samsung/Maxell cover, 1 Dec 2026: a Kazakh steel converter hall on a phone-import story."""
    STORY = "US trade panel orders import limits on some Samsung phones over Maxell patent"

    def test_a_plant_the_story_never_mentions_is_rejected_in_any_script(self):
        for f in ("Конвертерный цех Qarmet.jpg", "Stahlwerk Duisburg.jpg", "Steel mill at night.jpg"):
            for kind in ("place", "scene"):
                self.assertIn("heavy industry", relevance.problem(f, self.STORY, kind, "Business"), f)

    def test_a_plant_is_fine_when_the_story_is_about_industry_or_names_it(self):
        self.assertEqual(relevance.problem("Steel mill at night.jpg", "Steel output falls as mills cut shifts", "scene", "Economy"), "")
        self.assertEqual(relevance.problem("Qarmet steel plant.jpg", "Qarmet raises steel prices", "place", "Business"), "")
        self.assertEqual(relevance.problem("Samsung semiconductor plant.jpg", self.STORY, "company", "Business"), "")


if __name__ == "__main__":
    unittest.main()
