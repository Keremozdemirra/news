"""Somebody looks at the picture (10 Dec 2026): a hockey rink ran on a mining company, a Philadelphia bank on the West Bank."""
import json
import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from aidaily import covers, desk, entities, photoeye, relevance, templates as T

FIX = Path(__file__).resolve().parent / "fixtures" / "qa" / "good-cover-huang.jpg"
STORY = {"headline": "US in talks with First Quantum on copper smelter", "title": "US in talks with First Quantum on copper smelter",
         "company": "First Quantum", "dek": "", "summary": "", "topic": "Business"}


def says(ok, why="a hockey rink"):
    line = json.dumps({"type": "result", "result": json.dumps({"ok": ok, "why": why}), "modelUsage": {"m": {}}})
    return mock.Mock(return_value=SimpleNamespace(returncode=0, stdout=line, stderr=""))


class Eye(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        for x in (mock.patch.object(desk, "STATE", Path(self.tmp.name)), mock.patch.dict(os.environ, {"PHOTO_EYE": "1"}),
                  mock.patch.dict(desk.CONFIG["growth"], {"photo_eye": True}),
                  mock.patch.object(photoeye, "facts", return_value="")):   # Commons' record is test_recognisable's; no network here
            x.start()
            self.addCleanup(x.stop)

    def test_a_no_is_a_refusal_and_is_asked_once(self):
        run = says(False)
        for _ in range(2):
            self.assertIn("a hockey rink", photoeye.refuses(FIX, "Rink.jpg", STORY, runner=run))
        self.assertEqual(run.call_count, 1)
        self.assertEqual(list(desk._load(desk.STATE / "photo-eye.json", {})["days"].values())[0], {"calls": 1, "refused": 1, "error": 0})

    def test_a_yes_passes(self):
        self.assertEqual(photoeye.refuses(FIX, "Mine.jpg", STORY, runner=says(True)), "")

    def test_a_look_that_fails_refuses_this_time_and_is_asked_again(self):
        broken = mock.Mock(return_value=SimpleNamespace(returncode=1, stdout="", stderr="x"))
        self.assertEqual(photoeye.refuses(FIX, "Rink.jpg", STORY, runner=broken), photoeye.UNSEEN)
        self.assertTrue(photoeye.refuses(FIX, "Rink.jpg", STORY, runner=says(False)))

    def test_off_without_the_environment(self):
        run = says(False)
        with mock.patch.dict(os.environ, {"PHOTO_EYE": ""}):
            self.assertEqual(photoeye.refuses(FIX, "Rink.jpg", STORY, runner=run), "")
        run.assert_not_called()

    def test_a_check_that_cannot_see_raises_the_alarm(self):
        """10 Dec 2026: its first day in CI it had no Pillow, every look failed and nothing said so."""
        broken = mock.Mock(return_value=SimpleNamespace(returncode=1, stdout="", stderr="x"))
        for n in range(4):
            self.assertEqual(photoeye.alarms(desk.now()), [])
            photoeye.refuses(FIX, f"{n}.jpg", STORY, runner=broken)
        self.assertEqual(photoeye.alarms(desk.now())[0][0], "photo-eye-blind")

    def test_every_job_that_looks_has_what_it_needs(self):
        root = Path(__file__).resolve().parent.parent / ".github" / "workflows"
        daily, publish = (root / "daily.yml").read_text(), (root / "publish.yml").read_text()
        self.assertLess(daily.index("requirements-build.txt"), daily.index("PHOTO_EYE"))
        for step in publish.split("      - name: "):
            if "PHOTO_EYE" in step:
                self.assertIn("requirements-build.txt", step)

    def test_the_day_has_a_cap(self):
        run = says(True)
        with mock.patch.object(photoeye, "DAILY_CALLS", 1):
            photoeye.refuses(FIX, "a.jpg", STORY, runner=run)
            photoeye.refuses(FIX, "b.jpg", STORY, runner=run)
        self.assertEqual(run.call_count, 1)

    def test_the_cover_search_takes_the_next_photo(self):
        def fresh(subjects, used, **k):
            f = next((x for x in ("Rink.jpg", "Mine.jpg") if x not in used), "")
            return (FIX, "Photo: x, CC0", f) if f else (None, "", "")
        post = dict(STORY, headlines=[STORY["headline"]])
        with mock.patch.object(entities, "fresh_photo", side_effect=fresh), \
                mock.patch.object(photoeye, "refuses", side_effect=lambda p, f, *a, **k: "no" if f == "Rink.jpg" else ""):
            self.assertEqual(covers.cover_photo(post)[2], "Mine.jpg")

    def test_the_card_picker_takes_the_next_photo(self):
        def fresh(subjects, used, **k):
            f = next((x for x in ("First Quantum rink.jpg", "First Quantum mine.jpg") if x not in used), "")
            return (FIX, "Photo: x, CC0", f) if f else (None, "", "")
        with mock.patch.object(entities, "fresh_photo", side_effect=fresh), mock.patch.object(relevance, "enabled", return_value=False), \
                mock.patch.object(relevance, "categories", return_value=""), mock.patch.object(entities, "_commons_info", return_value={}), \
                mock.patch.object(T, "_company_home", return_value=set()), mock.patch.object(T.homeland, "story_home", return_value=set()), \
                mock.patch.object(T.homeland, "wrong_country", return_value=""), mock.patch.object(T.focus, "prominent_heads", return_value=0), \
                mock.patch.object(photoeye, "refuses", side_effect=lambda p, f, *a, **k: "no" if "rink" in f else ""):
            got = T._look(dict(STORY), [("company", ("First Quantum", False), None)], set(), "", False, STORY["title"], STORY["title"],
                          ["First Quantum"], "", True)
        self.assertEqual(got[2], "First Quantum mine.jpg")


    def test_an_explicit_yes_needs_somebody_to_have_looked(self):
        broken = mock.Mock(return_value=SimpleNamespace(returncode=1, stdout="", stderr="x"))
        self.assertFalse(photoeye.approves(FIX, "a.jpg", STORY, runner=broken))
        self.assertFalse(photoeye.approves(FIX, "b.jpg", STORY, runner=says(False)))
        self.assertTrue(photoeye.approves(FIX, "c.jpg", STORY, runner=says(True)))
        with mock.patch.dict(os.environ, {"PHOTO_EYE": ""}):
            self.assertFalse(photoeye.approves(FIX, "c.jpg", STORY, runner=says(True)))


class Supply(unittest.TestCase):
    """Half the stories of 9 and 10 Dec 2026 had no picture: the rules threw out the right ones too."""

    def post(self, headline, file_, **kw):
        return dict({"id": "x", "headlines": [headline], "dek": "", "body": "", "topic": "Business", "photo_file": file_, "credit_file": file_,
                     "photo_kind": "company", "credit": "Photo: A, CC BY 4.0, via Wikimedia Commons", "sources": ["Reuters"]}, **kw)

    def photo_problems(self, post):
        return [x for x in desk.audit(post) if isinstance(x, desk.PhotoProblem) and "photo_meta" not in x]

    def test_a_head_office_stands_where_it_stands(self):
        f, text = "Meta Platforms Headquarters Menlo Park California.jpg", "Meta brings its Muse personal AI agent to the UAE"
        self.assertIn("names ['us']", relevance.problem(f, text, "company", "AI"))
        self.assertEqual(relevance.problem(f, text, "company", "AI", owners=["Meta"]), "")
        self.assertTrue(relevance.problem("Careem office Menlo Park California.jpg", text, "company", "AI", owners=["Meta"]))
        self.assertEqual(self.photo_problems(self.post(text, f, company="Meta", orgs=["Meta"])), [])

    def test_a_reseller_shop_is_not_the_company(self):
        from aidaily import relevance as R
        self.assertIn("reseller", R.problem("MacStore, Gran Plaza Mazatlán, 8 de julio de 2023.jpg", "Apple's financing can lock iPhone apps", "company", "Business"))
        self.assertNotIn("reseller", R.problem("Apple park cupertino 2019.jpg", "Apple's financing can lock iPhone apps", "company", "Business"))

    def test_a_list_of_organisations_in_the_dek_is_no_subject(self):
        from aidaily import leaders as L
        head = "more australian kids use eight of ten platforms than before social media ban"
        story = {"headline": head, "dek": "TikTok and Snapchat use rose.", "orgs": ["TikTok", "Snapchat"]}
        self.assertEqual([s for t, s, _ in L.more_subjects(story, head, "") if t == "company"], [])
        one = dict(story, dek="TikTok use rose.", orgs=["TikTok"])
        self.assertIn(("TikTok", False), [s for t, s, _ in L.more_subjects(one, head, "") if t == "company"])

    def test_an_organisation_the_story_names_may_stand_for_it(self):
        # a regional Reserve Bank's tower is not the Fed that sets rates (10 Dec 2026), so the Board's own building stands for it
        fed = "Federal Reserve Bank Building, Boston, Massachusetts.jpg"
        self.assertTrue(self.photo_problems(self.post("Yen drops to its lowest since July after the Fed lifts rates", fed, topic="Markets",
                                                      orgs=["Federal Reserve"])))
        board = "Marriner S. Eccles Federal Reserve Board Building.jpg"
        self.assertEqual(self.photo_problems(self.post("Yen drops to its lowest since July after the Fed lifts rates", board, topic="Markets",
                                                       orgs=["Federal Reserve"])), [])
        tiktok = "TikTok Headquarters.jpg"
        head = "More Australian kids use eight of ten platforms than before the ban"
        self.assertEqual(self.photo_problems(self.post(head, tiktok, dek="TikTok and Instagram lead.", orgs=["TikTok", "Instagram"])), [])
        self.assertTrue(self.photo_problems(self.post(head, tiktok, orgs=["TikTok"])))   # only the report names it

    def test_a_thing_is_shown_only_after_a_yes(self):
        story = {"headline": "New South Wales to ban smart glasses in public schools", "dek": "", "company": "", "image_query": "smart glasses",
                 "topic": "Politics", "orgs": []}
        files = ["Smart glasses booth.jpg", "Smart glasses on a desk.jpg"]

        def fresh(subjects, used, **k):
            self.assertEqual(subjects[0][3], "object")
            f = next((x for x in files if x not in used), "")
            return (FIX, "Photo: x, CC0", f) if f else (None, "", "")
        for yes, want in (("Smart glasses on a desk.jpg", "Smart glasses on a desk.jpg"), ("", "")):
            with mock.patch.object(entities, "fresh_photo", side_effect=fresh), mock.patch.object(photoeye, "enabled", return_value=True), \
                    mock.patch.object(relevance, "categories", return_value=""), mock.patch.object(entities, "_commons_info", return_value={}), \
                    mock.patch.object(T.focus, "prominent_heads", return_value=0), mock.patch.object(T, "USED", set()), \
                    mock.patch.object(photoeye, "approves", side_effect=lambda p, f, *a, **k: f == yes):
                self.assertEqual(T.object_photo(story, story["headline"], "")[2] or "", want)
        self.assertEqual(T.object_photo(story, story["headline"], ""), (None, "", ""))   # nobody to look: no picture

    def test_a_looked_at_thing_is_shown_on_the_site_and_passes_the_audit(self):
        from aidaily import feedlayouts, site
        p = self.post("American Bar Association loses federal role accrediting law schools", "Stanford Law School June 2019.jpg", photo_kind="object",
                      topic="Politics")
        self.assertTrue(site.shows_photo(p))
        self.assertTrue(site.generic_photo(p))
        self.assertEqual(feedlayouts.photo_fit(dict(p, headline=p["headlines"][0])), "high")
        self.assertEqual(self.photo_problems(p), [])

    def test_the_files_of_a_thing_carry_all_its_words(self):
        with mock.patch.object(entities, "_search_titles", return_value=["Aircraft engine on a stand.jpg", "Aircraft on a runway.jpg", "Data centre roof.jpg",
                                                                         "Smart glasses worn by a woman.jpg", "Smart glasses.jpg"]):
            self.assertEqual(entities.fallback_files("aircraft engine", "object"), ["Aircraft engine on a stand.jpg"])
            self.assertEqual(entities.fallback_files("data center", "object"), ["Data centre roof.jpg"])
            self.assertEqual(entities.fallback_files("smart glasses", "object"), ["Smart glasses.jpg"])


if __name__ == "__main__":
    unittest.main()
