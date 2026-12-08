"""Owner, 2026-12-01: "no photo" is never a hold reason. A story with no photo of its own gets, in order, a photo of every
other entity it names, the photo of the one company's leader (leaders.py: an explicit map), and else a typographic cover."""
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from aidaily import covers, desk, leaders, templates as T  # noqa: E402

ANTH = {"headline": "Anthropic finds a theoretical way to crack advanced encryption", "company": "Anthropic",
        "dek": "Dario Amodei said discoveries could point to weaknesses.", "topic": "AI", "orgs": ["Anthropic"]}


class LeaderMap(unittest.TestCase):
    def test_a_named_company_gets_its_leader(self):
        self.assertEqual(leaders.for_story(ANTH)[0], "Dario Amodei")
        self.assertEqual(leaders.for_story({"headline": "OpenAI launches a new reasoning model for developers", "dek": "Sam Altman presented it.", "company": "OpenAI"})[0], "Sam Altman")

    def test_someone_else_with_the_leaders_surname_shows_nobody(self):
        """2 Dec 2026: Jensen Huang's photo went out over "firms tied to Alice Huang"."""
        f = lambda h, dek="Jensen Huang spoke.": leaders.for_story({"headline": h, "dek": dek, "company": "Nvidia"})[0]
        self.assertEqual(f("Filings show nearly 400 Nvidia AI servers at firms tied to Alice Huang", dek=""), "")
        for h in ("Nvidia's Huang warns on China", "Nvidia CEO Huang warns", "Nvidia CEO Jensen Huang says", "Nvidia raises guidance"):
            self.assertEqual(f(h), "Jensen Huang", h)

    def test_two_companies_in_one_headline_show_nobody(self):
        self.assertEqual(leaders.for_story({"headline": "OpenAI and Anthropic race to sign Pentagon deals", "company": "OpenAI"}), ("", ""))

    def test_a_company_the_headline_does_not_name_shows_nobody(self):
        self.assertEqual(leaders.for_story({"headline": "Regulators study AI encryption risk", "company": "Anthropic"}), ("", ""))

    def test_an_unlisted_company_is_never_guessed(self):
        self.assertEqual(leaders.for_story({"headline": "Cohere raises $500 million", "company": "Cohere"}), ("", ""))

    def test_a_critical_story_shows_no_face(self):
        self.assertEqual(leaders.for_story({"headline": "Anthropic sued over training data", "company": "Anthropic"}), ("", ""))

    def test_a_story_that_names_a_person_keeps_that_person(self):
        self.assertEqual(leaders.for_story(dict(ANTH, person="Jack Clark")), ("", ""))

    def test_the_leader_is_the_last_subject_tried(self):
        got = leaders.more_subjects(ANTH, ANTH["headline"], "Anthropic")
        self.assertEqual(got[-1][1][0], "Dario Amodei")
        self.assertEqual(got[-1][2], ("Dario Amodei", "Anthropic"))

    def test_another_named_organisation_comes_before_the_leader(self):
        s = dict(ANTH, dek="Dario Amodei said the method breaks a standard from NIST.", orgs=["Anthropic", "NIST"])
        got = leaders.more_subjects(s, s["headline"], "Anthropic")
        self.assertEqual([x[1][0] for x in got if x[0] == "company"], ["NIST"])
        self.assertEqual(got[-1][2][0], "Dario Amodei")


    def test_no_face_unless_the_text_holds_the_leaders_full_name(self):
        """Owner, 8 Dec 2026: the face must match a full name in the text. Sam Altman under an OpenAI story that does not name him
        is no stand-in; the company's premises come instead."""
        for dek in ("", "The company missed its revenue goal.", "Altman declined to comment."):
            self.assertEqual(leaders.for_story({"headline": "OpenAI trails its internal revenue goal", "dek": dek, "company": "OpenAI"}), ("", ""))
        self.assertEqual(leaders.for_story({"headline": "OpenAI trails its goal", "dek": "Sam Altman told staff.", "company": "OpenAI"})[0], "Sam Altman")


class PickPhoto(unittest.TestCase):
    def pick(self, fresh, story=ANTH, used=()):
        T.USED.clear()
        T.USED.update(used)
        story = dict(story)
        with mock.patch("aidaily.entities.fresh_photo", side_effect=fresh) as m, \
                mock.patch("aidaily.scenes.photo", return_value=(None, "", "", "")), \
                mock.patch("aidaily.relevance.enabled", return_value=False):
            got = T.pick_photo(story, story["headline"].lower(), story["company"])
        return got, story, m

    def test_the_leader_photo_stands_in_and_is_recorded(self):
        def fresh(subjects, used, **kw):
            return (Path("/tmp/a.jpg"), "Photo: X, CC BY 4.0, via Wikimedia Commons", "Dario Amodei 2025.jpg") if subjects[0][0] == "Dario Amodei" \
                else (None, "", "")
        (ph, credit, file_, kind, alt), story, _ = self.pick(fresh)
        self.assertEqual((file_, kind), ("Dario Amodei 2025.jpg", "person"))
        self.assertEqual(story["_leader"], {"name": "Dario Amodei", "company": "Anthropic"})
        self.assertIn("Archive photo of Dario Amodei", alt)
        self.assertNotIn("said", alt)  # the photo never implies a quote

    def test_a_leader_with_no_commons_photo_leaves_no_photo_not_a_hold(self):
        (ph, credit, file_, kind, alt), story, _ = self.pick(lambda *a, **k: (None, "", ""))
        self.assertEqual((file_, kind), ("", ""))
        self.assertNotIn("_leader", story)

    def test_a_leader_photo_that_ran_lately_is_not_repeated(self):
        seen = []

        def fresh(subjects, used, **kw):
            seen.append((subjects[0][0], set(used)))
            return (None, "", "")
        self.pick(fresh, used={"Dario Amodei 2025.jpg"})
        amodei = [u for n, u in seen if n == "Dario Amodei"]
        self.assertTrue(amodei and "Dario Amodei 2025.jpg" in amodei[0])

    def test_the_stories_own_company_photo_wins_over_the_leader(self):
        def fresh(subjects, used, **kw):
            if subjects[0][0] == "Anthropic":
                return Path("/tmp/c.jpg"), "Photo: X, CC BY 4.0, via Wikimedia Commons", "Anthropic office.jpg"
            if subjects[0][0] == "Dario Amodei":
                return Path("/tmp/a.jpg"), "Photo: Y, CC BY 4.0, via Wikimedia Commons", "Dario Amodei 2025.jpg"
            return None, "", ""
        with mock.patch("aidaily.photofit.depicts", return_value=True):
            (ph, credit, file_, kind, alt), story, _ = self.pick(fresh)
        self.assertEqual((file_, kind), ("Anthropic office.jpg", "company"))
        self.assertNotIn("_leader", story)


class CoverPhoto(unittest.TestCase):
    def test_the_second_search_finds_the_leader_and_says_so(self):
        post = {"headlines": [ANTH["headline"]], "dek": ANTH["dek"], "company": "Anthropic", "topic": "AI", "orgs": ["Anthropic"]}

        def fresh(subjects, used, **kw):
            return (Path("/tmp/a.jpg"), "Photo: X, CC BY 4.0, via Wikimedia Commons", "Dario Amodei 2025.jpg") if subjects[0][0] == "Dario Amodei" \
                else (None, "", "")
        with mock.patch("aidaily.entities.fresh_photo", side_effect=fresh):
            got = covers.cover_photo(post)
        self.assertEqual(got[2:], ("Dario Amodei 2025.jpg", "person"))
        self.assertEqual(post["_leader"]["name"], "Dario Amodei")


def record(**kw):
    p = {"id": "2026-12-01-0705-1", "created": "2026-12-01T07:05:20+00:00", "headlines": [ANTH["headline"]], "company": "Anthropic",
         "dek": "Discoveries made by Anthropic's AI could point to future weaknesses in post-quantum encryption standards.",
         "body": "The theoretical method solves complex math used in encryption. Cryptographers are studying it.",
         "topic": "AI", "tier": "web", "status": "web", "layout": "type", "photo_file": "", "photo_kind": "", "credit": ""}
    p.update(kw)
    return p


class Audit(unittest.TestCase):
    def test_no_photo_is_never_a_hold_reason(self):
        self.assertNotIn("no photo", desk.audit(record()))

    def test_a_typographic_cover_is_allowed_on_social(self):
        for layout in ("type", "brief", "number"):
            self.assertTrue(desk.social_allowed(record(layout=layout)))
        self.assertFalse(desk.photo_less_text(record()))

    def test_the_score_floors_still_apply_to_a_cover(self):
        low = record(score=6.0, platforms={})
        # the floor is pinned here: other tests in the same shard change CONFIG, and a CI shard once saw no bluesky floor
        floors = dict(desk.CONFIG.get("platform_min_score") or {}, bluesky=7.0)
        with mock.patch.object(desk, "topic_allowed", return_value=True), mock.patch.object(desk, "platform_room", return_value=1), \
                mock.patch.object(desk, "story_sent_to", return_value=""), mock.patch("aidaily.europe.hold", return_value=""), \
                mock.patch.dict(desk.CONFIG, {"platform_min_score": floors}):
            self.assertIn("score floor", desk.platform_skip(low, "bluesky"))
            self.assertEqual(desk.social_floor("bluesky"), 7.0)
            self.assertGreater(desk.social_floor("facebook"), 0)

    def test_a_leader_photo_passes_when_the_headline_names_the_company(self):
        got = desk.audit(record(dek="Dario Amodei said so.", photo_file="Dario Amodei 2025.jpg", photo_kind="person", credit="Photo: X, CC BY 4.0, via Wikimedia Commons",
                                credit_file="Dario Amodei 2025.jpg", leader={"name": "Dario Amodei", "company": "Anthropic"}))
        self.assertEqual([x for x in got if "face of" in x or "person the story does not name" in x], [])

    def test_a_person_photo_with_no_named_person_and_no_leader_is_held(self):
        got = desk.audit(record(photo_file="Someone.jpg", photo_kind="person", credit="Photo: X, CC BY 4.0, via Wikimedia Commons",
                                credit_file="Someone.jpg"))
        self.assertTrue([x for x in got if "person the story does not name" in x])

    def test_a_leader_photo_on_a_two_company_headline_is_held(self):
        got = desk.audit(record(headlines=["OpenAI and Anthropic race to sign Pentagon deals"], company="OpenAI", photo_file="Sam Altman.jpg",
                                photo_kind="person", credit="Photo: X, CC BY 4.0, via Wikimedia Commons", credit_file="Sam Altman.jpg",
                                leader={"name": "Sam Altman", "company": "OpenAI"}))
        self.assertTrue([x for x in got if "face of" in x])


class Namesake(unittest.TestCase):
    """2 Dec 2026: Jensen Huang's face went out on Instagram over "firms tied to Alice Huang"."""
    def test_another_person_with_the_surname_is_named(self):
        from aidaily import entities as E
        self.assertEqual(E.namesake("Jensen", "Huang", "Nvidia AI servers at firms tied to Alice Huang"), "Alice Huang")
        self.assertEqual(E.namesake("Donald", "Trump", "Eric Trump launches a fund"), "Eric Trump")
        self.assertFalse(E.person_named("Jensen Huang Stanford 2026.jpg", "Servers at firms tied to Alice Huang"))

    def test_the_same_person_is_not_a_namesake(self):
        from aidaily import entities as E
        for first, last, text in [("Jensen", "Huang", "Nvidia's Huang warns. CEO Huang said"),
                                  ("Jensen", "Huang", "Nvidia CEO Jensen Huang and his sister Alice Huang"),
                                  ("Elon", "Musk", "Tesla Musk pay package"),
                                  ("Chris", "Hollen", "Senator Van Hollen says"),
                                  ("Raffaele", "Fitto", "Vice-President Fitto said"),
                                  ("Donald", "Trump", "Officials brief Trump in Washington. Trump's aides")]:
            self.assertEqual(E.namesake(first, last, text, name_words=["Chris", "Van", "Hollen"] if last == "Hollen" else ()), "", text)


if __name__ == "__main__":
    unittest.main()
