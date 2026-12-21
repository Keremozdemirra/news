import json
import re
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock
from datetime import datetime, timezone

from aidaily import markets

ECB = """<?xml version="1.0"?><gesmes:Envelope xmlns:gesmes="http://www.gesmes.org/xml/2002-08-01" xmlns="http://www.ecb.int/vocabulary/2002-08-01/eurofxref">
<Cube><Cube time='2026-11-26'><Cube currency='USD' rate='1.1000'/><Cube currency='JPY' rate='165.00'/><Cube currency='GBP' rate='0.8800'/><Cube currency='CNY' rate='7.7000'/></Cube>
<Cube time='2026-11-25'><Cube currency='USD' rate='1.0900'/><Cube currency='JPY' rate='163.50'/><Cube currency='GBP' rate='0.8800'/><Cube currency='CNY' rate='7.7000'/></Cube></Cube></gesmes:Envelope>"""
UST = """<feed xmlns="http://www.w3.org/2005/Atom" xmlns:m="m" xmlns:d="d"><entry><content><m:properties><d:NEW_DATE>2026-11-24T00:00:00</d:NEW_DATE>
<d:BC_2YEAR>4.60</d:BC_2YEAR><d:BC_10YEAR>4.90</d:BC_10YEAR><d:BC_30YEAR>5.20</d:BC_30YEAR></m:properties></content></entry>
<entry><content><m:properties><d:NEW_DATE>2026-11-25T00:00:00</d:NEW_DATE><d:BC_2YEAR>4.55</d:BC_2YEAR><d:BC_10YEAR>4.85</d:BC_10YEAR><d:BC_30YEAR>5.24</d:BC_30YEAR></m:properties></content></entry></feed>"""
EIA = {"response": {"data": [{"period": "2026-11-25", "series": "RBRTE", "value": "72.40"}, {"period": "2026-11-24", "series": "RBRTE", "value": "71.90"},
                             {"period": "2026-11-25", "series": "RWTC", "value": "68.10"}, {"period": "2026-11-24", "series": "RWTC", "value": "68.50"},
                             {"period": "2026-11-23", "series": "EMM_EPMR_PTE_NUS_DPG", "value": "3.071"}, {"period": "2026-11-16", "series": "EMM_EPMR_PTE_NUS_DPG", "value": "3.050"}]}}


def data(with_eia=False):
    series = {k: [list(x) for x in v] for k, v in markets.parse_ecb_hist(ECB).items()}
    rows = markets.parse_treasury(UST)
    series["ust10"] = [[r["date"], r["10YEAR"]] for r in rows]
    series["ust2"] = [[r["date"], r["2YEAR"]] for r in rows]
    if with_eia:
        by = markets.parse_eia(EIA)
        for key, spec in markets.SERIES.items():
            if spec[5] in by:
                series[key] = [list(x) for x in by[spec[5]]]
    return {"series": series, "curve": rows[-2:], "dfr": {"value": 2.5, "since": "2026-09-16"}}


class RateInForce(unittest.TestCase):
    def test_a_decided_rate_waits_for_its_day(self):
        rows = "KEY,TIME_PERIOD,OBS_VALUE\nk,2026-09-16,2.5\nk,2026-12-23,2.75\n"
        self.assertEqual(markets.parse_dfr(rows, "2026-12-21"), {"value": 2.5, "since": "2026-09-16"})
        self.assertEqual(markets.parse_dfr(rows, "2026-12-23"), {"value": 2.75, "since": "2026-12-23"})


class FrozenNow(datetime):
    """The fixtures are prints of 24-26 Nov 2026: read on that week, not on whatever day the suite runs (a week later the
    freshness check called them stale and the kept-series test failed)."""
    @classmethod
    def now(cls, tz=None):
        return datetime(2026, 11, 27, 12, tzinfo=timezone.utc).astimezone(tz) if tz else datetime(2026, 11, 27, 12)


class Markets(unittest.TestCase):
    def setUp(self):
        p = mock.patch.object(markets, "datetime", FrozenNow)
        p.start()
        self.addCleanup(p.stop)

    def test_euro_rates_for_sterling_and_lira_come_straight_from_the_ecb(self):
        xml = ECB.replace("<Cube currency='CNY' rate='7.7000'/></Cube>\n<Cube time='2026-11-25'>",
                          "<Cube currency='CNY' rate='7.7000'/><Cube currency='TRY' rate='47.2510'/></Cube>\n<Cube time='2026-11-25'>")
        s = markets.parse_ecb_hist(xml)
        self.assertEqual(s["eurgbp"], [("2026-11-25", 0.88), ("2026-11-26", 0.88)])
        self.assertEqual(s["eurtry"], [("2026-11-26", 47.251)])  # a day without TRY drops only that rate
        self.assertEqual(markets.SERIES["eurtry"][3], "ecb")
        self.assertNotIn("eurtry", markets.parse_ecb_hist(ECB))

    def test_crosses_are_computed_from_the_ecb_rates_and_changes_use_the_previous_day(self):
        r = {x["k"]: x for x in markets.rows(data(), markets.RAIL)}
        self.assertEqual(r["EUR/USD"]["v"], "1.1000")
        self.assertEqual(r["USD/JPY"]["v"], "150.00")
        self.assertEqual(r["GBP/USD"]["v"], "1.2500")
        self.assertEqual(r["USD/JPY"]["src"], "Calculated from ECB reference rates")
        self.assertIn("up", r["EUR/USD"]["chg"])  # 1.09 -> 1.10
        self.assertIn("chg up", r["EUR/USD"]["chg"])
        self.assertIn("chg down", r["US 10-year"]["chg"])  # 4.90 -> 4.85
        self.assertEqual(r["US 10-year"]["date"], "25 Nov 2026")

    def test_no_energy_rows_without_data_and_never_a_pending_row(self):
        html = markets.rates_box(data()) + markets.strip(data()) + markets.cards(data())
        for word in ("Brent", "WTI", "gasoline", "Pending"):
            self.assertNotIn(word, html)
        self.assertIn("Sources: ECB statistics; U.S. Department of the Treasury.", markets.attribution(data()))

    def test_energy_rows_appear_in_order_with_sparkline_arrow_and_attribution(self):
        m = data(True)
        order = [r["k"] for r in markets.rows(m, markets.RAIL)]
        # the same order of importance as the strip: euro-dollar, oil, the 10-year, then the rest
        self.assertEqual(order[:3], ["EUR/USD", "Brent", "US 10-year"])
        self.assertEqual([k for k in order if k in ("USD/JPY", "GBP/USD", "WTI")], ["USD/JPY", "GBP/USD", "WTI"])
        self.assertEqual(markets.STRIP[:len(markets.RAIL)], markets.RAIL)
        self.assertEqual(markets.MARKET_CARDS[:len(markets.RAIL)], markets.RAIL)
        box = markets.rates_box(m)
        self.assertIn("<svg class=\"spark\"", box)
        self.assertIn("▲", box)
        self.assertIn("▼", box)  # WTI fell
        self.assertIn("$72.40", box)
        self.assertIn("U.S. Energy Information Administration", markets.attribution(m))
        strip = markets.strip(m)
        self.assertNotIn("US gasoline", strip)  # a weekly US retail price is not a headline market
        self.assertLess(strip.index("EUR/USD"), strip.index("Brent"))
        self.assertLess(strip.index("Brent"), strip.index("US 10-year"))
        self.assertNotIn("USD/CNY", markets.rates_box(m))  # on the numbers page only
        self.assertIn("How many US dollars one euro buys", markets.cards(m))

    def test_load_keeps_last_good_blocks_and_does_not_replace_a_series_with_older_data(self):
        with tempfile.TemporaryDirectory() as d:
            f = Path(d) / "markets.json"
            old = data(True)
            f.write_text(json.dumps({"series": {k: v for k, v in old["series"].items() if k.startswith("ust") or k == "brent"}}))
            older = [["2026-11-01", 70.0], ["2026-11-02", 71.0]]
            fresh = {"series": {"eurusd": old["series"]["eurusd"], "brent": older, "wti": old["series"]["wti"]}}
            with mock.patch.object(markets, "FILE", f), mock.patch.object(markets, "fetch", return_value=fresh):
                m = markets.load(live=True)
                self.assertEqual(sorted(m["series"]), ["brent", "eurusd", "ust10", "ust2", "wti"])  # no key needed for energy rows
                self.assertEqual(m["series"]["brent"][-1][0], "2026-11-25")  # the older fresh copy did not replace the kept one
                self.assertIn("wti", json.loads(f.read_text())["series"])
                stamp = json.loads(f.read_text())["fetched"]
                with mock.patch.object(markets, "fetch", return_value=fresh):
                    markets.load(live=True)
                self.assertEqual(json.loads(f.read_text())["fetched"], stamp)  # nothing moved: the file is left as it was

    def test_dnav_pages_parse_to_dated_values(self):
        fx = Path(__file__).parent / "fixtures"
        for sid, name, last in (("RBRTE", "eia_rbrte_d.html", ("2026-11-24", 91.8)), ("RWTC", "eia_rwtc_d.html", ("2026-11-24", 82.24)),
                                ("RNGWHHD", "eia_rngwhhd_d.html", ("2026-11-24", 3.3)), ("EMM_EPMR_PTE_NUS_DPG", "eia_gasoline_w.html", ("2026-11-23", 3.642))):
            pts = markets.parse_dnav((fx / name).read_text(), markets.DNAV[sid][1])
            self.assertEqual(pts[-1], last, sid)
            self.assertEqual(pts, sorted(pts))
        brent = dict(markets.parse_dnav((fx / "eia_rbrte_d.html").read_text(), "daily"))
        self.assertEqual([brent[d] for d in ("2026-11-16", "2026-11-17", "2026-11-18", "2026-11-19", "2026-11-20")], [92.90, 92.94, 92.88, 95.17, 92.76])
        self.assertIn("2025-12-29", brent)  # a week that runs over the new year is dated from its Monday
        self.assertIn("2026-01-02", brent)
        self.assertEqual(dict(markets.parse_dnav((fx / "eia_gasoline_w.html").read_text(), "weekly"))["2025-12-29"], 2.811)

    def test_fetch_falls_back_to_dnav_when_the_api_fails_and_has_no_key_path(self):
        fx = Path(__file__).parent / "fixtures"
        pages = {"RBRTED.htm": "eia_rbrte_d.html", "RWTCD.htm": "eia_rwtc_d.html", "RNGWHHDD.htm": "eia_rngwhhd_d.html", "NUS_DPG&f=W": "eia_gasoline_w.html"}

        def get(url, timeout=20, retry_curl=True):
            if "api.eia.gov" in url:
                raise OSError("504")
            for k, v in pages.items():
                if url.endswith(k):
                    return (fx / v).read_text()
            raise OSError("not reachable in the test")
        for env in ({}, {"EIA_API_KEY": "test-key"}):
            with mock.patch.object(markets, "_get", get), mock.patch.dict(os.environ, env):
                got = markets.fetch()["series"]
            self.assertEqual({k: got[k][-1] for k in ("brent", "wti", "henryhub", "gasoline")},
                             {"brent": ["2026-11-24", 91.8], "wti": ["2026-11-24", 82.24], "henryhub": ["2026-11-24", 3.3], "gasoline": ["2026-11-23", 3.642]})

    def test_context_box_only_when_a_series_matches(self):
        m = data(True)
        p = {"headlines": ["ECB holds rates as inflation cools"], "dek": ""}
        self.assertIn("Euro-area deposit facility rate", markets.context_for(p, m))
        self.assertIn("Source: ECB statistics.", markets.context_for(p, m))
        self.assertIn("US 10-year", markets.context_for({"headlines": ["Fed chair signals a pause"], "dek": ""}, m))
        self.assertIn("Brent", markets.context_for({"headlines": ["Oil jumps as OPEC cuts output"], "dek": ""}, m))
        self.assertEqual(markets.context_for({"headlines": ["SAP explores job cuts"], "dek": "Restructuring."}, m), "")
        self.assertEqual(markets.context_for(p, None), "")


FIXTURES = Path(__file__).parent / "fixtures"


class Metals(unittest.TestCase):
    setUp = Markets.setUp  # the October monthly averages, read in November: 75 days on, the age check holds them
    def pink(self):
        return markets.parse_pink((FIXTURES / "pink_sheet_mini.xlsx").read_bytes())

    def test_pink_sheet_parses_by_header_name_and_skips_unpublished_cells(self):
        got = self.pink()
        self.assertEqual(set(got), set(markets.METALS))
        self.assertEqual(got["gold"][-1], ("2026-10-01", 4105.0))
        self.assertEqual(got["aluminium"][-1], ("2026-10-01", 3061.0))
        self.assertEqual(got["ironore"][-1], ("2026-10-01", 90.8))
        self.assertEqual(len(got["tin"]), 13)  # one "…" cell left out, not read as zero
        self.assertEqual(got["gold"], sorted(got["gold"]))

    def test_the_download_link_is_read_from_the_page_not_hard_coded(self):
        page = '<a href="https://thedocs.worldbank.org/en/doc/abc123-0050012026/related/CMO-Historical-Data-Monthly.xlsx">Monthly</a>'
        self.assertTrue(markets.WB_LINK.search(page).group(0).endswith("CMO-Historical-Data-Monthly.xlsx"))
        with mock.patch.object(markets, "_get", return_value=page), mock.patch.object(markets, "_get_bytes", return_value=(FIXTURES / "pink_sheet_mini.xlsx").read_bytes()) as g:
            self.assertIn("copper", markets.pink())
        self.assertIn("abc123", g.call_args[0][0])
        with mock.patch.object(markets, "_get", return_value="<html>moved</html>"), self.assertRaises(ValueError):
            markets.pink()

    def test_metals_are_labelled_as_monthly_averages_with_thousands_separators(self):
        m = data()
        m["series"].update({k: [list(x) for x in v] for k, v in self.pink().items()})
        r = {x["k"]: x for x in markets.rows(m, markets.METALS)}
        self.assertEqual(r["Gold"]["v"], "$4,105")
        self.assertEqual(r["Gold"]["date"], "Oct 2026 avg")
        self.assertEqual(r["Silver"]["v"], "$57.00")
        self.assertIn("chg down", r["Gold"]["chg"])  # 4319 -> 4105
        html = markets.cards(m, markets.METALS)
        self.assertIn("Oct 2026 avg", html)
        self.assertIn("monthly averages", html)
        self.assertIn("World Bank, Commodity Price Data (The Pink Sheet), CC BY 4.0", html)
        self.assertNotIn("Series date 1 ", html)

    def test_metals_stay_out_of_the_rail_and_the_other_attribution(self):
        m = data(True)
        m["series"].update({k: [list(x) for x in v] for k, v in self.pink().items()})
        self.assertNotIn("Gold", markets.rates_box(m))
        self.assertNotIn("World Bank", markets.attribution(m))
        self.assertNotIn("Gold", markets.cards(m))

    def test_the_strip_carries_daily_series_only(self):
        m = data(True)
        m["series"].update({k: [list(x) for x in v] for k, v in self.pink().items()})
        strip = markets.strip(m)
        self.assertNotIn("Gold", strip)  # a monthly average next to daily prices reads as today's price
        self.assertNotIn("avg", strip)
        self.assertTrue(all(markets.SERIES[k][3] != "wb" for k in markets.STRIP))

    def test_a_failed_pink_sheet_keeps_the_last_good_metals(self):
        with tempfile.TemporaryDirectory() as d:
            f = Path(d) / "m.json"
            f.write_text(json.dumps({"series": {"gold": [["2026-10-01", 4105.0]]}}))
            with mock.patch.object(markets, "FILE", f), mock.patch.object(markets, "fetch", return_value={}):
                self.assertEqual(markets.load()["series"]["gold"][-1][1], 4105.0)


class Freshness(unittest.TestCase):
    """What may be shown as current (audit 2026-12-02: Brent, WTI and gas of 24 Nov under "Markets close, 1 Dec")."""
    D = staticmethod(lambda s: __import__("datetime").date.fromisoformat(s))

    def test_the_audit_case_is_stale(self):
        self.assertFalse(markets.is_fresh("brent", "2026-11-24", self.D("2026-12-01")))
        self.assertFalse(markets.is_fresh("henryhub", "2026-11-24", self.D("2026-12-02")))

    def test_daily_series_three_business_days(self):
        # Monday 7 Dec: Friday's print is one business day old, Wednesday's is three (Thu, Fri, Mon), Tuesday's is four
        self.assertTrue(markets.is_fresh("eurusd", "2026-12-04", self.D("2026-12-07")))
        self.assertTrue(markets.is_fresh("brent", "2026-12-02", self.D("2026-12-07")))
        self.assertFalse(markets.is_fresh("brent", "2026-12-01", self.D("2026-12-07")))
        self.assertTrue(markets.is_fresh("ust10", "2026-12-07", self.D("2026-12-07")))

    def test_weekend_does_not_age_a_print(self):
        self.assertEqual(markets.business_days_old("2026-12-04", self.D("2026-12-06")), 0)  # Friday print read on a Sunday
        self.assertTrue(markets.is_fresh("ust2", "2026-12-04", self.D("2026-12-06")))

    def test_holidays_do_not_age_a_print(self):
        # Thanksgiving 26 Nov 2026 and Christmas 25 Dec are not business days; Good Friday 2027-03-26 and Easter Monday are not either
        self.assertEqual(markets.business_days_old("2026-11-25", self.D("2026-11-27")), 1)  # Wed print, Thu closed, Fri open
        self.assertTrue(markets.us_closed(self.D("2026-11-26")))
        self.assertTrue(markets.us_closed(self.D("2026-12-25")))
        self.assertTrue(markets.us_closed(self.D("2027-03-26")))
        self.assertTrue(markets.us_closed(self.D("2027-07-05")))   # 4 July 2027 is a Sunday: observed on the Monday
        self.assertTrue(markets.us_closed(self.D("2026-07-03")))   # 4 July 2026 is a Saturday: observed on the Friday
        self.assertFalse(markets.us_closed(self.D("2026-12-24")))
        self.assertTrue(markets.is_fresh("eurusd", "2027-03-25", self.D("2027-03-30")))  # Thu print, Good Friday, weekend, Easter Monday, Tue
        self.assertTrue(markets.is_fresh("eurusd", "2027-03-25", self.D("2027-04-01")))
        self.assertFalse(markets.is_fresh("eurusd", "2027-03-25", self.D("2027-04-02")))

    def test_weekly_series_ten_days_and_monthly_never_now(self):
        self.assertTrue(markets.is_fresh("gasoline", "2026-11-23", self.D("2026-12-03")))
        self.assertFalse(markets.is_fresh("gasoline", "2026-11-23", self.D("2026-12-04")))
        self.assertEqual(markets.cadence("gold"), "monthly")
        self.assertFalse(markets.is_fresh("gold", "2026-08-01", self.D("2026-12-04")))

    def test_a_reading_dated_in_the_future_is_not_fresh(self):
        self.assertFalse(markets.is_fresh("eurusd", "2026-12-20", self.D("2026-12-02")))

    def test_the_ticker_and_the_rail_leave_a_stale_series_out_and_date_the_rest(self):
        m = {"series": {"eurusd": [["2026-11-30", 1.09], ["2026-12-01", 1.10]], "brent": [["2026-11-23", 90.0], ["2026-11-24", 91.8]],
                        "ust10": [["2026-11-30", 4.90], ["2026-12-01", 4.93]]}}
        today = self.D("2026-12-02")
        strip = markets.strip(m, today=today)
        self.assertIn("EUR/USD", strip)
        self.assertNotIn("Brent", strip)
        box = markets.rates_box(m, today=today)
        self.assertIn("EUR/USD", box)
        self.assertNotIn("Brent", box)
        self.assertIn("1 Dec 2026", box)  # each row keeps its own date
        self.assertNotIn("Energy Information", box)  # and the source line names only what is shown
        self.assertIn("Brent", markets.cards(m))  # /numbers/ keeps the series with its own as-of date
        self.assertEqual([r["k"] for r in markets.rows(m, ("brent", "eurusd"), today, fresh=True)], ["EUR/USD"])
        self.assertEqual(len(markets.rows(m, ("brent", "eurusd"))), 2)

    def test_the_ticker_dates_a_print_older_than_yesterday(self):
        m = {"series": {"eurusd": [["2026-11-27", 1.09], ["2026-11-30", 1.10]]}}
        self.assertIn('class="sd">30 Nov', markets.strip(m, today=self.D("2026-12-02")))


class TargetCalendar(unittest.TestCase):
    def test_closing_days_and_easter(self):
        from datetime import date
        self.assertEqual([markets._easter(y) for y in (2026, 2027, 2028)], [date(2026, 4, 5), date(2027, 3, 28), date(2028, 4, 16)])
        closed = [date(2026, 12, 25), date(2026, 12, 26), date(2027, 1, 1), date(2027, 3, 26), date(2027, 3, 29), date(2027, 5, 1),
                  date(2026, 12, 5)]  # and a Saturday
        open_ = [date(2026, 12, 24), date(2026, 12, 28), date(2026, 12, 31), date(2027, 1, 4), date(2027, 3, 30)]
        self.assertTrue(all(markets.ecb_closed(d) for d in closed))
        self.assertFalse(any(markets.ecb_closed(d) for d in open_))
