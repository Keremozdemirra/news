"""A namesake's premises never stand for the story's company (8 Dec 2026, 2026-12-08-0707-1): Woolworths Group is Australian, the
picker ran "Woolworths Johannesburg.jpg" of the South African Woolworths Holdings, and it opened the Short."""
import unittest
from unittest import mock

from aidaily import entities as E, homeland, templates as T
from test_photo_yield import Net, info, item


def country(net, qid, label, description="country"):
    net.add(item(qid, label), description=description)


class StoryHome(unittest.TestCase):
    STORY = {"headline": "Woolworths shuts online shopping after second cyberattack in days", "dek": "Everyday Rewards members were told.",
             "company": "Woolworths", "orgs": ["Woolworths", "Milkrun", "Big W"],
             "sources": ["The Straits Times", "The Guardian", "The Sydney Morning Herald"],
             "links": ["https://www.smh.com.au/business/x"]}

    def test_a_currency_a_market_and_a_loyalty_scheme_name_a_country(self):
        self.assertEqual(homeland.text_groups("Shares rose A$1.20 on the ASX"), {"australia"})
        self.assertIn("india", homeland.text_groups("Sensex falls, rupee weakens"))
        self.assertIn("australia", homeland.story_home({"dek": "Everyday Rewards members"}))

    def test_newsrooms_and_addresses_name_a_country(self):
        got = homeland.source_groups(self.STORY)
        self.assertEqual(got, {"singapore", "uk", "australia"})
        self.assertEqual(homeland.source_groups({"links": ["https://example.co.za/a"]}), {"south_africa"})

    def test_the_woolworths_story_is_australian_among_others(self):
        self.assertIn("australia", homeland.story_home(self.STORY))


class Pictures(unittest.TestCase):
    def test_title_categories_and_gps_say_where_a_picture_is(self):
        self.assertEqual(homeland.picture_groups("Woolworths Johannesburg.jpg"), {"south_africa"})
        self.assertEqual(homeland.picture_groups("Store.jpg", "Retail in Cape Town"), {"south_africa"})
        gps = {"extmetadata": {"GPSLatitude": {"value": "-26.2"}, "GPSLongitude": {"value": "28.0"}}}
        self.assertIn("south_africa", homeland.picture_groups("Store.jpg", "", gps))
        gps = {"extmetadata": {"GPSLatitude": {"value": "40.76"}, "GPSLongitude": {"value": "-73.97"}}}
        self.assertEqual(homeland.picture_groups("Tower.jpg", "", gps), {"us"})

    def test_another_country_is_refused_and_an_unknown_one_is_not(self):
        self.assertTrue(homeland.wrong_country("Woolworths Johannesburg.jpg", "", None, {"australia"}))
        self.assertEqual(homeland.wrong_country("Woolworths Johannesburg.jpg", "", None, {"south_africa"}), "")
        self.assertEqual(homeland.wrong_country("Woolworths HQ.jpg", "", None, {"australia"}), "")   # names no country
        self.assertEqual(homeland.wrong_country("Woolworths Johannesburg.jpg", "", None, set()), "")  # the story has none
        gps = {"extmetadata": {"GPSLatitude": {"value": "-33.8"}, "GPSLongitude": {"value": "151.2"}}}
        self.assertEqual(homeland.wrong_country("Woolworths store.jpg", "", gps, {"australia"}), "")
        self.assertTrue(homeland.wrong_country("Woolworths store.jpg", "", gps, {"uk"}))

    def test_trump_tower_in_manhattan_is_not_a_tower_in_hanoi(self):
        self.assertTrue(homeland.wrong_country("Trump Tower December 2024.jpg", "Trump Tower (Manhattan) New York City", None, {"vietnam"}))


class Entities(unittest.TestCase):
    def setUp(self):
        self.net = Net()
        for q, label in (("Q408", "Australia"), ("Q258", "South Africa"), ("Q145", "United Kingdom")):
            country(self.net, q, label)
        self.net.add(item("Q607272", "Woolworths Group", P31=["Q4830453"], P17="Q408", P373="Woolworths Group"),
                     hit_for=["woolworths"], description="Australian retail company")
        self.net.add(item("Q8033997", "Woolworths", P31=["Q4830453"], P17="Q258", P373="Woolworths Holdings"),
                     hit_for=["woolworths"], description="South African retail company")
        self.net.add(item("Q958479", "Woolworths Group", P17="Q145", P576="2009"), hit_for=["woolworths"],
                     description="British retail company (1909–2009)")
        self.net.add(item("Q109361685", "Woolworths", P17="Q408"), hit_for=["woolworths"], description="Australian website for ordering groceries")
        p = mock.patch.object(E, "_get", self.net)
        p.start()
        self.addCleanup(p.stop)
        E._GROUPS.clear()

    def test_the_story_home_picks_the_company_among_namesakes(self):
        label, claims, groups = E.company_for_story("Woolworths", {"australia"})
        self.assertEqual((label, groups), ("Woolworths Group", {"australia"}))
        label, _, groups = E.company_for_story("Woolworths", {"south_africa"})
        self.assertEqual((label, groups), ("Woolworths", {"south_africa"}))

    def test_no_candidate_of_the_home_falls_back_to_the_old_lookup(self):
        label, _, groups = E.company_for_story("Woolworths", {"brazil"})
        self.assertEqual(groups, {"south_africa"})   # as before: the exact label
        self.assertEqual(E.company_for_story("Woolworths", set())[2], {"south_africa"})

    def test_the_premises_come_from_the_right_companys_category(self):
        self.net.cats["Woolworths Group"] = ([], ["Woolworths Group headquarters"])
        self.net.cats["Woolworths Group headquarters"] = (["Bella Vista campus.jpg"], [])
        self.net.cats["Woolworths Holdings"] = ([], ["Woolworths Holdings headquarters"])
        self.net.cats["Woolworths Holdings headquarters"] = (["Cape Town head office.jpg"], [])
        E.HOME["groups"] = frozenset({"australia"})
        self.addCleanup(E.HOME.update, groups=frozenset())
        self.assertEqual(E.fallback_files("Woolworths", "hq"), ["Bella Vista campus.jpg"])


class OwnPremises(unittest.TestCase):
    """A picture in the own category of the verified company is that company, abroad or not (Nvidia's Toronto office)."""

    def setUp(self):
        self.net = Net()
        self.net.add(item("Q9", "Nvidia", P31=["Q4830453"], P17="Q30", P373="Nvidia"), description="American technology company")
        self.net.add(item("Q30", "United States"), description="country")
        self.net.cats["Nvidia"] = ([], ["Nvidia offices"])
        self.net.cats["Nvidia offices"] = (["NVIDIATorontoOffice.jpg", "Nvidia Santa Clara.jpg"], [])
        p = mock.patch.object(E, "_get", self.net)
        p.start()
        self.addCleanup(p.stop)
        E._GROUPS.clear()
        E.OWN.clear()
        E.ELIGIBLE.clear()
        self.addCleanup(E.OWN.clear)
        T._COMPANY_HOME.clear()
        T.USED, T.LAST, T.BATCH = set(), {}, set()
        T._FB_UNTIL[0] = 1e12

    def test_the_only_company_of_the_name_owns_its_files_in_every_country(self):
        E.HOME["groups"] = frozenset({"singapore"})
        self.addCleanup(E.HOME.update, groups=frozenset())
        self.assertEqual(E.fallback_files("Nvidia", "hq"), ["NVIDIATorontoOffice.jpg", "Nvidia Santa Clara.jpg"])
        self.assertIn("NVIDIATorontoOffice.jpg", E.OWN)

    def test_the_picker_keeps_the_toronto_office_for_nvidia(self):
        story = {"headline": "Nvidia shares fall 5%", "dek": "", "company": "Nvidia", "orgs": ["Nvidia"], "topic": "Business",
                 "sources": ["The Straits Times"]}
        got = []

        def fresh(subjects, used, **kw):
            sub = subjects[0]
            if len(sub) > 3 and sub[3] == "hq":
                f = "NVIDIATorontoOffice.jpg"
                got.append(f)
                return "p/" + f, "Photo: A, CC0", f
            return None, "", ""
        E.HOME["groups"] = frozenset({"singapore"})
        self.addCleanup(E.HOME.update, groups=frozenset())
        E.OWN.add("NVIDIATorontoOffice.jpg")
        with mock.patch.object(E, "fresh_photo", side_effect=fresh), mock.patch.object(T.relevance, "enabled", return_value=False), \
                mock.patch.object(T.relevance, "categories", return_value="Nvidia offices Toronto"), mock.patch.object(E, "_commons_info", return_value=info()), \
                mock.patch.object(T.scenes, "photo", return_value=(None, "", "", "")), mock.patch("aidaily.leaders.more_subjects", return_value=[]), \
                mock.patch.object(T, "_reusable", return_value=set()), mock.patch.object(T.photofit, "depicts", return_value="nvidia"), \
                mock.patch.object(T.focus, "prominent_heads", return_value=0), mock.patch.object(T.focus, "other_faces", return_value=0):
            out = T.pick_photo(story, "nvidia shares fall 5%", "Nvidia", True)
        self.assertEqual(out[2], "NVIDIATorontoOffice.jpg")


class Faces(unittest.TestCase):
    FIXTURE = "capitol_carillonneur.jpg"

    def path(self):
        from pathlib import Path
        return str(Path(__file__).with_name("fixtures") / self.FIXTURE)

    def test_the_man_at_the_foot_of_the_carillon_is_a_prominent_head(self):
        from aidaily import focus
        self.assertGreaterEqual(focus.prominent_heads(self.path()), 1)

    def test_a_place_picture_with_a_head_goes_to_the_next_candidate(self):
        T.USED, T.LAST, T.BATCH = set(), {}, set()
        T._FB_UNTIL[0] = 1e12
        story = {"headline": "AOC says the Capitol bells will ring", "dek": "", "company": "", "orgs": [], "venue": "United States Capitol",
                 "topic": "Politics"}
        files = {"Capitol Carillonneur (14115208616).jpg": self.path(), "United States Capitol west front.jpg": "/nonexistent.jpg"}

        def fresh(subjects, used, **kw):
            if subjects[0][0] != "United States Capitol":
                return None, "", ""
            for f, path in files.items():
                if f not in used:
                    return path, "Photo: A, CC BY 4.0, via Wikimedia Commons", f
            return None, "", ""
        with mock.patch.object(E, "fresh_photo", side_effect=fresh), mock.patch.object(T.relevance, "enabled", return_value=False), \
                mock.patch.object(T.relevance, "categories", return_value=""), mock.patch.object(E, "_commons_info", return_value=info()), \
                mock.patch.object(T.scenes, "photo", return_value=(None, "", "", "")), mock.patch("aidaily.leaders.more_subjects", return_value=[]), \
                mock.patch.object(T, "_reusable", return_value=set()), mock.patch.object(T.photofit, "depicts", return_value="capitol"):
            out = T.pick_photo(story, story["headline"].lower(), "", True)
        self.assertEqual(out[2], "United States Capitol west front.jpg")


class LogoAndTicker(unittest.TestCase):
    """The cached logo and ticker are of the company the story's country picks, keyed by entity id, not by name."""

    def setUp(self):
        import tempfile
        from pathlib import Path
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.net = Net()
        for q, label in (("Q408", "Australia"), ("Q258", "South Africa")):
            country(self.net, q, label)
        self.net.add(item("Q607272", "Woolworths Group", P31=["Q4830453"], P17="Q408", P154="Woolworths AU logo.svg"),
                     hit_for=["woolworths"], description="Australian retail company")
        self.net.add(item("Q8033997", "Woolworths", P31=["Q4830453"], P17="Q258", P154="Woolworths ZA logo.svg"),
                     hit_for=["woolworths"], description="South African retail company")
        for f in ("Woolworths AU logo.svg", "Woolworths ZA logo.svg"):
            self.net.files[f] = info(lic="CC0")
        net = self.net

        def get(url, raw=False):
            return b"<svg/>" if raw else net(url)
        for patch in (mock.patch.object(E, "_get", get), mock.patch.object(E, "CACHE", Path(self.tmp.name))):
            patch.start()
            self.addCleanup(patch.stop)
        E._GROUPS.clear()

    def test_the_australian_story_gets_the_australian_logo_and_the_south_african_one_its_own(self):
        au = E.logo("Woolworths", home=frozenset({"australia"}))
        za = E.logo("Woolworths", home=frozenset({"south_africa"}))
        self.assertNotEqual(au, za)
        self.assertEqual(au.name, "logo-woolworths~Q607272.svg")
        self.assertEqual(za.name, "logo-woolworths~Q8033997.svg")
        self.assertEqual(E.logo_meta("Woolworths", frozenset({"australia"}))["file"], "Woolworths AU logo.svg")
        self.assertEqual(E.logo_meta("Woolworths", frozenset({"south_africa"}))["file"], "Woolworths ZA logo.svg")

    def test_a_name_with_namesakes_and_none_of_the_stories_country_gets_no_logo(self):
        self.assertIsNone(E.logo("Woolworths", home=frozenset({"brazil"})))

    def test_a_name_cached_before_is_not_trusted_for_a_story_with_a_home(self):
        from pathlib import Path
        (Path(self.tmp.name) / "logo-woolworths.svg").write_bytes(b"<svg>za</svg>")
        (Path(self.tmp.name) / "logo-woolworths.json").write_text('{"name": "Woolworths", "file": "old.svg"}')
        got = E.logo("Woolworths", home=frozenset({"australia"}))
        self.assertEqual(got.name, "logo-woolworths~Q607272.svg")
        self.assertEqual(E.logo("Woolworths").name, "logo-woolworths.svg")   # no home: as before

    def test_the_ticker_cache_is_keyed_by_entity_too(self):
        from pathlib import Path
        with mock.patch.object(E, "us_directory", return_value={}), mock.patch.object(E, "pick_ticker", return_value={"exchange": "ASX", "symbol": "WOW"}):
            t = E.ticker("Woolworths", home=frozenset({"australia"}))
        self.assertEqual(t, {"exchange": "ASX", "symbol": "WOW"})
        self.assertTrue((Path(self.tmp.name) / "ticker-woolworths~Q607272.json").exists())
        self.assertFalse((Path(self.tmp.name) / "ticker-woolworths.json").exists())


class Picker(unittest.TestCase):
    """The first file the name search gives, "Woolworths Johannesburg.jpg", is refused for the Australian story and the next, the
    company's own headquarters, is taken."""

    def setUp(self):
        T.USED, T.LAST, T.BATCH = set(), {}, set()
        T._FB_UNTIL[0] = 1e12
        T._COMPANY_HOME.clear()

    def test_the_south_african_store_is_refused_for_the_australian_company(self):
        story = dict(StoryHome.STORY, topic="Business", image_query="")

        def fresh(subjects, used, **kw):
            if not subjects[0][0] or subjects[0][1]:   # the real lookup skips an empty subject; a person is not the company
                return None, "", ""
            for f in ("Woolworths Johannesburg.jpg", "Woolworths Limited Headquarters.jpg"):
                if f not in used:
                    return "p/" + f, "Photo: A, CC BY 4.0, via Wikimedia Commons", f
            return None, "", ""
        with mock.patch.object(E, "fresh_photo", side_effect=fresh), mock.patch.object(T.relevance, "enabled", return_value=False), \
                mock.patch.object(T.relevance, "categories", return_value=""), mock.patch.object(E, "_commons_info", return_value=info()), \
                mock.patch.object(E, "company_for_story", return_value=("Woolworths Group", {}, {"australia"})), \
                mock.patch.object(T.scenes, "photo", return_value=(None, "", "", "")), mock.patch("aidaily.leaders.more_subjects", return_value=[]), \
                mock.patch.object(T, "_reusable", return_value=set()), mock.patch.object(T.photofit, "depicts", return_value="woolworths"):
            got = T.pick_photo(story, story["headline"].lower(), "Woolworths", True)
        self.assertEqual(got[2], "Woolworths Limited Headquarters.jpg")

    def test_an_unknown_company_country_leaves_the_story_home_to_decide(self):
        story = {"headline": "Nvidia shares fall", "dek": "", "company": "Nvidia", "orgs": [], "topic": "Business"}
        with mock.patch.object(E, "fresh_photo", side_effect=lambda subs, used, **kw: ("p/NVIDIATorontoOffice.jpg", "Photo: A, CC0", "NVIDIATorontoOffice.jpg") if subs[0][0] and not subs[0][1] else (None, "", "")), \
                mock.patch.object(T.relevance, "enabled", return_value=False), mock.patch.object(T.relevance, "categories", return_value=""), \
                mock.patch.object(E, "_commons_info", return_value=info()), mock.patch.object(E, "company_for_story", side_effect=LookupError), \
                mock.patch.object(T.scenes, "photo", return_value=(None, "", "", "")), mock.patch("aidaily.leaders.more_subjects", return_value=[]), \
                mock.patch.object(T, "_reusable", return_value=set()), mock.patch.object(T.photofit, "depicts", return_value="nvidia"):
            got = T.pick_photo(story, "nvidia shares fall", "Nvidia", True)
        self.assertEqual(got[2], "NVIDIATorontoOffice.jpg")   # no story country, no entity country: no refusal


if __name__ == "__main__":
    unittest.main()
