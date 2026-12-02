"""Regressions from the 1 Dec 2026 quality audit of everything BoardRead published on 30 Nov and 1 Dec."""
import os
import unittest

from unittest import mock

from aidaily import desk, entities, focus, outlets, rank, feedlayouts, gate, photofit, photopool, postcheck, scenes, site
from aidaily import templates as T


class CreditLabels(unittest.TestCase):
    """Audit fault 6: 1458-1 and 1907-4 printed Commons' own labels inside the credit."""

    def test_language_label_and_its_note_go(self):
        bad = ("Photo: Français\xa0: Fonds monétaire international (identité du photographe non mentionnée), "
               "Public domain, via Wikimedia Commons")
        self.assertEqual(entities.clean_credit(bad),
                         "Photo: Fonds monétaire international, Public domain, via Wikimedia Commons")

    def test_photographer_label_goes(self):
        bad = "Photo: Photographer: Lukasz Kobus (European Commission), CC BY 4.0, via Wikimedia Commons"
        self.assertEqual(entities.clean_credit(bad),
                         "Photo: Lukasz Kobus (European Commission), CC BY 4.0, via Wikimedia Commons")

    def test_names_that_start_like_a_label_stay(self):
        for name in ("Photon Labs", "Englishman Smith", "Authority Press"):
            self.assertEqual(entities.strip_label(name), name)


class EditedOnEveryCrop(unittest.TestCase):
    """Audit fault 5: feed layouts, story frames and pre-30-Nov cards printed CC BY credits without "Edited"."""

    BY = "Photo: Jim Linwood, CC BY 2.0, via Wikimedia Commons"

    def test_feed_layout_credit_says_edited(self):
        line = feedlayouts.compact_credit([("", {"credit": self.BY})])
        self.assertIn("Wikimedia Commons. Edited", line)

    def test_two_photo_credit_says_edited_once(self):
        html = feedlayouts.compact_credit([("Place", {"credit": self.BY}), ("Sundar Pichai", {"credit": self.BY})])
        self.assertEqual(html.count("Edited"), 1)

    def test_story_frame_credit_says_edited(self):
        self.assertIn("Commons. Edited", T._credit(self.BY))

    def test_public_domain_and_cc0_stay_as_they_are(self):
        for c in ("Photo: X, CC0, via Wikimedia Commons", "Photo: X, Public domain, via Wikimedia Commons"):
            self.assertNotIn("Edited", T._credit(c))
            self.assertNotIn("Edited", feedlayouts.compact_credit([("", {"credit": c})]))

    def test_never_twice(self):
        self.assertEqual(entities.edited(self.BY + ". Edited"), self.BY + ". Edited")


class PhotoMustShowANamedThing(unittest.TestCase):
    """Audit fault 1: keyword beats printed photos that showed nothing the story names."""

    CASES = [  # (headline. dek, Commons file the desk printed)
        ("Israeli settlers attack churches in two West Bank villages near Ramallah. The arson attacks follow a surge "
         "in settler violence.", "The bank building facade.jpg"),
        ("South Korea's FTC orders Simmons-K to fix unfair contract terms with retailers. The mattress maker forced "
         "retailers to accept unfair terms.", "Inland Empire CA 20230909 204403616.jpg"),
        ("China to require export licenses for advanced humanoid robots. Exporters will need licenses.",
         "Fiber Optic cable inside a box at McKinney, TX.jpg"),
        ("US agencies warn of a significant deterioration in China's investment climate. The advisory cites decrees.",
         "Washington State Ferry with Port of Seattle cranes from Kerry Park, June 2026.jpg"),
        ("Quebec court lets lawmakers take seats without oath to King Charles. The ruling lets the legislature meet.",
         "Palace of Westminster Victoria Tower Gardens South 2020.jpg"),
        ("Canada says AI tools appear involved in intrusion into government networks. The CIO found activity.",
         "Katrin Radio Tower.jpg"),
        ("S&P Dow Jones Indices will drop Indonesian stocks with concentrated ownership. MSCI reviewed them.",
         "Financial District East Skyline, 2025.jpg"),
        ("US trade panel orders import limits on some Samsung phones over Maxell patent. The ITC found a violation.",
         "Конвертерный цех Qarmet.jpg"),
        ("Apple brings back Product(RED) with five red devices for the holidays. The lineup covers the HomePod mini 2.",
         "Two iPhones (1091302).jpg"),
        ("Malaysia wants the US to name companies importing Nvidia AI chips. Malaysia lacks information.",
         "US Dollar banknotes I.jpg"),
    ]
    GOOD = [
        ("Thames Water creditors offer 40% debt writedown in revised rescue plan. Creditors submitted a plan.",
         "Thames Water HQ.jpg"),
        ("Hundreds of Myanmar nationalists rally against ICJ genocide ruling. Monks accuse the court.",
         "Den Haag Peace Palace (1).jpg"),
        ("Bank of Japan chief sees strong chance of December rate hike. Inflation is near target.",
         "Bank of Japan Kobe Branch.jpg"),
        ("Nvidia's Huang is due before House committees in closed-door sessions. Committees asked in November.",
         "Nvidia sign.jpg"),
    ]

    def test_audit_misfits_show_nothing_named(self):
        for text, f in self.CASES:
            self.assertEqual(photofit.depicts(f, text), "", f)

    def test_photos_of_the_named_subject_pass(self):
        for text, f in self.GOOD:
            self.assertTrue(photofit.depicts(f, text), f)

    def test_a_company_counts_only_when_the_headline_or_dek_names_it(self):
        self.assertEqual(photofit.depicts("Clariant HQ.jpg", "Chemicals deal closes. Ashland is listed.", ["Clariant"]), "")
        self.assertTrue(photofit.depicts("Clariant HQ.jpg", "Clariant agrees to buy Ashland.", ["Clariant"]))

    def test_scene_picker_takes_no_keyword_scene(self):
        data = {"sport": [], "retired": [], "topics": {}, "rules": [
            {"id": "banks", "match": r"\b(banks?)\b", "files": [{"file": "The bank building facade.jpg", "alt": "A bank"}]}]}
        with mock.patch.object(photopool, "enabled", return_value=False), \
                mock.patch.object(scenes.entities, "_commons_info", return_value={"width": 3000, "url": "x"}), \
                mock.patch.object(scenes.entities, "photo_ok", return_value=(True, "Photo: A, CC0, via Wikimedia Commons")):
            got = scenes.photo("Israeli settlers attack churches in two West Bank villages", "World", set(), data=data)
        self.assertEqual(got, (None, "", "", ""))

    def test_pool_beat_alone_is_no_reason(self):
        fake = {"beats": {"banks": {"match": r"\b(banks?)\b"}}, "photos": [
            {"file": "The bank building facade.jpg", "path": "banks/a.jpg", "beat": "banks", "kind": "scene", "alt": "",
             "photo_meta": {"creator": "A", "licence": "CC0", "file_page": "x", "title": "t"}}]}
        with mock.patch("pathlib.Path.exists", return_value=True):
            got = photopool.pick("Settlers attack churches in two West Bank villages; banks closed", "World", set(), data=fake)
        self.assertEqual(got, (None, "", "", ""))


class SiteArticlePhoto(unittest.TestCase):
    """Audit fault 2: the site showed the stored stand-in under articles whose card was a type card."""

    def post(self, **kw):
        p = {"id": "x", "layout": "photo", "photo_kind": "scene", "photo_file": "Thames Water HQ.jpg",
             "headlines": ["Thames Water creditors offer 40% debt writedown"], "dek": "Creditors submitted a plan."}
        p.update(kw)
        return p

    def test_no_photo_under_a_photoless_card(self):
        for layout in ("type", "brief", "number"):
            self.assertFalse(site.shows_photo(self.post(layout=layout)))
            self.assertFalse(site.shows_photo(self.post(layout=layout, visual="none")))
        # a type card with a photo band carried the photo: the article keeps it when it shows the subject
        self.assertTrue(site.shows_photo(self.post(layout="type", visual="photo")))

    def test_a_stand_in_that_shows_nothing_named_is_not_shown(self):
        self.assertFalse(site.shows_photo(self.post(photo_file="Office Building Off Old Street (215200145).jpeg",
                                                    headlines=["Bengaluru startup Astrobase raises $75M"])))

    def test_the_named_subject_and_portraits_are_shown(self):
        self.assertTrue(site.shows_photo(self.post()))
        self.assertTrue(site.shows_photo(self.post(photo_kind="person", photo_file="Kristen Michal in 2024.jpg",
                                                   headlines=["Estonia closes its bridge"])))


class SubjectLogo(unittest.TestCase):
    """Audit fault 3: 0843-2 carried Microsoft's chip alone over Amazon's own campus on Amazon's story."""

    A = {"logos": ["file:///amazon.svg", "file:///microsoft.svg"], "logo_names": ["Amazon", "Microsoft"]}

    def test_photo_of_the_subject_leaves_no_bystander_chip(self):
        story = {"company": "Amazon"}
        self.assertEqual(T.card_logos(story, self.A, "Amazon Hyderabad Campus Telangana.jpg"), [])

    def test_subject_chip_leads(self):
        story = {"company": "Amazon"}
        a = {"logos": ["file:///microsoft.svg", "file:///amazon.svg"], "logo_names": ["Microsoft", "Amazon"]}
        self.assertEqual([n for _, n in T.card_logos(story, a, "Office.jpg")], ["Amazon"])  # the subject's own mark only (2e)

    def test_no_subject_logo_means_no_logo(self):
        story = {"company": "Amazon"}
        a = {"logos": ["file:///microsoft.svg"], "logo_names": ["Microsoft"]}
        self.assertEqual(T.card_logos(story, a), [])


# fixtures/photos: Kristen Michal (FinnishGovernment, CC BY 2.0) and Jensen Huang (Anders Eidesvik, CC BY 4.0), both via
# Wikimedia Commons, downscaled for the test; the two portraits the audit read under their headlines
PHOTOS = os.path.join(os.path.dirname(__file__), "fixtures", "photos")


class TextOverFaceOrSign(unittest.TestCase):
    """Audit fault 9: 1359-1 set the headline over Michal's chin (the face detector found no head), 1216-1 over a sign.
    Post design v3 keeps type off the picture on every layout: gate.face_problems judges every text box and plate against
    where each photo is drawn (the page reports it). The rendered cases are in test_gate.Faces."""

    # the photo window runs 144 to 840 on a v3 cover (cards.TOP to cards.LINE_Y); the headline hangs under the line
    UNDER = [{"t": "Estonia closes its", "x1": 72, "y1": 869, "x2": 780, "y2": 1140, "fs": 88}]
    OVER = [{"t": "Estonia closes its", "x1": 72, "y1": 420, "x2": 780, "y2": 760, "fs": 88}]

    def m(self, name, text, kind="person", lettering=False):
        src = "file://" + os.path.join(PHOTOS, name)
        w, h = focus.jpeg_size(os.path.join(PHOTOS, name))
        drawn = [72, 144, 936, round(936 * h / w)]
        window = {"x1": 72, "y1": 144, "x2": 1008, "y2": 840, "kind": kind, "lettering": lettering, "cutout": False, "face": None,
                  "src": src, "drawn": drawn}
        return {"text": text, "photos": [window], "plates": []}

    def test_headline_over_a_tight_portrait_fails(self):
        self.assertTrue(gate.face_problems(self.m("tight-portrait.jpg", self.OVER)))
        # the headline hangs under the line: nothing of it covers the face
        self.assertEqual(gate.face_problems(self.m("tight-portrait.jpg", self.UNDER)), [])

    def test_headline_under_a_clear_face_passes(self):
        self.assertEqual(gate.face_problems(self.m("portrait-clear.jpg", self.UNDER)), [])

    def test_headline_over_a_sign_fails(self):
        m = self.m("portrait-clear.jpg", self.OVER, kind="company", lettering=True)
        self.assertTrue(any("lettering" in p for p in gate.face_problems(m)))

    def test_a_plate_over_the_face_fails_and_any_layout_is_judged(self):
        m = self.m("tight-portrait.jpg", [])
        m["plates"] = [{"x1": 72, "y1": 300, "x2": 900, "y2": 700}]
        self.assertTrue(any("face" in p for p in gate.face_problems(m)))


class CopyGate(unittest.TestCase):
    """Audit fault 10: words a copy editor would have sent back went out."""

    def post(self, **kw):
        p = {"headlines": ["Lagarde set to become chair of the World Economic Forum, reports say"],
             "dek": "Bloomberg reported that Lagarde is set to be appointed later this week.",
             "body": "Lagarde joined the forum's board in 2008. The forum runs the annual Davos meeting."}
        p.update(kw)
        return p

    def test_clean_post_passes(self):
        self.assertEqual(postcheck.reasons(self.post()), [])

    def test_lowercase_sentence_start(self):
        r = postcheck.reasons(self.post(body="The forum runs the annual Davos meeting. the appointment ends a period."))
        self.assertTrue(any("lowercase" in x for x in r))
        self.assertEqual(postcheck.reasons(self.post(body="Apple Inc. said so. U.S. officials met on Monday.")), [])

    def test_lowercase_is_repaired_where_the_copy_is_written(self):
        self.assertEqual(postcheck.capitalise_starts("Davos meeting. the appointment ends."), "Davos meeting. The appointment ends.")

    def test_repeated_opener(self):
        body = ("Lawmakers are set to question him on national security. Lawmakers are set to probe Huang's ties.")
        self.assertTrue(any("open alike" in x for x in postcheck.reasons(self.post(body=body))))

    def test_dek_restating_the_headline(self):
        p = self.post(headlines=["Canada's economy grows at an annualized 2.2% in the third quarter"],
                      dek="Output expanded at an annualized 2.2% in the third quarter, faster than expected.")
        self.assertIn("dek says the headline again", postcheck.reasons(p))

    def test_empty_body(self):
        self.assertIn("no report under the dek", postcheck.reasons(self.post(body="")))

    def test_a_faulty_post_stays_on_the_site(self):
        self.assertTrue(desk.social_allowed(self.post(topic="Business")))
        self.assertFalse(desk.social_allowed(self.post(topic="Business", body="")))


class CloseLeavesStalePrintsOut(unittest.TestCase):
    """Audit fault 8: "Markets close, 30 Nov" printed Brent, WTI and gas from 24 Nov."""

    M = {"series": {"ust2": [["2026-11-27", 4.69], ["2026-11-30", 4.74]], "ust10": [["2026-11-27", 4.94], ["2026-11-30", 4.93]],
                    "brent": [["2026-11-21", 91.2], ["2026-11-24", 91.8]], "wti": [["2026-11-21", 81.42], ["2026-11-24", 82.24]]}}

    def test_close_rows_leave_out_week_old_energy(self):
        from datetime import date
        rows, keys = desk._market_rows(self.M, desk.RATES_ENERGY_KEYS, date(2026, 11, 30), max_days=desk.CLOSE_MAX_DAYS)
        self.assertEqual(keys, ["ust2", "ust10"])

    def test_pages_with_date_cells_keep_them(self):
        from datetime import date
        rows, keys = desk._market_rows(self.M, desk.RATES_ENERGY_KEYS, date(2026, 11, 30))
        self.assertIn("brent", keys)
        self.assertEqual(rows[keys.index("brent")][3], "24 Nov")


class SourceClusters(unittest.TestCase):
    """Audit fault 7: one newsroom listed twice, and Cyber Monday deal lists filed under a stock-market story."""

    def test_the_and_no_the_are_one_newsroom(self):
        p = {"sources": ["New York Times", "The New York Times"]}
        self.assertEqual(outlets.newsrooms(p), ["The New York Times"])
        self.assertEqual(desk.outlets({"source": "New York Times"}, {"newsrooms": ["The New York Times"]}),
                         ["The New York Times"])

    def test_shopping_lists_do_not_join_a_market_story(self):
        items = [{"title": "Stocks just had their best Thanksgiving week since 2008. Back then, the S&P 500 plunged "
                           "on Cyber Monday.", "url": "https://www.marketwatch.com/story/a"},
                 {"title": "Cyber Monday 2026: the best deals since Black Friday", "url": "https://www.theverge.com/b"},
                 {"title": "The best early Cyber Monday deals you can already get", "url": "https://www.theverge.com/c"}]
        groups = [sorted(i["url"] for i in s["items"]) for s in rank.cluster(items)]
        self.assertIn(["https://www.marketwatch.com/story/a"], groups)

    def test_one_bridging_title_does_not_chain_two_events(self):
        a = {"title": "Ford to end car production in Cologne, cutting 2,300 jobs", "url": "u1"}
        b = {"title": "Ford Cologne plant closure hits 2,300 jobs as Germany car industry struggles", "url": "u2"}
        c = {"title": "Germany car industry struggles as Volkswagen weighs plant closure", "url": "u3"}
        groups = [sorted(i["url"] for i in s["items"]) for s in rank.cluster([a, b, c])]
        self.assertNotIn(["u1", "u2", "u3"], groups)


class SecondPassReadsDirection(unittest.TestCase):
    """Audit fault 4: 0845-1 said "VAR decisions against Arsenal"; ESPN says they went against Man City. It ran before
    the second pass existed (E021, 30 Nov 15:07 UTC); the check now names the trap, since every word was in the source."""

    def test_checker_is_told_to_read_the_direction(self):
        from aidaily import copy as C
        self.assertIn("which side a decision", C.CHECK_PROMPT)

    def test_a_no_on_the_headline_holds_the_story(self):
        from aidaily import copy as C
        s = {"copy_status": "ok", "headline": "Man City to write to Pro Ref over VAR decisions against Arsenal",
             "dek": "Arsenal draw with Man City.", "linkedin_post": "Maresca wants an apology.", "title": "t", "summary": ""}
        with mock.patch.object(C, "fall_back"):
            rejected, log = C.second_pass([s], ask=lambda prompt, model=None: [{"id": 0, "H": "no", "S1": "yes",
                                                                             "why": {"H": "went against City"}}])
        self.assertEqual(s["second_pass"], "no")
        self.assertTrue(rejected)


class MovesTooSmallToShow(unittest.TestCase):
    """A move that rounds to nothing at the series' decimals read "▼ 0.00 (0.00%)" in the close and "▲ 0.00" on the site."""

    def test_close_and_site_say_unchanged(self):
        from datetime import date
        from aidaily import markets
        m = {"series": {"ust10": [["2026-11-27", 4.931], ["2026-11-30", 4.929]], "usdjpy": [["2026-11-27", 159.501], ["2026-11-30", 159.5049]],
                        "brent": [["2026-11-27", 91.0], ["2026-11-30", 91.6]]}}
        rows, keys = desk._market_rows(m, ["ust10", "usdjpy", "brent"], date(2026, 11, 30))
        moves = dict(zip(keys, (r[2] for r in rows)))
        self.assertEqual((moves["ust10"], moves["usdjpy"]), ("unchanged", "unchanged"))
        self.assertTrue(moves["brent"].startswith("▲ 0.60"))
        html = markets.change_html("ust10", -0.002, None)
        self.assertIn('class="chg flat"', html)
        self.assertIn("unchanged", html)


if __name__ == "__main__":
    unittest.main()
