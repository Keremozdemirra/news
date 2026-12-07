"""E027 and E028: photo provenance is stored and audited; a logo needs a stored source and never sits on a critical story."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from aidaily import desk, entities, photometa, site
from aidaily import templates as T

CREDIT = "Photo: Anders Eidesvik, CC BY 4.0, via Wikimedia Commons"
FILE = "Oslo harbour 2020.jpg"


def post(**kw):
    p = {"photo_file": FILE, "credit": CREDIT, "credit_file": FILE, "photo_meta": photometa.build(FILE, CREDIT)}
    p.update(kw)
    return p


class PhotoMeta(unittest.TestCase):
    def test_build_keeps_creator_licence_title_and_file_page(self):
        m = photometa.build(FILE, CREDIT)
        self.assertEqual((m["creator"], m["licence"], m["title"]), ("Anders Eidesvik", "CC BY 4.0", "Oslo harbour 2020"))
        self.assertEqual(m["file_page"], "https://commons.wikimedia.org/wiki/File:Oslo_harbour_2020.jpg")
        self.assertEqual(photometa.render(m), CREDIT)

    def test_a_creator_with_a_comma_and_the_label_twice_still_parse(self):
        m = photometa.build("a.jpg", "Photo: Foto: Smith, John / Agency, CC0, via Wikimedia Commons")
        self.assertEqual((m["creator"], m["licence"]), ("Smith, John / Agency", "CC0"))

    def test_no_creator_and_licence_means_no_meta(self):
        self.assertIsNone(photometa.build(FILE, ""))
        self.assertIsNone(photometa.build(FILE, "Archive picture"))

    def test_a_complete_matching_photo_passes(self):
        self.assertEqual(photometa.check_post(post()), [])

    def test_a_photo_without_meta_fails(self):
        self.assertIn("no photo_meta", photometa.check_post(post(photo_meta=None))[0])

    def test_incomplete_meta_fails(self):
        m = dict(photometa.build(FILE, CREDIT), creator="")
        self.assertTrue(any("lacks creator" in x for x in photometa.check_post(post(photo_meta=m))))

    def test_a_licence_outside_the_list_fails(self):
        for lic in ("CC BY-SA 4.0", "OGL", "OGL v3.0", "CC BY-NC 2.0", "All rights reserved"):
            credit = f"Photo: A, {lic}, via Wikimedia Commons"
            self.assertTrue(any("not on the allowed list" in x for x in photometa.check_post(post(credit=credit, photo_meta=photometa.build(FILE, credit)))), lic)

    def test_the_drawn_credit_must_be_the_metas(self):
        other = "Photo: Someone Else, CC BY 4.0, via Wikimedia Commons"
        self.assertTrue(any("credit differs" in x for x in photometa.check_post(post(credit=other))))

    def test_meta_for_another_file_fails(self):
        self.assertTrue(any("is for" in x for x in photometa.check_post(post(photo_file="Other.jpg"))))

    def test_archive_credit_is_fine_only_without_attribution(self):
        pd = "Photo: Wikimedia Commons, Public domain, via Wikimedia Commons"
        self.assertEqual(photometa.check_post(post(credit=pd, photo_meta=photometa.build(FILE, pd))), [])
        by = "Photo: Wikimedia Commons, CC BY 4.0, via Wikimedia Commons"
        self.assertTrue(photometa.check_post(post(credit=by, photo_meta=photometa.build(FILE, by))))

    def test_each_card_photo_is_checked(self):
        ok = {"file": "b.jpg", "credit": CREDIT, "meta": photometa.build("b.jpg", CREDIT)}
        bad = {"file": "c.jpg", "credit": CREDIT}
        self.assertEqual(photometa.check_post(post(photos=[ok])), [])
        self.assertTrue(any("card photo 'c.jpg'" in x for x in photometa.check_post(post(photos=[ok, bad]))))

    def test_a_post_without_a_photo_has_nothing_to_check(self):
        self.assertEqual(photometa.check_post({"headlines": ["x"]}), [])

    def test_every_licence_photo_ok_accepts_is_on_the_list(self):
        for lic in ("CC BY 2.0", "CC BY 4.0", "CC0", "Public domain"):
            self.assertTrue(photometa.ALLOWED.match(lic), lic)
        self.assertFalse(photometa.ALLOWED.match("OGL"))

    def test_the_switch_is_on_in_desk_json(self):
        cfg = json.loads(Path(photometa.DESK).read_text())["growth"]
        self.assertTrue(cfg["photo_meta"] and cfg["logo_gate"])


class AuditHook(unittest.TestCase):
    def test_desk_audit_reads_the_checks_behind_their_switches(self):
        src = Path(desk.__file__).read_text()
        self.assertIn('growth("photo_meta")', src)
        self.assertIn('growth("logo_gate")', src)


PD = {"name": "Acme", "file": "Acme logo.svg", "licence": "Public domain", "source": "public-domain",
      "source_url": "https://commons.wikimedia.org/wiki/File:Acme_logo.svg"}


class Logos(unittest.TestCase):
    def test_a_logo_with_a_stored_public_domain_source_passes(self):
        self.assertEqual(photometa.logo_problems({"headlines": ["Acme opens a plant"], "logo_names": ["Acme"], "logo_meta": [PD]}), [])

    def test_a_logo_with_no_source_fails(self):
        self.assertTrue(any("no stored source" in x for x in photometa.logo_problems({"headlines": ["Acme opens"], "logo_names": ["Acme"]})))

    def test_a_source_that_is_neither_press_kit_nor_public_domain_fails(self):
        m = dict(PD, source="wikidata")
        self.assertTrue(photometa.logo_problems({"headlines": ["Acme opens"], "logo_names": ["Acme"], "logo_meta": [m]}))
        m = dict(PD, source_url="")
        self.assertTrue(photometa.logo_problems({"headlines": ["Acme opens"], "logo_names": ["Acme"], "logo_meta": [m]}))

    def test_public_domain_with_a_cc_by_licence_fails(self):
        m = dict(PD, licence="CC BY 4.0")
        self.assertTrue(photometa.logo_problems({"headlines": ["Acme opens"], "logo_names": ["Acme"], "logo_meta": [m]}))

    def test_a_press_kit_source_passes(self):
        m = {"name": "Acme", "source": "press-kit", "source_url": "https://acme.example/press", "licence": "press kit"}
        self.assertEqual(photometa.logo_problems({"headlines": ["Acme opens"], "logo_names": ["Acme"], "logo_meta": [m]}), [])

    def test_critical_stories_take_no_logo(self):
        for head in ("Acme sued over data use", "Acme faces fraud charges", "Acme lays off 900 staff", "Acme founder dies",
                     "Acme job cuts reach 2,000", "Acme files for bankruptcy", "Class action against Acme"):
            self.assertTrue(photometa.critical(head), head)
            self.assertTrue(any("critical" in x for x in photometa.logo_problems({"headlines": [head], "logo_names": ["Acme"], "logo_meta": [PD]})), head)

    def test_an_ordinary_story_is_not_critical(self):
        # the logo rule stays narrow: queued breach/outage stories are not held, "fine-tuned" keeps its badge
        for head in ("Acme opens a plant in Ohio", "Acme raises $2B", "Acme and Beta agree a supply deal",
                     "Nvidia fine-tuned model beats rivals", "Anthropic launches Claude with fine margins",
                     "Microsoft Recall returns to Windows", "OpenAI launches investigation tool for researchers",
                     "Allstate outage ends", "Acme breach disclosed"):
            self.assertEqual(photometa.critical(head), "", head)

    def test_faces_stay_off_the_wider_bad_news_list(self):
        for head in ("OpenAI faces FTC probe", "Acme breach exposes data", "Acme fined $5M", "Executive arrested at Acme",
                     "Acme recalls 2M cars", "Allstate outage hits users"):
            self.assertTrue(photometa.negative(head), head)
        for head in ("Nvidia fine-tuned model beats rivals", "Anthropic launches Claude with fine margins"):
            self.assertEqual(photometa.negative(head), "", head)

    def test_a_story_with_no_logo_has_nothing_to_check(self):
        self.assertEqual(photometa.logo_problems({"headlines": ["Acme sued"], "logo_names": []}), [])


class Fetch(unittest.TestCase):
    """entities.logo stores the source beside the file, and takes public domain and free licences (Apache 2.0, CC BY) and refuses ShareAlike and NonCommercial."""

    def run_logo(self, lic):
        claims = {"P154": [{"mainsnak": {"datavalue": {"value": "Acme logo.svg"}}}]}
        info = {"url": "u", "extmetadata": {"LicenseShortName": {"value": lic}, "Artist": {"value": "Acme Inc"}}}
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        with mock.patch.object(entities, "CACHE", Path(d.name)), \
             mock.patch.object(entities, "company_entity", return_value=("Acme", claims)), \
             mock.patch.object(entities, "_commons_info", return_value=info), \
             mock.patch.object(entities, "_get", return_value=b"<svg/>"), \
             mock.patch.object(entities, "LOGO_SOURCES_FILE", Path(d.name) / "none.json"):
            got = entities.logo("Acme")
            return got, entities.logo_meta("Acme"), Path(d.name)

    def test_a_public_domain_logo_is_cached_with_its_source(self):
        got, meta, _ = self.run_logo("Public domain")
        self.assertIsNotNone(got)
        self.assertEqual(meta["source"], "public-domain")
        self.assertEqual(meta["source_url"], "https://commons.wikimedia.org/wiki/File:Acme_logo.svg")
        self.assertEqual(meta["licence"], "Public domain")
        self.assertEqual(photometa.logo_problems({"headlines": ["Acme opens"], "logo_names": ["Acme"], "logo_meta": [meta]}), [])

    def test_a_cc_by_logo_is_taken_as_a_free_licence_with_its_credit(self):
        # 7 Dec 2026: permissive free licences (Apache 2.0, CC BY) are taken, the card carries the licence's credit
        got, meta, _ = self.run_logo("CC BY 4.0")
        self.assertIsNotNone(got)
        self.assertEqual((meta["source"], meta["licence"]), ("free-licence", "CC BY 4.0"))
        self.assertEqual(photometa.logo_problems({"headlines": ["Acme opens"], "logo_names": ["Acme"], "logo_meta": [meta]}), [])

    def test_a_sharealike_or_noncommercial_logo_is_refused(self):
        for lic in ("CC BY-SA 4.0", "CC BY-NC 4.0"):
            got, meta, cache = self.run_logo(lic)
            self.assertIsNone(got, lic)
            self.assertIsNone(meta, lic)
            self.assertTrue((cache / "logo-acme.none").exists(), lic)

    def test_a_cached_logo_without_a_stored_source_is_not_used(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        (Path(d.name) / "logo-acme.svg").write_text("<svg/>")
        with mock.patch.object(entities, "CACHE", Path(d.name)), mock.patch.object(entities, "LOGO_SOURCES_FILE", Path(d.name) / "n.json"):
            self.assertIsNone(entities.logo("Acme", fetch=False))

    def test_a_press_kit_entry_needs_a_page_and_a_day(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        f = Path(d.name) / "kits.json"
        f.write_text(json.dumps({"press_kit": {"acme": {"file": "x.svg", "url": "http://acme.example", "retrieved": "2026-11-30"}}}))
        with mock.patch.object(entities, "LOGO_SOURCES_FILE", f):
            self.assertIsNone(entities.press_kit("Acme"))  # not https
        f.write_text(json.dumps({"press_kit": {"acme": {"file": "x.svg", "url": "https://acme.example/press", "retrieved": "2026-11-30"}}}))
        with mock.patch.object(entities, "LOGO_SOURCES_FILE", f), mock.patch.object(entities, "CACHE", Path(d.name)):
            self.assertEqual(entities.logo_meta("Acme")["source"], "press-kit")

    def test_the_shipped_press_kit_list_is_valid_json(self):
        self.assertIsInstance(json.loads(entities.LOGO_SOURCES_FILE.read_text())["press_kit"], dict)


class Assets(unittest.TestCase):
    def story(self, head):
        return {"headline": head, "title": head, "company": "Acme", "topic": "Business"}

    def run_assets(self, head, meta=PD):
        logo = Path("/tmp/acme.svg")
        with mock.patch.object(entities, "logo", return_value=logo), mock.patch.object(entities, "logo_meta", return_value=meta), \
             mock.patch.object(entities, "ticker", return_value=None), \
             mock.patch.object(T, "pick_photo", return_value=(None, "", "", "", "")):
            s = self.story(head)
            return T.assets(s, fetch=False), s

    def test_an_ordinary_story_carries_the_logo_and_its_source(self):
        a, _ = self.run_assets("Acme opens a plant in Ohio")
        self.assertEqual(a["logo_names"], ["Acme"])
        self.assertEqual(a["logo_meta"], [PD])

    def test_a_critical_story_is_text_only(self):
        a, s = self.run_assets("Acme lays off 900 staff")
        self.assertEqual((a["logo"], a["logos"], a["logo_names"], a["logo_meta"]), ("", [], [], []))
        self.assertEqual(T._own_logo(s), ("", "Acme"))  # the name is set in type

    def test_a_logo_with_no_stored_source_is_not_drawn(self):
        a, _ = self.run_assets("Acme opens a plant in Ohio", meta=None)
        self.assertEqual((a["logo"], a["logos"], a["logo_names"]), ("", [], []))

    def test_the_standards_page_says_logos_are_not_affiliated(self):
        h = site.standards_page()
        self.assertIn("not affiliated with", h)
        self.assertIn("press kit", h)


class Backfill(unittest.TestCase):
    def setUp(self):
        import sys
        sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
        import backfill_photo_meta
        self.b = backfill_photo_meta

    def test_it_fills_from_the_credit_and_file_and_leaves_the_credit_alone(self):
        p = {"photo_file": FILE, "credit": CREDIT, "credit_file": FILE,
             "photos": [{"file": "b.jpg", "credit": CREDIT, "name": ""}]}
        changed, skipped = self.b.backfill(p)
        self.assertTrue(changed)
        self.assertEqual(skipped, [])
        self.assertEqual(p["credit"], CREDIT)
        self.assertEqual(photometa.check_post(p), [])

    def test_it_never_pairs_a_photo_with_another_files_credit(self):
        p = {"photo_file": FILE, "credit": CREDIT, "credit_file": "Other.jpg"}
        changed, skipped = self.b.backfill(p)
        self.assertFalse(changed)
        self.assertIn("belongs to", skipped[0])
        self.assertNotIn("photo_meta", p)

    def test_a_credit_with_no_licence_is_listed_not_invented(self):
        p = {"photo_file": FILE, "credit": "Photo: NASA", "credit_file": FILE}
        changed, skipped = self.b.backfill(p)
        self.assertFalse(changed)
        self.assertEqual(len(skipped), 1)

    def test_an_existing_meta_is_kept(self):
        m = photometa.build(FILE, CREDIT)
        p = {"photo_file": FILE, "credit": CREDIT, "credit_file": FILE, "photo_meta": m}
        self.assertEqual(self.b.backfill(p), (False, []))


class CompanyPageLogo(unittest.TestCase):
    """/c/nvidia/ showed Gigabyte's mark: the stored logo is the card's first logo, not the page company's."""

    def run_logo(self, posts, name):
        from aidaily import sitepages
        with tempfile.TemporaryDirectory() as d:
            media, out = Path(d) / "media", Path(d) / "out"
            (out / "img").mkdir(parents=True)
            for p in posts:
                (media / p["id"]).mkdir(parents=True)
                (media / p["id"] / "logo.svg").write_text("<svg/>")
            with mock.patch.object(desk, "MEDIA", media):
                return sitepages.company_logo(out, "co", posts, name)

    def post(self, pid, head, names, sourced):
        return {"id": pid, "headlines": [head], "logo_names": names, "logo_meta": [{"name": n} for n in sourced]}

    def test_another_company_logo_is_not_used(self):
        p = self.post("a", "Gigabyte raises outlook on Nvidia demand", ["Gigabyte", "Nvidia"], ["Gigabyte", "Nvidia"])
        self.assertEqual(self.run_logo([p], "Nvidia"), "")

    def test_own_sourced_logo_is_used(self):
        p = self.post("a", "Nvidia beats estimates", ["Nvidia"], ["Nvidia"])
        self.assertTrue(self.run_logo([p], "Nvidia").endswith("/img/co-co.svg"))

    def test_unsourced_logo_is_not_used(self):
        p = self.post("a", "Nvidia beats estimates", ["Nvidia"], [])
        self.assertEqual(self.run_logo([p], "Nvidia"), "")

    def test_no_logo_over_a_critical_newest_story(self):
        crit = self.post("b", "Norse Atlantic files for bankruptcy", ["Norse Atlantic"], ["Norse Atlantic"])
        old = self.post("a", "Norse Atlantic adds a route", ["Norse Atlantic"], ["Norse Atlantic"])
        self.assertEqual(self.run_logo([crit, old], "Norse Atlantic"), "")


if __name__ == "__main__":
    unittest.main()
