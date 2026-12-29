"""The offline photo pool (E045): a manifest every entry of which carries its photo_meta and a free licence, a size
budget, and a picker that stays behind its switch and never repeats a file."""
import json
import unittest
from datetime import datetime, timezone
from unittest import mock

from aidaily import entities, feedlayouts, photopool, scenes

DATA = photopool.load()
FAKE = {
    "beats": {"energy": {"match": r"\b(refiner(?:y|ies)|crude|oil|lng)\b"}},
    "photos": [
        {"file": "Refinery A.jpg", "path": "energy/a.jpg", "beat": "energy", "kind": "scene", "alt": "A refinery",
         "photo_meta": {"creator": "A. Author", "licence": "CC BY 4.0", "file_page": "https://x/A", "title": "Refinery A.jpg"}},
        {"file": "Refinery B.jpg", "path": "energy/b.jpg", "beat": "energy", "kind": "scene", "alt": "Another refinery",
         "photo_meta": {"creator": "B. Author", "licence": "CC0", "file_page": "https://x/B", "title": "Refinery B.jpg"}},
        {"file": "Acme HQ.jpg", "path": "hq/acme.jpg", "beat": "hq", "kind": "hq", "company": "Acme", "alt": "Acme's head office",
         "photo_meta": {"creator": "C. Author", "licence": "Public domain", "file_page": "https://x/C", "title": "Acme HQ.jpg"}},
    ]}


class Manifest(unittest.TestCase):
    def test_every_photo_has_meta_a_free_licence_and_a_file(self):
        for i in DATA["photos"]:
            m = i["photo_meta"]
            self.assertTrue(all(m.get(k) for k in ("creator", "licence", "file_page", "title")), i["file"])
            self.assertRegex(m["licence"], entities.OK_LICENCES, i["file"])
            self.assertTrue(m["file_page"].startswith("https://commons.wikimedia.org/wiki/File:"), i["file"])
            self.assertTrue((photopool.DIR / i["path"]).is_file(), i["file"])
            self.assertIn(i["beat"], list(DATA["beats"]) + ["hq"], i["file"])

    def test_no_file_twice_and_the_pool_stays_under_the_size_budget(self):
        files = [i["file"] for i in DATA["photos"]]
        self.assertEqual(len(files), len(set(files)))
        total = sum(p.stat().st_size for p in photopool.DIR.rglob("*") if p.is_file())
        self.assertLess(total, 40 * 1024 * 1024)

    def test_no_pool_file_is_retired(self):
        retired = set(scenes.load().get("retired", []))
        self.assertFalse(retired & {i["file"] for i in DATA["photos"]})


class Picker(unittest.TestCase):
    def setUp(self):
        self.exists = mock.patch("pathlib.Path.exists", return_value=True)
        self.exists.start()
        # the fake head office counts as one a reader knows; the rule itself is tested in test_recognisable
        self.known = mock.patch.object(entities, "recognisable", return_value=True)
        self.known.start()

    def tearDown(self):
        self.exists.stop()
        self.known.stop()

    def test_switch_off_leaves_the_scene_picker_unchanged(self):
        with mock.patch.object(photopool, "enabled", return_value=False), mock.patch.object(photopool, "load", return_value=FAKE):
            self.assertEqual(scenes.photo("Oil refinery outage lifts crude", "Economy", set(), fetch=True, data={
                "sport": [], "rules": [], "topics": {}, "retired": []}), (None, "", "", ""))

    def test_switch_on_fills_in_when_no_scene_fits(self):
        # a beat is a reason to look, never to print (audit 2026-12-01): only a photo of what the headline names fills in
        empty = {"sport": [], "rules": [], "topics": {}, "retired": []}
        with mock.patch.object(photopool, "enabled", return_value=True), mock.patch.object(photopool, "load", return_value=FAKE):
            self.assertEqual(scenes.photo("Oil refinery outage lifts crude, LNG", "Economy", set(), fetch=True, data=empty)[2], "")
            p, credit, file_, alt = scenes.photo("Acme refinery outage lifts crude, LNG", "Business", set(), fetch=True, data=empty)
        self.assertEqual(file_, "Acme HQ.jpg")
        self.assertRegex(credit, r"^Photo: \w\. Author, (CC BY 4\.0|CC0|Public domain), via Wikimedia Commons$")

    def test_batch_and_recent_files_are_skipped(self):
        now = datetime.now(timezone.utc).isoformat()
        r = photopool.pick("Refinery fire lifts crude oil", "Economy", set(), {"Refinery A.jpg": now}, batch={"Refinery B.jpg"}, data=FAKE)
        self.assertEqual(r, (None, "", "", ""))

    def test_company_premises_only_when_the_headline_names_the_company(self):
        r = photopool.pick("Acme beats forecasts", "Business", set(), data=FAKE)
        self.assertEqual(r[2], "Acme HQ.jpg")
        r = photopool.pick("Acmeville council backs plan", "Business", set(), data=FAKE)
        self.assertEqual(r[2], "")

    def test_sport_and_unrelated_topics_get_nothing(self):
        self.assertEqual(photopool.pick("Refinery fire lifts crude oil", "Sport", set(), data=FAKE)[2], "")
        self.assertEqual(photopool.pick("Refinery fire lifts crude oil", "Culture", set(), data=FAKE)[2], "")

    def test_a_beat_photo_is_high_only_for_an_article_about_the_beat(self):
        item = FAKE["photos"][0]
        self.assertTrue(photopool.fits(item, "Refinery fire lifts crude oil", "Refinery fire lifts crude oil", FAKE))
        self.assertFalse(photopool.fits(item, "Chipmaker raises guidance", "Chipmaker raises guidance", FAKE))


if __name__ == "__main__":
    unittest.main()
