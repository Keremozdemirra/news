import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from aidaily import releases

NOW = datetime(2026, 11, 30, 14, tzinfo=timezone.utc)


def doc(values, updated="2026-11-30T11:00:00+0100", times=("2026-Q2", "2026-Q3")):
    """A JSON-stat answer for DE, FR, IT x two periods; values keyed by flat index (geo major, time minor)."""
    return {"id": ["freq", "geo", "time"], "size": [1, 3, 2], "updated": updated,
            "value": {str(i): v for i, v in enumerate(values) if v is not None},
            "dimension": {"geo": {"category": {"index": {"DE": 0, "FR": 1, "IT": 2}}},
                          "time": {"category": {"index": {t: i for i, t in enumerate(times)}}}}}


FULL = doc([0.3, 0.1, 0.0, -0.2, 0.2, 0.0])


class Releases(unittest.TestCase):
    def setUp(self):
        self.path = Path(tempfile.mkdtemp()) / "release-cards.json"

    def run_with(self, answers, now=NOW):
        return releases.run(now=now, fetch=lambda url: answers[next(i["id"] for i in releases.INDICATORS if i["dataset"] in url)],
                            path=self.path)

    def test_parse_reads_geo_and_time_strides(self):
        got = releases.parse(FULL, ["DE", "FR", "IT"])
        self.assertEqual(got["series"]["FR"], {"2026-Q2": 0.0, "2026-Q3": -0.2})
        self.assertEqual(got["updated"], datetime(2026, 11, 30, 10, tzinfo=timezone.utc))

    def test_card_holds_three_countries_source_and_date(self):
        made = self.run_with({"gdp": FULL, "hicp": doc([1] * 6, "2026-11-01T11:00:00+0100"), "unemployment": doc([1] * 6, "2026-11-01T11:00:00+0100")})
        self.assertEqual([c["key"] for c in made], ["gdp-2026-Q3"])
        c = made[0]
        self.assertEqual([x["code"] for x in c["countries"]], ["DE", "FR", "IT"])
        self.assertEqual(c["countries"][1], {"code": "FR", "name": "France", "value": -0.2, "previous": 0.0, "change": -0.2})
        self.assertEqual((c["released"], c["source"]["name"], c["period_label"]), ("2026-11-30", "Eurostat", "Q3 2026"))
        self.assertIn("namq_10_gdp", c["source"]["url"])
        self.assertIn("calculated by Boardread", c["source"]["note"])

    def test_idempotent_across_runs_and_revisions(self):
        ans = {"gdp": FULL, "hicp": doc([1] * 6, "2026-10-01T11:00:00+0100"), "unemployment": doc([1] * 6, "2026-10-01T11:00:00+0100")}
        self.assertEqual(len(self.run_with(ans)), 1)
        self.assertEqual(self.run_with(ans), [])
        # same period revised later: still nothing
        ans["gdp"] = doc([0.4, 0.1, 0.0, -0.2, 0.2, 0.0])
        self.assertEqual(self.run_with(ans, NOW + timedelta(hours=1)), [])

    def test_no_card_when_a_country_lacks_the_period(self):
        # Italy has Q2 only: the newest period all three share is Q2, not Q3
        part = doc([0.3, 0.1, 0.0, -0.2, 0.2, None])
        old = {"hicp": doc([1] * 6, "2026-10-01T11:00:00+0100"), "unemployment": doc([1] * 6, "2026-10-01T11:00:00+0100")}
        made = self.run_with({"gdp": part, **old})
        self.assertEqual(made[0]["period"], "2026-Q2")

    def test_stale_dataset_makes_nothing_and_a_dead_api_does_not_stop_the_rest(self):
        def fetch(url):
            if "hicp" in url:
                raise OSError("down")
            return doc([1] * 6, "2026-11-01T11:00:00+0100") if "une" in url else FULL
        made = releases.run(now=NOW, fetch=fetch, path=self.path)
        self.assertEqual([c["indicator"] for c in made], ["gdp"])


if __name__ == "__main__":
    unittest.main()
