"""Revision Receipts (aidaily/revisions.py). The fixtures in tests/fixtures/revisions/ are ALFRED's own answers, captured live on
2026-11-30: per series the vintage selector of its download page (the options from 2025 on, verbatim) and every vintage CSV the
module asks for, byte for byte. A test that needs a figure derives it from those files, never from the module."""
import csv
import html
import io
import json
import os
import re
import shutil
import tempfile
import unittest
from datetime import datetime, timezone
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path
from unittest import mock

from aidaily import desk, render
from aidaily import revisions as R

FX = Path(__file__).parent / "fixtures" / "revisions"
NOW = datetime(2026, 11, 30, 14, tzinfo=timezone.utc)
HAVE_CHROME = R.chrome_ok()


def fixture_get(url):
    sid = re.search(r"(?:seid|id)=([A-Z0-9]+)", url).group(1)
    if "downloaddata" in url:
        return (FX / sid / "vintages.html").read_text()
    return (FX / sid / (re.search(r"vintage_date=([\d-]+)", url).group(1) + ".csv")).read_text()


def alfred(sid, vintage):
    """One vintage as ALFRED answered it: {observation date: Decimal}, read with the csv module, not the module's parser."""
    rows = list(csv.reader(io.StringIO((FX / sid / f"{vintage}.csv").read_text())))
    return {r[0]: Decimal(r[1]) for r in rows[1:] if re.fullmatch(r"-?\d+(\.\d+)?", r[1])}


class Base(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        self.path = self.dir / "revisions.json"
        self.addCleanup(shutil.rmtree, self.dir, True)

    def run_at(self, now=NOW, get=fixture_get, every_hours=0):
        return R.run(now=now, get=get, path=self.path, every_hours=every_hours)

    def state(self):
        return json.loads(self.path.read_text())


class Exact(Base):
    """Every number the module keeps or derives matches what ALFRED printed."""

    def test_every_stored_level_is_alfreds_and_every_change_is_stored(self):
        self.run_at()
        st = self.state()
        for slug, cfg in R.SERIES.items():
            sd, sid = st["series"][slug], cfg["id"]
            self.assertTrue(sd["obs"])
            for obs, hist in sd["obs"].items():
                seen = [(v, alfred(sid, v)[obs]) for v in sd["vintages"] if obs in alfred(sid, v)]
                changes = [(v, x) for i, (v, x) in enumerate(seen) if i == 0 or x != seen[i - 1][1]]
                self.assertEqual([(v, Decimal(x)) for v, x in hist], changes, f"{slug} {obs}")

    def test_vintages_are_the_selector_options_from_the_first_possible_print(self):
        self.run_at()
        sd = self.state()["series"]["payrolls"]
        listed = re.findall(r'value="(\d{4}-\d\d-\d\d)"', (FX / "PAYEMS" / "vintages.html").read_text())
        self.assertEqual(sd["vintages"], [v for v in listed if v >= "2025-11-01"])
        self.assertEqual(sd["last"], "2026-11-06")

    def test_payroll_headline_is_the_level_difference_inside_one_vintage(self):
        self.run_at()
        sd = self.state()["series"]["payrolls"]
        ls = R.lines(sd, "payrolls", "2026-08-01")
        want = [(v, alfred("PAYEMS", v)["2026-08-01"] - alfred("PAYEMS", v)["2026-07-01"]) for v in ("2026-09-04", "2026-10-02", "2026-11-06")]
        self.assertEqual([(x["vintage"], x["value"]) for x in ls], want)
        self.assertEqual([int(x["value"]) for x in ls], [162, 133, 186])  # hand-checked: 159075-158913, 159015-158882, 159068-158882

    def test_cpi_and_retail_headlines_are_one_decimal_monthly_changes(self):
        self.run_at()
        st = self.state()["series"]
        for slug, sid, obs, prev in (("cpi", "CPIAUCSL", "2026-10-01", "2026-09-01"), ("retail-sales", "RSAFS", "2026-08-01", "2026-07-01")):
            for x in R.lines(st[slug], slug, obs):
                a = alfred(sid, x["vintage"])
                self.assertEqual(x["value"], ((a[obs] / a[prev] - 1) * 100).quantize(Decimal("0.1"), ROUND_HALF_UP), f"{slug} {x['vintage']}")
        self.assertEqual([str(x["value"]) for x in R.lines(st["cpi"], "cpi", "2026-10-01")], ["0.4"])
        self.assertEqual([str(x["value"]) for x in R.lines(st["retail-sales"], "retail-sales", "2026-08-01")][0], "1.2")

    def test_gdp_is_the_rate_alfred_holds_vintage_by_vintage(self):
        self.run_at()
        ls = R.lines(self.state()["series"]["gdp"], "gdp", "2026-01-01")
        self.assertEqual([(x["vintage"], str(x["value"])) for x in ls],
                         [("2026-04-30", "2.0"), ("2026-05-28", "1.6"), ("2026-06-25", "2.1"), ("2026-09-30", "2.5")])
        for x in ls:
            self.assertEqual(x["value"], alfred("A191RL1Q225SBEA", x["vintage"])["2026-01-01"])

    def test_a_level_shift_between_vintages_does_not_leak_into_a_monthly_change(self):
        """Retail sales were rebased in the 2026-09-28 vintage (levels about 4.6% lower); the m/m change of May stays one decimal-sized."""
        self.run_at()
        ls = R.lines(self.state()["series"]["retail-sales"], "retail-sales", "2026-05-01")
        self.assertEqual([str(x["value"]) for x in ls if x["moved"]], ["0.9", "1.0", "0.9", "1.0"])


class Events(Base):
    def test_a_fresh_vintage_gets_the_receipt_of_what_it_revised_most(self):
        self.run_at()
        sd = self.state()["series"]
        ev = R.event_for(sd["payrolls"], "payrolls", "2026-11-06", NOW)
        self.assertEqual((ev["obs"], ev["stamp"], ev["claim"]), ("2026-08-01", "REVISED", "August 2026 payrolls were revised from +162K to +186K."))
        self.assertEqual([(i["label"], i["vintage"], i["value"], i["change"]) for i in ev["lines"]],
                         [("1st print", "2026-09-04", "+162K", ""), ("Revision 1", "2026-10-02", "+133K", "−29K"), ("Revision 2", "2026-11-06", "+186K", "+53K")])
        self.assertEqual((ev["net"], ev["relative"]), ("+24K jobs", "The net revision is 15% of the first print."))
        self.assertIn("Sep 4, 2026", ev["caption"])
        self.assertIn("boardread.news/revisions/payrolls/", ev["caption"])

    def test_a_vintage_with_nothing_revised_is_a_first_print_receipt(self):
        self.run_at()
        ev = R.event_for(self.state()["series"]["cpi"], "cpi", "2026-11-10", NOW)
        self.assertEqual((ev["stamp"], ev["claim"], ev["net"], len(ev["lines"])), ("FIRST PRINT", "October 2026 CPI first printed at +0.4%.", "", 1))

    def test_every_claim_is_a_sentence_of_30_to_95_characters(self):
        self.run_at()
        for slug, sd in self.state()["series"].items():
            for v in sd["vintages"][-6:]:
                ev = R.event_for(sd, slug, v, NOW)
                if ev:
                    self.assertTrue(30 <= len(ev["claim"]) <= 95, ev["claim"])
                    self.assertTrue(ev["claim"].endswith("."), ev["claim"])

    def test_only_vintages_of_the_last_days_make_events_and_a_rerun_makes_none(self):
        self.assertEqual(self.run_at(), [])  # the newest vintage is 5 days old on 2026-11-30
        self.path.unlink()
        made = self.run_at(now=datetime(2026, 11, 27, 9, tzinfo=timezone.utc))
        self.assertEqual([e["key"] for e in made], ["gdp-2026-07-01-2026-11-25"])
        self.assertEqual(self.run_at(now=datetime(2026, 11, 27, 9, tzinfo=timezone.utc)), [])
        self.assertEqual(len(self.state()["events"]), 1)

    def test_alfred_is_read_at_most_every_two_hours(self):
        self.run_at(now=datetime(2026, 11, 27, 9, tzinfo=timezone.utc))
        calls = []
        self.assertEqual(R.run(now=datetime(2026, 11, 27, 10, tzinfo=timezone.utc), get=lambda u: calls.append(u), path=self.path), [])
        self.assertEqual(calls, [])

    def test_one_series_down_leaves_the_others_and_its_own_state_alone(self):
        def get(url):
            if "id=CPIAUCSL" in url or "seid=CPIAUCSL" in url:
                raise OSError("ALFRED unreachable")
            return fixture_get(url)
        self.run_at(get=get)
        st = self.state()["series"]
        self.assertNotIn("cpi", st)
        self.assertEqual(st["payrolls"]["last"], "2026-11-06")
        self.run_at()  # the next run catches up
        self.assertEqual(self.state()["series"]["cpi"]["last"], "2026-11-10")

    def test_a_page_that_is_not_alfred_csv_is_refused(self):
        with self.assertRaises(ValueError):
            R.parse_csv("<html>blocked</html>", "PAYEMS")


class Weekly(Base):
    def test_ranks_by_net_revision_against_the_first_print_and_only_what_moved_that_week(self):
        self.run_at()
        wk = R.weekly(self.state(), datetime(2026, 11, 10, 12, tzinfo=timezone.utc))
        self.assertEqual([(i["series"], i["obs"], i["first"], i["latest"]) for i in wk["items"]], [("payrolls", "2026-09-01", "+29K", "+60K")])
        wk = R.weekly(self.state(), datetime(2026, 11, 27, 12, tzinfo=timezone.utc))
        self.assertEqual([(i["series"], i["obs"], i["first"], i["latest"], i["net"]) for i in wk["items"]], [("gdp", "2026-07-01", "+3.4%", "+4.3%", "+0.9 pp")])


class Cards(Base):
    def ev(self, slug, v):
        self.run_at()
        return R.event_for(self.state()["series"][slug], slug, v, NOW)

    def test_the_receipt_lists_every_line_the_stamp_and_the_net(self):
        page = R.card_html(self.ev("payrolls", "2026-11-06"))
        for text in ("August 2026 payrolls were revised from +162K to +186K.", "REVISED", "1st print", "Revision 2", "Nov 6, 2026", "+186K", "+24K", "15% of the first print",
                     "ALFRED", "PAYEMS", "boardread.news/revisions/payrolls/"):
            self.assertIn(text, page)
        self.assertIn("height:1920px", R.card_html(self.ev("payrolls", "2026-11-06"), "1920"))

    def test_a_first_print_card_says_so_and_has_no_net(self):
        page = R.card_html(self.ev("cpi", "2026-11-10"))
        self.assertIn("FIRST PRINT", page)
        self.assertNotIn("Net change", page)

    def test_more_than_seven_lines_fold_the_middle(self):
        ev = self.ev("gdp", "2026-11-25")
        ev["lines"] = [{"label": f"Revision {i}", "vintage_label": "Nov 1, 2026", "value": "+1.0%", "change": "+0.1 pp"} for i in range(10)]
        page = R.card_html(ev)
        self.assertIn("6 more revisions", page)
        self.assertEqual(len(re.findall(r'class="r(?: now| old)?"', page)), R.MAX_LINES - 1)

    @unittest.skipUnless(HAVE_CHROME, "needs Chrome")
    def test_both_sizes_render(self):
        ev = self.ev("gdp", "2026-11-25")
        for size, (w, h) in (("1350", (1080, 1350)), ("1920", (1080, 1920))):
            png = self.dir / f"{size}.png"
            for attempt in range(3):  # headless Chrome now and then aborts on a busy machine
                try:
                    R.render_card(R.card_html(ev, size), png, size)
                    break
                except Exception:  # noqa: BLE001
                    if attempt == 2:
                        raise
            head = png.read_bytes()[:24]
            self.assertEqual((int.from_bytes(head[16:20], "big"), int.from_bytes(head[20:24], "big")), (w, h))


class Pages(Base):
    def test_series_pages_hold_the_definition_and_every_vintage(self):
        from aidaily import site
        self.run_at()
        out = self.dir / "site"
        out.mkdir()
        sm = []
        with mock.patch.object(desk, "STATE", self.dir), mock.patch.dict(os.environ, {"DESK_SITE_OFFLINE": "1"}):
            R.build(out, sm, now=NOW)
        page = (out / "revisions" / "payrolls" / "index.html").read_text()
        for text in (R.DEFINITION, html.escape(R.SERIES["payrolls"]["define"]), "August 2026", "Sep 4, 2026", "Oct 2, 2026", "Nov 6, 2026", "159,068", "158,882", "+186K", "+24K", "PAYEMS"):
            self.assertIn(text, page)
        self.assertIn("Every vintage", page)
        index = (out / "revisions" / "index.html").read_text()
        for slug in R.SERIES:
            self.assertIn(f"/revisions/{slug}/", index)
            self.assertTrue((out / "revisions" / slug / "index.html").exists())
        self.assertEqual(len(sm), 5)
        self.assertTrue(all(u.startswith(site.SITE + "/revisions/") for u, _ in sm))

    def test_no_state_writes_nothing(self):
        out = self.dir / "site"
        out.mkdir()
        with mock.patch.object(desk, "STATE", self.dir):
            R.build(out, [], now=NOW)
        self.assertFalse((out / "revisions").exists())


if __name__ == "__main__":
    unittest.main()
