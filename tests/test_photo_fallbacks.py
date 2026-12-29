"""More posts with a real, legal picture (owner, 8 Dec 2026: 13 of 15 posts held for "no visual: the cover shows no picture").

The rule that a post goes out only with a picture stays. What changed is how hard the picker looks: a leader's role in
Wikidata's words, the writer's own picture query, a company's premises category, an institution found by name, a city's
lead image. Every file found this way still goes through the licence, agency, size, people and relevance checks."""
import unittest
from datetime import datetime, timezone
from unittest import mock

from aidaily import entities as E, status, templates as T
from test_photo_yield import Net, info, item


class Roles(unittest.TestCase):
    def hits(self, description):
        return {"search": [{"id": "Q1", "label": "Sam Altman", "description": description}]}

    def ent(self):
        human = {"P18": ["x"], "P31": [{"mainsnak": {"datavalue": {"value": {"id": "Q5"}}}}]}
        return {"entities": {"Q1": {"labels": {"en": {"value": "Sam Altman"}}, "claims": human}}}, human

    def test_a_chief_executive_is_the_entrepreneur_and_investor_wikidata_describes(self):
        ent, human = self.ent()
        with mock.patch.object(E, "_get", side_effect=[self.hits("American entrepreneur and investor (born 1985)"), ent]):
            self.assertEqual(E.person_entity("Sam Altman", "chief executive CEO OpenAI")[1], human)

    def test_a_business_title_does_not_take_a_politician_of_the_same_name(self):
        with mock.patch.object(E, "_get", return_value=self.hits("American politician and mayor")):
            self.assertEqual(E.person_entity("Sam Altman", "chief executive CEO OpenAI"), (None, {}))

    def test_a_political_role_does_not_take_a_businessman_of_the_same_name(self):
        with mock.patch.object(E, "_get", return_value=self.hits("American entrepreneur and investor")):
            self.assertEqual(E.person_entity("Sam Altman", "Senator, Republican"), (None, {}))

    def test_what_counts_as_a_business_title(self):
        for role in ("chief executive CEO OpenAI", "American billionaire, Dell Technologies founder", "chief financial officer"):
            self.assertTrue(E.business_role(role), role)
        for role in ("Bank of England governor", "Australian cricketer", ""):
            self.assertFalse(E.business_role(role), role)


class Lookups(unittest.TestCase):
    def setUp(self):
        self.net = Net()
        p = mock.patch.object(E, "_get", self.net)
        p.start()
        self.addCleanup(p.stop)
        E.PROVEN.clear()

    def test_a_picture_query_finds_files_whose_title_carries_it_and_shows_no_one(self):
        self.net.search["xpeng p7"] = ["Xpeng P7 front.jpg", "Xpeng P7 at the Guangzhou auto show crowd.jpg", "Xpeng G6.jpg",
                                      "Xpeng P7 owner portrait.jpg", "Xpeng P7 interior.png"]
        self.assertEqual(E.fallback_files("Xpeng P7", "query"), ["Xpeng P7 front.jpg"])

    def test_money_is_never_a_picture(self):
        self.net.search["japanese yen banknotes"] = ["Japanese yen banknotes.jpg"]
        self.assertEqual(E.fallback_files("Japanese yen banknotes", "query"), [])

    def test_an_institution_is_found_by_the_name_its_files_carry(self):
        self.net.search["office for students"] = ["Office for Students, Nicholson House.jpg", "Office for Students logo.jpg",
                                                  "Office for Students staff meeting man speaking.jpg"]
        self.assertEqual(E.fallback_files("Office for Students", "search"), ["Office for Students, Nicholson House.jpg"])

    def test_a_company_premises_come_from_its_headquarters_category(self):
        self.net.add(item("Q9", "Nvidia", P31=["Q4830453"], P373="Nvidia"), description="American technology company")
        self.net.cats["Nvidia"] = (["Nvidia sign.jpg", "Nvidia Jensen Huang keynote.jpg"],
                                   ["Nvidia headquarters", "Nvidia GPUs", "Nvidia people"])
        self.net.cats["Nvidia headquarters"] = (["Endeavor building.jpg", "Voyager atrium visitors crowd.jpg"], [])
        got = E.fallback_files("Nvidia", "hq")
        self.assertEqual(got, ["Endeavor building.jpg"])
        self.assertIn("Endeavor building.jpg", E.PROVEN)   # its category says so, its title need not
        self.assertNotIn("Nvidia sign.jpg", E.PROVEN)

    def test_no_company_entity_no_premises(self):
        self.assertEqual(E.fallback_files("Okta Flock Ora", "hq"), [])

    def test_a_city_gives_its_lead_image_and_a_person_does_not(self):
        self.net.add(item("Q5", "Jakarta", P1082="x", P18=["Jakarta skyline.jpg"]), description="capital of Indonesia")
        self.net.add(item("Q6", "Jakarta Smith", P18=["Jakarta Smith.jpg"]), description="researcher")
        self.assertEqual(E.fallback_files("Jakarta", "city"), ["Jakarta skyline.jpg"])
        self.assertIn("Jakarta skyline.jpg", E.PROVEN)
        self.assertEqual(E.fallback_files("Jakarta Smith", "city"), [])

    def test_people_at_work_and_events_are_not_a_place(self):
        self.net.search["kennedy center"] = ["Obamas with 2012 Kennedy Center Honorees.jpg", "Kennedy Center awards ceremony.jpg",
                                             "Kennedy Center from the Potomac.jpg", "Channel One cameraman outside Kennedy Center.jpg"]
        self.assertEqual(E.fallback_files("Kennedy Center", "search"), ["Kennedy Center from the Potomac.jpg"])

    def test_a_corner_of_a_place_is_not_the_place(self):
        self.net.search["dumfries house"] = ["Mounting block at Dumfries House.JPG", "Beech hedge, Dumfries House.jpg",
                                             "Dumfries House from the south.jpg"]
        self.assertEqual(E.fallback_files("Dumfries House", "search"), ["Dumfries House from the south.jpg"])

    def test_a_name_with_a_capital_inside_matches_only_its_own_spelling(self):
        self.net.search["minimax"] = ["Art Deco Entrance of the Minimax Factory.jpg", "MiniMax office Shanghai.jpg"]
        self.assertEqual(E.fallback_files("MiniMax", "search"), ["MiniMax office Shanghai.jpg"])

    def test_only_jpegs_that_are_photos(self):
        self.net.search["acme tower"] = ["Acme Tower.svg", "Acme Tower map.jpg", "Acme Tower dusk.jpg"]
        self.assertEqual(E.fallback_files("Acme Tower", "search"), ["Acme Tower dusk.jpg"])


class Checks(unittest.TestCase):
    """A file a fallback finds meets fresh_photo's checks like any other, and one more: a game's screenshot is not a photo."""

    def setUp(self):
        self.net = Net()
        for target, effect in ((E, "_get"), ):
            p = mock.patch.object(target, effect, self.net)
            p.start()
            self.addCleanup(p.stop)
        for name, fn in (("_fetched", lambda info, credit, f: ("path/" + f, credit, f)),
                         ("_strongest", lambda passed, *_: ("path/" + passed[0][2], passed[0][1], passed[0][2]))):
            p = mock.patch.object(E, name, side_effect=fn)
            p.start()
            self.addCleanup(p.stop)

    def run_for(self, files, subject):
        self.net.files.update(files)
        with mock.patch.object(E, "candidates", return_value=list(files)):
            return E.fresh_photo([subject], set(), allow="x")[2]

    def test_a_screenshot_is_refused_for_a_picture_query_and_a_photo_is_not(self):
        shot = {"The Witcher 3 fight.jpg": info(cats="Screenshots of The Witcher 3|Video game screenshots")}
        photo = {"The Witcher 3 box.jpg": info(cats="The Witcher 3")}
        self.assertEqual(self.run_for(shot, ("The Witcher 3", False, None, "query")), "")
        self.assertEqual(self.run_for(photo, ("The Witcher 3", False, None, "query")), "The Witcher 3 box.jpg")

    def test_the_licence_gate_is_the_same(self):
        sa = {"Xpeng P7 front.jpg": info(lic="CC BY-SA 4.0")}
        self.assertEqual(self.run_for(sa, ("Xpeng P7", False, None, "query")), "")


class Cache(unittest.TestCase):
    def test_a_fallback_answer_is_kept_and_read_again(self):
        import tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as d, mock.patch.object(E, "CACHE", Path(d)), \
                mock.patch.object(E, "_get_live", return_value={"query": {"search": [{"title": "File:Acme Tower dusk.jpg"}]}}) as live:
            self.assertEqual(E.fallback_files("Acme Tower", "search"), ["Acme Tower dusk.jpg"])
            self.assertEqual(E.fallback_files("Acme Tower", "search"), ["Acme Tower dusk.jpg"])
            self.assertEqual(live.call_count, 1)
            self.assertFalse(E.FB_CACHE["on"])
        # outside a fallback lookup nothing is cached
        with tempfile.TemporaryDirectory() as d, mock.patch.object(E, "CACHE", Path(d)), mock.patch.object(E, "_get_live", return_value={}) as live:
            E._get("https://x/y")
            E._get("https://x/y")
            self.assertEqual(live.call_count, 2)


class FacesInFrame(unittest.TestCase):
    def test_a_single_head_has_no_other(self):
        from aidaily import focus
        mask = [[0] * 40 for _ in range(40)]
        for y in range(5, 20):
            for x in range(10, 22):
                mask[y][x] = 1
        with mock.patch.object(focus, "skin_mask", return_value=mask), mock.patch.object(focus, "_decode", return_value=b"x"), \
                mock.patch.object(focus, "jpeg_size", return_value=(400, 400)), mock.patch.object(focus, "DECODE_W", 40):
            self.assertEqual(focus.other_faces("p.jpg"), 0)
            for y in range(8, 21):
                for x in range(28, 38):
                    mask[y][x] = 1
            self.assertEqual(focus.other_faces("p.jpg"), 1)
            for y in range(30, 32):   # a long thin arm is no face
                for x in range(0, 30):
                    mask[y][x] = 1
            self.assertEqual(focus.other_faces("p.jpg"), 1)


class Chances(unittest.TestCase):
    story = {"headline": "Xpeng CEO expects robot profit to top car profit as Indonesia Stock Exchange watches", "dek": "The Xpeng P7 maker.",
             "company": "Xpeng", "orgs": ["Xpeng", "Indonesia Stock Exchange", "Nvidia"], "venue": "", "image_query": "Xpeng P7"}

    def modes(self, story=None, **kw):
        return [(t, s[0], s[3]) for t, s, _ in T.fallback_chances(story or self.story, "", "Xpeng", **kw)]

    def test_each_way_is_offered_for_a_subject_the_story_names(self):
        got = self.modes()
        self.assertIn(("place", "Xpeng P7", "query"), got)
        self.assertIn(("company", "Xpeng", "hq"), got)
        self.assertIn(("place", "Indonesia Stock Exchange", "search"), got)

    def test_an_organisation_the_headline_and_dek_do_not_name_is_not_looked_up(self):
        self.assertNotIn(("company", "Nvidia", "hq"), self.modes())

    def test_a_generic_picture_query_stays_with_the_vetted_scenes(self):
        story = dict(self.story, image_query="data center")
        self.assertFalse([m for m in self.modes(story) if m[2] == "query"])
        self.assertFalse(T.specific_query("semiconductor wafer", "Samsung chip exports hit a record"))
        self.assertFalse(T.specific_query("Japanese yen banknotes", "Yen weakens past 160 per dollar"))
        self.assertFalse(T.specific_query("China", "China shuts golf courses"))
        self.assertTrue(T.specific_query("Gaia spacecraft", "ESA releases Gaia data on 2.8 billion stars"))

    def test_an_institution_is_searched_only_when_its_name_says_which_one(self):
        # a search for "Ministry of Education" found Palau's for a story about China's; a lone brand name found a Bogota ride
        story = dict(self.story, orgs=["Ministry of Education", "Uber", "Office for Students"],
                     headline="Ministry of Education, Uber and Office for Students all named")
        got = self.modes(story)
        self.assertNotIn(("place", "Ministry of Education", "search"), got)
        self.assertNotIn(("place", "Uber", "search"), got)
        self.assertIn(("place", "Office for Students", "search"), got)
        self.assertFalse(T.distinctive("Ministry of Education"))
        self.assertTrue(T.distinctive("Federal Court of Australia"))

    def test_premises_only_for_the_own_company_or_one_the_headline_names(self):
        story = dict(self.story, orgs=["Xpeng", "Google"], headline="Xpeng profit rises", dek="Xpeng said Google also took part.")
        got = self.modes(story)
        self.assertIn(("company", "Xpeng", "hq"), got)
        self.assertNotIn(("company", "Google", "hq"), got)   # in the dek only: a data centre under a story about someone else
        story = dict(self.story, orgs=["Pentagon Press Office", "White House Briefing Room"], dek="", headline="Pentagon Press Office briefs")
        got = self.modes(story)
        self.assertNotIn(("place", "White House Briefing Room", "search"), got)   # a bystander the headline does not name

    def test_a_city_is_offered_only_when_the_text_names_it(self):
        story = dict(self.story, image_query="Jakarta skyline", dek="Jakarta stocks fall.")
        self.assertIn(("place", "Jakarta", "city"), self.modes(story))
        story["dek"] = "Stocks fall."
        self.assertNotIn(("place", "Jakarta", "city"), self.modes(story))

    def test_never_for_sport_and_never_when_switched_off(self):
        self.assertEqual(self.modes(sport=True), [])
        with mock.patch.object(T, "FALLBACKS", False):
            self.assertEqual(self.modes(), [])


class Picker(unittest.TestCase):
    """The picker takes a fallback's file only through the same checks: a title that names nothing in the story still fails."""

    cats = ""

    def setUp(self):
        T.USED, T.LAST, T.BATCH = set(), {}, set()
        T._FB_UNTIL[0] = 1e12
        self.addCleanup(E.PROVEN.clear)

    def pick(self, files, story, **kw):
        def fresh(subjects, used, **_):
            mode = subjects[0][3] if len(subjects[0]) > 3 else ""
            f = files.get(mode, "")
            return (("path/" + f, "Photo: A, CC BY 4.0, via Wikimedia Commons", f) if f and f not in used else (None, "", ""))
        with mock.patch.object(E, "fresh_photo", side_effect=fresh), mock.patch.object(T.relevance, "enabled", return_value=False), \
                mock.patch.object(T.scenes, "photo", return_value=(None, "", "", "")), \
                mock.patch.object(T.relevance, "categories", return_value=self.cats), \
                mock.patch("aidaily.leaders.more_subjects", return_value=[]), mock.patch.object(T, "_reusable", return_value=set()):
            out = T.pick_photo(story, story["headline"].lower(), story.get("company", ""), True, **kw)
        return out

    def test_the_writers_query_supplies_the_picture_and_is_recorded_as_the_way_it_came(self):
        story = {"headline": "Xpeng CEO expects robot profit to top car profit", "dek": "The Xpeng P7 maker.", "company": "",
                 "orgs": [], "image_query": "Xpeng P7", "topic": "Business"}
        _, _, file_, kind, _ = self.pick({"query": "Xpeng P7 front.jpg"}, story)
        self.assertEqual((file_, kind, story["_via"]), ("Xpeng P7 front.jpg", "place", "query"))

    def test_a_file_the_title_of_which_names_nothing_the_story_names_is_refused(self):
        story = {"headline": "Okta shares fall", "dek": "Outlook misses.", "company": "Okta", "orgs": ["Okta"], "image_query": "Okta Verify",
                 "topic": "Business"}
        # a premises file whose category proves it passes; a search hit with a title about something else does not
        with mock.patch.object(E, "PROVEN", set()):
            got = self.pick({"search": "Random tower.jpg"}, dict(story, orgs=["Okta"]))
        self.assertEqual(got[2], "")

    def test_a_picture_taken_in_another_country_than_the_story_is_refused(self):
        # Trump Tower in Manhattan under a story about a tower in Hanoi
        story = {"headline": "Vietnam plans $919 million Trump Tower in Hanoi", "dek": "", "company": "", "orgs": [],
                 "image_query": "Trump Tower", "topic": "Politics"}
        self.cats = "Trump Tower (Manhattan) New York City"
        self.assertEqual(self.pick({"query": "Trump Tower December 2024.jpg"}, dict(story))[2], "")
        self.cats = "Skyscrapers in Hanoi"
        self.assertEqual(self.pick({"query": "Trump Tower December 2024.jpg"}, dict(story))[2], "Trump Tower December 2024.jpg")
        self.cats = ""

    def test_a_named_persons_frame_with_another_face_goes_to_the_next_candidate(self):
        story = {"headline": "Michael Dell says accounts remain unclaimed", "dek": "", "company": "Dell", "orgs": [],
                 "person": "Michael Dell", "person_role": "founder", "topic": "Business"}
        seen = iter([1, 0])
        with mock.patch("aidaily.focus.other_faces", side_effect=lambda p: next(seen)), \
                mock.patch.object(E, "photo_is_of", return_value=True), \
                mock.patch.object(E, "fresh_photo", side_effect=lambda subj, used, **kw: (("p/" + n, "Photo: A, CC BY 4.0", n) if (n := next((f for f in ("Dell group.jpg", "Dell portrait.jpg") if f not in used), "")) else (None, "", ""))), \
                mock.patch.object(T.relevance, "enabled", return_value=False), mock.patch.object(T.scenes, "photo", return_value=(None, "", "", "")), \
                mock.patch("aidaily.leaders.more_subjects", return_value=[]), mock.patch.object(T, "_reusable", return_value=set()):
            got = T.pick_photo(dict(story), story["headline"].lower(), "Dell", True)
        self.assertEqual(got[2], "Dell portrait.jpg")

    def test_the_fallbacks_stop_when_their_time_is_up(self):
        story = {"headline": "Xpeng CEO expects robot profit", "dek": "The Xpeng P7 maker.", "company": "", "orgs": [],
                 "image_query": "Xpeng P7", "topic": "Business"}
        T._FB_UNTIL[0] = 0.0
        with mock.patch.object(T, "fallback_chances", wraps=T.fallback_chances):
            pass
        # pick_photo restarts the clock itself; an expired clock at _look time means no fallback subject is asked
        calls = []
        with mock.patch.object(T.time, "monotonic", side_effect=[0.0, 100.0, 100.0, 100.0, 100.0, 100.0, 100.0]), \
                mock.patch.object(E, "fresh_photo", side_effect=lambda *a, **k: calls.append(a) or (None, "", "")), \
                mock.patch.object(T.relevance, "enabled", return_value=False), mock.patch.object(T.scenes, "photo", return_value=(None, "", "", "")), \
                mock.patch("aidaily.leaders.more_subjects", return_value=[]), mock.patch.object(T, "_reusable", return_value=set()):
            T.pick_photo(dict(story), story["headline"].lower(), "", True)
        self.assertFalse([c for c in calls if len(c[0][0]) > 3 and c[0][0][3] in E.FALLBACK_MODES])

    def test_the_old_lookups_come_first(self):
        story = {"headline": "Xpeng profit", "dek": "", "company": "Xpeng", "orgs": [], "image_query": "Xpeng P7", "topic": "Business"}
        _, _, file_, _, _ = self.pick({"": "Xpeng premises.jpg", "query": "Xpeng P7 front.jpg"}, story)
        self.assertEqual(file_, "Xpeng premises.jpg")
        self.assertEqual(story["_via"], "")


class Today(unittest.TestCase):
    def rows(self, n_with, n_without, day="2026-12-08", **kw):
        made = lambda i, photos: ({"id": f"{day}-{i}", "created": f"{day}T08:00:00+00:00", "layout": "photo" if photos else "type",
                                   "render_version": 4, "photos": [{"file": "A.jpg"}] if photos else [], **kw}, None)  # noqa: E731
        return [made(i, True) for i in range(n_with)] + [made(100 + i, False) for i in range(n_without)]

    def test_the_count_is_todays_feed_posts_with_a_picture(self):
        rows = self.rows(3, 7) + self.rows(5, 5, day="2026-12-07") + [({"id": "s", "kind": "story", "created": "2026-12-08T09:00:00+00:00"}, None)]
        self.assertEqual(status.photo_coverage(rows, "2026-12-08"), (3, 10))

    def test_a_low_day_with_enough_posts_warns_and_a_quiet_one_does_not(self):
        line, warn = status.photo_coverage_line(self.rows(2, 10), "2026-12-08")
        self.assertEqual(line, "photo coverage: 2 of 12 posts today (16%)")
        self.assertIn("under", warn)
        self.assertEqual(status.photo_coverage_line(self.rows(4, 6), "2026-12-08")[1], "")
        self.assertEqual(status.photo_coverage_line(self.rows(0, 4), "2026-12-08")[1], "")   # four posts say nothing
        self.assertEqual(status.photo_coverage_line([], "2026-12-08"), ("photo coverage: 0 of 0 posts today", ""))

    def test_a_withdrawn_post_is_not_counted(self):
        rows = self.rows(2, 2, status="deleted")
        self.assertEqual(status.photo_coverage(rows, "2026-12-08"), (0, 0))

    def test_health_prints_the_line_and_a_warning_annotation(self):
        out = []
        with mock.patch.object(status.desk, "posts", return_value=self.rows(1, 11, day=f"{datetime.now(timezone.utc):%Y-%m-%d}")), \
                mock.patch.object(status, "problems", return_value=[]), mock.patch.object(status.desk, "_save"), \
                mock.patch.object(status.desk, "_load", return_value={"since": {}, "issue": None, "reported": [], "clear_since": None}), \
                mock.patch("builtins.print", side_effect=lambda *a: out.append(" ".join(map(str, a)))):
            status.health({"workflows": {}, "tokens": {}}, gh=mock.Mock(enabled=lambda: False))
        self.assertTrue(any(o.startswith("health: photo coverage: 1 of 12 posts today") for o in out), out)
        self.assertTrue(any(o.startswith("::warning title=Photo coverage::") for o in out), out)


if __name__ == "__main__":
    unittest.main()
