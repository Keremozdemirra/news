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
