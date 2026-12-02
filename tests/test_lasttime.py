"""Last Time: the comparison, the series checks and the caps, on small series made for the edge cases."""
import json
import tempfile
import unittest
from datetime import date, datetime, timezone
from decimal import Decimal
from pathlib import Path
from unittest import mock

from aidaily import desk, lasttime as L

D = Decimal


def monthly(*vals, start=(2000, 1)):
    """Ascending monthly readings from `start`; None leaves the month out."""
    y, m = start
    out = []
    for v in vals:
        if v is not None:
            out.append((date(y, m, 1), D(str(v))))
        m += 1
        if m > 12:
            m, y = 1, y + 1
    return out


def years(*pairs):
    """(year, value) readings dated 1 June of each year."""
    return [(date(y, 6, 1), D(str(v))) for y, v in pairs]


NOW = datetime(2026, 11, 30, 4, 0, tzinfo=timezone.utc)
SPEC = L.S("t", "fred", "TEST", "Test rate", "The test rate", "%", 1, "monthly", "SA", "A Bureau", units="Percent")


def fred_page(units="Percent", adj="Seasonally Adjusted", freq="Monthly", updated="Nov 6, 2026"):
    return f"<html><body><div>Observations <span>Oct 2026:</span> 4.1 | {units}, {adj} | {freq} Updated: {updated} Next Release Date: Dec 4, 2026</div></body></html>"


def fred_csv(rows):
    return "observation_date,TEST\n" + "\n".join(f"{d},{v}" for d, v in rows) + "\n"


class Compare(unittest.TestCase):
    def test_finds_the_most_recent_earlier_reading_at_least_as_high(self):
        obs = years((1990, 9.0), (2000, 7.0), (2008, 6.0), (2015, 3.0), (2026, 6.5))
        r = L.compare(obs, "high")
        self.assertEqual(r["earlier"], (date(2000, 6, 1), D("7.0")))      # 2008's 6.0 is lower, so the search goes on
        self.assertFalse(r["tie"])
        self.assertAlmostEqual(r["gap_years"], 26.0, delta=0.1)

    def test_a_tie_counts_as_equal_and_says_so(self):
        obs = years((1995, 5.0), (2000, 4.5), (2010, 3.0), (2026, 4.5))
        r = L.compare(obs, "high")
        self.assertEqual(r["earlier"][0], date(2000, 6, 1))
        self.assertTrue(r["tie"])

    def test_a_tie_is_exact_not_float_equal(self):
        # 4.10 and 4.1 are the same reading; 0.1 + 0.2 style float noise never decides a comparison
        obs = [(date(2000, 6, 1), D("4.10")), (date(2010, 6, 1), D("3.0")), (date(2026, 6, 1), D("4.1"))]
        self.assertTrue(L.compare(obs, "high")["tie"])
        obs = [(date(2000, 6, 1), D("4.1000001")), (date(2026, 6, 1), D("4.1"))]
        self.assertFalse(L.compare(obs, "high")["tie"])

    def test_a_recent_equal_reading_ends_the_search_and_no_card_follows(self):
        obs = years((1990, 9.0)) + monthly(2.0, 2.0, 5.0, 3.0, 5.0, start=(2026, 1))
        r = L.compare(obs, "high")
        self.assertEqual(r["earlier"][0], date(2026, 3, 1))
        self.assertFalse(L.qualifies(r))

    def test_gap_of_less_than_five_years_is_no_card_five_is(self):
        short = years((2022, 9.0), (2023, 3.0), (2026, 5.0))      # 4 years back
        self.assertFalse(L.qualifies(L.compare(short, "high")))
        exact = [(date(2021, 11, 30), D("9")), (date(2025, 1, 1), D("3")), (date(2026, 11, 30), D("5"))]
        self.assertTrue(L.qualifies(L.compare(exact, "high")))    # 5.0 years
        under = [(date(2021, 12, 1), D("9")), (date(2025, 1, 1), D("3")), (date(2026, 11, 30), D("5"))]
        self.assertFalse(L.qualifies(L.compare(under, "high")))   # one day short

    def test_lowest_since_mirrors_highest_since(self):
        obs = years((1992, 2.0), (2001, 6.0), (2010, 8.0), (2026, 3.0))
        r = L.compare(obs, "low")
        self.assertEqual(r["earlier"][0], date(1992, 6, 1))
        self.assertTrue(L.qualifies(r))

    def test_a_record_needs_a_long_history(self):
        long_ = years(*[(1990 + i, 1.0 + i * 0.01) for i in range(30)], (2026, 9.0))
        r = L.compare(long_, "high")
        self.assertTrue(r["record"] and L.qualifies(r))
        brief = years((2016, 1.0), (2018, 2.0), (2026, 9.0))
        r = L.compare(brief, "high")
        self.assertTrue(r["record"])
        self.assertFalse(L.qualifies(r))      # a record in ten years of data says little

    def test_best_takes_the_bigger_look_back_and_nothing_when_flat(self):
        obs = years((1990, 5.0), (1995, 1.0), (2000, 9.0), (2010, 4.0), (2026, 5.0))
        r = L.best(obs, "monthly")
        self.assertEqual(r["direction"], "high")
        self.assertEqual(r["earlier"][0], date(2000, 6, 1))
        self.assertIsNone(L.best(years((2022, 5.0), (2023, 3.0), (2026, 4.0)), "monthly"))

    def test_needs_two_readings_and_a_known_direction(self):
        with self.assertRaises(ValueError):
            L.compare(years((2026, 1.0)), "high")
        with self.assertRaises(ValueError):
            L.compare(years((2020, 1.0), (2026, 2.0)), "up")

    def test_a_month_the_office_did_not_publish_is_named(self):
        # a complete monthly record from March 2008, except October and November 2025 (not collected)
        vals = [5.0] + [3.0] * (12 * 17 + 6)            # March 2008, then lower readings through September 2025... 
        obs = monthly(*vals, start=(2008, 3))
        obs = [(d, v) for d, v in obs if d not in (date(2025, 10, 1), date(2025, 11, 1))]
        obs += [(date(2026, 1, 1), D("4.6"))]
        obs = [(d, v) for d, v in obs if d != date(2026, 1, 1)] + [(date(2026, 1, 1), D("4.6"))]
        r = L.compare(obs, "high", "monthly")
        self.assertEqual(r["earlier"][0], date(2008, 3, 1))
        self.assertIn(date(2025, 10, 1), r["missing"])
        self.assertIn(date(2025, 11, 1), r["missing"])
        self.assertEqual(L.missing_periods(obs, "daily", date(2008, 3, 1), date(2026, 1, 1)), [])   # daily series are not gap-checked
        self.assertEqual(L.missing_periods(obs, "monthly", date(2025, 8, 1), date(2025, 12, 1)), [date(2025, 10, 1), date(2025, 11, 1), date(2025, 12, 1)])

    def test_a_long_gap_list_is_cut_in_the_card_and_counted(self):
        ld = {"spec": SPEC, "obs": years(*[(1990 + i, 3.0) for i in range(30)] + [(2026, 9.0)]), "updated": date(2026, 11, 6),
              "fetched": date(2026, 11, 30), "source_url": "u", "flags": {}}
        res = L.compare(ld["obs"][:-1] + [(date(2026, 6, 1), D("3.0"))], "high", "monthly")
        res["missing"] = [date(2000, m, 1) for m in range(1, 10)]
        card = L.build_card(ld, res, [], NOW)
        self.assertEqual(len(card["missing"]), L.MAX_MISSING_SHOWN)
        self.assertEqual(card["missing_more"], 3)
        self.assertIn("and 3 more", card["caption"])


class Parsing(unittest.TestCase):
    def test_fred_csv_drops_missing_values_never_reads_them_as_zero(self):
        rows = L.parse_fred_csv("observation_date,X\n2026-01-01,4.1\n2026-02-01,.\n2026-03-01,\n2026-04-01,4.3\n")
        self.assertEqual(rows, [(date(2026, 1, 1), D("4.1")), (date(2026, 4, 1), D("4.3"))])

    def test_the_series_page_gives_units_adjustment_frequency_and_the_update_day(self):
        meta = L.parse_fred_page(fred_page())
        self.assertEqual((meta["units"], meta["adj"], meta["freq"], meta["updated"]),
                         ("Percent", "SA", "monthly", date(2026, 11, 6)))
        self.assertEqual(L.parse_fred_page(fred_page(adj="Not Seasonally Adjusted"))["adj"], "NSA")
        self.assertEqual(L.parse_fred_page(fred_page(adj="Seasonally Adjusted Annual Rate"))["adj"], "SAAR")
        with self.assertRaises(L.MetaMismatch):
            L.parse_fred_page("<html>nothing here</html>")

    def test_a_seasonal_adjustment_mismatch_refuses_the_series(self):
        # the spec says seasonally adjusted; the publisher's page says the series is not
        with self.assertRaises(L.MetaMismatch):
            L.check_meta(SPEC, L.parse_fred_page(fred_page(adj="Not Seasonally Adjusted")))
        with self.assertRaises(L.MetaMismatch):
            L.check_meta(SPEC, L.parse_fred_page(fred_page(freq="Quarterly")))
        with self.assertRaises(L.MetaMismatch):
            L.check_meta(SPEC, L.parse_fred_page(fred_page(units="Index 2017=100")))
        self.assertEqual(L.check_meta(SPEC, L.parse_fred_page(fred_page()))["adj"], "SA")

    def test_load_refuses_a_series_whose_page_disagrees(self):
        def fetch(url):
            return (fred_page(adj="Not Seasonally Adjusted") if "/series/" in url else fred_csv([("2026-10-01", "4.1"), ("2026-09-01", "4.2")])).encode()
        with self.assertRaises(L.MetaMismatch):
            L.load(SPEC, fetch, date(2026, 11, 30))

    def eurostat_doc(self, time, values, **dims):
        dim = {"freq": {"category": {"index": {"M": 0}}}, "unit": {"category": {"index": {"PC_ACT": 0}}},
               "s_adj": {"category": {"index": {"SA": 0}}}, "geo": {"category": {"index": {"EA21": 0}}},
               "time": {"category": {"index": {t: i for i, t in enumerate(time)}}}}
        dim.update(dims)
        ids = list(dim)
        size = [len(dim[k]["category"]["index"]) for k in ids]
        return {"id": ids, "size": size, "dimension": dim, "value": values, "updated": "2026-11-24T11:00:00+0100"}

    def test_eurostat_answer_must_hold_exactly_the_asked_filters(self):
        doc = self.eurostat_doc(["2026-08", "2026-09"], {"0": 6.5, "1": 6.4})
        obs, meta = L.parse_eurostat(doc, {"geo": "EA21", "s_adj": "SA"})
        self.assertEqual(obs, [(date(2026, 8, 1), D("6.5")), (date(2026, 9, 1), D("6.4"))])
        self.assertEqual(meta["updated"], date(2026, 11, 24))
        with self.assertRaises(L.MetaMismatch):       # the data is not seasonally adjusted
            L.parse_eurostat(self.eurostat_doc(["2026-08"], {"0": 6.5}, s_adj={"category": {"index": {"NSA": 0}}}), {"s_adj": "SA"})
        with self.assertRaises(L.MetaMismatch):       # two units folded into one line
            L.parse_eurostat(self.eurostat_doc(["2026-08"], {"0": 6.5}, unit={"category": {"index": {"PC_ACT": 0, "PC_POP": 1}}}), {"unit": "PC_ACT"})

    def test_eurostat_missing_values_and_quarters(self):
        doc = self.eurostat_doc(["2026-Q1", "2026-Q2", "2026-Q3"], {"0": 1.0, "2": 3.0})
        obs, _ = L.parse_eurostat(doc, {})
        self.assertEqual(obs, [(date(2026, 1, 1), D("1.0")), (date(2026, 7, 1), D("3.0"))])

    def test_yoy_never_bridges_a_missing_month(self):
        idx = [(date(2024, m, 1), D("100")) for m in range(1, 13)] + [(date(2025, 1, 1), D("103")), (date(2025, 3, 1), D("104"))]
        # February 2025 has no reading and neither has February 2024's partner in the base for it; March 2025 has March 2024
        self.assertEqual(L.yoy(idx), [(date(2025, 1, 1), D("3.0")), (date(2025, 3, 1), D("4.0"))])
        idx = [(date(2024, 3, 1), D("100")), (date(2025, 4, 1), D("110"))]
        self.assertEqual(L.yoy(idx), [])          # no April 2024: no rate


class Words(unittest.TestCase):
    def res(self, obs, direction="high"):
        return L.compare(obs, direction, "monthly")

    def test_strict_tie_and_record_claims(self):
        strict = self.res(years((2008, 9.0), (2012, 4.0), (2026, 6.8)))
        self.assertEqual(L.claim(SPEC, strict), "The test rate is 6.8%, its highest since June 2008")
        tie = self.res(years((2008, 6.8), (2012, 4.0), (2026, 6.8)))
        self.assertEqual(L.claim(SPEC, tie), "The test rate is 6.8%, tying its highest since June 2008")
        rec = self.res(years(*[(1990 + i, 1.0) for i in range(30)], (2026, 6.8)))
        self.assertEqual(L.claim(SPEC, rec), "The test rate is 6.8%, a record high")
        low = self.res(years((2008, 1.0), (2012, 4.0), (2026, 2.0)), "low")
        self.assertEqual(L.claim(SPEC, low), "The test rate is 2.0%, its lowest since June 2008")

    def test_quarterly_readings_are_named_by_quarter(self):
        spec = dict(SPEC, freq="quarterly")
        obs = [(date(2008, 4, 1), D("9")), (date(2012, 1, 1), D("3")), (date(2026, 7, 1), D("5"))]
        self.assertTrue(L.claim(spec, L.compare(obs, "high", "quarterly")).endswith("highest since Q2 2008"))

    def test_every_series_claim_fits_the_frame_zero_rules_with_its_widest_value(self):
        for spec in L.SERIES:
            for direction in ("high", "low"):
                for kind in ("strict", "tie", "record"):
                    cur = D("99999.999") if spec["unit"] in ("bn$", "count", "thousand", "$") and spec["dec"] == 0 else D("88.888")
                    cur = D("18460.3") if spec["unit"] == "bn$" else cur
                    res = {"direction": direction, "current": (date(2026, 10, 1), cur), "record": kind == "record", "tie": kind == "tie",
                           "earlier": None if kind == "record" else (date(2008, 9, 1), cur), "history_start": date(1959, 1, 1)}
                    text = L.claim(spec, res)
                    self.assertEqual(L.claim_problems(text), [], text)

    def test_the_value_is_shown_at_the_series_precision_and_unit(self):
        self.assertEqual(L.fmt(L.BY_KEY["gasoline"], D("3.642")), "$3.642")
        self.assertEqual(L.fmt(L.BY_KEY["claims"], D("189000")), "189,000")
        self.assertEqual(L.fmt(L.BY_KEY["dspic"], D("18460.3")), "$18.46 trillion")
        self.assertEqual(L.fmt(L.BY_KEY["unrate"], D("4.1")), "4.1%")


class Caps(unittest.TestCase):
    def state(self, cards=(), seen=None):
        return {"cards": list(cards), "seen": seen or {}}

    def test_one_card_a_day(self):
        st = self.state([{"created": "2026-11-30T01:00:00+00:00"}])
        self.assertEqual(L.allowed(st, "unrate", "2026-10-01", NOW), (False, "daily cap"))
        st = self.state([{"created": "2026-11-29T23:00:00+00:00"}])
        self.assertTrue(L.allowed(st, "unrate", "2026-10-01", NOW)[0])

    def test_the_same_series_waits_fourteen_days_and_the_same_reading_never_repeats(self):
        st = self.state(seen={"unrate": {"obs": "2026-09-01", "at": "2026-11-20T04:00:00+00:00"}})
        self.assertEqual(L.allowed(st, "unrate", "2026-10-01", NOW), (False, "series cooled down"))       # 10 days
        st = self.state(seen={"unrate": {"obs": "2026-09-01", "at": "2026-11-15T04:00:00+00:00"}})
        self.assertTrue(L.allowed(st, "unrate", "2026-10-01", NOW)[0])                                    # 15 days
        self.assertFalse(L.allowed(st, "unrate", "2026-09-01", NOW)[0])                                   # same reading
        self.assertTrue(L.allowed(st, "claims", "2026-11-21", NOW)[0])                                    # another series


class Run(unittest.TestCase):
    def fake(self, pages):
        def fetch(url):
            for code, (page, rows) in pages.items():
                if f"/series/{code}" in url:
                    return page.encode()
                if f"id={code}" in url:
                    return fred_csv(rows).encode()
            raise OSError("no such url " + url)
        return fetch

    def spec(self, key, code):
        return L.S(key, "fred", code, key, f"The {key}", "%", 1, "monthly", "SA", "A Bureau", units="Percent")

    def rows(self, current, peak=9.0):
        out = [(f"{y}-06-01", peak if y == 2008 else 3.0) for y in range(1990, 2026) if y != 2008] + [("2008-06-01", peak)]
        return sorted(out) + [("2026-10-01", current)]

    def test_a_qualifying_series_makes_one_card_and_nothing_else_the_same_day(self):
        pages = {"AAA": (fred_page(), self.rows(6.0)), "BBB": (fred_page(), self.rows(5.0))}
        specs = (self.spec("aaa", "AAA"), self.spec("bbb", "BBB"))
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "c.json"
            made = L.run(NOW, self.fake(pages), path, specs)
            self.assertIsNotNone(made)
            self.assertEqual(made["series"], "aaa")           # equal look-back: the first series in the list
            self.assertIn("highest since June 2008", made["claim"])
            self.assertEqual(L.run(NOW, self.fake(pages), path, specs), None)                         # the daily cap
            later = datetime(2026, 12, 1, 4, 0, tzinfo=timezone.utc)
            second = L.run(later, self.fake(pages), path, specs)
            self.assertEqual(second["series"], "bbb")                                                 # aaa is cooling down
            third = L.run(datetime(2026, 12, 2, 4, 0, tzinfo=timezone.utc), self.fake(pages), path, specs)
            self.assertIsNone(third)                                                                  # both cooling down
            self.assertEqual(len(json.loads(path.read_text())["cards"]), 2)

    def test_a_series_on_hold_is_never_read(self):
        held = dict(self.spec("aaa", "AAA"), hold="terms unconfirmed")
        with tempfile.TemporaryDirectory() as tmp:
            self.assertIsNone(L.run(NOW, self.fake({"AAA": (fred_page(), self.rows(6.0))}), Path(tmp) / "c.json", (held,)))
        self.assertIn("hold", L.BY_KEY["mortgage30"])

    def test_one_dead_source_stops_only_its_own_series(self):
        pages = {"BBB": (fred_page(), self.rows(5.0))}
        specs = (self.spec("aaa", "AAA"), self.spec("bbb", "BBB"))
        with tempfile.TemporaryDirectory() as tmp, mock.patch("builtins.print"):
            made = L.run(NOW, self.fake(pages), Path(tmp) / "c.json", specs)
        self.assertEqual(made["series"], "bbb")

    def test_a_series_with_a_stale_newest_reading_is_not_used(self):
        old = self.rows(6.0)[:-1] + [("2026-06-01", 6.0)]      # newest reading 182 days old, monthly window is 100
        pages = {"AAA": (fred_page(), old)}
        with tempfile.TemporaryDirectory() as tmp:
            self.assertIsNone(L.run(NOW, self.fake(pages), Path(tmp) / "c.json", (self.spec("aaa", "AAA"),)))

    def test_a_series_that_does_not_reach_back_five_years_makes_no_card(self):
        rows = [(f"{y}-06-01", 3.0) for y in range(1990, 2022)] + [("2022-06-01", 9.0), ("2023-06-01", 4.0), ("2026-10-01", 6.0)]
        with tempfile.TemporaryDirectory() as tmp:
            self.assertIsNone(L.run(NOW, self.fake({"AAA": (fred_page(), rows)}), Path(tmp) / "c.json", (self.spec("aaa", "AAA"),)))

    def test_the_card_names_the_series_id_the_update_day_and_the_vintage(self):
        pages = {"AAA": (fred_page(updated="Nov 6, 2026"), self.rows(6.0))}
        with tempfile.TemporaryDirectory() as tmp:
            card = L.run(NOW, self.fake(pages), Path(tmp) / "c.json", (self.spec("aaa", "AAA"),))
        cap = card["caption"]
        self.assertIn("series AAA", cap)
        self.assertIn("updated this series on 6 Nov 2026", cap)
        self.assertIn("latest vintage", cap.lower())
        self.assertIn("revised", cap)
        self.assertEqual(card["updated"], "2026-11-06")
        self.assertEqual(card["fetched"], "2026-11-30")

    def test_a_series_break_inside_the_look_back_makes_no_card(self):
        spec = L.S("eu", "eurostat", "ds", "eu", "The eu", "%", 1, "monthly", "NSA", "Eurostat", query="geo=EA", expect={})
        obs = [(date(y, 6, 1), D("3.0")) for y in range(1990, 2026)] + [(date(2008, 6, 1), D("9.0")), (date(2026, 10, 1), D("6.0"))]
        obs.sort()
        ld = {"spec": spec, "obs": obs, "updated": date(2026, 11, 18), "fetched": date(2026, 11, 30), "source_url": "u", "flags": {}}
        self.assertEqual(len(L.candidates({"eu": ld}, date(2026, 11, 30))), 1)
        ld["flags"] = {date(2015, 1, 1): "b"}
        self.assertEqual(L.candidates({"eu": ld}, date(2026, 11, 30)), [])
        ld["flags"] = {date(2026, 10, 1): "p"}            # provisional is normal for the newest month
        self.assertEqual(len(L.candidates({"eu": ld}, date(2026, 11, 30))), 1)


class Pieces(unittest.TestCase):
    def test_decimation_keeps_the_peak_and_both_ends(self):
        rows = [(date(2000, 1, 1).fromordinal(date(2000, 1, 1).toordinal() + i), D("1")) for i in range(5000)]
        rows[2500] = (rows[2500][0], D("99"))
        small = L.decimate(rows)
        self.assertLessEqual(len(small), L.POINTS + 4)
        self.assertEqual((small[0], small[-1]), (rows[0], rows[-1]))
        self.assertIn(rows[2500], small)

    def test_chips_come_from_the_earlier_month_only_and_never_from_a_quarterly_series(self):
        def ld(key, freq, rows):
            spec = dict(L.BY_KEY[key], freq=freq)
            return {"spec": spec, "obs": rows}
        loaded = {"fedfunds": ld("fedfunds", "monthly", [(date(2008, 3, 1), D("3.0")), (date(2008, 4, 1), D("2.3"))]),
                  "unrate": ld("unrate", "monthly", [(date(2008, 4, 1), D("5.0"))]),
                  "cpi": ld("cpi", "quarterly", [(date(2008, 1, 1), D("4.0"))])}
        chips = L.chips_for(loaded, "fred", date(2008, 3, 14), "dgs10")
        self.assertEqual([(c["key"], c["value"]) for c in chips], [("fedfunds", "3.00%")])     # unrate has no March reading

    def test_site_block_is_empty_with_the_switch_off(self):
        with mock.patch.dict(desk.CONFIG, {"growth": {}}):
            self.assertEqual(L.site_block(), "")

    def test_short_job_takes_the_newest_card_no_short_was_made_from(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "c.json"
            path.write_text(json.dumps({"cards": [{"key": "a-2026-10-01", "created": "2026-11-29T04:00:00+00:00"},
                                                   {"key": "b-2026-10-01", "created": "2026-11-30T04:00:00+00:00"},
                                                   {"key": "c-2026-10-01", "created": "2026-11-20T04:00:00+00:00"}]}))
            self.assertEqual(L.short_job({}, NOW, path)["key"], "lasttime-b-2026-10-01")
            self.assertEqual(L.short_job({"attempted": {"lasttime-b-2026-10-01": {}}}, NOW, path)["key"], "lasttime-a-2026-10-01")
            self.assertIsNone(L.short_job({"attempted": {"lasttime-b-2026-10-01": {}, "lasttime-a-2026-10-01": {}}}, NOW, path))

    def test_due_once_a_day_after_the_hour(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "c.json"
            self.assertFalse(L.due(datetime(2026, 11, 30, 2, 0, tzinfo=timezone.utc), path))
            self.assertTrue(L.due(datetime(2026, 11, 30, 3, 0, tzinfo=timezone.utc), path))
            path.write_text(json.dumps({"last_run": "2026-11-30"}))
            self.assertFalse(L.due(datetime(2026, 11, 30, 9, 0, tzinfo=timezone.utc), path))
            self.assertTrue(L.due(datetime(2026, 12, 1, 3, 0, tzinfo=timezone.utc), path))


class Hooks(unittest.TestCase):
    """The three places the Short plugs into shorts.py, and the numbers page block."""
    CARD = {"key": "unrate-2026-10-01", "series": "unrate", "code": "UNRATE", "claim": "The U.S. unemployment rate is 4.5%, its highest since March 2008",
            "caption": "The U.S. unemployment rate is 4.5%, its highest since March 2008.\n\nSource: x, series UNRATE.\n\n#economy #data",
            "created": "2026-11-30T03:00:00+00:00", "source_url": "https://fred.stlouisfed.org/series/UNRATE", "source_text": "Source: x.",
            "obs_label": "October 2026", "code2": "", "points": [["2008-03-01", 5.0], ["2026-10-01", 4.5]], "value": "4.5", "earlier_date": "2008-03-01",
            "earlier_value": "5.0", "obs_date": "2026-10-01", "history_start": "1948-01-01", "record": False, "freq": "monthly",
            "earlier_label": "March 2008", "earlier_text": "5.0%", "chips": []}

    def test_plan_jobs_puts_the_chart_short_first_only_with_its_own_switch(self):
        from aidaily import shorts
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "lasttime-cards.json").write_text(json.dumps({"cards": [dict(self.CARD, created=desk.now().isoformat())]}))
            with mock.patch.object(desk, "STATE", Path(tmp)), mock.patch.object(shorts, "candidates", return_value=[]):
                with mock.patch.dict(desk.CONFIG, {"growth": {}}):
                    self.assertEqual(shorts.plan_jobs({}), [])
                with mock.patch.dict(desk.CONFIG, {"growth": {"last_time": True}}):
                    self.assertEqual(shorts.plan_jobs({}), [])        # the nightly job alone does not make Shorts
                with mock.patch.dict(desk.CONFIG, {"growth": {"last_time_short": True}}):
                    jobs = shorts.plan_jobs({})
                    self.assertEqual([j["structure"] for j in jobs], ["lasttime"])
                    self.assertEqual(shorts.plan_jobs({"attempted": {jobs[0]["key"]: {}}}), [])      # one Short per card

    def test_the_short_is_titled_with_the_claim_and_described_with_the_caption(self):
        from aidaily import shorts
        job = {"structure": "lasttime", "key": "lasttime-" + self.CARD["key"], "card": self.CARD}
        with mock.patch.dict(desk.CONFIG, {"growth": {"shorts_ai_line": True}}):
            res = shorts.metadata_job(job)
        self.assertEqual(res["snippet"]["title"], self.CARD["claim"])
        self.assertIn("series UNRATE", res["snippet"]["description"])
        self.assertIn("Chart drawn and written by AI", res["snippet"]["description"])
        self.assertNotIn("#economy #data", res["snippet"]["description"].split("\n\n")[2])
        self.assertTrue(res["status"]["containsSyntheticMedia"])

    def test_the_context_slide_of_a_card_with_no_chips_shows_the_two_readings(self):
        card = dict(self.CARD, adj="SA", missing=[], direction="high", fetched="2026-11-30", updated="2026-11-06", publisher="A Bureau", name="Unemployment", value_text="4.5%", source="fred", note="")
        html_ = L.slide_context(card)
        self.assertIn("The two readings", html_)
        self.assertIn("March 2008", html_)
        self.assertIn("5.0%", html_)

    def test_site_block_names_the_series_and_shows_only_recent_cards(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "c.json"
            old = dict(self.CARD, key="x-old", created="2026-09-01T03:00:00+00:00")
            path.write_text(json.dumps({"cards": [self.CARD, old]}))
            with mock.patch.dict(desk.CONFIG, {"growth": {"last_time": True}}):
                html_ = L.site_block(path=path, now=NOW)
        self.assertEqual(html_.count("<article"), 1)
        self.assertIn("highest since March 2008", html_)
        self.assertIn(">UNRATE</a>", html_)



class V3Short(unittest.TestCase):
    def test_the_short_is_ink_on_the_field(self):
        html_ = L.base_html(dict(Hooks.CARD, source="fred", publisher="A Bureau", updated="2026-11-06", fetched="2026-11-30"))
        self.assertIn(L.T.FIELD, html_)
        for bad in ("rgba(", "border-radius", "linear-gradient", "#fff;", '"#fff"', "#c8102e", "#9aa0a8", "#3a3a3a"):
            self.assertNotIn(bad, html_)


if __name__ == "__main__":
    unittest.main()
