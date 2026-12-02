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
