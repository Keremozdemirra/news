import re
import unittest
from datetime import datetime, timedelta, timezone

import shutil
from pathlib import Path

from aidaily import desk, gate, ownshort as O, reelcard as RC, render, shortforms as SF

HAVE = shutil.which("ffmpeg") and (Path(render.CHROME).exists() if render.CHROME.startswith("/") else shutil.which(render.CHROME))

FACT = {"text": "Nvidia reported revenue of $96.22 billion for the quarter ended Jul 26, 2026, in its 10-Q filed Aug 26, 2026, "
                "against $46.74 billion a year earlier.", "label": "U.S. Securities and Exchange Commission (EDGAR)"}
RATE = {"text": "The effective federal funds rate was 3.88% in October 2026, against 3.75% in September 2026.", "label": "FRED"}
RANGE = {"text": "The Federal Reserve's target range is 3.75% to 4.00%, in place since Sep 17, 2026.", "label": "FRED"}


def post(**kw):
    p = {"id": "a", "headlines": ["Spain holds snap election"], "dek": "Sanchez called the vote.", "body": "", "context": [],
         "coverage": [], "by_source": []}
    p.update(kw)
    return p


def markets(key="brent", n=60, last=None):
    day = (last or desk.now().date())
    return {"series": {key: [[(day - timedelta(days=n - i)).isoformat(), 70 + i * 0.1] for i in range(n)]}}


class Compare(unittest.TestCase):
    def test_two_figures_are_read_from_the_fact_and_nothing_else(self):
        rows = O.comparison(FACT["text"])
        self.assertEqual([r[1] for r in rows], ["$96.22 billion", "$46.74 billion"])
        self.assertEqual(rows[1][0], "A year earlier")
        self.assertEqual([r[1] for r in O.comparison(RATE["text"])], ["3.88%", "3.75%"])
        self.assertEqual(O.comparison(RATE["text"])[1][0], "September 2026")

    def test_a_range_a_date_or_mixed_units_is_no_comparison(self):
        self.assertIsNone(O.comparison(RANGE["text"]))
        self.assertIsNone(O.comparison("Revenue was $5 billion, up from 12% last year."))
        self.assertIsNone(O.comparison("The 10-Q was filed on Aug 26, 2026, from 2025."))

    def test_the_bars_are_in_proportion(self):
        svg = O.bars_svg(O.comparison(FACT["text"]))
        self.assertIn("$96.22B", svg)  # the unit short, every other character as published (templates.short_figure)
        self.assertEqual(svg.count("<rect"), 2)

    def test_a_long_figure_is_sized_to_stay_inside_the_svg(self):
        # "$96.22 billion" at a fixed 52 px, centred on a 250 px bar, ran 100 px past each side of the svg (30 Nov 2026)
        rows = [("Latest", "$96.22 billion", 96.2), ("A year earlier", "$46.74 billion", 46.7)]
        for size, text in re.findall(r'font-size="(\d+)"[^>]*>([^<]+)</text>', O.bars_svg(rows)):
            self.assertLessEqual(0.6 * int(size) * len(text), 250, text)


@unittest.skipUnless(HAVE, "needs ffmpeg and Chrome")
class CompareGate(unittest.TestCase):
    def test_the_nvidia_comparison_passes_the_reel_gate(self):
        # the exact fact that was refused on 30 Nov 2026 (run 46495876751): text at x<120 and x>880
        rows = O.comparison(FACT["text"])
        html = RC.page("middle", O.compare_html(rows, FACT))
        self.assertEqual(gate.layout_problems(gate.measure(html, "reel"), "reel"), [])

    def test_long_labels_and_figures_pass_too(self):
        rows = [("Quarter to July", "$1,234.56 billion", 1234.56), ("The same quarter last year", "$999.99 billion", 999.99)]
        html = RC.page("middle", O.compare_html(rows, FACT))
        self.assertEqual(gate.layout_problems(gate.measure(html, "reel"), "reel"), [])


class Pick(unittest.TestCase):
    def test_order_is_compare_history_timeline_added(self):
        cov = [["Reuters", "2026-11-30T06:00:00+00:00"], ["BBC", "2026-11-30T06:25:00+00:00"]]
        self.assertEqual(O.element(post(context=[FACT], coverage=cov), {})["kind"], "compare")
        oil = post(headlines=["Oil prices fall as OPEC weighs output"], coverage=cov)
        self.assertEqual(O.element(oil, markets())["kind"], "history")
        self.assertEqual(O.element(post(coverage=cov), {})["kind"], "timeline")
        rows = [{"outlet": "A", "line": "x"}, {"outlet": "B", "line": "y"}]
        self.assertEqual(O.element(post(by_source=rows), {})["kind"], "added")
        self.assertIsNone(O.element(post(), {}))
        self.assertIsNone(O.element(post(coverage=cov[:1]), {}))

    def test_a_stale_or_short_series_says_nothing(self):
        oil = post(headlines=["Oil prices fall"])
        self.assertIsNone(O.element(oil, markets(last=desk.now().date() - timedelta(days=30))))
        self.assertIsNone(O.element(oil, markets(n=10)))
        self.assertIsNone(O.element(post(headlines=["Gold prices fall"]), markets("gold")))  # monthly series are not used

    def test_the_series_word_must_be_in_headline_or_dek_not_the_body(self):
        self.assertIsNone(O.element(post(body="Oil prices fell too."), markets()))


class Timeline(unittest.TestCase):
    def test_first_newsroom_has_the_clock_the_rest_the_wait(self):
        t0 = datetime(2026, 11, 30, 6, 12, tzinfo=timezone.utc)
        rows = [("B", t0 + timedelta(minutes=38)), ("A", t0), ("C", t0 + timedelta(minutes=95)), ("D", t0 + timedelta(hours=40))]
        self.assertEqual(O.timeline_rows(sorted(rows, key=lambda r: r[1])), [("A", O.timeline_rows(sorted(rows, key=lambda r: r[1]))[0][1]), ("B", "+38 min"), ("C", "+1 h 35 min")])


class Listed(unittest.TestCase):
    def test_the_timeline_shows_only_newsrooms_the_page_lists(self):
        cov = [["Bloomberg", "2026-11-30T08:01:10+00:00"], ["CNBC", "2026-11-30T08:01:20+00:00"], ["The Verge", "2026-11-30T13:15:00+00:00"]]
        rows = O.coverage_of(post(coverage=cov, sources=["CNBC", "Bloomberg", "The Verge"]))
        self.assertEqual([c for _, c in O.timeline_rows(rows)], [O.timeline_rows(rows)[0][1], "same minute", "+5 h 14 min"])
        rows = O.coverage_of(post(coverage=cov, sources=["Bloomberg", "The Verge"]))
        self.assertEqual([n for n, _ in rows], ["Bloomberg", "The Verge"])
        self.assertIsNone(O.coverage_of(post(coverage=cov, sources=["CNBC"])))
        # two newsrooms in the same minute are no timeline; ten minutes apart they are
        self.assertIsNone(O.coverage_of(post(coverage=cov[:2], sources=["CNBC", "Bloomberg"])))
        late = [cov[0], ["CNBC", "2026-11-30T08:15:00+00:00"]]
        self.assertEqual(len(O.coverage_of(post(coverage=late, sources=["CNBC", "Bloomberg"]))), 2)


class Add(unittest.TestCase):
    def plan(self, n=3, d=5.0):
        pages = [("base", 0.0, None, "base")]
        for i in range(n):
            pages += [(f"m{i}", i * d, (i + 1) * d, "text"), (f"h{i}", i * d, (i + 1) * d, "text")]
        pages.append(("end", n * d, None, "end"))
        p = SF.Plan((pages, n * d + SF.END_SECONDS))
        return p

    def post(self):
        return post(coverage=[["A", "2026-11-30T06:00:00+00:00"], ["B", "2026-11-30T06:10:00+00:00"]])

    def test_the_element_is_the_second_beat_and_the_opening_claim_keeps_frame_zero(self):
        plan, kind = O.add(self.plan(), self.post(), "lower")
        self.assertEqual(kind, "timeline")
        starts = [(p[1], p[2]) for p in plan[0] if p[3] == "text"]
        self.assertEqual(starts[0], (0.0, 5.0))
        self.assertEqual(starts[2][0], 5.0)  # the element, after the claim
        self.assertAlmostEqual(plan[1], 3 * 5.0 + O.TIMELINE_SECONDS + SF.END_SECONDS)
        end = plan[0][-1]
        self.assertEqual((end[3], end[1]), ("end", 15.0 + O.TIMELINE_SECONDS))

    def test_trailing_beats_go_before_the_cap_is_broken(self):
        plan, kind = O.add(self.plan(n=8, d=5.0), self.post(), "lower")
        self.assertEqual(kind, "timeline")
        self.assertLessEqual(plan[1], SF.MAX_SECONDS)

    def test_no_element_or_a_narrated_plan_comes_back_as_it_was(self):
        base = self.plan()
        self.assertEqual(O.add(base, post(), "lower"), (base, None))
        base.cues = [(0.2, "x")]
        self.assertEqual(O.add(base, self.post(), "lower"), (base, None))

    def test_every_layout_gets_a_page_that_fits_its_text_box(self):
        el = O.element(self.post(), {})
        for layout in RC.GEO:
            if layout != "plain":
                self.assertIn("Who reported it", RC.page(layout, O.html_of(el)))


class Credit(unittest.TestCase):
    def test_the_credit_line_reaches_the_frame_for_a_photo_and_for_footage(self):
        # the foot's credit div gained data-credit and the regex that reads it back stopped matching: no Short or Reel
        # carried its photo credit (found 2026-11-30 while checking the footage tier)
        from aidaily import shorts
        p = post(photo_file="x.jpg", credit="Photo: A. Person, CC BY 4.0, via Wikimedia Commons")
        story = shorts.story_from(p, "/tmp/photo.jpg", p["credit"])
        self.assertIn("A. Person", RC._credit_text(story))
        from aidaily import broll, cardvideo
        clip = next(c for c in broll.load()["clips"] if c["id"] == "gpm-hurricane-season")
        self.assertIn("Archive footage from before this event", RC._credit_text(cardvideo.with_footage(story, clip)))



class V3Contract(unittest.TestCase):
    def test_no_element_paints_a_panel_or_a_colour(self):
        now = datetime(2026, 12, 1, 8, 0, tzinfo=timezone.utc)
        rows = [("Quarter to July", "$96.22 billion", 96.22), ("The same quarter last year", "$46.74 billion", 46.74)]
        pages = [O.compare_html(rows, FACT), O.timeline_html([("Reuters", now), ("Bloomberg", now + timedelta(minutes=30))]),
                 O.added_html([("Reuters", "One fact."), ("Bloomberg", "Another fact.")])]
        for html in pages:
            for bad in ("rgba(", "border-radius", "linear-gradient", "#fff;", '"#fff"', "#c8102e", "#9aa0a8", "#3a3a3a"):
                self.assertNotIn(bad, html)


class DatedTimeline(unittest.TestCase):
    """2026-11-30: the first newsroom carries its date, and a later day is named ("+12 h 14 min" alone read as today)."""

    def test_next_day_shows_the_date(self):
        from datetime import datetime, timedelta, timezone
        t0 = datetime(2026, 11, 29, 21, 30, tzinfo=timezone.utc)
        got = O.timeline_rows([("A", t0), ("B", t0 + timedelta(minutes=41)), ("C", t0 + timedelta(hours=12, minutes=14))])
        self.assertEqual([c for _, c in got], ["29 Nov, 21:30 UTC", "+41 min", "+12 h 14 min, 30 Nov"])


if __name__ == "__main__":
    unittest.main()
