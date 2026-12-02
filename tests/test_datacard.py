"""The number of the day (E110): one card a day at /card/<date>/, chosen from the official series, stable once dated."""
import unittest

from aidaily import datacard as D


def series(base, moves, start=1):
    pts, v = [], base
    for i, mv in enumerate(moves):
        v += mv
        pts.append([f"2026-11-{start + i:02d}", round(v, 4)])
    return pts


M = {"series": {"eurusd": series(1.10, [0.001, -0.001] * 13 + [0.001, 0.010]),      # last move ten times its usual size
                "brent": series(80, [0.5, -0.5] * 13 + [0.5, 0.6]),
                "ust10": series(4.5, [0.02, -0.02] * 13 + [0.02, 0.05])}}


class Pick(unittest.TestCase):
    def test_the_most_unusual_move_wins_whatever_the_unit(self):
        c = D.pick(M, "2026-11-28")
        self.assertEqual(c["key"], "eurusd")
        self.assertEqual(c["d"], "2026-11-28")

    def test_a_reading_is_a_card_once_and_old_readings_are_not_cards(self):
        got = D.cards(M, "2026-12-08")
        days = sorted(got)
        self.assertEqual(len({(c["key"], c["d"]) for c in got.values()}), len(got))
        self.assertNotIn("2026-12-08", got)  # nothing newer than four days: no card
        self.assertEqual(D.cards(M, "2026-11-30")["2026-11-28"]["key"], got["2026-11-28"]["key"])  # a dated card never changes
        self.assertTrue(days)

    def test_yields_move_in_points(self):
        c = dict(D.pick({"series": {"ust10": M["series"]["ust10"]}}, "2026-11-28"))
        self.assertTrue(D.change_text(c).endswith("points"))
        c2 = D.pick({"series": {"brent": M["series"]["brent"]}}, "2026-11-28")
        self.assertIn("%)", D.change_text(c2))

    def test_page_links_source_explainer_and_follow(self):
        c = D.pick(M, "2026-11-28")
        h = D.page_body(c, "2026-11-28", "", prev="2026-11-27")
        self.assertIn("Source: ECB statistics.", h)
        self.assertIn('href="/explain/euro-dollar/"', h)
        self.assertIn('href="/follow/"', h)
        self.assertIn('href="/card/2026-11-27/"', h)


class Fresh(unittest.TestCase):
    def test_a_weekly_lagged_price_is_not_the_number_of_the_day(self):
        # Brent last printed 24 Nov (EIA lag) and moved most: on 1 Dec it is a week old and is not a card; the euro-dollar is
        m = {"series": {"eurusd": series(1.10, [0.001, -0.001] * 13 + [0.001, 0.002], start=1)[:28] + [["2026-11-30", 1.103]],
                        "brent": series(80, [0.5, -0.5] * 12 + [0.5, 9.0], start=1)}}
        m["series"]["brent"] = [[f"2026-10-{i + 1:02d}" if i < 22 else f"2026-11-{i - 21:02d}", v] for i, (_, v) in enumerate(m["series"]["brent"])]
        m["series"]["brent"][-1][0] = "2026-11-24"
        c = D.pick(m, "2026-12-01")
        self.assertTrue(c is None or c["key"] != "brent")


if __name__ == "__main__":
    unittest.main()
