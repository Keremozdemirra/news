"""A strong story without a picture reaches no channel: the lookups that left it bare (28 December), and the line that says why."""
import unittest
from pathlib import Path
from unittest import mock

from aidaily import covers, desk, entities as E, photoeye, scenes


class Brand(unittest.TestCase):
    CATS = {"Hynix": (["Hynix logo old 1999.jpg"], ["Hynix memory products", "LG Semiconductor"]),
            "Hynix memory products": (["SK Hynix DDR5 form factors.jpg", "Hynix H5PS5162FFA.jpg",
                                       "SK Hynix advertisement.jpg", "SK Hynix engineer speaking.jpg"], []),
            "LG Semiconductor": ([], [])}

    def test_only_files_of_its_own_category_that_carry_its_name(self):
        claims = {"P373": [{"mainsnak": {"datavalue": {"value": "Hynix"}}}]}
        with mock.patch.object(E, "company_for_story_id", return_value=("Q1", "SK Hynix", claims, set())), \
                mock.patch.object(E, "_category", side_effect=lambda c: self.CATS[c]):
            self.assertEqual(E.fallback_files("SK hynix", "brand"), ["SK Hynix DDR5 form factors.jpg"])   # not "Hynix ...", nor its staff

    def ask(self, score, yes, head="SK hynix starts mass output of a memory chip"):
        post = {"headlines": [head], "company": "SK hynix", "topic": "Tech", "score": score}

        def fresh(subjects, used, **kw):
            if subjects[0][3:] == ("brand",) and "SK Hynix memory module.jpg" not in used:
                return Path("img.jpg"), "Photo: A, CC BY 4.0, via Wikimedia Commons", "SK Hynix memory module.jpg"
            return None, "", ""

        with mock.patch.object(E, "fresh_photo", side_effect=fresh), mock.patch.object(photoeye, "approves", return_value=yes), \
                mock.patch.object(photoeye, "refuses", return_value=""), \
                mock.patch.object(scenes, "photo", return_value=(None, "", "", "")):
            return covers.cover_photo(post)

    def test_a_strong_story_takes_it_only_after_a_look_said_yes(self):
        self.assertEqual(self.ask(9.6, True)[2:], ("SK Hynix memory module.jpg", "company"))
        self.assertIsNone(self.ask(9.6, False))
        self.assertIsNone(self.ask(8.0, True))

    def test_a_product_the_story_is_not_about_is_passed_over(self):
        self.assertIsNone(self.ask(9.6, True, head="SK hynix says shoppers' card details may be exposed"))

    def test_the_cover_lookup_uses_the_storys_own_countries(self):
        E.HOME["groups"] = frozenset({"left over from another story"})
        self.ask(8.0, True)
        self.assertNotIn("left over from another story", E.HOME["groups"])


class Why(unittest.TestCase):
    def test_the_reason_says_what_happened(self):
        self.assertIn("no candidate", desk.why_no_picture({"_visual": "none"}, {}))
        s = {"_passed_over": [("x", "a.jpg", "too old"), ("x", "b.jpg", "too old"), ("x", "", "lookup failed: SearchBusy")]}
        self.assertEqual(desk.why_no_picture({"_visual": "none"}, s),
                         "candidates passed over: too old 2, lookup failed: SearchBusy 1")
        self.assertIn("visual gate", desk.why_no_picture({"_visual": "photo"}, {}))
        self.assertIn("48 h", desk.why_no_picture({"_visual": "none"}, {"_no_photo": True}))




class Bodies(unittest.TestCase):
    def test_a_body_every_country_has_is_not_asked_by_its_bare_name(self):
        from aidaily import leaders
        story = {"headline": "Thailand's Supreme Court suspends 25 senators", "orgs": ["Supreme Court", "Senate"],
                 "dek": "The Senate loses members.", "topic": "Politics"}
        self.assertEqual(leaders.more_subjects(story, story["headline"], ""), [])




class Redo(unittest.TestCase):
    def setUp(self):
        import tempfile, json
        self.tmp = Path(tempfile.mkdtemp())
        for d in ("state", "queue/a", "media/a"):
            (self.tmp / d).mkdir(parents=True)
        (self.tmp / "queue/a/post.json").write_text(json.dumps({"id": "a", "photo_file": "Old.jpg"}))
        (self.tmp / "media/a/card.jpg").write_bytes(b"x")
        (self.tmp / "state/redo-pictures.json").write_text(json.dumps({"a": {"file": "New.jpg", "kind": "place"}}))
        for name in ("state", "queue", "media"):
            patch = mock.patch.object(desk, name.upper(), self.tmp / name)
            patch.start()
            self.addCleanup(patch.stop)

    def redo(self, licensed, swapped):
        with mock.patch.object(E, "_commons_info", return_value={}), mock.patch.object(E, "photo_ok", return_value=(licensed, "c")), \
                mock.patch.object(E, "download_photo"), mock.patch.object(desk, "swap_photo", return_value=swapped) as swap:
            done = desk.redo_pictures()
        return done, swap.call_count, desk._load(self.tmp / "state/redo-pictures.json", {})

    def test_a_redrawn_post_leaves_the_list(self):
        self.assertEqual(self.redo(True, True), (["a"], 1, {}))

    def test_an_unlicensed_file_is_never_drawn_and_the_row_ends_after_three_tries(self):
        self.assertEqual(self.redo(False, True)[:2], ([], 0))
        self.redo(False, True)
        self.assertEqual(self.redo(False, True)[2], {})




class Old(unittest.TestCase):
    def test_a_painting_from_before_1800_is_too_old(self):
        info = {"extmetadata": {"DateTimeOriginal": {"value": "circa 1790"}}, "width": 3000, "height": 4000}
        E.TRACE = []
        self.addCleanup(setattr, E, "TRACE", None)
        with mock.patch.object(E, "candidates", return_value=["Portrait of John Williams.jpg"]), \
                mock.patch.object(E, "_commons_info", return_value=info), mock.patch.object(E, "photo_ok", return_value=(True, "c")), \
                mock.patch.object(E, "derivative_blocked", return_value=False), mock.patch.object(E, "look_ahead"):
            self.assertEqual(E.fresh_photo([("John Williams", True, None)], set())[2], "")
        self.assertIn("too old", [why for _, _, why in E.TRACE])


if __name__ == "__main__":
    unittest.main()
