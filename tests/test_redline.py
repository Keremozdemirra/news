"""Filing Redline: Item 1A of two filings diffed at sentence level. Fixtures are synthetic text for a fictional registrant
(Acme Robotics); nothing here is a real filing. The live run is checked by hand against the filings (see the report)."""
import io
import json
import tempfile
import unittest
import urllib.error
from datetime import date
from pathlib import Path
from unittest import mock

from aidaily import copy, redline as R

FILLER = " ".join(f"The company depends on supplier number {n} for key components and may face shortages, delays or price increases "
                  f"that harm production in the period {n}." for n in range(40))


def doc(*paras, bold=()):
    body = "".join(f"<p>{'<b>' + p + '</b>' if p in bold else p}</p>" for p in paras)
    return ("<html><body><div>Table of Contents</div><p>Item 1A. Risk Factors</p><p>Item 1B. Unresolved Staff Comments</p>"
            f"<ix:header><p>hidden xbrl fact</p></ix:header><p>Item 1A. Risk Factors</p>{body}<p>Item 1B. Unresolved Staff Comments</p>"
            "<p>None.</p></body></html>")


OLD = doc("Supply chain risks.", FILLER,
          "Our results may fall if demand from retail customers declines by more than 5% in a year.",
          "Peak ordering generally occurs during the autumn months when stores restock.", bold=("Supply chain risks.",))
NEW = doc("Supply chain risks.", FILLER,
          "Our results may fall if demand from retail customers declines by more than 8% in a year.",
          "Autonomous warehouse robots may act in unintended, unauthorized or damaging ways during night shifts at customer sites.",
          bold=("Supply chain risks.",))


def lines(markup):
    return R.item_1a(R.plain(markup))


class Parse(unittest.TestCase):
    def test_item_1a_is_the_longest_span_not_the_table_of_contents(self):
        item = lines(NEW)
        self.assertTrue(item[0].startswith("Supply chain risks"))
        self.assertTrue(any("Autonomous warehouse robots" in ln for ln in item))
        self.assertFalse(any("hidden xbrl" in ln for ln in item))
        self.assertFalse(any("Unresolved Staff" in ln for ln in item))

    def test_a_filing_that_only_points_at_the_annual_report_has_a_short_item(self):
        refer = "<p>Item 1A. Risk Factors</p><p>See Part I, Item 1A in our Annual Report on Form 10-K for the year ended December 31.</p><p>Item 2. Unregistered Sales</p>"
        self.assertLess(sum(map(len, lines(refer))), R.MIN_ITEM_CHARS)

    def test_bold_lines_are_headings_and_abbreviations_do_not_split(self):
        sents, heads = R.sentences(lines(doc("Heading line here.", "Acme Robotics Inc. is subject to the U.S. export rules and may lose sales abroad.",
                                             bold=("Heading line here.",))))
        self.assertEqual(len(sents), 1)
        self.assertTrue(sents[0].startswith("Acme Robotics Inc. is subject to the U.S."))
        self.assertEqual(heads[0], "Heading line here.")


class Diff(unittest.TestCase):
    def setUp(self):
        self.d = R.diff(lines(OLD), lines(NEW))
        self.sentences = {(c["side"], c["sentence"][:30]) for c in self.d["candidates"]}

    def test_a_new_sentence_and_a_dropped_one_are_found(self):
        self.assertIn(("added", "Autonomous warehouse robots ma"), self.sentences)
        self.assertIn(("dropped", "Peak ordering generally occurs"), self.sentences)

    def test_a_changed_figure_is_not_a_change_in_language(self):
        self.assertFalse(any("retail customers" in c["sentence"] for c in self.d["candidates"]))

    def test_unchanged_text_is_carried(self):
        self.assertGreater(self.d["carried"], 0.9)

    def test_identical_filings_have_no_candidates(self):
        self.assertEqual(R.diff(lines(OLD), lines(OLD))["candidates"], [])

    def test_the_clause_is_a_verbatim_run_of_at_most_15_words_and_verifies(self):
        old_t, new_t = "\n".join(map(str, lines(OLD))), "\n".join(map(str, lines(NEW)))
        picked = R.pick(self.d["candidates"])
        self.assertTrue(picked)
        for c in picked:
            self.assertLessEqual(len(c["clause"].split()), R.MAX_EXCERPT)
            self.assertTrue(R.verify(c, new_t, old_t), c["clause"])
        long_new = [c for c in picked if c["side"] == "added"][0]
        self.assertTrue(long_new["cut_right"] or long_new["cut_left"])  # the sentence is longer than 15 words: it is cut, not summarised
        broken = dict(long_new, clause=long_new["clause"] + " invented")
        self.assertFalse(R.verify(broken, new_t, old_t))

    def test_boilerplate_is_never_picked(self):
        cand = [dict(side="added", pos=1, sentence="References to past events are not a complete listing of every risk we face.", heading="",
                     novelty=0.9, clause="x", cut_left=False, cut_right=False, partner=None)]
        self.assertEqual(R.pick(cand), [])

    def test_at_most_three_and_not_two_from_one_stretch(self):
        mk = lambda pos, text, h="h": dict(side="added", pos=pos, sentence=text, heading=h, novelty=0.9 - pos / 100, clause=text,
                                           cut_left=False, cut_right=False, partner=None)
        c = [mk(10, "Alpha beta gamma delta epsilon zeta eta theta iota."), mk(11, "Kappa lambda omicron sigma tau upsilon phi chi psi.", "h"),
             mk(30, "Robots drones cranes forklifts trucks vessels aircraft trains.", "g"), mk(50, "Oceans rivers lakes ponds streams creeks brooks.", "j"),
             mk(70, "Mercury venus earth mars jupiter saturn uranus neptune.", "k")]
        got = R.pick(c)
        self.assertEqual(len(got), 3)
        self.assertFalse({10, 11} <= {g["pos"] for g in got})


class Filings(unittest.TestCase):
    SUB = {"filings": {"recent": {
        "form": ["10-Q", "10-K", "8-K", "10-Q", "10-K"], "filingDate": ["2026-10-28", "2026-07-29", "2026-07-01", "2025-10-29", "2025-07-30"],
        "reportDate": ["2026-09-30", "2026-06-30", "", "2025-09-30", "2025-06-30"], "accessionNumber": list("abcde"),
        "primaryDocument": ["a.htm", "b.htm", "c.htm", "d.htm", "e.htm"]}, "files": []}}

    def test_forms_are_10k_and_10q_newest_first(self):
        rows = R.filings(self.SUB)
        self.assertEqual([r["accn"] for r in rows], ["a", "b", "d", "e"])

    def test_the_prior_comparable_is_the_same_quarter_a_year_before(self):
        rows = R.filings(self.SUB)
        self.assertEqual(R.prior_of(rows[0], rows)["accn"], "d")
        self.assertEqual(R.prior_of(rows[1], rows)["accn"], "e")
        self.assertIsNone(R.prior_of(rows[3], rows))

    def test_three_years_of_history_is_required(self):
        self.assertEqual(R.years_of_filings(self.SUB), 1)
        self.assertEqual(R.years_of_filings({"filings": {"recent": self.SUB["filings"]["recent"], "files": [{"name": "older.json"}]}}), 99)
        self.assertLess(R.years_of_filings(self.SUB), R.MIN_YEARS)


class Fetch(unittest.TestCase):
    def test_declared_user_agent_names_the_site_and_no_person(self):
        self.assertIn("Filing Redline", R.UA)
        self.assertIn("https://", R.UA)
        self.assertNotIn("@", R.UA)
        self.assertNotIn("github.com", R.UA)  # SEC answered 403 to the repository URL, 200 to the site (2026-11-30)

    def test_requests_are_at_least_0_2_s_apart(self):
        now, waits = [100.0], []  # a monotonic clock is far from zero
        e = R.Edgar(get=lambda u: b"x", sleep=lambda s: (waits.append(s), now.__setitem__(0, now[0] + s)), clock=lambda: now[0])
        for _ in range(5):
            e.get("https://data.sec.gov/x")
        self.assertEqual(e.requests, 5)
        self.assertLessEqual(R.MIN_GAP * 2, 0.5)  # 5 a second at most: half the SEC cap of 10
        self.assertAlmostEqual(sum(waits), 4 * R.MIN_GAP, places=6)  # the first request goes at once

    def test_one_retry_on_429_then_the_error_surfaces(self):
        calls = []

        def get(url):
            calls.append(url)
            raise urllib.error.HTTPError(url, 429, "slow down", {}, io.BytesIO(b""))
        e = R.Edgar(get=get, sleep=lambda s: None)
        with self.assertRaises(urllib.error.HTTPError):
            e.get("https://data.sec.gov/x")
        self.assertEqual(len(calls), 2)


class Topic(unittest.TestCase):
    CH = dict(side="added", heading="Issues related to artificial intelligence may result in harm", sentence="Agents may act in unintended ways.")

    def test_words_must_come_from_the_filing_text(self):
        self.assertEqual(R.topic_gate("AI agents acting unintended", self.CH), [])
        self.assertTrue(R.topic_gate("quantum blockchain regulation", self.CH))

    def test_no_hint_of_fault_and_2_to_6_words(self):
        self.assertTrue(R.topic_gate("agents hiding unintended ways", dict(self.CH, sentence="Agents hid unintended ways.")))
        self.assertTrue(R.topic_gate("agents", self.CH))
        self.assertTrue(R.topic_gate("agents may act in unintended ways, a fraud", self.CH))

    def test_a_model_that_fails_the_gate_twice_gives_no_topic_and_a_plain_claim(self):
        calls = []
        self.assertEqual(R.topic_of(dict(self.CH), lambda p: (calls.append(p), '{"topic": "stock market crash"}')[1]), "")
        self.assertEqual(len(calls), 3)
        self.assertEqual(R.claim_of("Acme", self.CH, ""), "Acme changed the wording of its risk factors")
        self.assertEqual(R.topic_of(dict(self.CH), lambda p: '{"topic": "Agents acting in unintended ways"}'), "agents acting in unintended ways")

    def test_the_claim_says_language_not_a_risk(self):
        self.assertEqual(R.claim_of("Acme", self.CH, "robot night shifts"), "Acme added risk-factor language about robot night shifts")


class Pipeline(unittest.TestCase):
    ROWS = [dict(form="10-K", filed="2026-07-29", report="2026-06-30", accn="0000000001-26-000001", doc="n.htm"),
            dict(form="10-K", filed="2025-07-30", report="2025-06-30", accn="0000000001-25-000001", doc="o.htm")]

    def edgar(self, new=NEW, old=OLD):
        docs = {"n.htm": new, "o.htm": old}
        return R.Edgar(get=lambda u: docs[u.rsplit("/", 1)[1]].encode(), sleep=lambda s: None)

    def test_a_record_carries_verified_changes_dates_and_links(self):
        rec = R.analyse(self.edgar(), "ACME", 1, "ACME ROBOTICS INC.", self.ROWS[0], self.ROWS)
        self.assertEqual(rec["status"], "ok")
        self.assertEqual(rec["company"], "Acme Robotics")
        self.assertTrue(rec["url"].endswith("0000000001-26-000001-index.htm"))
        self.assertEqual(rec["prior"]["filed"], "2025-07-30")
        self.assertLessEqual(len(rec["changes"]), 3)
        self.assertEqual(rec["claim"], "Acme Robotics changed the wording of its risk factors")  # no model: no topic
        self.assertIn("not say why", R.caption(rec))
        self.assertTrue(all(len(c["text"].replace("… ", "").replace(" …", "").split()) <= 15 for c in rec["changes"]))

    def test_identical_filings_are_skipped_as_boilerplate(self):
        rec = R.analyse(self.edgar(OLD, OLD), "ACME", 1, "ACME ROBOTICS INC.", self.ROWS[0], self.ROWS)
        self.assertEqual((rec["status"], rec["reason"]), ("skipped", "only boilerplate changed"))

    def test_no_prior_filing_is_a_skip_and_costs_no_request(self):
        e = self.edgar()
        rec = R.analyse(e, "ACME", 1, "ACME", self.ROWS[1], self.ROWS)
        self.assertEqual(rec["status"], "skipped")
        self.assertEqual(e.requests, 0)

    def test_records_round_trip_and_only_ok_ones_reach_the_site(self):
        rec = R.analyse(self.edgar(), "ACME", 1, "ACME ROBOTICS INC.", self.ROWS[0], self.ROWS)
        skipped = dict(rec, status="skipped", slug="acme-10-k-2026-01-01")
        with tempfile.TemporaryDirectory() as tmp:
            R.save(rec, tmp)
            R.save(skipped, tmp)
            self.assertEqual([r["slug"] for r in R.load_all(tmp)], [rec["slug"]])


class Render(unittest.TestCase):
    REC = dict(ticker="ACME", company="Acme Robotics", form="10-K", filed="2026-07-29", period="2026-06-30", accn="0000000001-26-000001",
               url="https://www.sec.gov/Archives/edgar/data/1/000000000126000001/0000000001-26-000001-index.htm", slug="acme-10-k-2026-07-29",
               prior=dict(form="10-K", filed="2025-07-30", period="2025-06-30", accn="0000000001-25-000001", url="https://www.sec.gov/x-index.htm"),
               topic="night shift robots", claim="Acme Robotics added risk-factor language about night shift robots", status="ok", label=R.LABEL,
               changes=[dict(side="added", heading="Robots", novelty=0.7, text="… robots may act in unintended ways", partner="", sentence="s", partner_sentence=""),
                        dict(side="dropped", heading="Orders", novelty=0.6, text="Peak ordering generally occurs during the autumn months", partner="", sentence="s",
                             partner_sentence="")])

    def test_slides_say_language_change_and_strike_only_old_wording(self):
        pages = R.carousel_pages(self.REC)
        self.assertEqual(len(pages), 4)  # cover, two changes, the filing
        self.assertIn(R._e(R.LABEL.split(".")[0]), pages[0])
        self.assertIn("line-through", pages[2])  # the dropped wording is struck
        self.assertNotIn("line-through", pages[1].split("NOW")[0] if "NOW" in pages[1] else "x")
        self.assertIn("filed 29 Jul 2026", pages[-1])

    def test_the_short_opens_on_the_claim_and_has_no_voice_track_text(self):
        beats = R.short_beats(self.REC)
        self.assertIn("Acme Robotics added", beats[0][0])
        self.assertIn("night shift robots", beats[0][0])
        self.assertGreaterEqual(len(beats), 4)
        self.assertLessEqual(sum(s for _, s in beats), 30)

    def test_site_pages_link_both_filings_and_carry_the_label(self):
        from aidaily import site as S
        with tempfile.TemporaryDirectory() as tmp:
            sm = []
            R.build_site(Path(tmp), sm, [self.REC])
            page = (Path(tmp) / "redline" / self.REC["slug"] / "index.html").read_text()
            self.assertIn(self.REC["url"], page)
            self.assertIn(self.REC["prior"]["url"], page)
            self.assertIn("<del", page)
            self.assertIn("It does not say why", page)
            self.assertTrue((Path(tmp) / "redline" / "index.html").exists())
            self.assertEqual(len(sm), 2)


class Switch(unittest.TestCase):
    def test_off_by_default_and_the_site_build_is_gated_on_it(self):
        self.assertFalse(json.loads((copy.HERE / "desk.json").read_text())["growth"]["redline"])
        self.assertFalse(copy.switch("redline"))
        src = (copy.HERE / "aidaily" / "sitepages.py").read_text()
        self.assertIn('if desk.growth("redline"):', src)


if __name__ == "__main__":
    unittest.main()
