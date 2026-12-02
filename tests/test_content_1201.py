"""Content audit 2026-12-01, changes 2 to 10: the cover headline, the share line, slide 2, the caption, the topic mix and the
event cap, and held cards that recover. Rendering lives in test_cover_system.py; nothing here starts Chrome."""
import json
import unittest
from datetime import timedelta
from unittest import mock

from aidaily import copy, desk, rank
from aidaily import feedlayouts as FL
from aidaily import templates as T

from test_desk import Tmp

STORY = {"title": "Apple files amended complaint against OpenAI",
         "summary": "Apple said OpenAI took at least 481 trade secrets in a talent raid for its hardware push, according to the "
                    "amended complaint filed Monday in federal court in San Jose. Apple and OpenAI once worked together. "
                    "Kristen Michal said the bridge is closed.",
         "source": "Reuters", "reports": [{"outlet": "Bloomberg", "title": "Apple sues OpenAI over secrets", "summary": "The suit names 481."}]}
GOOD = {"headline": "Apple's amended suit accuses OpenAI of taking at least 481 trade secrets",
        "dek": "Apple alleges OpenAI took the secrets in a talent raid for its hardware push.", "figure": "481",
        "linkedin_post": "Apple filed the amended lawsuit on Monday in federal court in San Jose.\n\nSource: Reuters"}


class CoverHeadline(unittest.TestCase):
    def problems(self, cover):
        return copy.cover_problems(STORY, GOOD, cover)

    def test_a_short_faithful_cover_passes(self):
        self.assertEqual(self.problems("Apple says OpenAI took at least 481 trade secrets"), [])

    def test_the_limits(self):
        self.assertTrue(any("characters" in p for p in self.problems("Apple accuses OpenAI of taking at least 481 trade secrets in a raid")))
        self.assertTrue(any("words" in p for p in self.problems("Apple sues")))

    def test_a_qualifier_the_headline_has_must_stay(self):
        """"Apple says OpenAI took 481 secrets" drops "at least": a different claim."""
        self.assertTrue(any("at least" in p for p in self.problems("Apple says OpenAI took 481 trade secrets")))

    def test_the_attribution_must_stay(self):
        self.assertTrue(any("attribution" in p for p in self.problems("OpenAI took at least 481 trade secrets from Apple")))

    def test_no_number_or_name_the_headline_lacks(self):
        self.assertTrue(self.problems("Apple accuses OpenAI of taking at least 500 trade secrets"))
        self.assertTrue(any("name not in the story" in p for p in self.problems("Apple accuses Google of taking at least 481 trade secrets")))

    def test_a_number_the_source_lacks_fails_like_a_headline(self):
        c = dict(GOOD, headline="Apple accuses OpenAI of taking 999 trade secrets")
        self.assertTrue(copy.cover_problems(STORY, c, "Apple accuses OpenAI of taking 999 trade secrets"))

    def test_apply_keeps_a_good_cover_and_drops_a_bad_one(self):
        for cover, kept in (("Apple says OpenAI took at least 481 trade secrets", True), ("Apple says OpenAI took 481 secrets", False)):
            s = dict(STORY)
            row = dict(GOOD, id=0, topic="Business", relevant=True, fits_category=True, cover=cover, share_for="if you follow Apple")
            copy.apply([s], [row])
            self.assertEqual(s["copy_status"], "ok", s)
            self.assertEqual(bool(s["cover"]), kept, (cover, s["cover"]))

    def test_the_cover_is_not_a_hold_reason_and_falls_back_empty(self):
        s = dict(STORY)
        copy.fall_back(s)
        self.assertEqual((s["cover"], s["share_for"]), ("", ""))

    def test_the_second_pass_drops_the_cover_alone(self):
        s = dict(STORY, headline=GOOD["headline"], dek=GOOD["dek"], linkedin_post=GOOD["linkedin_post"], copy_status="ok",
                 cover="Apple says OpenAI took at least 481 trade secrets")
        ask = lambda prompt, model=None: [{"id": 0, "H": "yes", "S1": "yes", "C": "no", "why": {"C": "drops a hedge"}}]  # noqa: E731
        rejected, log = copy.second_pass([s], ask=ask)
        self.assertEqual(rejected, [])
        self.assertEqual((s["cover"], s["second_pass"]), ("", "yes"))
        self.assertEqual(log[0]["verdict"], "cover dropped")

    def test_the_prompt_asks_for_the_cover_the_share_line_and_introduced_people(self):
        with mock.patch.object(copy, "switch", lambda n: n == "so_what"):
            p = copy.prompt("x")
            # the rule against "what it means" gives way to the so_what field only while that field is asked for
            self.assertIn("the one exception is the so_what field", p)
        for needle in ("- cover:", "6 to 9 words", "55 characters", "- share_for:", "introduced on first mention"):
            self.assertIn(needle, p)
        with mock.patch.object(copy, "switch", lambda n: False):
            self.assertNotIn("so_what", copy.prompt("x"))

    def test_the_cover_headline_is_what_the_card_sets(self):
        self.assertEqual(T.cover_title({"headline": "A long headline about things", "cover": "Short one"}), "Short one")
        self.assertEqual(T.cover_title({"headline": "A long headline about things"}), "A long headline about things")


class ShareLine(unittest.TestCase):
    def test_checks(self):
        ok = lambda t: copy.share_problems(STORY, t)  # noqa: E731
        self.assertEqual(ok("if you follow the Apple and OpenAI dispute"), [])
        self.assertTrue(ok("Send this to a colleague who covers Apple"))
        self.assertTrue(ok("if you hold 3 Apple shares"))            # a number
        self.assertTrue(ok("if you should buy Apple stock"))         # advice
        self.assertTrue(ok("if you follow Tesla and its rivals"))    # a name the story lacks
        self.assertTrue(ok("follow Apple"))                           # not "if you ..."
        self.assertTrue(ok("if you follow the Apple and OpenAI dispute closely and every filing too"))  # too long

    def test_send_line_uses_it_and_never_prints_covers(self):
        m, s = {"headline": "Apple sues OpenAI"}, dict(STORY, topic="Business", company="Apple", share_for="if you follow the Apple and OpenAI dispute")
        self.assertEqual(desk.send_line(m, s), "Send this on if you follow the Apple and OpenAI dispute.")
        s["share_for"] = "if you hold Tesla"   # fails the name check: the topic line stands
        line = desk.send_line(m, s)
        self.assertNotIn("covers", line)
        self.assertTrue(line.startswith("Send this to a colleague who"))

    def test_none_on_a_grave_story(self):
        self.assertEqual(desk.send_line({"headline": "Floods kill at least 34"}, dict(STORY, share_for="if you follow Apple")), "")


class Captions(unittest.TestCase):
    S = dict(STORY, headline=GOOD["headline"], dek=GOOD["dek"], topic="Business", company="Apple", orgs=["Apple", "OpenAI"],
             linkedin_post="Apple filed the amended lawsuit on Monday in federal court in San Jose. Apple and OpenAI once worked together. "
                           "The suit calls the 481 secrets the tip of the iceberg.\n\nSource: Reuters",
             share_for="if you follow the Apple and OpenAI dispute", person="")

    def cap(self, **kw):
        s = dict(self.S, **kw)
        with mock.patch.object(desk, "growth", lambda n: n in ("caption_ai_line", "keyword_caption")), \
                mock.patch.object(desk, "outlets", lambda m, s: ["Reuters", "Bloomberg"]), mock.patch.object(desk, "last_post_tags", lambda x="": set()):
            return desk.caption({"headline": s["headline"], "url": "u"}, s)

    def test_the_caption_adds_facts_and_does_not_paste_the_report(self):
        c = self.cap()
        self.assertTrue(c.startswith(self.S["headline"]))
        self.assertNotIn("Apple and OpenAI once worked together.", c)  # the least new sentence stays on the slides
        self.assertIn("Monday", c)
        self.assertIn("Send this on if you follow the Apple and OpenAI dispute.", c)

    def test_the_ai_line_is_last_and_tags_are_entities(self):
        c = self.cap()
        with mock.patch.object(desk, "growth", lambda n: n == "caption_ai_line"):
            self.assertEqual(c.splitlines()[-1], desk.ai_line())
        tags = [l for l in c.splitlines() if l.startswith("#")][0].split()
        self.assertEqual(tags[:2], ["#apple", "#openai"])  # the entities first; the section's forms fill up to three (2026-12-02)
        self.assertTrue(3 <= len(tags) <= 5)

    def test_added_facts_keeps_report_order_and_two_sentences(self):
        got = desk.added_facts(self.S, self.S["headline"])
        self.assertEqual(len(got), 2)
        report = desk.report(self.S)
        self.assertLess(report.index(got[0]), report.index(got[1]))

    def test_tags_fall_back_to_the_section_only_when_nothing_is_named(self):
        with mock.patch.object(desk, "last_post_tags", lambda x="": set()):
            self.assertEqual(desk.hashtags({"headline": "Spain votes"}, {"topic": "Politics", "headline": "Spain votes"}), ["#politics", "#government", "#politicalnews"])
            self.assertEqual(desk.hashtags({"headline": "Spain election turnout rises"}, {"topic": "Politics", "headline": "x"}),
                             ["#elections", "#politics", "#government"])
            got = desk.hashtags({"headline": "Apple sues OpenAI over trade secrets"}, dict(self.S))
            self.assertEqual(got[:2], ["#apple", "#openai"])
            self.assertTrue(3 <= len(got) <= 5)


class Mix(unittest.TestCase):
    def test_business_topics_rank_a_seventh_higher_for_instagram_slots(self):
        self.assertAlmostEqual(rank.ig_priority(10, "Markets"), 11.5)
        self.assertEqual(rank.ig_priority(10, "Politics"), 10)
        self.assertGreater(rank.ig_priority(9, "AI"), rank.ig_priority(10, "World"))

    def test_the_event_cap_is_one(self):
        self.assertEqual(desk.EVENT_CAP, 1)


class EventCap(Tmp):
    def post(self, pid, headline, **kw):
        return self.write_post(pid, headlines=[headline], topic="Politics", status="published", tier="instagram", urls=[pid], **kw)

    def test_a_second_post_on_one_event_is_capped_but_a_later_official_step_is_not(self):
        self.post("a", "Spain election turnout reaches record 67.7% by 6 p.m.")
        crowded = lambda h: desk.event_crowded({"headline": h}, {"topic": "Politics", "headline": h})  # noqa: E731
        self.assertTrue(crowded("Spain's Vox gains in survey ahead of election"))
        self.assertFalse(crowded("Spain's People's Party wins election result"))   # the official step
        self.post("b", "Spain's People's Party wins election result")
        self.assertTrue(crowded("Spain's Socialists concede election result"))   # one step is out already


class ReAudit(Tmp):
    """A held card younger than reaudit_hours (36) recovers when its reasons no longer apply under the code as it is now."""
    def held(self, pid, hours=2, **kw):
        base = dict(status="held", held=["old reason"], tier="instagram", urls=[pid], gate=[], gate_version=1,
                    created=(desk.now() - timedelta(hours=hours)).isoformat(timespec="seconds"))
        base.update(kw)
        return self.write_post(pid, **base)

    def load(self, path):
        return json.loads(path.read_text())

    def run_it(self, problems=()):
        with mock.patch.object(desk, "audit", lambda p: list(problems)), mock.patch.object(desk, "event_crowded", lambda m, s, cap=None: False):
            return desk.reaudit_held()

    def test_a_fresh_card_whose_reason_is_gone_is_queued_with_the_current_gate_version(self):
        path = self.held("a")
        self.assertEqual(self.run_it(), ["a"])
        p = self.load(path)
        self.assertEqual((p["status"], p["gate_version"]), ("queued", desk.gate_version()))
        self.assertNotIn("held", p)
        self.assertTrue(p["publish_after"])

    def test_a_card_older_than_the_publish_age_is_released_to_the_site_only(self):
        # 2 Dec 2026: 72 held records passed the audit and sat out the 12-hour window; social keeps its own age gate
        path = self.held("a", hours=13)
        self.assertEqual(self.run_it(), ["a"])
        p = self.load(path)
        self.assertEqual((p["status"], p["tier"]), ("web", "web"))

    def test_a_card_older_than_the_window_stays_held(self):
        path = self.held("a", hours=desk.reaudit_hours() + 1)
        self.assertEqual(self.run_it(), [])
        self.assertEqual(self.load(path)["status"], "held")

    def test_a_card_that_still_fails_stays_held_with_its_new_reasons(self):
        path = self.held("a")
        self.assertEqual(self.run_it(["photo is not a news photo"]), [])
        p = self.load(path)
        self.assertEqual((p["status"], p["held"], p["reaudits"]), ("held", ["photo is not a news photo"], 1))

    def test_a_card_that_already_went_out_is_never_queued_again(self):
        for kw in ({"media_id": "17"}, {"published": "2026-12-01T10:00:00"}):
            path = self.held("a", **kw)
            self.assertEqual(self.run_it(), [])
            self.assertEqual(self.load(path)["status"], "held")
            path.parent.joinpath("post.json").unlink()
            path.parent.rmdir()

    def test_a_duplicate_of_a_story_another_post_carries_is_left_alone(self):
        self.write_post("live", status="published", urls=["same"], headlines=["Lab ships a model"], tier="instagram")
        path = self.held("a", urls=["same"])
        self.assertEqual(self.run_it(), [])
        self.assertEqual(self.load(path)["status"], "held")

    def test_two_held_cards_on_one_story_requeue_only_the_first(self):
        a, b = self.held("a", urls=["same"]), self.held("b", urls=["same"])
        self.assertEqual(self.run_it(), ["a"])
        self.assertEqual(self.load(b)["status"], "held")

    def test_a_crowded_event_goes_to_the_web_tier(self):
        path = self.held("a")
        with mock.patch.object(desk, "audit", lambda p: []), mock.patch.object(desk, "event_crowded", lambda m, s, cap=None: True):
            self.assertEqual(desk.reaudit_held(), ["a"])
        p = self.load(path)
        self.assertEqual((p["status"], p["tier"]), ("web", "web"))
        self.assertTrue(p["published"])

    def test_other_kinds_and_the_retry_limit(self):
        k = self.held("k", kind="story")
        r = self.held("r", reaudits=desk.REAUDIT_MAX, audit_version=desk.AUDIT_VERSION)  # an older gate gets its tries back (test_photo_never_holds)
        self.assertEqual(self.run_it(), [])
        self.assertEqual((self.load(k)["status"], self.load(r)["status"]), ("held", "held"))

    def test_a_stored_visual_gate_result_keeps_the_card_held_for_real(self):
        """audit() reads post["gate"]: a card drawn under an old gate stays held until a new render replaces the result."""
        path = self.held("a", gate=["text over the face"])
        self.assertEqual(desk.reaudit_held(), [])
        self.assertEqual(self.load(path)["status"], "held")


class SlideTwo(unittest.TestCase):
    S = dict(STORY, headline=GOOD["headline"], dek=GOOD["dek"], topic="Business", company="Apple", orgs=["Apple", "OpenAI"],
             linkedin_post=Captions.S["linkedin_post"], published="2026-12-01T10:00:00+00:00", figure="481")

    def test_place_and_date_come_from_the_copy_only(self):
        self.assertEqual(desk.place_of(self.S), "San Jose")
        self.assertEqual(desk.place_of(dict(self.S, linkedin_post="Apple filed on Monday.\n\nSource: x", dek="Apple alleges it.")), "")
        self.assertEqual(desk.detail_info(self.S), "Tuesday 1 December 2026 · San Jose")
        self.assertEqual(desk.detail_info({"headline": "x"}), "")

    def test_a_company_the_story_names_is_not_a_place(self):
        s = dict(self.S, linkedin_post="The suit was filed in Apple's name in San Jose.\n\nSource: x", dek="", orgs=["Apple"])
        self.assertEqual(desk.place_of(s), "San Jose")

    def test_the_slide_has_no_second_headline_and_adds_a_date_line_and_the_figure(self):
        with mock.patch.object(desk, "reported_by", lambda o: "Reuters"):
            html = T.detail(dict(self.S, _assets={"logos": [], "photo": "", "ticker": None}), "Apple filed the amended lawsuit on Monday in federal court.\nApple and OpenAI once worked together.",
                            ["Reuters"], info="Tuesday 1 December 2026 · San Jose",
                            figure_line="The suit says OpenAI took at least 481 trade secrets.")
        self.assertNotIn("<h2", html)             # no cover headline field: the cover set the headline, slide 2 does not repeat it
        self.assertIn("What was reported", html)
        self.assertIn("Tuesday 1 December 2026", html)
        self.assertIn(">481<", html.replace(" ", ""))
        self.assertIn("Source: Reuters", html)

    def test_with_a_short_cover_headline_slide_two_names_the_story_once_in_full(self):
        s = dict(self.S, cover="Apple says OpenAI took at least 481 trade secrets", _assets={"logos": [], "photo": "", "ticker": None})
        with mock.patch.object(desk, "reported_by", lambda o: "Reuters"):
            html = T.detail(s, "Apple filed on Monday.", ["Reuters"], info="Tuesday 1 December 2026")
        self.assertEqual(html.count("amended suit accuses OpenAI"), 1)

    def test_slide_two_is_dropped_when_it_would_only_repeat_the_cover(self):
        s = dict(self.S, dek="", linkedin_post="Apple's amended suit accuses OpenAI of taking at least 481 trade secrets.\n\nSource: x", figure="")
        m = {"headline": s["headline"]}
        with mock.patch.object(desk, "extra_slides", lambda m, s, web, ctas: [("sources", "<html>")]), \
                mock.patch.object(desk, "detail_figure_line", lambda s, n: ""):
            self.assertFalse(desk.detail_needed(m, s, False, 0))
            self.assertTrue(desk.detail_needed(m, s, True, 0))            # the web tier keeps its two slides
            s["linkedin_post"] = "Apple filed on Monday in federal court in San Jose.\n\nSource: x"
            self.assertTrue(desk.detail_needed(m, s, False, 0))

    def test_alt_texts_follow_the_cards_present(self):
        with mock.patch.object(desk, "growth", lambda n: n == "alt_text"):
            got = desk.alt_texts({"headlines": ["H"], "dek": "D", "cards": ["card.jpg", "sources.jpg"], "sources": ["A", "B"]})
        self.assertEqual(got, ["H", "Reported by A; B"])


if __name__ == "__main__":
    unittest.main()
