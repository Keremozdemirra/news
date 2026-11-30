"""E098: the Europe business lane. Off by default; when on, one pick a day, its own page and feed, #europe on Telegram."""
import json
import os
import unittest
from datetime import timedelta
from unittest import mock

os.environ.setdefault("DESK_SITE_OFFLINE", "1")
from aidaily import desk, europe, insights, platforms, site
from test_desk import Tmp

NOON = desk.now().replace(hour=15, minute=0, second=0, microsecond=0)
TWO = ["Reuters", "FT"]


def on(hour=14):
    return mock.patch.dict(desk.CONFIG, {"growth": {**desk.CONFIG["growth"], "europe_lane": True}, "europe_hour": hour})


def at(hour):
    return mock.patch.object(desk, "now", lambda: NOON.replace(hour=hour))


class Subject(unittest.TestCase):
    def test_institutions_and_companies_in_the_headline(self):
        for head in ("ECB holds rates at 2%", "Siemens lifts its outlook", "German factory orders fall", "Brussels fines Meta over ads",
                     "Euro zone inflation eases", "Mercedes-Benz profit slips"):
            self.assertTrue(europe.subject({"headlines": [head], "topic": "Business"}), head)

    def test_other_stories_have_no_european_subject(self):
        for head in ("Nvidia beats estimates", "Fed holds rates", "Spain's prime minister concedes", "Shell script bug hits Apple"):
            self.assertEqual(europe.subject({"headlines": [head], "topic": "Business"}), "", head)

    def test_sport_and_culture_never_count(self):
        self.assertEqual(europe.subject({"headlines": ["Bayern beat Siemens XI"], "topic": "Sport"}), "")

    def test_extracted_company_counts(self):
        self.assertEqual(europe.subject({"headlines": ["Shares jump after results"], "company": "Novo Nordisk", "topic": "Business"}), "Novo Nordisk")


class Basis(unittest.TestCase):
    def test_two_newsrooms_or_one_primary_source(self):
        self.assertEqual(europe.basis({"sources": TWO}), "2 newsrooms")
        self.assertEqual(europe.basis({"sources": ["Reuters", "Reuters"]}), "")
        self.assertEqual(europe.basis({"sources": ["ECB"], "source_urls": ["https://www.ecb.europa.eu/press/pr/x.html"]}), "primary: ecb.europa.eu")
        self.assertEqual(europe.basis({"sources": ["Reuters"], "source_urls": ["https://notecb.europa.eu.evil.com/x"]}), "")

    def test_candidate_needs_both(self):
        self.assertIsNone(europe.candidate({"headlines": ["ECB holds rates"], "sources": ["Reuters"]}))
        self.assertIsNone(europe.candidate({"headlines": ["Fed holds rates"], "sources": TWO}))
        self.assertEqual(europe.candidate({"headlines": ["ECB holds rates"], "sources": TWO}), {"subject": "ECB", "basis": "2 newsrooms"})


class Decide(Tmp):
    def post(self, pid, head, score, **kw):
        kw.setdefault("sources", TWO)
        return self.write_post(pid, status="web", published=NOON.replace(hour=9).isoformat(), headlines=[head], score=score, topic="Business", **kw)

    def state(self):
        return json.loads((desk.STATE / "europe.json").read_text())["days"]

    def test_off_by_default_and_ships_off(self):
        self.assertFalse(json.loads((desk.HERE / "desk.json").read_text() if (desk.HERE / "desk.json").exists() else
                                    (__import__("pathlib").Path(europe.__file__).parent.parent / "desk.json").read_text())["growth"]["europe_lane"])
        self.post("2026-11-30-0900-1", "ECB holds rates", 12)
        with at(15):
            self.assertIsNone(europe.decide())
        self.assertFalse((desk.STATE / "europe.json").exists())

    def test_the_highest_scoring_qualifying_story_is_marked(self):
        a = self.post("2026-11-30-0900-1", "Siemens lifts outlook", 9)
        b = self.post("2026-11-30-0900-2", "ECB holds rates", 12)
        self.post("2026-11-30-0900-3", "Fed holds rates", 20)  # higher, but not European
        self.post("2026-11-30-0900-4", "BMW recalls cars", 15, sources=["Reuters"])  # one newsroom, no primary
        with on(), at(15):
            rec = europe.decide()
        self.assertEqual(rec["post"], "2026-11-30-0900-2")
        self.assertEqual(json.loads(b.read_text())["region"], "europe")
        self.assertNotIn("region", json.loads(a.read_text()))
        self.assertEqual(self.state()[f"{NOON:%Y-%m-%d}"]["considered"], 2)

    def test_no_pick_before_the_hour_and_only_one_a_day(self):
        self.post("2026-11-30-0900-1", "ECB holds rates", 12)
        with on(14), at(13):
            self.assertIsNone(europe.decide())
        with on(14), at(14):
            self.assertTrue(europe.decide()["post"])
            self.post("2026-11-30-0900-2", "Siemens lifts outlook", 30)
            self.assertIsNone(europe.decide())

    def test_no_qualifying_story_skips_the_day_without_filler(self):
        p = self.post("2026-11-30-0900-1", "Fed holds rates", 12)
        with on(), at(15):
            rec = europe.decide()
        self.assertIsNone(rec["post"])
        self.assertNotIn("region", json.loads(p.read_text()))
        self.assertIsNone(self.state()[f"{NOON:%Y-%m-%d}"]["post"])

    def test_only_todays_published_articles_are_considered(self):
        self.write_post("2026-11-29-0900-1", status="web", published=(NOON - timedelta(days=1)).isoformat(), headlines=["ECB holds rates"],
                        score=30, topic="Business", sources=TWO)
        self.write_post("2026-11-30-0900-9", status="queued", headlines=["ECB cuts rates"], score=30, topic="Business", sources=TWO)
        with on(), at(15):
            self.assertIsNone(europe.decide()["post"])


class Channels(Tmp):
    def eu(self, **kw):
        return {"id": "p1", "headlines": ["ECB holds rates"], "topic": "Politics", "sources": TWO, "status": "web", **kw}

    def test_telegram_holds_a_candidate_until_the_pick_is_made(self):
        with on(14), at(10):
            self.assertIn("Europe lane", europe.hold(self.eu(), "telegram"))
            self.assertEqual(europe.hold(self.eu(), "bluesky"), "")  # only the social lane waits
            self.assertEqual(europe.hold(self.eu(headlines=["Fed holds rates"]), "telegram"), "")
        with on(14), at(15):
            self.assertEqual(europe.hold(self.eu(), "telegram"), "")

    def test_hold_is_off_with_the_switch(self):
        with at(10):
            self.assertEqual(europe.hold(self.eu(), "telegram"), "")

    def test_the_pick_passes_telegrams_topic_lane_and_carries_the_tag(self):
        with mock.patch.dict(desk.CONFIG, {"platform_topics": {"telegram": ["Business"], "bluesky": ["Business"]}}):
            self.assertFalse(desk.topic_allowed(self.eu(), "telegram"))
            self.assertTrue(desk.topic_allowed(self.eu(region="europe"), "telegram"))
            self.assertFalse(desk.topic_allowed(self.eu(region="europe"), "bluesky"))
        self.assertEqual(platforms.telegram_tag(self.eu(region="europe")), "#europe")
        self.assertEqual(platforms.telegram_tag(self.eu(topic="Business")), "#business")

    def test_insights_compares_the_lane_with_the_rest(self):
        self.assertEqual(insights.DIMENSIONS["series"](self.eu(region="europe")), "europe")
        self.assertEqual(insights.DIMENSIONS["series"](self.eu()), "other")


class Site(Tmp):
    def build(self):
        for i, (head, region) in enumerate((("ECB holds rates", "europe"), ("Fed holds rates", None)), 1):
            kw = {"region": region} if region else {}
            self.write_post(f"2026-11-30-1300-{i}", status="published", published=desk.now().isoformat(), headlines=[head], dek="Dek.",
                            body="Body.", sources=TWO, source_urls=["https://www.reuters.com/x"], categories=["policy"], photo_kind="person", **kw)
        with mock.patch.object(site, "og_image", return_value=False), mock.patch.object(site, "share_card", return_value=False):
            return site.build(self.root / "_site")

    def test_page_and_feed_hold_only_the_europe_articles_while_on(self):
        with on():
            out = self.build()
        page = (out / "europe" / "index.html").read_text()
        feed = (out / "europe" / "feed.xml").read_text()
        self.assertIn("ECB holds rates", page)
        self.assertNotIn("Fed holds rates", page)
        self.assertIn("ECB holds rates", feed)
        self.assertNotIn("Fed holds rates", feed)
        self.assertIn(f'href="{site.BASE}/europe/"', (out / "index.html").read_text())  # reachable from the footer

    def test_no_page_while_off(self):
        out = self.build()
        self.assertFalse((out / "europe").exists())
        self.assertNotIn("/europe/", (out / "index.html").read_text())


if __name__ == "__main__":
    unittest.main()
