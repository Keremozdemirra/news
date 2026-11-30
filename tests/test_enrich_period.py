"""The period guard for enrichment: a figure from the wrong period never reaches copy. Fixtures and inline payloads only,
no network. The case that started it: a Microsoft quarter ended December 2010 in a 2026 story, because the SEC adapter took
the first XBRL tag that had any value, however old, and never compared its period with the story's date."""
import json
import os
import unittest
from datetime import datetime, timezone
from pathlib import Path

os.environ.setdefault("DESK_SITE_OFFLINE", "1")
from aidaily import enrich
from test_enrich import FX, NoNetwork, story

NOW = datetime(2026, 11, 28, 9, 0, tzinfo=timezone.utc)
CIK = 1999001


def row(start, end, val, filed, form="10-Q", accn="0001999001-26-000001"):
    return {"start": start, "end": end, "val": val, "accn": accn, "form": form, "filed": filed}


def concept_ctx(by_tag, now=NOW):
    """A Ctx whose data.sec.gov answers come from `by_tag` (tag -> rows); a tag not in it is a 404, as for a company that
    never used it."""
    def get(url, ua=""):
        if "company_tickers" in url:
            return (FX / "sec_tickers.json").read_bytes()
        if "submissions" in url:
            return json.dumps({"filings": {"recent": {"form": [], "filingDate": [], "accessionNumber": []}}}).encode()
        for tag, rows in by_tag.items():
            if url.endswith(f"/us-gaap/{tag}.json"):
                return json.dumps({"units": {"USD": rows}}).encode()
        raise OSError("404")
    return enrich.Ctx(get=get, ask=lambda p: "[]", now=now, contact="desk@example.test")


OLD_Q = row("2010-10-01", "2010-12-31", 19953000000, "2011-01-27")
OLD_PRIOR = row("2009-10-01", "2009-12-31", 19022000000, "2010-01-28")
NEW_Q = row("2026-07-01", "2026-09-30", 36629000000, "2026-10-28")
NEW_PRIOR = row("2025-07-01", "2025-09-30", 27747000000, "2025-10-29")


class SecPeriod(NoNetwork):
    def test_a_tag_that_stopped_in_2010_is_skipped_for_the_next_tag(self):
        c = concept_ctx({"Revenues": [OLD_PRIOR, OLD_Q],
                         "RevenueFromContractWithCustomerExcludingAssessedTax": [NEW_PRIOR, NEW_Q]})
        tag, last, prior = enrich.sec_concept(c, CIK, ("Revenues", "RevenueFromContractWithCustomerExcludingAssessedTax"), "ua")
        self.assertEqual((tag, last["end"], prior["end"]), ("RevenueFromContractWithCustomerExcludingAssessedTax", "2026-09-30", "2025-09-30"))

    def test_no_recent_value_means_no_value(self):
        c = concept_ctx({"Revenues": [OLD_PRIOR, OLD_Q]})
        self.assertEqual(enrich.sec_concept(c, CIK, ("Revenues", "SalesRevenueNet"), "ua"), (None, None, None))

    def test_a_company_with_only_stale_data_yields_no_sec_fact(self):
        s = story("Acme Robotics beats estimates", published="2026-11-26T09:00:00+00:00")
        c = concept_ctx({"Revenues": [OLD_PRIOR, OLD_Q], "NetIncomeLoss": [OLD_PRIOR, OLD_Q]})
        self.assertEqual(enrich.sec_company(s, c), [])

    def test_the_window_is_fifteen_months_from_the_story_date_not_from_the_newest_filing(self):
        ok = row("2025-07-01", "2025-09-30", 5, "2025-10-28")   # ended 14 months before the story
        late = row("2025-04-01", "2025-06-30", 5, "2025-07-30")  # ended 16 months before
        self.assertEqual(enrich.sec_concept(concept_ctx({"T": [ok]}), CIK, ("T",), "ua", datetime(2026, 11, 26, tzinfo=timezone.utc))[1]["end"], "2025-09-30")
        self.assertIsNone(enrich.sec_concept(concept_ctx({"T": [late]}), CIK, ("T",), "ua", datetime(2026, 11, 26, tzinfo=timezone.utc))[1])

    def test_a_restated_period_takes_the_latest_filing_and_a_period_after_the_story_is_not_used(self):
        first = row("2026-07-01", "2026-09-30", 100, "2026-10-28", accn="a-1")
        restated = row("2026-07-01", "2026-09-30", 110, "2026-11-10", "10-Q", "a-2")
        future = row("2026-10-01", "2026-12-31", 999, "2027-01-30", "10-K")
        _, last, _ = enrich.sec_concept(concept_ctx({"T": [first, restated, future]}), CIK, ("T",), "ua", datetime(2026, 11, 26, tzinfo=timezone.utc))
        self.assertEqual((last["val"], last["accn"]), (110, "a-2"))

    def test_ashland_fiscal_2019_in_a_2026_story_yields_no_fact(self):
        # Ashland's net income for fiscal 2019 (year ended Sep 30, 2019) ran in a 2026 story: an annual row obeys the same window
        fy19 = row("2018-10-01", "2019-09-30", 296000000, "2019-11-20", "10-K")
        s = story("Acme Robotics beats estimates", published="2026-11-26T09:00:00+00:00")
        self.assertEqual(enrich.sec_company(s, concept_ctx({"NetIncomeLoss": [fy19]})), [])

    def test_the_window_stays_inside_eighteen_months(self):
        self.assertLessEqual(enrich.FRESH_DAYS["sec"], 548)
        self.assertTrue(enrich.stale_period("sec", "2025-03-31", NOW))
        self.assertFalse(enrich.stale_period("sec", "2025-09-30", NOW))

    def test_only_the_latest_period_is_the_figure_and_the_older_one_is_the_year_earlier_comparison(self):
        older = row("2026-04-01", "2026-06-30", 1, "2026-07-30")
        _, last, prior = enrich.sec_concept(concept_ctx({"T": [NEW_PRIOR, older, NEW_Q]}), CIK, ("T",), "ua")
        self.assertEqual((last["end"], prior["end"]), ("2026-09-30", "2025-09-30"))

    def test_the_period_is_in_the_copy_and_the_fact(self):
        s = story("Acme Robotics beats estimates", published="2026-11-26T09:00:00+00:00")
        c = concept_ctx({"Revenues": [OLD_Q, NEW_Q], "NetIncomeLoss": [NEW_Q]})
        facts = enrich.sec_company(s, c)
        self.assertEqual({f["period"] for f in facts}, {"2026-09-30"})
        self.assertTrue(all("ended Sep 30, 2026" in f["text"] and f["src"] == "sec" for f in facts if f["kind"] == "filing"))
        self.assertTrue(all(enrich.fact_problems(s, f) == [] for f in facts))


class LossSigns(NoNetwork):
    S = story("Acme Robotics beats estimates", published="2026-11-26T09:00:00+00:00")

    def net_income_text(self, now_val, prior_val):
        cur = row("2026-07-01", "2026-09-30", now_val, "2026-10-28")
        pri = row("2025-07-01", "2025-09-30", prior_val, "2025-10-29")
        facts = enrich.sec_company(self.S, concept_ctx({"NetIncomeLoss": [pri, cur]}))
        (f,) = [x for x in facts if "net " in x["text"] and x["kind"] == "filing"]
        self.assertEqual(enrich.fact_problems(self.S, f), [])
        return f["text"]

    def test_loss_to_profit(self):
        t = self.net_income_text(50_000_000, -30_000_000)
        self.assertIn("net income of $50.0 million", t)
        self.assertIn("against a net loss of $30.0 million a year earlier", t)

    def test_profit_to_loss(self):
        t = self.net_income_text(-125_000_000, 310_000_000)
        self.assertIn("net loss of $125.0 million", t)
        self.assertIn("against $310.0 million a year earlier", t)

    def test_loss_to_loss(self):
        t = self.net_income_text(-125_000_000, -310_000_000)
        self.assertIn("net loss of $125.0 million", t)
        self.assertIn("against a net loss of $310.0 million a year earlier", t)
        self.assertNotIn("-", t.split("quarter")[0])


class EverySourceHasAWindow(NoNetwork):
    CASES = {"eurostat": ("2026-10", "2025-12"), "ecb": ("2026-03-15", "2024-06-01"), "bls": ("2026-10", "2026-04"),
             "ons": ("2026-10", "2026-04"), "sec": ("2026-09-30", "2010-12-31"), "fred:FEDFUNDS": ("2026-10-01", "2026-05-01"),
             "fred:A191RL1Q225SBEA": ("2026-07-01", "2025-07-01"), "fred:DFEDTAR": ("2026-11-25", "2026-10-01")}

    def test_each_source_keeps_a_fresh_period_and_drops_an_old_one(self):
        self.assertEqual(set(self.CASES), set(enrich.FRESH_DAYS))
        for src, (fresh_p, old_p) in self.CASES.items():
            self.assertFalse(enrich.stale_period(src, fresh_p, NOW), src)
            self.assertTrue(enrich.stale_period(src, old_p, NOW), src)

    def test_a_missing_unreadable_or_future_period_is_stale(self):
        for bad in ("", "soon", "2027-06-01"):
            self.assertTrue(enrich.stale_period("bls", bad, NOW), bad)

    def test_a_source_without_a_window_is_not_judged_here(self):
        self.assertFalse(enrich.stale_period("", "2010-01-01", NOW))

    def test_the_gate_drops_a_stale_fact_from_each_source(self):
        s = story("Markets wait for central banks", published="2026-11-26T09:00:00+00:00")
        for src, (fresh_p, old_p) in self.CASES.items():
            f = enrich._fact("The figure was 4.2% in the period.", "Agency", "https://example.test/x", "series 4.2 3.9", "stat", "", src, old_p)
            self.assertTrue(any("older than" in w for w in enrich.fact_problems(s, f)), src)
            f["period"] = fresh_p
            self.assertFalse(any("older than" in w for w in enrich.fact_problems(s, f)), src)
        kept, dropped = enrich.gate_facts(s, [enrich._fact("The figure was 4.2% in the period.", "Agency", "https://example.test/x", "series 4.2 3.9", "stat", "", "bls", "2024-01")])
        self.assertEqual(kept, [])
        self.assertIn("older than", dropped[0]["why"][0])

    def test_a_stale_adapter_print_is_dropped_in_each_macro_fixture(self):
        # the adapters read the same table: the October 2026 Eurostat fixture is no fresh print in April 2027
        from test_enrich import ctx
        c = ctx(now=datetime(2027, 4, 1, tzinfo=timezone.utc))
        self.assertEqual(enrich.macro(story("France's inflation slows in March"), c), [])


class UnitCheck(NoNetwork):
    EV = "SEC EDGAR Revenues CIK0001999001 10-Q filed 2026-10-30: 2026-06-28 to 2026-09-26 val 4210000000; year earlier val 3870000000"

    def test_scale_must_match_the_source(self):
        self.assertEqual(enrich.unit_problems("Revenue was $4.21 billion.", self.EV), [])
        self.assertEqual(enrich.unit_problems("Revenue was $4,210 million.", self.EV), [])
        self.assertTrue(enrich.unit_problems("Revenue was $4.21 million.", self.EV))
        self.assertTrue(enrich.unit_problems("Revenue was $421 billion.", self.EV))

    def test_a_literal_number_in_the_evidence_does_not_license_another_scale(self):
        ev = "BLS CUUR0000SA0: 2026 M09 94.93; change 94.93 / 93.1 = 1.9%"
        self.assertEqual(enrich.unit_problems("The index stood at 94.93.", ev), [])
        self.assertTrue(enrich.unit_problems("The index stood at 94.93 billion.", ev))

    def test_a_percentage_must_be_a_rate_not_a_money_amount(self):
        self.assertEqual(enrich.unit_problems("The rate was 3.88% in October.", "FRED FEDFUNDS: 2026-09-01 3.75; 2026-10-01 3.88"), [])
        self.assertTrue(enrich.unit_problems("Profit was 4,210,000,000%.", "val 4210000000"))

    def test_percentage_points_must_be_in_the_evidence_or_a_gap_of_two_values(self):
        ev = "ECB DFR: 2025-06-11 2.0; 2025-09-17 2.25"
        self.assertEqual(enrich.unit_problems("The rate rose 0.25 percentage points.", ev), [])
        self.assertEqual(enrich.unit_problems("Unemployment rose 0.3 pp.", "BLS LNS14000000: 4.1; 4.4"), [])
        self.assertTrue(enrich.unit_problems("The rate rose 1.5 percentage points.", ev))
        cpi = "BLS CUUR0000SA0: 93.1; 94.93; change 94.93 / 93.1 = 1.9%"
        self.assertTrue(enrich.unit_problems("Prices rose 1.9 percentage points.", cpi))
        self.assertEqual(enrich.unit_problems("Prices rose 1.9%.", cpi), [])

    def test_the_gate_applies_it(self):
        s = story("Acme Robotics reports", published="2026-11-26T09:00:00+00:00")
        f = enrich._fact("Acme Robotics reported revenue of $4.21 million for the quarter ended Sep 26, 2026.", "SEC", "https://www.sec.gov/x", self.EV, "filing")
        self.assertTrue(any("billion" in w or "million" in w for w in enrich.fact_problems(s, f)))


class AuditAgainstThePostDate(NoNetwork):
    MS = {"text": "Microsoft reported revenue of $19.95 billion for the quarter ended Dec 31, 2010, in its 10-Q filed Jan 27, 2011.",
          "label": "U.S. Securities and Exchange Commission (EDGAR)", "url": "https://www.sec.gov/x", "kind": "filing",
          "evidence": "SEC EDGAR Revenues CIK0000789019 10-Q filed 2011-01-27: 2010-10-01 to 2010-12-31 val 19953000000"}

    def test_a_saved_row_without_a_period_is_read_from_its_evidence(self):
        self.assertTrue(any("2010-12-31 is older than the sec window" in p for p in enrich.audit([self.MS], NOW)))

    def test_a_fresh_row_passes(self):
        ok = dict(self.MS, text="Microsoft reported net income of $36.63 billion for the quarter ended Sep 30, 2026, in its 10-Q filed Oct 28, 2026.",
                  evidence="SEC EDGAR NetIncomeLoss CIK0000789019 10-Q filed 2026-10-28: 2026-07-01 to 2026-09-30 val 36629000000")
        self.assertEqual(enrich.audit([ok], NOW), [])

    def test_check_context_keeps_the_period_on_every_row(self):
        s = story("Acme Robotics beats estimates", published="2026-11-26T09:00:00+00:00")
        c = concept_ctx({"Revenues": [NEW_PRIOR, NEW_Q], "NetIncomeLoss": [NEW_PRIOR, NEW_Q]})
        facts = enrich.sec_company(s, c)
        s["enrich"] = {"facts": facts}
        rows = enrich.check_context(s, [])
        self.assertTrue(rows and all(r["src"] == "sec" and r["period"] == "2026-09-30" for r in rows))


if __name__ == "__main__":
    unittest.main()
