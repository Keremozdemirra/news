"""The three places at the top of the page ask for more than points (29 Dec 2026). The headlines, newsrooms and scores are the
published ones of that night; the feed titles are the ones the newsrooms sent."""
import json
import unittest
from datetime import datetime, timezone
from pathlib import Path

from aidaily import rank, views

ROOT = Path(__file__).resolve().parent.parent


def post(i, title, topic, score, sources, published, **kw):
    return {"id": i, "headlines": [title], "dek": "", "topic": topic, "score": score, "sources": sources,
            "published": published, **kw}


CUBA = post("cuba", "Trump says US launched precision strike on military sites in Cuba", "World", 10.9,
            ["Bloomberg", "Financial Times", "CNBC", "South China Morning Post"], "2026-12-28T07:43:00+00:00")
PUTIN = post("putin", "Putin admits a Russian cruise missile strayed into Finland", "World", 8.021,
             ["Financial Times", "Bloomberg", "CBC News", "Yle"], "2026-12-28T18:35:27+00:00")
CXMT = post("cxmt", "US removes CXMT from Pentagon's Chinese military list", "Politics", 9.0,
            ["South China Morning Post", "Reuters"], "2026-12-28T22:11:00+00:00")
BOJ = post("boj", "Bank of Japan lists November average contract rates on loans and discounts", "Economy", 9.228,
           ["Bank of Japan"], "2026-12-29T01:36:53+00:00")
THAI = post("thai", "Thai General Insurance Association proposes 20-25 billion baht debt purchase", "Business", 8.429,
            ["Bangkok Post"], "2026-12-29T01:36:46+00:00")


class TopSlots(unittest.TestCase):
    def test_the_night_of_29_december(self):
        ranked = views.front_rank([BOJ, THAI, CXMT, PUTIN, CUBA])
        lead, _, tier, others = views.top_stories(ranked)
        self.assertEqual([p["id"] for p in [lead, *tier]], ["cuba", "putin", "cxmt"])
        self.assertEqual({p["id"] for p in others}, {"boj", "thai"})  # still on the page, lower down

    def test_one_strong_newsroom_and_an_act_still_reach_the_top(self):
        for title, outlet in (("Cost to insure AI debt against default hits a record", "Financial Times"),
                              ("UK bans unregulated gambling firms from Premier League sponsorship", "The Guardian"),
                              ("Bank of Japan raises its benchmark rate for the third time in 2026", "Bank of Japan")):
            self.assertTrue(views.top_ok(post("a", title, "Economy", 9, [outlet], "2026-12-28T00:00:00+00:00")), title)

    def test_an_appeal_a_table_and_the_days_index_points_do_not(self):
        for title, outlets in (("ICC official urges states to build euro-based funding against US sanctions", ["The Japan Times"]),
                               ("Campaigners urge UK government to ban trail hunting", ["The Guardian"]),
                               ("ASX set to open 73 points higher as Wall Street slips", ["The Sydney Morning Herald", "Euronews"]),
                               ("US markets dip as defense stocks outperform", ["Al Jazeera"]),
                               (BOJ["headlines"][0], ["Bank of Japan"]), (THAI["headlines"][0], ["Bangkok Post"])):
            self.assertFalse(views.top_ok(post("a", title, "Economy", 9, outlets, "2026-12-28T00:00:00+00:00")), title)
        for title in ("Chip stocks fall after House votes 331-0 to tighten export curbs", "Dow falls 7% as tariffs take effect"):
            self.assertFalse(rank.routine(title), title)

    def test_the_feeds_own_titles_score_low(self):
        sources = {x["id"]: x for x in json.loads((ROOT / "sources.json").read_text())["working"]}
        now = datetime(2026, 12, 29, 1, 36, tzinfo=timezone.utc)
        score = lambda sid, title: rank.score_story({"items": [{"source_id": sid, "title": title, "url": "https://x.test/a",  # noqa: E731
                                                                "summary": "", "published": now}]}, sources, now)[0]
        self.assertLess(score("boj-whatsnew", "Average Contract Interest Rates on Loans and Discounts (Nov.)"), 6)
        self.assertLess(score("bangkokpost-business", "Association mulls insurance debt buyout"), 6)
        self.assertGreater(score("boj-whatsnew", "Change in the Guideline for Money Market Operations"), 8)


if __name__ == "__main__":
    unittest.main()
