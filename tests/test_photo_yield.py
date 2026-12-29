"""Why stories with a licensed photo of their own subject went out with none (owner, 2 Dec 2026: 74 of 183 stories since
30 Nov): the name spelled one way in the story and another on Commons, a person's photos filed in subcategories, venues
whose Wikidata class was not on a fixed list, a 429 read as "nothing on Commons", a cap spent on files already used,
and a photo that last ran a month ago refused for a story about the one person it shows."""
import io
import json
import urllib.error
import urllib.parse
import unittest
from datetime import datetime, timedelta, timezone
from unittest import mock

from aidaily import desk, entities as E, templates as T


def claim(pid, value):
    return {"mainsnak": {"datavalue": {"value": value}}}


def item(qid, label, **claims):
    """A Wikidata entity: claims given as P31=["Q5"] (item ids) or P373="Category" (strings)."""
    out = {}
    for pid, v in claims.items():
        vals = v if isinstance(v, list) else [v]
        out[pid] = [claim(pid, {"id": x} if isinstance(x, str) and x[:1] == "Q" and x[1:].isdigit() else x) for x in vals]
    return {"id": qid, "labels": {"en": {"value": label}}, "claims": out}


class Net:
    """A stand-in for Commons and Wikidata: entities by id, search hits by query, categories, and file metadata."""

    def __init__(self):
        self.entities, self.hits, self.cats, self.files, self.search = {}, {}, {}, {}, {}

    def add(self, ent, hit_for=None, description=""):
        self.entities[ent["id"]] = ent
        for q in (hit_for or [ent["labels"]["en"]["value"]]):
            self.hits.setdefault(q.lower(), []).append({"id": ent["id"], "label": ent["labels"]["en"]["value"], "description": description})

    def __call__(self, url, raw=False):
        qs = urllib.parse.parse_qs(urllib.parse.urlparse(url).query)
        one = lambda k: (qs.get(k) or [""])[0]  # noqa: E731
        if "wbsearchentities" in url:
            return {"search": self.hits.get(one("search").lower(), [])}
        if "Special:EntityData" in url:
            qid = url.rsplit("/", 1)[1].split(".")[0]
            return {"entities": {qid: self.entities[qid]}}
        if "wbgetentities" in url and "sites=commonswiki" in url:
            return {"entities": {}}
        if "wbgetentities" in url:
            return {"entities": {q: self.entities.get(q, {"claims": {}}) for q in one("ids").split("|")}}
        if "list=categorymembers" in url:
            files, subs = self.cats.get(one("cmtitle")[9:], ([], []))
            return {"query": {"categorymembers": [{"title": "File:" + f} for f in files] + [{"title": "Category:" + c} for c in subs]}}
        if "list=search" in url:
            return {"query": {"search": [{"title": "File:" + f} for f in self.search.get(one("srsearch").split('"')[1].lower(), [])]}}
        if "prop=imageinfo" in url:
            name = one("titles")[5:]
            return {"query": {"pages": {"1": {"imageinfo": [self.files[name]]}}}}
        raise AssertionError(url)


def info(lic="CC BY 4.0", year="2023", w=2000, h=1500, cats="", desc="", artist="A. Photographer"):
    return {"width": w, "height": h, "url": "https://example.org/x.jpg", "thumburl": "https://example.org/t.jpg",
            "extmetadata": {"LicenseShortName": {"value": lic}, "Artist": {"value": artist},
                            "DateTimeOriginal": {"value": year}, "Categories": {"value": cats},
                            "ImageDescription": {"value": desc}}}


class Name(unittest.TestCase):
    def test_hyphens_dots_and_accents_do_not_make_another_name(self):
        for name, title, ok in [("Kim Jong Un", "Kim Jong-un (2023-09-13).jpg", True),
                                ("Kim Jong Un", "Kim Jong Il Books.jpg", False),
                                ("Jean-Luc Mélenchon", "Jean Luc Melenchon 2022.jpg", True),
                                ("Rockstar Games", "Rockstar-Games office.jpg", True),
                                ("Rockstar", "Rockstarfish.jpg", False)]:
            with self.subTest(name=name, title=title):
                self.assertEqual(E.phrase_in(name, title), ok)

    def test_bare_title_is_the_name_and_dates_only(self):
        forms = ["Kim Jong Un", "Kim Jong-un"]
        for title, ok in [("Kim Jong-un (2023-09-13) 01.jpg", True), ("Kim Jong-un (2025).jpg", True),
                          ("Kim Jong-un 2019 (cropped).jpg", True), ("Kim Jong-un at the Workers' Party.jpg", False),
                          ("Kim Jong-un and Donald Trump 2019.jpg", False), ("Kim Jong-un signature.jpg", False)]:
            with self.subTest(title=title):
                self.assertEqual(E._bare(title, forms), ok)


class Retry(unittest.TestCase):
    def test_a_429_is_waited_out_not_taken_for_an_empty_answer(self):
        err = urllib.error.HTTPError("u", 429, "Too Many Requests", {}, io.BytesIO(b""))
        ok = mock.MagicMock()
        ok.__enter__.return_value.read.return_value = b'{"a": 1}'
        with mock.patch.object(E.urllib.request, "urlopen", side_effect=[err, ok]) as op, mock.patch.object(E.time, "sleep") as nap:
            self.assertEqual(E._get("https://commons.wikimedia.org/w/api.php"), {"a": 1})
        self.assertEqual(op.call_count, 2)
        nap.assert_called_once()

    def test_a_404_is_not_retried(self):
        err = urllib.error.HTTPError("u", 404, "Not Found", {}, io.BytesIO(b""))
        with mock.patch.object(E.urllib.request, "urlopen", side_effect=err) as op, mock.patch.object(E.time, "sleep"):
            with self.assertRaises(urllib.error.HTTPError):
                E._get("https://commons.wikimedia.org/w/api.php")
        self.assertEqual(op.call_count, 1)


class Person(unittest.TestCase):
    def setUp(self):
        self.net = Net()
        kim = item("Q1", "Kim Jong-un", P31=["Q5"], P373="Kim Jong-un",
                   P18=["Kim Jong-un and Vladimir Putin (2023-09-13) 12 (cropped).jpg"])
        self.net.add(kim, hit_for=["kim jong un"], description="North Korean leader")
        self.net.cats["Kim Jong-un"] = (
            ["Kim Jong Il Books (33012753981).jpg", "Kim Jong-un Signature.png", "Kim Jong-un's order on H-bomb test.jpg",
             "Kim Jong-un (2023-09-13).jpg"],
            ["Portraits of Kim Jong-un", "Kim Jong-un by year", "Videos of Kim Jong-un"])
        self.net.cats["Portraits of Kim Jong-un"] = (["Kim Jong-un 2019 (cropped).jpg"], [])
        self.net.cats["Kim Jong-un by year"] = ([], ["Kim Jong-un in 2019", "Kim Jong-un in 2025", "Kim Jong-un in 2023"])
        self.net.cats["Kim Jong-un in 2025"] = (["Kim Jong-un (2025) 02.jpg", "Kim Jong-un and Vladimir Putin (2025).jpg"], [])
        self.net.cats["Kim Jong-un in 2023"] = (["Kim Jong-un (2023-09-13) 01.jpg"], [])
        self.net.cats["Kim Jong-un in 2019"] = (["Kim Jong-un (2019-04-25) 04.jpg"], [])
        self.net.search["kim jong un"] = ["Kim Jong-un at the Workers' Party main building.jpg", "Kim Jong-un April 2019 (cropped).jpg"]
        p = mock.patch.object(E, "_get", self.net)
        p.start()
        self.addCleanup(p.stop)
        E.PERSON_CATS.clear()
        E.RELAXED.clear()

    def test_the_portraits_and_newest_years_are_reached_and_group_shots_are_not(self):
        got = E.candidates("Kim Jong Un", True, role="North Korean leader")
        self.assertIn("Kim Jong-un 2019 (cropped).jpg", got)      # the Portraits subcategory
        self.assertIn("Kim Jong-un (2025) 02.jpg", got)           # the newest year
        self.assertIn("Kim Jong-un (2023-09-13).jpg", got)        # the name and a date, no "portrait" in it
        self.assertIn("Kim Jong-un April 2019 (cropped).jpg", got)
        self.assertNotIn("Kim Jong-un (2019-04-25) 04.jpg", got)  # only the two newest years are read
        for bad in ("Kim Jong Il Books (33012753981).jpg", "Kim Jong-un and Vladimir Putin (2025).jpg",
                    "Kim Jong-un's order on H-bomb test.jpg", "Kim Jong-un at the Workers' Party main building.jpg"):
            self.assertNotIn(bad, got)
        self.assertEqual(E.PERSON_CATS[("kim jong un", "North Korean leader")], "Kim Jong-un")

    def test_a_file_in_the_category_needs_every_word_of_the_name(self):
        # "Kim" and "Jong" are two of the three words in both Kims; the short one used to be dropped from the check
        got = E.candidates("Kim Jong Un", True, role="North Korean leader")
        self.assertNotIn("Kim Jong Il portrait.jpg", got)
        self.net.cats["Kim Jong-un"] = (["Kim Jong Il portrait.jpg"], [])
        self.assertNotIn("Kim Jong Il portrait.jpg", E.candidates("Kim Jong Un", True, role="North Korean leader"))

    def test_the_spelling_of_the_persons_own_subcategories_counts_as_the_name(self):
        # Wikidata and the story say Eisenkot, Commons files him as Eizenkot: the story ran with the Knesset's fence (11 Dec 2026)
        N = self.net
        N.add(item("Q9", "Gadi Eisenkot", P31=["Q5"], P373="Gadi Eisenkot", P18=["Eisenkot 2025.jpg"]), hit_for=["gadi eisenkot"],
              description="Israeli politician")
        crop = "160804-D-PB383-018 (28695500081) (cropped).jpg"
        N.cats["Gadi Eisenkot"] = ([], ["Gadi Eizenkot by year", "Portrait photographs of Gadi Eizenkot", "Portraits of Hannah Eisenkot"])
        N.cats["Portrait photographs of Gadi Eizenkot"] = ([crop, "CJCS Visit to Israel, May 2017.jpg", "Gadi Eizenkot portrait.jpg",
                                                                  "Gadi Eizenkot (2016).jpg"], [])
        N.cats["Gadi Eizenkot by year"] = ([], ["Gadi Eizenkot in 2024"])
        N.cats["Gadi Eizenkot in 2024"] = (["160805-D-PB383-001 (cropped).jpg", "Gadi Eizenkot and Joseph Dunford (cropped).jpg"], [])
        N.search["gadi eizenkot"] = ["Gadi Eizenkot 2019 official.jpg"]
        got = E.candidates("Gadi Eisenkot", True, role="Israeli politician")
        for good in (crop, "Gadi Eizenkot portrait.jpg", "Gadi Eizenkot 2019 official.jpg", "Gadi Eizenkot (2016).jpg"):
            self.assertIn(good, got)
        self.assertNotIn("Gadi Eizenkot (2016).jpg", E.RELAXED)
        # no name and no portrait category, another person in it, or an event: not taken
        for bad in ("160805-D-PB383-001 (cropped).jpg", "Gadi Eizenkot and Joseph Dunford (cropped).jpg", "CJCS Visit to Israel, May 2017.jpg"):
            self.assertNotIn(bad, got)
        self.assertTrue(E._filed_under("Gadi Eizenkot in 2024", "Gadi Eisenkot"))
        self.assertEqual(E._respelled("Kim Jong Un", ["Kim Jong-il by year", "Portraits of Kim Jong-un"]), [])

    def test_files_kept_on_their_name_alone_are_marked_for_the_depicts_check(self):
        E.candidates("Kim Jong Un", True, role="North Korean leader")
        self.assertIn("Kim Jong-un (2025) 02.jpg", E.RELAXED)
        self.assertNotIn("Kim Jong-un 2019 (cropped).jpg", E.RELAXED)

    def test_filed_under_the_person_is_not_a_namesake(self):
        self.assertTrue(E._filed_under("Kim Jong-un in 2019|Photographs by X", "Kim Jong-un"))
        self.assertTrue(E._filed_under("Portraits of Kim Jong-un", "Kim Jong-un"))
        self.assertFalse(E._filed_under("Frank Thomas (baseball) in 1997", "Thomas Frank"))
        self.assertFalse(E._filed_under("Kim Jong-un impersonators", "Kim Jong-un"))
        self.assertFalse(E._filed_under("anything", None))


class FreshPhoto(unittest.TestCase):
    def setUp(self):
        self.net = Net()
        p = mock.patch.object(E, "_get", self.net)
        p.start()
        self.addCleanup(p.stop)
        E.SEARCHED.clear()
        E.RELAXED.clear()
        E.PERSON_CATS.clear()
        for name in ("_fetched",):
            q = mock.patch.object(E, name, side_effect=lambda info, credit, f: ("path/" + f, credit, f))
            q.start()
            self.addCleanup(q.stop)
        q = mock.patch.object(E, "_strongest", side_effect=lambda passed, *_: ("path/" + passed[0][2], passed[0][1], passed[0][2]))
        q.start()
        self.addCleanup(q.stop)

    def run_for(self, files, subject, used=(), **kw):
        for f, meta in files.items():
            self.net.files[f] = meta
        with mock.patch.object(E, "candidates", return_value=list(files)), mock.patch.object(E, "recognisable", return_value=True):
            return E.fresh_photo([subject], set(used), allow="x", **kw)

    def test_used_files_do_not_eat_the_cap_of_thirty_lookups(self):
        files = {f"Jane Doe portrait {i:02d}.jpg": info() for i in range(40)}
        used = list(files)[:35]
        got = self.run_for(files, ("Jane Doe", True, "senator"), used=used)
        self.assertEqual(got[2], "Jane Doe portrait 35.jpg")

    def test_a_person_with_only_old_portraits_gets_the_newest_of_them_a_place_gets_none(self):
        # 29 December: a present holder's face stands to fifteen years old, so the year is counted from today
        old = {"Thaksin Shinawatra official portrait.jpg": info(year=f"{datetime.now().year - 13}-06-01")}
        self.assertEqual(self.run_for(old, ("Thaksin Shinawatra", True, "prime minister"))[2], "Thaksin Shinawatra official portrait.jpg")
        scan = {"Bangkok street 2005.jpg": info(year="2005")}
        self.assertEqual(self.run_for(scan, ("Bangkok Street", False))[2], "")
        too_old = {"Thaksin Shinawatra 1995.jpg": info(year="1995")}
        self.assertEqual(self.run_for(too_old, ("Thaksin Shinawatra", True, "prime minister"))[2], "")

    def test_an_upright_portrait_a_little_small_stands_in_only_when_nothing_larger_passes(self):
        """2 Dec 2026: Warren Buffett's one public-domain portrait is 818 x 1090; his obituary would have gone out with a
        Berkshire Hathaway "for sale" sign."""
        small = {"Warren Buffett at the 2015 Summit (cropped).jpg": info(lic="Public domain", year="2015-04-17", w=818, h=1090)}
        who = ("Warren Buffett", True, "investor")
        self.assertEqual(self.run_for(small, who)[2], "Warren Buffett at the 2015 Summit (cropped).jpg")
        # a full-size photo wins over it, whatever the order
        both = {**small, "Warren Buffett 2019.jpg": info(w=2400, h=3000)}
        self.assertEqual(self.run_for(both, who)[2], "Warren Buffett 2019.jpg")
        # too small, lying on its side, or not a person: no stand-in
        for meta in (info(w=600, h=800), info(w=880, h=700), info(lic="CC BY-SA 4.0", w=818, h=1090)):
            self.assertEqual(self.run_for({"Warren Buffett tiny.jpg": meta}, who)[2], "")
        self.assertEqual(self.run_for({"Omaha Tower.jpg": info(w=818, h=1090)}, ("Omaha Tower", False))[2], "")
        # a recent small portrait is preferred to a full-size one from before 2008
        aged = {"Warren Buffett 2005.jpg": info(year="2005", w=2400, h=3000), **small}
        self.assertEqual(self.run_for(aged, who)[2], "Warren Buffett at the 2015 Summit (cropped).jpg")

    def test_a_place_whose_title_says_it_is_a_scan_is_skipped_whatever_its_metadata_says(self):
        files = {"Capitol 1860s (8167281998).jpg": info(year=""), "Capitol Building (50233232923).jpg": info()}
        self.assertEqual(self.run_for(files, ("United States Capitol", False, None, "venue"))[2], "Capitol Building (50233232923).jpg")

    def test_a_recent_portrait_beats_an_old_one(self):
        files = {"Thaksin Shinawatra official portrait.jpg": info(year="2005"),
                 "Thaksin Shinawatra 2024 (cropped).jpg": info(year="2024")}
        self.assertEqual(self.run_for(files, ("Thaksin Shinawatra", True, "prime minister"))[2], "Thaksin Shinawatra 2024 (cropped).jpg")

    def test_a_search_hit_filed_under_the_person_needs_no_role_word_in_its_caption(self):
        f = "Chuck Schumer 2024 (cropped).jpg"
        E.SEARCHED.add(f)
        E.PERSON_CATS[("chuck schumer", "senate democratic leader")] = "Chuck Schumer"
        files = {f: info(cats="Chuck Schumer in 2024|Photographs", desc="At the Capitol")}
        self.assertEqual(self.run_for(files, ("Chuck Schumer", True, "senate democratic leader"))[2], f)
        # a namesake's file, found by the same search, still has to prove itself by its caption
        g = "Chuck Schumer parade.jpg"
        E.SEARCHED.add(g)
        files = {g: info(cats="Parades in Brooklyn", desc="A parade")}
        self.assertEqual(self.run_for(files, ("Chuck Schumer", True, "senate democratic leader"))[2], "")

    def test_a_name_only_file_is_refused_when_commons_says_someone_else_is_in_it(self):
        f = "Kim Jong-un (2025) 02.jpg"
        E.RELAXED.add(f)
        files = {f: info()}
        with mock.patch.object(E, "_depicted_humans", return_value=["Kim Jong-un", "Vladimir Putin"]):
            self.assertEqual(self.run_for(files, ("Kim Jong Un", True, "leader"))[2], "")
        with mock.patch.object(E, "_depicted_humans", return_value=["Kim Jong-un"]):
            self.assertEqual(self.run_for(files, ("Kim Jong Un", True, "leader"))[2], f)
        # Commons saying nothing is not proof: the snapshot under an airline's logo was "John Wayne (1963).jpg"
        with mock.patch.object(E, "_depicted_humans", return_value=[]):
            self.assertEqual(self.run_for(files, ("Kim Jong Un", True, "leader"))[2], "")

    def test_licence_rules_are_untouched(self):
        for lic, artist in [("CC BY-SA 4.0", "A"), ("CC BY 4.0", "Reuters"), ("CC BY 2.0", "TASS")]:
            with self.subTest(lic=lic, artist=artist):
                files = {"Jane Doe portrait.jpg": info(lic=lic, artist=artist)}
                self.assertEqual(self.run_for(files, ("Jane Doe", True, "senator"))[2], "")


class Venue(unittest.TestCase):
    def setUp(self):
        self.net = Net()
        N = self.net
        N.add(item("Q10", "building", P279=["Q811979"]))
        N.add(item("Q11", "building of public administration", P279=["Q10"]))
        N.add(item("Q12", "legislative body", P279=["Q43229"]))
        N.add(item("Q4830453", "business", P279=["Q43229"]))
        N.add(item("Q14", "city", P279=["Q486972"]))
        N.add(item("Q15", "human settlement", P279=["Q43229"]))
        N.add(item("Q20", "Berlaymont building", P31=["Q11"], P18=["Belgique - Berlaymont - 01.jpg"], P373="Berlaymont building"),
              description="seat of the European Commission")
        N.add(item("Q21", "United States Senate", P31=["Q12"], P18=["United States Senate Floor.jpg"], P373="United States Senate"))
        N.add(item("Q22", "Acme", P31=["Q4830453"], P18=["Acme logo shirt.jpg"], P373="Acme"))
        N.add(item("Q23", "London", P31=["Q14"], P1082=["+9000000"], P18=["London skyline.jpg"], P373="London"))
        N.add(item("Q24", "Hospital building of Institute of Neurosurgery", P31=["Q11"], P18=["Kyiv hospital-1.jpg"]),
              hit_for=["hospital building"])
        N.add(item("Q25", "Great Hall of the People", P31=["Q11"], P18=["China Senate House.jpg"], P373="Great Hall of the People"))
        N.add(item("Q26", "United States Capitol", P31=["Q11"], P18=["United States Capitol west front.jpg"], P373="United States Capitol"))
        N.add(item("Q27", "Supreme Court of the United States", P31=["Q12"], P373="Supreme Court of the United States",
                   P159=["Q30", "Q40"], P276=["Q41"]))
        N.add(item("Q30", "Washington, D.C.", P31=["Q14"], P1082=["+700000"], P18=["Washington skyline.jpg"], P373="Washington, D.C."))
        N.add(item("Q40", "Supreme Court Building", P31=["Q11"], P18=["Supreme Court Building 2019.jpg"], P373="Supreme Court Building"))
        N.add(item("Q41", "Old Senate Chamber", P31=["Q11"], P18=["Old Senate Chamber 2015.jpg"], P373="Old Senate Chamber"))
        N.cats["Supreme Court Building"] = (["Supreme Court Building facade 2021.jpg", "Supreme Court Building 1935.jpg",
                                             "Construction of the Supreme Court Building 2015.jpg"], [])
        N.add(item("Q28", "Parliament House", P31=["Q11"], P18=["Parliament House Port Moresby 2019.jpg"]), hit_for=["parliament house"],
              description="parliament building in Port Moresby")
        N.cats["Great Hall of the People"] = (["200505 Great Hall of the People.jpg", "Great Hall of the People, Beijing (3).jpg",
                                               "People at the Great Hall of the People.jpg", "Beijing street scene.jpg"], [])
        N.cats["United States Capitol"] = (["Capitol Building (50233232923).jpg", "Capitol Hill 2020.jpg"], ["Exterior of the United States Capitol", "Events at the United States Capitol"])
        N.cats["Exterior of the United States Capitol"] = (["Capitol west facade (1).jpg"], [])
        N.cats["Supreme Court of the United States"] = (["Supreme Court Historical Society building.jpg", "Supreme Court of the United States 2019.jpg"], [])
        p = mock.patch.object(E, "_get", N)
        p.start()
        self.addCleanup(p.stop)
        E._PARENTS.clear()

    def test_a_building_or_institution_is_a_venue_by_its_class_chain_not_by_a_fixed_list(self):
        self.assertEqual(E.venue_entity("Berlaymont building")[0], "Berlaymont building")
        self.assertEqual(E.venue_entity("United States Senate")[0], "United States Senate")

    def test_a_company_and_a_city_are_not_venues(self):
        self.assertEqual(E.venue_entity("Acme"), (None, {}))
        self.assertEqual(E.venue_entity("London"), (None, {}))

    def test_the_word_for_the_kind_of_thing_need_not_be_in_the_label(self):
        self.net.hits["berlaymont"] = self.net.hits["berlaymont building"]
        self.assertEqual(E.venue_entity("Berlaymont headquarters")[0], "Berlaymont building")

    def test_a_made_up_picture_query_must_name_the_entity_and_nothing_more(self):
        self.assertEqual(E.venue_entity("hospital building", exact=True), (None, {}))
        self.assertEqual(E.venue_entity("hospital building")[0], "Hospital building of Institute of Neurosurgery")

    def test_a_picture_query_never_resolves_to_a_bazaar_or_a_square(self):
        self.net.add(item("Q50", "Grand Bazaar", P31=["Q11"], P18=["Grand Bazaar 2019.jpg"], P373="Grand Bazaar"))
        self.assertEqual(E.venue_entity("Grand Bazaar", exact=True), (None, {}))
        self.assertEqual(E.venue_entity("Grand Bazaar")[0], "Grand Bazaar")  # a venue the story itself names is still looked up

    def test_a_shorter_query_finds_the_building_its_description_places(self):
        self.assertEqual(E.venue_entity("Parliament House Port Moresby", exact=True)[0], "Parliament House")

    def test_the_venue_own_name_may_hold_a_word_the_people_rule_rejects(self):
        label, claims = E.venue_entity("Great Hall of the People")
        got = E.venue_files(claims, label)
        self.assertIn("200505 Great Hall of the People.jpg", got)
        self.assertNotIn("People at the Great Hall of the People.jpg", got)  # the rule still reads the rest of the title
        self.assertNotIn("Beijing street scene.jpg", got)

    def test_a_building_files_its_photos_without_the_country_but_an_institution_does_not(self):
        label, claims = E.venue_entity("United States Capitol")
        got = E.venue_files(claims, label)
        self.assertIn("Capitol Building (50233232923).jpg", got)
        self.assertIn("Capitol west facade (1).jpg", got)   # its Exterior subcategory
        label, claims = E.venue_entity("Supreme Court of the United States")
        got = E.venue_files(claims, label)
        self.assertIn("Supreme Court of the United States 2019.jpg", got)
        self.assertNotIn("Supreme Court Historical Society building.jpg", got)


    def test_an_institution_is_photographed_as_its_headquarters_building(self):
        got = E.candidates("Supreme Court of the United States", venue=True)
        self.assertIn("Supreme Court Building facade 2021.jpg", got)
        self.assertNotIn("Old Senate Chamber 2015.jpg", got)        # "located in" is where it sat until 1935, not where it sits
        self.assertNotIn("Washington skyline.jpg", got)             # a city is never the seat
        self.assertNotIn("Construction of the Supreme Court Building 2015.jpg", got)

    def test_a_scan_of_a_place_is_refused_by_the_year_in_its_title_a_person_is_not(self):
        for title, old in [("Capitol 1860s (8167281998).jpg", True), ("Berlaymont building 1974.jpg", True),
                           ("Berlaymont building (22850599395).jpg", False), ("200505 Great Hall of the People.jpg", False),
                           ("Canvas Stadium 2021.jpg", False)]:
            with self.subTest(title=title):
                self.assertEqual(bool(E.OLD_TITLE.search(E.re.sub(r"\(\d{6,}\)", "", title))), old)


class Repeat(unittest.TestCase):
    """A photo of the story's own subject that last ran more than two days ago comes back before any scene."""

    def setUp(self):
        self.now = datetime(2026, 12, 2, 12, 0, tzinfo=timezone.utc)
        self.saved = (set(T.USED), dict(T.LAST), T.NOW)
        T.USED.clear()
        T.LAST.clear()
        T.BATCH.clear()
        T.NOW = self.now
        self.addCleanup(self.restore)
        self.story = {"headline": "Senate Democrats re-elect Chuck Schumer as their leader", "dek": "", "person": "Chuck Schumer",
                      "person_role": "Senate Democratic leader", "topic": "Politics", "image_query": "United States Capitol"}

    def restore(self):
        T.USED.clear()
        T.USED.update(self.saved[0])
        T.LAST.clear()
        T.LAST.update(self.saved[1])
        T.NOW = self.saved[2]
        T.BATCH.clear()

    def pick(self, fresh):
        def fake(subjects, used, **kw):
            for f in fresh.get(subjects[0][0], []):
                if f not in used:
                    return "p", "Photo: A, CC BY 4.0, via Wikimedia Commons", f
            return None, "", ""
        scene = ("p", "Photo: S, CC0", "Scene.jpg", "alt")
        with mock.patch.object(E, "fresh_photo", side_effect=fake), mock.patch.object(T.scenes, "photo", return_value=scene), \
                mock.patch.object(T.relevance, "enabled", return_value=False), mock.patch.object(T.photofit, "depicts", return_value="x"):
            return T.pick_photo(self.story, self.story["headline"].lower(), "")

    def mark(self, f, days_ago):
        T.USED.add(f)
        T.LAST[f] = (self.now - timedelta(days=days_ago)).isoformat(timespec="seconds")

    def test_a_portrait_from_last_month_comes_back_before_a_scene(self):
        self.mark("Chuck Schumer official photo.jpg", 20)
        got = self.pick({"Chuck Schumer": ["Chuck Schumer official photo.jpg"]})
        self.assertEqual((got[2], got[3]), ("Chuck Schumer official photo.jpg", "person"))

    def test_a_fresh_portrait_still_goes_first(self):
        self.mark("Chuck Schumer official photo.jpg", 20)
        got = self.pick({"Chuck Schumer": ["Chuck Schumer official photo.jpg", "Chuck Schumer 2024.jpg"]})
        self.assertEqual(got[2], "Chuck Schumer 2024.jpg")

    def test_a_photo_from_inside_the_repeat_window_never_comes_back(self):
        self.mark("Chuck Schumer official photo.jpg", 1)
        got = self.pick({"Chuck Schumer": ["Chuck Schumer official photo.jpg"]})
        self.assertEqual((got[2], got[3]), ("Scene.jpg", "scene"))

    def test_the_wait_is_not_shorter_than_the_audits_gate(self):
        self.assertGreaterEqual(T.REPEAT_AFTER_HOURS, desk.REPEAT_HOURS)

    def test_the_picture_query_is_a_place_subject_by_exact_name(self):
        seen = []

        def fake(subjects, used, **kw):
            seen.append(subjects[0])
            return None, "", ""
        where = ("United States Capitol", False, None, "venue-exact")
        with mock.patch.object(E, "fresh_photo", side_effect=fake), mock.patch.object(T.scenes, "photo", return_value=(None, "", "", "")):
            T.pick_photo(self.story, "x", "")
            self.assertNotIn(where, seen)   # 29 December: a building stands only for a story whose words name it
            T.pick_photo(dict(self.story, dek="Senators met at the United States Capitol."), "x", "")
        self.assertIn(where, seen)


if __name__ == "__main__":
    unittest.main()
