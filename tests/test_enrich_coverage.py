"""Enrich coverage, 2026-12-01: the registrant is the company the story is about (Post Office is not Post Holdings), a
story tried in one run keeps its facts in the next, social-bound stories are tried first, one strong fact may stand
alone, and the "what it means" line is shown only after the second pass says yes and only when it adds a fact."""
import json
import tempfile
import unittest
from datetime import timedelta
from pathlib import Path
from unittest import mock

from aidaily import copy, desk, enrich
from test_enrich import FX, NOW, NoNetwork, ctx, story

TICKERS = {"0": {"cik_str": 1530950, "ticker": "POST", "title": "Post Holdings, Inc."},
           "1": {"cik_str": 1018724, "ticker": "AMZN", "title": "AMAZON COM INC"},
           "2": {"cik_str": 789019, "ticker": "MSFT", "title": "MICROSOFT CORP"},
           "3": {"cik_str": 1045810, "ticker": "NVDA", "title": "NVIDIA CORP"}}

FED = {"text": "The Federal Reserve's target range for the federal funds rate is 3.75% to 4.00%, in place since Sep 17, 2026.",
       "label": "Federal Reserve Board via FRED", "url": "https://fred.stlouisfed.org/series/DFEDTARU", "kind": "stat",
       "evidence": "FRED DFEDTARL 2026-11-25 3.75; DFEDTARU 2026-11-25 4.00; the upper limit changed on 2026-09-17",
       "src": "fred:DFEDTAR", "period": "2026-11-25"}


class Registrant(unittest.TestCase):
    def test_post_office_is_not_post_holdings(self):
        # 2026-12-01-0628-2 printed Post Holdings' 10-K under a story about the Post Office Horizon inquiry
        s = story("Police focus Post Office Horizon inquiry on 15 suspects",
                  "Police investigating the Post Office Horizon scandal have narrowed their inquiry to 15 suspects.")
        self.assertIsNone(enrich.match_registrant(s, TICKERS))

    def test_the_company_named_whole_still_matches(self):
        s = story("Post Holdings raises its outlook", "Post Holdings said sales of cereal rose.")
        self.assertEqual(enrich.match_registrant(s, TICKERS)["ticker"], "POST")

    def test_a_title_case_headline_is_read_from_its_summary(self):
        s = story("Post Office Says Horizon Payouts Will Rise", "The Post Office said payouts would rise.")
        self.assertIsNone(enrich.match_registrant(s, TICKERS))

    def test_the_company_named_first_is_the_subject(self):
        s = story("Amazon announces AI word processor and spreadsheet apps to rival Microsoft", "Amazon Web Services launched the apps.")
        self.assertEqual(enrich.match_registrant(s, TICKERS)["ticker"], "AMZN")

    def test_a_role_or_a_possessive_after_the_name_is_not_part_of_it(self):
        self.assertEqual(enrich.match_registrant(story("Nvidia CEO Jensen Huang is due to testify"), TICKERS)["ticker"], "NVDA")
        self.assertEqual(enrich.match_registrant(story("Nvidia's Huang is due before House committees"), TICKERS)["ticker"], "NVDA")

    def test_the_writers_section_drops_a_filing_of_a_company_the_story_does_not_name(self):
        row = {"text": "Post Holdings reported revenue of $8.12 billion for the year ended Sep 30, 2026, in its 10-K filed Nov 19, 2026.",
               "label": "U.S. Securities and Exchange Commission (EDGAR)", "url": "https://www.sec.gov/x", "kind": "filing",
               "evidence": "SEC EDGAR Revenues CIK0001530950 10-K filed 2026-11-19: 2025-10-01 to 2026-09-30 val 8120000000",
               "src": "sec", "period": "2026-09-30"}
        s = story("Police focus Post Office Horizon inquiry on 15 suspects", headline="Police focus Post Office Horizon inquiry on 15 suspects",
                  dek="Clayman says the team is determined to secure successful prosecutions.", enrich={"facts": [row, dict(row)]},
                  published="2026-12-01T06:00:00+00:00")
        self.assertEqual(enrich.check_context(s, []), [])


class OneStrongFact(NoNetwork):
    def test_one_dated_official_figure_is_a_section(self):
        s = story("Fed officials weigh a December cut", headline="Fed officials weigh a December cut", dek="", published="2026-11-28T08:00:00+00:00",
                  enrich={"facts": [FED]})
        self.assertTrue(enrich.strong(FED, NOW))
        self.assertEqual([r["text"] for r in enrich.check_context(s, [])], [FED["text"]])

    def test_one_fact_without_a_period_or_link_is_not(self):
        weak = {k: v for k, v in FED.items() if k not in ("src", "period")}
        self.assertFalse(enrich.strong(weak, NOW))
        self.assertFalse(enrich.strong(dict(FED, url="http://x.test"), NOW))
        s = story("Fed officials weigh a December cut", headline="Fed officials weigh a December cut", enrich={"facts": [weak]})
        self.assertEqual(enrich.check_context(s, []), [])

    def test_a_stale_one_fails_audit(self):
        self.assertFalse(enrich.strong(dict(FED, period="2025-01-02"), NOW))


class Runs(NoNetwork):
    def test_a_story_tried_in_one_run_keeps_its_facts_in_the_next_under_another_lead_url(self):
        # 2026-11-30-1830-2: enriched as CNA's report at 17:17, queued as Techmeme's at 18:30 with no context
        with tempfile.TemporaryDirectory() as d, mock.patch.object(enrich, "STATE", Path(d) / "enrich.json"):
            first = story("ECB policymakers weigh another rate move", url="https://cna.test/a", links=["https://cna.test/a"])
            enrich.run([first], ctx(), limit=1)
            self.assertTrue(first.get("enrich"))
            calls = []
            again = story("ECB policymakers weigh another rate move", url="https://techmeme.test/b",
                          links=["https://cna.test/a", "https://techmeme.test/b"])
            done = enrich.run([again], ctx(now=NOW + timedelta(minutes=70), calls=calls), limit=1)
            self.assertEqual((done, calls), ([], []))  # no request and no share of the hour
            self.assertEqual(again["enrich"]["facts"], first["enrich"]["facts"])

    def test_a_story_that_found_nothing_is_not_tried_again_within_the_day(self):
        with tempfile.TemporaryDirectory() as d, mock.patch.object(enrich, "STATE", Path(d) / "enrich.json"):
            s = story("ECB policymakers weigh another rate move", url="https://x.test/0")
            c = ctx()
            c.get = lambda url, ua="": (_ for _ in ()).throw(OSError("down"))
            enrich.run([s], c, limit=1)
            self.assertEqual(enrich.run([dict(s)], ctx(now=NOW + timedelta(hours=2)), limit=1), [])
            self.assertEqual(len(enrich.run([dict(s)], ctx(now=NOW + timedelta(hours=25)), limit=1)), 1)

    def test_social_bound_stories_are_tried_first(self):
        low = story("ECB policymakers weigh another rate move low", score=desk.CONFIG["min_score"] - 1, url="https://x.test/low")
        sport = story("ECB policymakers weigh another rate move sport", score=20, category="Sport", url="https://x.test/sport")
        top = story("ECB policymakers weigh another rate move top", score=desk.CONFIG["min_score"] + 1, url="https://x.test/top")
        done = enrich.run([low, sport, top], ctx(), limit=1, log=False)
        self.assertEqual([t for t, _ in done], [top["title"]])

    def test_the_model_is_asked_at_most_a_few_times_a_run(self):
        c = ctx("[]")
        for _ in range(enrich.ASK_PER_RUN + 3):
            c.ask("prompt")
        self.assertEqual(len(c.asked), enrich.ASK_PER_RUN)

    def test_the_hour_allows_more_than_one_run_of_picks(self):
        self.assertGreaterEqual(enrich.PER_HOUR, 12)


class SoWhat(unittest.TestCase):
    LINE = "The Sweden Democrats hold leverage over the government's legislation because it depends on their votes."

    def s(self, **kw):
        s = {"title": "Kristersson returns as Sweden's prime minister", "source": "Reuters", "url": "https://x/1",
             "summary": "Kristersson was re-elected after the Sweden Democrats backed him; his minority government depends on their votes.",
             "headline": "Kristersson returns as Sweden's prime minister to lead minority government",
             "dek": "Kristersson was re-elected on Monday.", "linkedin_post": "The Sweden Democrats backed him.\n\nSource: Reuters",
             "copy_status": "ok", "so_what": self.LINE}
        s.update(kw)
        return s

    def test_the_second_pass_reads_the_line_and_a_no_costs_the_line_only(self):
        seen = {}
        s = self.s()
        rejected, log = copy.second_pass([s], lambda p, model=None: seen.update(p=p) or [{"id": 0, "H": "yes", "S1": "yes", "W": "no"}])
        self.assertIn(f"W: {self.LINE}", seen["p"])
        self.assertEqual((rejected, s["copy_status"], s["so_what"], s["so_what_pass"]), ([], "ok", "", "no"))
        self.assertEqual(log[0]["claim"], "W")

    def test_a_yes_keeps_it_and_the_feed_shows_it_only_then(self):
        s = self.s()
        copy.second_pass([s], lambda p, model=None: [{"id": 0, "H": "yes", "S1": "yes", "W": "yes"}])
        with mock.patch.dict(desk.CONFIG["growth"], {"so_what": True}):
            self.assertEqual(desk.so_what(s), self.LINE)
            self.assertEqual(desk.so_what(dict(s, so_what_pass="no")), "")
            self.assertEqual(desk.so_what({k: v for k, v in s.items() if k != "so_what_pass"}), "")
        with mock.patch.dict(desk.CONFIG["growth"], {"so_what": False}):
            self.assertEqual(desk.so_what(s), "")

    def test_a_line_with_no_number_or_name_beyond_the_headline_is_not_shown(self):
        s = self.s(so_what="Kristersson's minority government depends on votes to pass its legislation.", so_what_pass="yes")
        with mock.patch.dict(desk.CONFIG["growth"], {"so_what": True}):
            self.assertEqual(desk.so_what(s), "")


class Live(unittest.TestCase):
    def test_the_post_office_post_carries_no_post_holdings_figure_and_the_fix_is_recorded(self):
        post = json.loads((desk.HERE / "queue" / "2026-12-01-0628-2" / "post.json").read_text())
        self.assertFalse(any("Post Holdings" in (r.get("text") or "") for r in post.get("context") or []))
        rows = json.loads((desk.HERE / "corrections.json").read_text())
        fix = [r for r in rows if r["id"] == "2026-12-01-0628-2"]
        self.assertEqual(len(fix), 1)
        self.assertIn("Post Holdings", fix[0]["wrong"])
        self.assertFalse(fix[0].get("withdrawn"))


if __name__ == "__main__":
    unittest.main()
