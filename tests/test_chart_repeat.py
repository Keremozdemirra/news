"""No chart is posted again with the same last point inside 7 days (scorecard 3d). Real case: natural gas was charted to
$3.30 on 24 Nov by the 27 Nov carousel and again by the 29 Nov Sunday story, and the 1 Dec carousel drew the same line a third time."""
import unittest
from datetime import date, datetime, timedelta, timezone
from unittest import mock

from aidaily import desk

NAME = "Natural gas"
# the series as the EIA printed it: Tuesday 24 Nov is the last print until Wednesday's
GAS = [((date(2026, 11, 24) - timedelta(days=65 - i)).isoformat(), round(2.7 + i * 0.01, 2)) for i in range(66)]
GAS[-1] = ("2026-11-24", 3.30)
DATA_27 = {"id": "2026-11-27-data", "kind": "data", "series": "henryhub", "published": "2026-11-27T17:11:08+00:00",
           "alts": ["Line chart of Natural gas over three months: Up 16.6% since 24 Aug 2026, from $2.83 · 24 Aug 2026 to $3.30 · 24 Nov 2026."]}
STORY_29 = {"id": "2026-11-29-chart", "kind": "story", "series": "henryhub", "published": "2026-11-29T15:30:15+00:00"}


def at(day):
    return mock.patch.object(desk, "now", return_value=datetime.fromisoformat(day + "T17:00:00+00:00"))


def posts_of(*rows):
    return mock.patch.object(desk, "posts", return_value=[(dict(r), None) for r in rows])


class ChartRepeat(unittest.TestCase):
    def market(self, **series):
        return {"series": {"henryhub": GAS, **series}}

    def test_a_last_point_charted_two_days_ago_is_not_charted_again(self):
        with at("2026-11-29"), posts_of(DATA_27):
            self.assertEqual(desk.chart_last_points(self.market()), {"henryhub": ("2026-11-24", None)})
            self.assertIsNone(desk._chart_pick(self.market()))

    def test_the_sunday_story_without_figures_is_read_back_from_the_series(self):
        with at("2026-12-01"), posts_of(STORY_29):
            self.assertEqual(desk.chart_last_points(self.market()), {"henryhub": ("2026-11-24", 3.3)})
            self.assertIsNone(desk._chart_pick(self.market()))

    def test_a_new_print_makes_the_series_chartable_again(self):
        moved = GAS + [("2026-11-25", 3.36)]
        with at("2026-11-29"), posts_of(DATA_27):
            self.assertEqual(desk._chart_pick(self.market(henryhub=moved))[1], "henryhub")

    def test_after_seven_days_the_same_picture_may_return(self):
        with at("2026-12-05"), posts_of(DATA_27):
            self.assertEqual(desk.chart_last_points(self.market()), {})

    def test_a_held_chart_never_went_out_and_does_not_count(self):
        with at("2026-11-29"), posts_of(dict(DATA_27, status="held")):
            self.assertEqual(desk.chart_last_points(self.market()), {})

    def test_a_post_that_recorded_its_last_point_is_compared_on_the_value_too(self):
        row = {"id": "2026-11-26-data", "series": "henryhub", "published": "2026-11-26T17:00:00+00:00",
               "chart_last": {"date": "2026-11-24", "value": 3.31}}  # a revised print of the same date
        with at("2026-11-27"), posts_of(row):
            self.assertEqual(desk._chart_pick(self.market())[1], "henryhub")
        with at("2026-11-27"), posts_of(dict(row, chart_last={"date": "2026-11-24", "value": 3.3})):
            self.assertIsNone(desk._chart_pick(self.market()))

    def test_records_without_a_series_or_with_an_odd_alt_text_do_not_break_it(self):
        rows = [{"id": "2026-11-28-data", "published": "2026-11-28T17:00:00+00:00", "caption": "Chart: Natural gas, up"},
                {"id": "2026-11-28-chart", "series": "henryhub", "published": "2026-11-28T17:00:00+00:00", "alts": ["", ""]},
                {"id": "x-data", "series": "nonsense", "published": "2026-11-28T17:00:00+00:00", "alts": ["to $1 · 99 Foo 2026."]}]
        with at("2026-11-29"), posts_of(*rows):
            got = desk.chart_last_points(self.market())
            self.assertEqual(got, {"henryhub": ("2026-11-24", 3.3)})

    def test_the_carousel_records_what_it_charted_and_each_row_s_date(self):
        m = {"fx": None}
        with mock.patch("aidaily.markets.stat", side_effect=lambda mm, k: ("n", 1, "2026-11-30", 0, 0, 0) if k == "ust10" else None):
            asof = desk._close_asof({"dfr": {"since": "2025-09-16", "value": 2.0}}, ["dfr", "ust10", "brent"])
        self.assertEqual(asof, {"dfr": "2025-09-16", "ust10": "2026-11-30"})  # a series with no print is not claimed


if __name__ == "__main__":
    unittest.main()
