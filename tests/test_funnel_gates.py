"""The 2026-12-01 funnel audit: gates that held or dropped strong stories for silly reasons, each with the real false case
(posts of 11-28 to 12-01 under tests/fixtures/funnel) and a genuine case that must still hold."""
import copy as pycopy
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from aidaily import copy, desk, relevance
from aidaily import entities

FIX = Path(__file__).resolve().parent / "fixtures" / "funnel"


def post(name, **change):
    p = json.loads((FIX / f"{name}.json").read_text())
    p.pop("held", None)
    p.update(change)
    return p


def photo_problems(p):
    return [x for x in desk.audit(p) if "photo" in x]


class CaptionNumbers(unittest.TestCase):
    def test_the_desks_own_lines_are_not_claims(self):
        # Huang on Capitol Hill: ten newsrooms, held for the figures of its own "From the filing" line
        self.assertEqual(copy.surface_gap(post("2026-12-01-1621-1")), {})

    def test_a_ticker_with_an_exchange_name_is_not_a_claim(self):
        self.assertEqual(copy.surface_gap(post("2026-12-01-0244-1")), {})  # "(TSE Tokyo: 2206)"

    def test_the_archive_line_with_its_ordinal_and_date(self):
        p = post("2026-12-01-1621-1")
        p["caption"] += "\n\nEarlier on BoardRead: BoardRead's 3rd report on Nvidia in seven days. On 30 Nov: Nvidia sells chips."
        self.assertEqual(copy.surface_gap(p), {})

    def test_a_number_the_caption_adds_on_its_own_still_holds(self):
        p = post("2026-12-01-1621-1")
        p["caption"] += "\n\nShares rose 77% on the news."
        self.assertEqual(copy.surface_gap(p), {"caption": ["77"]})
        p["caption"] = p["caption"].replace("From the filing:", "In the filing:")  # not the desk's label: its numbers count
        self.assertIn("caption", copy.surface_gap(p))


class SkipTopic(unittest.TestCase):
    def test_injured_players_in_a_cricket_rule_is_not_violence(self):
        self.assertEqual(desk.skip_topic("ECB keeps injury replacements in the County Championship",
                                         "Counties may sign cover for injured players under the rule."), "")

    def test_the_source_title_and_the_body_are_not_read(self):
        # the Kyiv residence: the casualties belong to another line of the same attack
        self.assertEqual(desk.skip_topic("Russian attack damages UK ambassador's residence in Kyiv",
                                         "The residence was hit overnight and the ambassador was unharmed."), "")
        p = post("2026-12-01-1621-1", body="Questions followed. Two aides were wounded in a separate incident last year.")
        self.assertFalse([x for x in desk.audit(p) if x.startswith("skipped topic")])

    def test_people_hurt_in_the_dek_or_a_death_in_the_headline_still_skip(self):
        self.assertEqual(desk.skip_topic("Russian attack hits Kyiv", "Three people were injured when the missile struck."), "injured")
        self.assertEqual(desk.skip_topic("Broncos coach dies at 52", ""), "dies")
        self.assertEqual(desk.skip_topic("Gunman opens fire; murder suspect held", ""), "murder")

    def test_pick_applies_it(self):
        self.assertEqual(desk.skip_topic("Hamas says al-Hayya survived Israeli strike", "He was not at the meeting."), "")


class RiskClass(unittest.TestCase):
    def test_a_market_view_of_the_fed_is_no_central_bank_decision(self):
        for h in ("Bond traders position for three more Fed rate hikes this cycle", "Yields climb as investors price in rate hikes",
                  "Traders expect Fed to cut rates in March"):
            self.assertEqual(copy.risk_class(h), "", h)

    def test_a_banks_own_decision_still_needs_two_newsrooms(self):
        for h in ("Bank of Japan raises rates to 1%", "Markets rally as Fed cuts rates", "Fed holds rates steady, traders eye March cut",
                  "ECB lifts rates by 25 basis points"):
            self.assertEqual(copy.risk_class(h), "central-bank decision", h)
        self.assertIn("two newsrooms", copy.risk_hold("Bank of Japan raises rates to 1%", "", ["Reuters"], "", "yes"))

    def test_a_deal_is_still_a_deal(self):
        self.assertEqual(copy.risk_class("Targa buys Kinetik in $13 billion deal"), "merger or acquisition")
        # the institution's own release counts as one newsroom: its own page plus one newsroom make two
        self.assertEqual(copy.risk_hold("Targa buys Kinetik in $13 billion deal", "", ["Reuters", "Targa Resources"], "Targa Resources", "yes"), "")


class SportAndPremisesPhotos(unittest.TestCase):
    def test_a_team_story_at_its_ground_is_not_held_for_the_photo(self):
        for name in ("2026-11-28-1657-1", "2026-11-29-2002-1", "2026-11-30-2315-1"):  # Portman Road, Emirates, an arena
            self.assertEqual(photo_problems(post(name)), [], name)

    def test_a_company_story_with_its_headquarters_or_lobby_is_relevant(self):
        for name in ("2026-12-01-0552-1", "2026-12-01-1216-2"):  # Hyundai HQ at Fountain Valley, Valve's lobby
            self.assertEqual(photo_problems(post(name)), [], name)

    def test_an_italian_preposition_is_not_dell(self):
        self.assertEqual(entities.foreign_brand("Accademia di Firenze, veduta sul cortile dell'accademia.jpg", "Florence court orders Netflix"), "")
        self.assertEqual(entities.foreign_brand("Dell's new campus.jpg", "Florence court orders Netflix"), "Dell")
        # the point is the brand: the Florence museum under a Florence court story is no longer fine on the whole (the file
        # names "Firenze", the story "Florence": no whole-word name in common, audit 2026-12-02 2f), but never as Dell
        self.assertEqual([x for x in photo_problems(post("2026-12-01-1111-1")) if "shows nothing the headline or dek names" not in x], [])

    def test_a_wrong_person_still_holds_on_sport(self):
        p = post("2026-11-28-1657-1", photo_file="Thomas frank 2012.jpg", photo_kind="person", person="")
        self.assertTrue([x for x in photo_problems(p) if "person" in x])
        self.assertTrue(relevance.problem("Yemisi Ogunleye in 2024 World Athletics.jpg", "A story", "place", "Sport"))

    def test_another_companys_building_still_holds(self):
        p = post("2026-12-01-0552-1", photo_file="Kia Motors Headquarters Seoul.jpg")
        self.assertTrue([x for x in photo_problems(p) if "Kia" in x])
        # a place that is a landscape is still not the subject
        self.assertTrue(relevance.problem("Lake Garda from the hill.jpg", "Hyundai names a chief", "company", "Business"))

    def test_a_stadium_alone_is_not_football(self):
        self.assertEqual(relevance.problem("Petco Park Stadium.jpg", "Padres add five free agents, baseball", "place", "Sport"), "")


HEADS = {1: "Kim Jong Un reaches Beijing for Xi talks", 2: "Okta raises annual guidance on cloud demand", 3: "Polestar leaves the US car market",
         4: "Gold falls for a third month", 5: "Lagarde tells parliament inflation is easing"}


def ranked(i, score=7.0, rooms=1, dek="Output rose in the third quarter.", report=""):
    names = [f"Outlet {n}" for n in range(rooms)]
    return {"url": f"https://x/{i}", "title": HEADS[i], "score": score, "dek": dek, "copy_status": "ok", "headline": HEADS[i],
            "outlets": names, "newsrooms": names, "links": [], "linkedin_post": (report + "\n\n" if report else "") + "Source: Outlet 0"}


class ThinStrongStories(unittest.TestCase):
    def pick(self, *stories):
        manifest = [{"url": s["url"], "headline": s["headline"], "category": "launch"} for s in stories]
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(desk, "STATE", Path(tmp)), \
                mock.patch.object(desk, "_recent_posts", lambda days: []), mock.patch.object(desk, "risk_hold_of", lambda h, s: ""):
            got = desk.pick(manifest, list(stories), {})
            rested = json.loads((Path(tmp) / "thin.json").read_text()) if (Path(tmp) / "thin.json").exists() else {}
        return [m["headline"] for m, _ in got], rested

    def test_a_score_of_nine_or_three_newsrooms_keeps_a_thin_story(self):
        kept, rested = self.pick(ranked(1, score=9.2), ranked(2, score=7.5, rooms=3), ranked(3, score=7.5, rooms=1),
                                 ranked(4, score=9.5, dek=""))
        self.assertEqual(sorted(kept), [HEADS[1], HEADS[2]])
        self.assertEqual(set(rested), {"https://x/3"})  # only the weak thin story rests; the strong no-dek one is asked again

    def test_a_full_report_is_unchanged(self):
        kept, _ = self.pick(ranked(5, score=7.0, report="The company said the change reaches every customer this week, a decision a court blocked once. "
                                                         "Its rivals have not announced a matching plan so far."))
        self.assertEqual(kept, [HEADS[5]])

    def test_the_audit_does_not_hold_a_strong_brief_but_holds_a_weak_one(self):
        base = post("2026-12-01-0552-1", body="", dek="Lee takes the post a day after another executive resigned.")
        for sources, score, thin in ((["A", "B", "C"], 7.0, False), (["A"], 9.4, False), (["A"], 7.0, True)):
            got = [x for x in desk.audit(dict(base, sources=sources, score=score)) if x.startswith("report too thin")]
            self.assertEqual(bool(got), thin, (sources, score))
        self.assertTrue([x for x in desk.audit(dict(base, sources=["A", "B", "C"], dek="")) if x == "no dek"])


class RewriteThin(unittest.TestCase):
    def story(self):
        return {"url": "https://x/1", "title": "Meta unveils Muse Charm gadget", "source": "The Verge", "score": 9.1,
                "summary": "Meta will sell the Muse Charm for $299, a small AI gadget that clips to clothing.",
                "reports": [{"outlet": "Bloomberg", "title": "Meta plans AI pendant", "summary": "The device ships in spring and records voice notes."}],
                "outlets": ["The Verge", "Bloomberg", "CNBC"], "newsrooms": ["The Verge", "Bloomberg", "CNBC"], "copy_status": "ok",
                "headline": "Meta unveils Muse Charm AI gadget at $299", "dek": "", "x_post": "Meta unveils Muse Charm AI gadget at $299",
                "linkedin_post": "Source: The Verge", "topic": "Tech", "company": "Meta", "company_domain": "", "backer": "", "person": "",
                "person_role": "", "figure": "$299", "image_query": "", "venue": "", "orgs": ["Meta"]}

    def run_rewrite(self, row):
        s = self.story()
        got = desk.rewrite_thin([s], ask=lambda prompt: [dict(row, id=0)])
        return s, got

    def test_a_supported_rewrite_gives_the_story_a_dek_and_report(self):
        s, got = self.run_rewrite({"dek": "The pendant ships in spring and records voice notes.",
                                   "report": "The clip-on device is priced at $299 and wears on clothing."})
        self.assertEqual(got, ["https://x/1"])
        self.assertTrue(s["dek"].startswith("The pendant"))
        self.assertIn("$299", s["linkedin_post"])
        self.assertEqual(s["headline"], "Meta unveils Muse Charm AI gadget at $299")

    def test_a_number_no_source_holds_changes_nothing(self):
        s, got = self.run_rewrite({"dek": "The pendant ships in spring and sold 40,000 units.", "report": ""})
        self.assertEqual((got, s["dek"], s["linkedin_post"]), ([], "", "Source: The Verge"))

    def test_nothing_to_add_changes_nothing(self):
        s, got = self.run_rewrite({"dek": "", "report": ""})
        self.assertEqual((got, s["dek"]), ([], ""))

    def test_a_refused_draft_is_asked_for_again_with_the_reason(self):
        """11-12 Dec 2026: one call rewrote 9 of 15 thin strong stories; the rest went to the site with an empty body."""
        s, prompts = self.story(), []
        drafts = [{"dek": "The pendant ships in spring and sold 40,000 units.", "report": ""},
                  {"dek": "The pendant ships in spring and records voice notes.",
                   "report": "The clip-on device is priced at $299 and wears on clothing."}]

        def ask(prompt):
            prompts.append(prompt)
            return [dict(drafts[len(prompts) - 1], id=0)]
        self.assertEqual(desk.rewrite_thin([s], ask=ask), ["https://x/1"])
        self.assertEqual(len(prompts), 2)
        self.assertIn("refused", prompts[1])
        self.assertIn("$299", s["linkedin_post"])

    def test_a_short_dek_with_no_report_is_tried_again_and_kept_only_as_a_fallback(self):
        s, prompts = self.story(), []

        def ask(prompt):
            prompts.append(prompt)
            return [{"id": 0, "dek": "The pendant records voice notes.", "report": ""}]
        self.assertEqual(desk.rewrite_thin([s], ask=ask), [])
        self.assertEqual(len(prompts), copy.REWRITE_TRIES)
        self.assertEqual(s["dek"], "The pendant records voice notes.")

    def test_a_story_over_the_rewrite_floor_is_sent_back_though_not_strong(self):
        """11-12 Dec 2026: 38 thin stories dropped in 20 hours, only strong ones were ever rewritten."""
        mid = dict(self.story(), score=desk.REWRITE_FLOOR + 0.2, outlets=["The Verge"], newsrooms=["The Verge"])
        calls = []
        desk.rewrite_thin([mid], ask=lambda p: calls.append(p) or [])
        self.assertTrue(calls)

    def test_a_weak_story_is_not_sent_back_and_a_failed_call_is_quiet(self):
        weak = dict(self.story(), score=6.0, outlets=["The Verge"], newsrooms=["The Verge"])
        self.assertEqual(desk.rewrite_thin([weak], ask=lambda p: 1 / 0), [])

        def boom(prompt):
            raise RuntimeError("no model")
        self.assertEqual(desk.rewrite_thin([self.story()], ask=boom), [])


if __name__ == "__main__":
    unittest.main()
