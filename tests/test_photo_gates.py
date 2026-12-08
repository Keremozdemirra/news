"""WP4 photo, face and licence gates (audit 2026-12-02). Every fixture is a real record or headline of that audit.

- the drawn photo's creator and licence come from Commons, not the credit string, at build and at publish (2a, 2b)
- the leader and namesake regression set: bad news, surname-first and Jr/Sr show no portrait (2c, 2d)
- a face goes on the card only for a person the cover headline names (2c)
- the logo badge is the story's own company or none (2e)
- a photo shares a whole-word name with the story, or the card is type (2f)
- type never covers a detected face; a head that fills the frame is refused (3e)
"""
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from aidaily import desk, entities, gate, leaders, photometa
from aidaily import templates as T

try:
    from test_desk import Tmp          # unittest discovery and scripts/run_tests.py run with tests/ on the path
except ImportError:
    from tests.test_desk import Tmp    # python -m unittest tests.test_photo_gates from the repository root

PHOTOS = os.path.join(os.path.dirname(__file__), "fixtures", "photos")
PD = "Photo: U.S. Air Force / Trevor Cokley, Public domain, via Wikimedia Commons"
MUSK = "Elon Musk (54816836217) (cropped 2) (b).jpg"
REPORT = ("The company said the change reaches every customer this week, a decision a court blocked once. Its rivals have not "
          "announced a matching plan so far.")


def info(lic="CC BY 4.0", artist="Anders Eidesvik", sha1="a" * 40, credit="", cats="", attribution="", exif=None):
    """An imageinfo as Commons' extmetadata returns it."""
    meta = {"LicenseShortName": {"value": lic}, "Artist": {"value": artist}, "Credit": {"value": credit},
            "Categories": {"value": cats}, "Attribution": {"value": attribution}}
    return {"extmetadata": meta, "sha1": sha1, "metadata": exif or []}


class TruthCase(unittest.TestCase):
    """photometa.truth and refresh_truth with Commons stubbed: nothing leaves the process."""

    def setUp(self):
        self.calls = []
        self.answers = {}
        old = (photometa.LIVE, photometa.LOOKUP)
        photometa.reset_truth()
        photometa.LIVE = True
        photometa.LOOKUP = self.lookup
        self.addCleanup(lambda: (setattr(photometa, "LIVE", old[0]), setattr(photometa, "LOOKUP", old[1]), photometa.reset_truth()))

    def lookup(self, f):
        self.calls.append(f)
        a = self.answers[f]
        if isinstance(a, Exception):
            raise a
        return a


class CommonsIsTheTruth(TruthCase):
    def test_a_credit_that_is_not_the_files_is_found_without_the_credit_string_agreeing_with_itself(self):
        """2026-11-26-1446-5: the record said Public domain, USAF; Commons says Gage Skidmore, CC BY-SA 4.0. The story frame
        went out to Instagram printing BY-SA."""
        self.answers[MUSK] = info("CC BY-SA 4.0", "Gage Skidmore")
        post = {"photo_file": MUSK, "credit": PD, "created": "2026-11-26T14:00:00+00:00", "photo_meta": photometa.build(MUSK, PD)}
        self.assertEqual(photometa.check_post(post), [])  # the old audit: a string compared with itself
        photometa.refresh_truth(post)
        bad = photometa.truth_problems(post)
        self.assertTrue(any("ShareAlike" in x and "Gage Skidmore" in x for x in bad), bad)

    def test_the_wrong_creator_with_an_allowed_licence_is_found_too(self):
        """2026-11-26-1542-4 Altria: stored Packer1028 CC0; Commons has Eden, Janine and Jim, CC BY 2.0."""
        f = "Altria Building (8156028882).jpg"
        self.answers[f] = info("CC BY 2.0", "Eden, Janine and Jim from New York City")
        post = {"photo_file": f, "credit": "Photo: Packer1028, CC0, via Wikimedia Commons"}
        photometa.refresh_truth(post)
        bad = photometa.truth_problems(post)
        self.assertEqual(len(bad), 1)
        self.assertIn("Eden, Janine and Jim", bad[0])
        right = {"photo_file": f, "credit": "Photo: Eden, Janine and Jim from New York City, CC BY 2.0, via Wikimedia Commons"}
        photometa.refresh_truth(right)
        self.assertEqual(photometa.truth_problems(right), [])

    def test_the_meta_is_built_from_commons_not_from_the_credit(self):
        self.answers[MUSK] = info("CC BY-SA 4.0", "Gage Skidmore", sha1="b" * 40)
        m = photometa.build_verified(MUSK, PD)
        self.assertEqual((m["creator"], m["licence"], m["commons_sha1"]), ("Gage Skidmore", "CC BY-SA 4.0", "b" * 40))
        self.assertIn("verified_at", m)
        # so the credit that is drawn no longer equals the meta, and the old audit says so as well
        post = {"photo_file": MUSK, "credit": PD, "photo_meta": m}
        self.assertTrue(any("credit differs" in x for x in photometa.check_post(post)))

    def test_one_lookup_per_file_and_run(self):
        self.answers["a.jpg"] = info()
        for _ in range(3):
            photometa.truth("a.jpg")
        self.assertEqual(self.calls, ["a.jpg"])
        photometa.reset_truth()
        photometa.truth("a.jpg")
        self.assertEqual(self.calls, ["a.jpg", "a.jpg"])

    def test_commons_unreachable_is_no_answer_and_is_asked_again(self):
        self.answers["a.jpg"] = OSError("network down")
        self.assertIsNone(photometa.truth("a.jpg"))
        self.answers["a.jpg"] = info()
        self.assertEqual(photometa.truth("a.jpg")["creator"], "Anders Eidesvik")

    def test_a_file_that_is_not_on_commons_may_not_be_drawn(self):
        self.answers["gone.jpg"] = KeyError("imageinfo")
        post = {"photo_file": "gone.jpg", "credit": "Photo: A, CC0, via Wikimedia Commons"}
        photometa.refresh_truth(post)
        self.assertTrue(any("not on Commons" in x for x in photometa.truth_problems(post)))

    def test_every_banned_licence_and_agency_is_refused_from_commons_data(self):
        cases = [("CC BY-SA 2.0", "A", ""), ("CC BY-NC 4.0", "A", ""), ("CC BY-ND 2.0", "A", ""), ("OGL v3.0", "A", ""),
                 ("CC BY 4.0", "Getty Images", ""), ("CC BY 4.0", "A", "UPI"), ("CC BY 4.0", "Magnum Photos", ""),
                 ("CC BY 2.0", "Yonhap", ""), ("CC BY 4.0", "A", "Corbis via Getty")]
        for lic, artist, credit in cases:
            with self.subTest(lic=lic, artist=artist, credit=credit):
                ok, _, why, _, _ = entities.photo_verdict(info(lic, artist, credit=credit))
                self.assertFalse(ok)
                self.assertTrue(why)
        self.assertTrue(entities.photo_verdict(info("CC0", "Anders Eidesvik"))[0])
        self.assertTrue(entities.photo_verdict(info("Public domain", "Wikimedia Commons", credit="Own work"))[0])
        # the attribution field is read too, and a US-only public-domain file is refused from its categories
        self.assertFalse(entities.photo_verdict(info("CC BY 4.0", "A", attribution="Photo: Reuters"))[0])
        self.assertFalse(entities.photo_verdict(info("Public domain", "A", cats="Images|PD US no notice|Photos"))[0])

    def test_photo_ok_is_unchanged_for_the_old_callers(self):
        ok, credit = entities.photo_ok(info("CC BY 4.0", "Anders Eidesvik"))
        self.assertEqual((ok, credit), (True, "Photo: Anders Eidesvik, CC BY 4.0, via Wikimedia Commons"))
        self.assertEqual(entities.photo_ok(info("CC BY-SA 4.0")), (False, ""))

    def test_a_file_replaced_on_commons_after_the_card_was_cut_is_found(self):
        self.answers["a.jpg"] = info(sha1="a" * 40)
        credit = "Photo: Anders Eidesvik, CC BY 4.0, via Wikimedia Commons"
        post = {"photo_file": "a.jpg", "credit": credit}
        photometa.seal(post)
        self.assertEqual(post["photo_meta"]["commons_sha1"], "a" * 40)
        photometa.reset_truth()
        self.answers["a.jpg"] = info(sha1="c" * 40)
        photometa.refresh_truth(post)
        self.assertTrue(any("replaced on Commons" in x for x in photometa.truth_problems(post)))

    def test_the_drawn_image_and_its_source_are_hashed_and_a_swapped_image_is_found(self):
        self.answers["a.jpg"] = info()
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "photo.jpg").write_bytes(b"first")
            post = {"photo_file": "a.jpg", "credit": "Photo: Anders Eidesvik, CC BY 4.0, via Wikimedia Commons"}
            photometa.seal(post, d)
            self.assertEqual(post["photo_meta"]["drawn_sha256"], photometa.sha256(Path(d) / "photo.jpg"))
            self.assertEqual(photometa.truth_problems(post), [])
            (Path(d) / "photo.jpg").write_bytes(b"another image")
            photometa.refresh_truth(post, d)
            self.assertTrue(any("not the image that was cut" in x for x in photometa.truth_problems(post)))

    def test_both_photos_of_a_two_photo_card_are_checked(self):
        self.answers["a.jpg"] = info()
        self.answers["b.jpg"] = info("CC BY-SA 4.0", "B")
        post = {"photo_file": "a.jpg", "credit": "Photo: Anders Eidesvik, CC BY 4.0, via Wikimedia Commons",
                "photos": [{"file": "a.jpg", "credit": "x"}, {"file": "b.jpg", "credit": "Photo: B, CC BY 4.0, via Wikimedia Commons"}]}
        photometa.refresh_truth(post)
        bad = photometa.truth_problems(post)
        self.assertEqual(len(bad), 1)
        self.assertIn("card photo 'b.jpg'", bad[0])

    def test_offline_nothing_is_asked_and_nothing_is_required(self):
        photometa.LIVE = False
        post = {"photo_file": "a.jpg", "credit": "x", "created": "2026-12-03T10:00:00+00:00"}
        self.assertFalse(photometa.refresh_truth(post))
        self.assertEqual(self.calls, [])
        self.assertEqual(photometa.truth_problems(post), [])
        # build() is what an offline run falls back to, as before
        self.assertIsNone(photometa.build_verified("a.jpg", ""))

    def test_live_a_new_post_with_no_check_drops_its_photo_and_an_old_one_is_left_alone(self):
        new = {"photo_file": "a.jpg", "credit": "x", "created": "2026-12-03T10:00:00+00:00"}
        old = {"photo_file": "a.jpg", "credit": "x", "created": "2026-12-02T10:00:00+00:00"}
        self.assertTrue(any("never checked" in x for x in photometa.truth_problems(new)))
        self.assertEqual(photometa.truth_problems(old), [])

    def test_a_check_that_could_not_be_renewed_expires(self):
        self.answers["a.jpg"] = info()
        post = {"photo_file": "a.jpg", "credit": "Photo: Anders Eidesvik, CC BY 4.0, via Wikimedia Commons"}
        photometa.refresh_truth(post)
        self.assertEqual(photometa.truth_problems(post), [])
        later = photometa._now() + __import__("datetime").timedelta(hours=photometa.STALE_HOURS + 1)
        self.assertTrue(any("could not be checked" in x for x in photometa.truth_problems(post, now=later)))
        # and an outage during the refresh keeps the earlier answer
        photometa.reset_truth()
        self.answers["a.jpg"] = OSError("down")
        self.assertFalse(photometa.refresh_truth(post))
        self.assertEqual(photometa.truth_problems(post), [])

    def test_the_cache_name_of_two_long_titles_differs(self):
        a = "A very long title " * 8 + "one.jpg"
        b = "A very long title " * 8 + "two.jpg"
        self.assertNotEqual(entities.cache_name(a), entities.cache_name(b))
        self.assertEqual(entities.cache_name("Oslo harbour 2020.jpg"), "img-oslo-harbour-2020-jpg.jpg")

    def test_dhash_tells_two_photos_apart(self):
        a = Path(PHOTOS, "portrait-clear.jpg").read_bytes()
        b = Path(PHOTOS, "tight-portrait.jpg").read_bytes()
        self.assertEqual(photometa.distance(photometa.dhash(a), photometa.dhash(a)), 0)
        self.assertGreater(photometa.distance(photometa.dhash(a), photometa.dhash(b)), 0)
        self.assertIsNone(photometa.dhash(b"not an image"))


class AuditReadsTheTruth(Tmp):
    """desk.audit holds a photo whose Commons record says no; a photo problem drops the photo, never the post."""

    def post(self, **kw):
        base = dict(status="held", tier="web", gate=[], layout="photo", body=REPORT, sources=["Axios", "CNBC"])
        base.update(kw)
        self.n = getattr(self, "n", 0) + 1
        return json.loads(self.write_post(f"t{self.n}", **base).read_text())

    def test_a_sharealike_photo_under_a_public_domain_record_is_a_photo_problem(self):
        p = self.post(headlines=["SpaceX to give one share of its stock to every active Trump Account"], topic="Business",
                      photo_file=MUSK, photo_kind="company", credit=PD, company="SpaceX", venue="")
        p["photo_meta"] = photometa.build(MUSK, PD)
        p["photo_truth"] = {"at": photometa._now().isoformat(timespec="seconds"),
                            "files": {MUSK: {"file": MUSK, "ok": False, "why": "licence 'CC BY-SA 4.0' is ShareAlike, NonCommercial or NoDerivatives",
                                             "creator": "Gage Skidmore", "licence": "CC BY-SA 4.0", "credit": "", "sha1": ""}}}
        held = desk.audit(p)
        self.assertTrue(any("Gage Skidmore" in x and "may not be drawn" in x for x in held), held)
        self.assertTrue(desk.photo_only([x for x in held if "may not be drawn" in x]))

    def test_a_photo_that_shares_no_name_with_the_story_is_a_photo_problem(self):
        """2026-12-01-1111-2: 'The bank building facade.jpg' (a Philadelphia bank) on the West Bank churches story."""
        kw = dict(headlines=["Israeli settlers attack churches in two West Bank villages near Ramallah"], topic="World",
                  dek="Residents said the settlers set fire to two churches overnight.", photo_file="The bank building facade.jpg",
                  photo_kind="place", credit="Photo: Tony Webster, CC BY 2.0, via Wikimedia Commons")
        held = desk.audit(self.post(**kw))
        self.assertTrue(any("shows nothing the headline or dek names" in x for x in held), held)
        self.assertTrue(desk.photo_only([x for x in held if "shows nothing" in x]))

    def test_the_melbourne_skyline_on_an_rba_story_is_dropped_and_the_banks_own_building_is_not(self):
        """2026-11-30-0254-2 (published): the RBA sits in Sydney."""
        cr = "Photo: Tony Webster, CC BY 2.0, via Wikimedia Commons"
        kw = dict(headlines=["Reserve Bank of Australia official says operational risk is rising"], topic="Economy",
                  dek="The bank's deputy governor spoke on Tuesday.", photo_kind="place", credit=cr, venue="Reserve Bank of Australia",
                  orgs=["Reserve Bank of Australia"])
        held = desk.audit(self.post(photo_file="AUS Melbourne, Central Business District, Skyline 001.jpg", **kw))
        self.assertTrue(any("shows nothing the headline or dek names" in x for x in held), held)
        ok = self.post(photo_file="Reserve Bank of Australia, Sydney.jpg", **kw)
        self.assertFalse(any("shows nothing" in x for x in desk.audit(ok)))

    def test_a_venue_the_writer_gave_and_the_file_names_is_the_stories_own_place(self):
        kw = dict(headlines=["Buffett's $6 billion Japan bet returns more than 500% on average"], topic="Markets", person="Warren Buffett",
                  dek="Buffett spread the $6 billion across five Japanese trading houses.",
                  photo_file="Artefacts at Tokyo Stock Exchange (13864).jpg", photo_kind="place",
                  credit="Photo: Tony Webster, CC BY 2.0, via Wikimedia Commons", venue="Tokyo Stock Exchange")
        self.assertEqual([x for x in desk.audit(self.post(**kw)) if "shows nothing" in x], [])

    def test_a_vetted_scene_and_a_sport_ground_keep_their_photo(self):
        cr = "Photo: Tony Webster, CC BY 2.0, via Wikimedia Commons"
        scene = self.post(headlines=["Markets rally as oil falls"], topic="Markets", photo_file="Stockmarket.jpg", photo_kind="scene", credit=cr)
        self.assertEqual([x for x in desk.audit(scene) if "shows nothing" in x], [])

    def test_a_face_is_for_a_person_the_cover_headline_names(self):
        """2026-12-01-1359-1: Kristen Michal's face under 'Estonia closes its Friendship Bridge', named only in the report."""
        kw = dict(headlines=["Estonia closes its Friendship Bridge border crossing with Russia"], topic="World", person="Kristen Michal",
                  dek="Prime Minister Kristen Michal said the crossing closes on Thursday.", photo_file="Kristen Michal in 2024 (cropped).jpg",
                  photo_kind="person", credit="Photo: FinnishGovernment, CC BY 2.0, via Wikimedia Commons")
        held = desk.audit(self.post(**kw))
        self.assertTrue(any("cover headline does not name" in x for x in held), held)
        named = desk.audit(self.post(**dict(kw, headlines=["Estonia's Michal closes the Friendship Bridge border crossing with Russia"])))
        self.assertFalse(any("does not name" in x for x in named), named)
        # the cover is what the reader sees: a cover that drops the name drops the face as well
        cover = desk.audit(self.post(**dict(kw, headlines=["Estonia's Michal closes the Friendship Bridge"], cover="Estonia shuts its Russian border bridge")))
        self.assertTrue(any("cover headline does not name" in x for x in cover), cover)

    def test_a_short_surname_is_not_a_substring_of_an_ordinary_word(self):
        """2026-12-02-0645-2 Kim Jong Un ('un' in 'under'), 2026-12-02-0318-2 Leo Ng ('ng' in every -ing)."""
        for person, head, file_ in (("Kim Jong Un", "North Korea tests a missile under UN scrutiny until Friday", "Kim Jong-un (2019).jpg"),
                                    ("Leo Ng", "Singapore is testing and trying a new housing grant", "Leo Ng.jpg")):
            with self.subTest(person=person):
                held = desk.audit(self.post(headlines=[head], dek="Officials met on Tuesday.", body=REPORT, topic="World", person=person,
                                            photo_file=file_, photo_kind="person", credit="Photo: A, CC BY 4.0, via Wikimedia Commons"))
                self.assertTrue(any("who the text does not name" in x for x in held), held)
        ok = self.post(headlines=["Kim vows more missile tests"], dek="Kim Jong Un said so.", topic="World", person="Kim Jong Un",
                       photo_file="Kim Jong-un (2019).jpg", photo_kind="person", credit="Photo: A, CC BY 4.0, via Wikimedia Commons")
        self.assertFalse(any("does not name" in x for x in desk.audit(ok)))

    def test_jensen_huang_over_alice_huang_and_over_huang_wei(self):
        """2026-12-02-0318-1 (published, deleted) and the surname-first variant."""
        cr = "Photo: Anders Eidesvik, CC BY 4.0, via Wikimedia Commons"
        for head in ("Filings show nearly 400 Nvidia AI servers at firms tied to Alice Huang",
                     "Huang Wei, Nvidia supplier, is arrested in Taiwan"):
            with self.subTest(head=head):
                held = desk.audit(self.post(headlines=[head], topic="Tech", person="Jensen Huang", company="Nvidia", dek="Prosecutors said so.",
                                            photo_file="Jensen huang stanford 2026-04-30 008 (cropped).jpg", photo_kind="person", credit=cr))
                self.assertTrue(any("the story names" in x for x in held), held)

    def test_junior_is_not_senior(self):
        cr = "Photo: Daniel Torok, Public domain, via Wikimedia Commons"
        held = desk.audit(self.post(headlines=["Donald Trump Jr. said the family trust will buy more stock"], topic="Politics", person="Donald Trump",
                                    dek="He spoke on Tuesday.", photo_file="Donald Trump official portrait.jpg", photo_kind="person", credit=cr))
        self.assertTrue(any("the story names Donald Trump Jr." in x for x in held), held)


class LeaderAndNamesakeRegression(unittest.TestCase):
    """The 24+ headline set of the audit (PL-08, IGC-01): no portrait on bad news, on a surname-first namesake or on a Jr."""

    SET = json.loads(Path(__file__).with_name("fixtures").joinpath("leader_headlines.json").read_text())
    NEGATIVE, SURNAME, POSITIVE = SET["negative"], SET["surname"], SET["positive"]

    def test_bad_news_shows_no_portrait(self):
        for head, co in self.NEGATIVE:
            with self.subTest(head=head):
                self.assertEqual(leaders.for_story({"headline": head, "company": co}), ("", ""))

    def test_surname_first_and_given_name_namesakes_show_no_portrait(self):
        for head, co in self.SURNAME:
            with self.subTest(head=head):
                self.assertEqual(leaders.for_story({"headline": head, "company": co}), ("", ""))

    def test_the_leader_still_stands_for_a_neutral_headline(self):
        for head, co, who in self.POSITIVE:
            with self.subTest(head=head):
                # since 8 Dec 2026 the portrait needs the full name in the text
                self.assertEqual(leaders.for_story({"headline": head, "dek": f"{who} spoke.", "company": co})[0], who)
                if who not in head:
                    self.assertEqual(leaders.for_story({"headline": head, "company": co})[0], "")

    def test_a_namesake_in_the_dek_counts_too(self):
        s = {"headline": "Nvidia expands in Taiwan", "company": "Nvidia", "dek": "The deal was signed by Alice Huang, a local supplier."}
        self.assertEqual(leaders.for_story(s), ("", ""))
        self.assertEqual(leaders.for_story(dict(s, dek="Jensen Huang signed on Tuesday."))[0], "Jensen Huang")

    def test_openai_has_a_role_for_the_person_search(self):
        self.assertTrue(leaders.for_story({"headline": "OpenAI launches a model", "dek": "Sam Altman said so.", "company": "OpenAI"})[1])

    def test_the_total_regression_set_is_over_two_dozen(self):
        self.assertGreaterEqual(len(self.NEGATIVE) + len(self.SURNAME) + len(self.POSITIVE), 24)

    def test_namesake_reads_surname_first_given_name_and_generation(self):
        n = entities.namesake
        self.assertEqual(n("Jensen", "Huang", "firms tied to Alice Huang"), "Alice Huang")
        self.assertEqual(n("Jensen", "Huang", "Huang Wei, Nvidia supplier, is arrested"), "Huang Wei")
        self.assertEqual(n("Donald", "Trump", "Donald Trump Jr. said the family trust"), "Donald Trump Jr.")
        self.assertEqual(n("Donald", "Trump", "Trump Jr. said the family trust"), "Donald Trump Jr.")
        self.assertEqual(n("Donald", "Trump", "Donald Trump Sr. was a builder"), "Donald Trump Sr.")
        self.assertEqual(n("Donald", "Trump", "Donald Trump and Donald Trump Jr. spoke"), "")
        for same in ("Nvidia's Huang says", "Nvidia CEO Jensen Huang says", "Nvidia Huang says", "Huang says chips", "Trump Media shares fall",
                     "Huang Monday said", "Trump Tower opens", "Huang Nvidia"):
            with self.subTest(text=same):
                self.assertEqual(n("Jensen", "Huang", same, ("Jensen", "Huang", "nvidia")) if "Huang" in same else n("Donald", "Trump", same), "")
        # the junior's own photo is fine on the junior's own story
        self.assertEqual(n("Donald", "Trump", "Donald Trump Jr. said", name_words=["Donald", "Trump", "Jr."]), "")
        self.assertEqual(entities.split_name("Donald Trump Jr."), ("Donald", "Trump", "Jr."))
        self.assertEqual(entities.split_name("Kim Jong Un"), ("Kim", "Un", ""))

    def test_surname_named_is_whole_word(self):
        s = entities.surname_named
        self.assertFalse(s("Kim Jong Un", "Russia under pressure until the union meets"))
        self.assertFalse(s("Leo Ng", "testing and trying"))
        self.assertTrue(s("Leo Ng", "Leo Ng quits"))
        self.assertTrue(s("Leo Ng", "Ng quits"))
        self.assertTrue(s("Kim Jong Un", "Kim vows more tests"))
        self.assertTrue(s("Sam Altman", "Altman says"))
        self.assertFalse(s("Sam Altman", "Sam says"))  # a given name alone names nobody
        self.assertTrue(s("Pedro Sánchez", "Sánchez calls an election"))
        self.assertFalse(s("", "anything"))


class SceneNeedsAreNotLoose(unittest.TestCase):
    def test_a_radio_tower_is_not_the_picture_for_government_networks(self):
        """2026-12-01-0353-1: 'Katrin Radio Tower.jpg' on 'Canada says AI tools appear involved in intrusion into government networks'."""
        from aidaily import scenes
        data = scenes.load()
        items = [i for r in data["rules"] + data["sport"] for i in r["files"]] + [i for t in data["topics"].values() for i in t]
        tower = next(i for i in items if i["file"] == "Katrin Radio Tower.jpg")
        self.assertFalse(scenes.fits(tower, "Canada says AI tools appear involved in intrusion into government networks"))
        self.assertTrue(scenes.fits(tower, "Verizon expands its 5G mobile networks in rural areas"))


class BadgeIsTheCompany(unittest.TestCase):
    def test_the_rival_in_the_headline_gets_no_badge(self):
        """2026-11-30-0843-2: 'Amazon announces AI word processor and spreadsheet apps to rival Microsoft': Microsoft's badge on the cover."""
        story = {"company": "Amazon"}
        a = {"logos": ["file:///microsoft.svg", "file:///amazon.svg"], "logo_names": ["Microsoft", "Amazon"]}
        self.assertEqual([n for _, n in T.card_logos(story, a)], ["Amazon"])
        self.assertEqual([n for _, n in T.card_logos({"company": "Microsoft"}, a)], ["Microsoft"])
        self.assertEqual(T.card_logos({"company": "Meta"}, a), [])
        self.assertEqual(T.card_logos({"company": ""}, a), [])  # no company, no badge
        self.assertEqual([n for _, n in T.card_logos({"company": "AMAZON "}, a)], ["Amazon"])  # case and spacing

    def test_the_slide_two_logo_is_the_company_as_before(self):
        story = {"company": "Amazon", "headline": "Amazon announces apps to rival Microsoft",
                 "_assets": {"logo": "file:///amazon.svg", "logo_names": ["Amazon", "Microsoft"], "logos": ["file:///amazon.svg", "file:///m.svg"]}}
        self.assertEqual(T._own_logo(story), ("file:///amazon.svg", "Amazon"))


class PersonPhotoNeedsTheNameOnTheCover(unittest.TestCase):
    def pick(self, story):
        seen = []
        with mock.patch.object(T, "_look", side_effect=lambda st, chances, *a, **k: (seen.append(chances), (None, "", "", "", ""))[1]), \
                mock.patch("aidaily.scenes.photo", return_value=(None, "", "", "")), \
                mock.patch.object(T, "_reusable", return_value=set()):
            T.pick_photo(story, story["headline"], story.get("company", ""), fetch=True)
        return seen[0]

    def test_a_person_the_headline_does_not_name_is_not_searched(self):
        s = {"headline": "Estonia closes its Friendship Bridge border crossing with Russia", "person": "Kristen Michal", "topic": "World"}
        self.assertEqual(self.pick(s)[0][1][0], "")
        named = dict(s, headline="Estonia's Michal closes the Friendship Bridge")
        self.assertEqual(self.pick(named)[0][1][0], "Kristen Michal")

    def test_the_cover_headline_decides(self):
        # a cover line that drops the story's person gives way to the full headline (templates.cover_drops_meaning), which names him
        s = {"headline": "Estonia's Michal closes the Friendship Bridge", "cover": "Estonia shuts its Russian border bridge",
             "person": "Kristen Michal", "topic": "World"}
        self.assertEqual(self.pick(s)[0][1][0], "Kristen Michal")
        # a cover line that keeps no name of his, over a headline that never named him either, searches nobody
        s = {"headline": "Estonia closes its Friendship Bridge border crossing", "cover": "Estonia shuts its Russian border bridge",
             "person": "Kristen Michal", "topic": "World"}
        self.assertEqual(self.pick(s)[0][1][0], "")


class TypeNeverCoversAFace(unittest.TestCase):
    """The gate: every text box and every plate against the face the page reports, on any kind of photo; a head that fills
    its frame is refused. Under post design v3 the page says where each photo is drawn and where its face is
    (gate.MEASURE), so the checks read that measurement: gate.face_problems and gate.frame_filled stand where
    photo_text_problems stood."""

    def page(self, text, kind="company", face=(400, 100, 700, 600)):
        photo = {"x1": 0, "y1": 0, "x2": 1080, "y2": 1350, "kind": kind, "lettering": False, "cutout": False, "face": list(face) if face else None,
                 "src": "file://" + os.path.join(PHOTOS, "portrait-clear.jpg"), "drawn": [0, 0, 1080, 1350]}
        return {"text": text, "photos": [photo], "plates": []}

    def test_the_kicker_over_the_photo_counts_not_only_the_big_type(self):
        kicker = self.page([{"t": "WORLD", "x1": 380, "y1": 500, "x2": 600, "y2": 530, "fs": 26}])
        self.assertTrue(any("WORLD" in p for p in gate.face_problems(kicker)))
        clear = self.page([{"t": "WORLD", "x1": 380, "y1": 800, "x2": 600, "y2": 830, "fs": 26}])
        self.assertEqual(gate.face_problems(clear), [])
        # v3 is stricter than the card it replaced: a credit is type too, and it may not lie on a face either
        credit = self.page([{"t": "Photo: A", "x1": 400, "y1": 500, "x2": 700, "y2": 520, "fs": 22}])
        self.assertTrue(any("Photo: A" in p for p in gate.face_problems(credit)))
        # a plate counts as a whole, whatever the type on it
        plate = dict(self.page([]), plates=[{"x1": 72, "y1": 550, "x2": 1008, "y2": 900}])
        self.assertEqual(gate.face_problems(plate), ["type over the face: a plate"])

    def test_a_head_that_fills_the_frame_is_refused(self):
        with mock.patch.object(gate, "face_share", return_value=0.95):
            got = gate.frame_filled(self.page([], "person"))
            self.assertTrue(any("fills the frame" in p for p in got), got)
        # a whole face with ears and neck reads 0.7 to 0.8 on this detector (Jensen Huang's portraits): not refused
        for share in (0.45, 0.8):
            with mock.patch.object(gate, "face_share", return_value=share):
                self.assertEqual(gate.frame_filled(self.page([], "person")), [])

    def test_a_skin_coloured_place_is_not_a_head_filling_the_frame(self):
        # the detector is a skin mask: Zurich airport gates (2026-11-26-1446-10) read 1.13, an Egyptian textile (1830-3) 1.16
        for kind in ("company", "place", "scene"):
            with mock.patch.object(gate, "face_share", return_value=1.13):
                self.assertEqual(gate.frame_filled(self.page([], kind)), [], kind)
        with mock.patch.object(gate, "face_share", return_value=0.95):   # a leader's photo filed under the company
            self.assertTrue(any("fills the frame" in p for p in gate.frame_filled(self.page([], "company"), {"_leader": {"name": "Jensen Huang", "company": "Nvidia"}})))

    def test_the_share_is_asked_of_the_box_the_photo_is_drawn_in(self):
        seen = []
        with mock.patch.object(gate, "face_share", side_effect=lambda src, w, h, *a, **k: seen.append((w, h)) or 0.2):
            m = self.page([], "person")
            m["photos"][0].update(x1=72, y1=144, x2=643, y2=904)        # a narrow window on a paper cover
            gate.frame_filled(m)
        self.assertEqual(seen, [(571, 760)])


if __name__ == "__main__":
    unittest.main()
