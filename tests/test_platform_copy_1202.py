"""Platform copy fixes of the output audit 2026-12-02: alt text that follows the photo, tickers before possessives, the
Politics/World fallback lane, Bluesky hooks and tags, Threads copy, Instagram tag length. Every case is a post from the queue
of 1 Dec 2026 (the id is in the comment)."""
import json
import unittest
from datetime import timedelta
from pathlib import Path
from unittest import mock

from aidaily import contribution, desk, photometa, platforms, site

_growth = mock.patch.dict(desk.CONFIG["growth"], {k: False for k in desk.CONFIG["growth"] if isinstance(desk.CONFIG["growth"][k], bool)})


def setUpModule():
    _growth.start()


def tearDownModule():
    _growth.stop()


def post(**kw):
    base = {"id": "2026-12-01-0000-1", "headlines": ["Headline"], "dek": "", "body": "", "topic": "Business", "company": "", "person": "",
            "orgs": [], "ticker": None, "cards": ["card.jpg"], "contribution": None, "score": 9.5}
    base.update(kw)
    return base


SAMSUNG = post(id="2026-12-01-0738-3", headlines=["US trade panel orders import limits on some Samsung phones over Maxell patent"],
               photo_file="Конвертерный цех Qarmet.jpg", photo_kind="place", photo_alt="A bulk carrier at a grain terminal seen from above")
FORD = post(id="2026-12-01-1251-2", headlines=["Ford to end car production in Germany, cutting 2,300 jobs"], company="Ford",
            dek="Ford says production costs in Germany and increased competition leave no viable path to profitable vehicle manufacturing.",
            photo_file="Ford World Headquarters under clouds, next to F-150, from parking lot (2).jpg", photo_kind="place",
            photo_alt="Electric car charging points in a car park")
RED = post(id="2026-11-30-1419-4", headlines=["Apple brings back Product(RED) with five red devices for the holidays"], company="Apple",
           photo_file="Two iPhones (1091302).jpg", photo_kind="place", photo_alt="Two smartphones on a dark surface")


class AltFollowsThePhoto(unittest.TestCase):
    def test_an_alt_written_for_another_file_is_not_used(self):
        for p, wrong in ((SAMSUNG, "bulk carrier"), (FORD, "charging points")):
            self.assertEqual(photometa.own_alt(p), "")
            self.assertNotIn(wrong, photometa.photo_description(p))
            self.assertNotIn(wrong, site.photo_alt(p))
            self.assertNotIn(wrong, platforms._image_alt(p))
            self.assertTrue(photometa.alt_problems(p))

    def test_a_scene_keeps_its_own_description_with_or_without_a_marker(self):
        # "Two iPhones" is the scene file scenes.json describes as "Two smartphones on a dark surface": right for that file
        self.assertEqual(photometa.own_alt(RED), "Two smartphones on a dark surface")
        self.assertIn("Two smartphones", site.photo_alt(RED))
        moved = dict(RED, photo_file="Ford HQ.jpg")
        self.assertEqual(photometa.own_alt(moved), "")
        marked = dict(RED, photo_alt="a hand-written line", photo_alt_file="Two iPhones (1091302).jpg")
        self.assertEqual(photometa.own_alt(marked), "a hand-written line")
        self.assertEqual(photometa.own_alt(dict(marked, photo_file="Other.jpg")), "")

    def test_a_leaders_portrait_alt_belongs_to_the_leaders_photo_only(self):
        alt = "Archive photo of Jensen Huang, chief executive of Nvidia"
        self.assertEqual(photometa.own_alt(post(photo_file="Jensen huang stanford 2026-04-30 010 (cropped).jpg", photo_alt=alt)), alt)
        self.assertEqual(photometa.own_alt(post(photo_file="Nvidia sign.jpg", photo_alt=alt)), "")

    def test_bluesky_image_alt_is_the_headline_and_what_the_photo_shows(self):
        alt = platforms._image_alt(FORD)
        # since WP5 (audit 2026-12-02, PC-04) a file-title fallback is never alt text on a platform: no description written
        # for this photo exists, so the alt is the headline alone
        self.assertEqual(alt, "Ford to end car production in Germany, cutting 2,300 jobs")
        self.assertEqual(platforms._image_alt(post(headlines=["Headline"])), "Headline")

    def test_a_new_photo_drops_the_old_description_in_ensure_visual(self):
        m = {"headline": "Ford to end car production in Germany", "photo_file": "Old scene.jpg", "photo_alt": "Electric car charging points",
             "photo_alt_file": "Old scene.jpg", "photo_kind": "scene", "photo": "file:///x.jpg", "credit": "c"}
        s = {"_assets": {"file": "Old scene.jpg", "alt": "Electric car charging points"}, "company": "Ford", "dek": ""}
        with mock.patch.object(desk, "recent_photos", return_value={"Old scene.jpg": "earlier"}), \
                mock.patch("aidaily.covers.cover_photo", return_value=("/tmp/new.jpg", "Photo: x", "Ford Cologne plant.jpg", "company")):
            self.assertEqual(desk.ensure_visual(m, s), "photo+")
        self.assertEqual((m["photo_file"], m["photo_alt"], m["photo_alt_file"]), ("Ford Cologne plant.jpg", "", "Ford Cologne plant.jpg"))
        self.assertEqual(s["_assets"]["alt"], "")

    def test_repick_stores_the_file_its_alt_was_written_for(self):
        src = (Path(__file__).resolve().parent.parent / "scripts" / "repick_photos.py").read_text()
        self.assertIn("photo_alt_file=file_", src)

    def test_a_stale_alt_is_dropped_when_the_card_is_redrawn(self):
        src = (Path(__file__).resolve().parent.parent / "aidaily" / "desk.py").read_text()
        self.assertIn("photometa.alt_belongs(a[\"alt\"], a[\"file\"])", src)


TK = {"exchange": "NYSE", "symbol": "MS"}


class TickerBeforePossessive(unittest.TestCase):
    def t(self, text, **kw):
        return platforms._with_ticker(post(ticker=TK, company="Morgan Stanley", **kw), text, 300)

    def test_possessive_is_skipped(self):
        # 2026-11-30-1028-1
        for text in ("Morgan Stanley's Wilson says investors should buy US stocks now", "Morgan Stanley’s Wilson says buy"):
            self.assertEqual(self.t(text), text)

    def test_a_later_plain_mention_takes_it(self):
        self.assertEqual(self.t("Morgan Stanley's Wilson says Morgan Stanley is bullish"),
                         "Morgan Stanley's Wilson says Morgan Stanley (NYSE: MS) is bullish")

    def test_plain_end_of_sentence_plural_quote_and_already_tickered(self):
        self.assertEqual(self.t("Morgan Stanley units settle SEC charges"), "Morgan Stanley (NYSE: MS) units settle SEC charges")
        self.assertEqual(self.t("SEC charges Morgan Stanley."), "SEC charges Morgan Stanley (NYSE: MS).")
        self.assertEqual(self.t("Morgan Stanleys rise"), "Morgan Stanleys rise")
        self.assertEqual(self.t('Wilson: "buy Morgan Stanley" he said'), 'Wilson: "buy Morgan Stanley" he said')
        self.assertEqual(self.t("Morgan Stanley (NYSE: MS) rises"), "Morgan Stanley (NYSE: MS) rises")
        self.assertEqual(self.t("Why NYSE: MS fell as Morgan Stanley reports"), "Why NYSE: MS fell as Morgan Stanley reports")


class LaneFallback(unittest.TestCase):
    def setUp(self):
        self.cfg = mock.patch.dict(desk.CONFIG, {"platform_topic_fallback": {"topics": ["Politics", "World"], "platforms": ["bluesky", "telegram"],
                                                                         "min_score": 9.0},
                                                 "platform_topics": {"bluesky": ["Business"], "telegram": ["Business"]}})
        self.cfg.start()
        self.addCleanup(self.cfg.stop)
        allow = mock.patch.object(desk, "social_allowed", return_value=True)  # the copy checks have their own tests
        allow.start()
        self.addCleanup(allow.stop)
        self.now = desk.now()

    def pool(self, *rows):
        return mock.patch.object(desk, "posts", return_value=[(r, Path("x")) for r in rows])

    def p(self, topic, score, **kw):
        return post(topic=topic, score=score, status="web", published=self.now.isoformat(timespec="seconds"),
                    created=self.now.isoformat(timespec="seconds"), **kw)

    def test_a_high_score_politics_story_fills_an_empty_lane(self):
        schumer = self.p("Politics", 10.1, id="s1")  # 2026-12-01-2133-1
        with self.pool(schumer):
            self.assertTrue(desk.lane_fallback(schumer, "bluesky"))
            self.assertNotIn("lane", desk.platform_skip(schumer, "telegram") or "")

    def test_below_the_bar_or_off_list_topic_or_platform_stays_out(self):
        with self.pool():
            self.assertFalse(desk.lane_fallback(self.p("Politics", 8.9), "bluesky"))
            self.assertFalse(desk.lane_fallback(self.p("Sport", 10.0), "bluesky"))
            self.assertFalse(desk.lane_fallback(self.p("World", 10.0), "threads"))

    def test_an_in_lane_story_ready_blocks_the_fallback(self):
        biz = self.p("Business", 8.5, id="b1")
        world = self.p("World", 9.8, id="w1")
        with self.pool(biz, world):
            self.assertFalse(desk.lane_fallback(world, "bluesky"))
            self.assertIn("lane", desk.platform_skip(world, "bluesky"))
        # once the business story has been sent there, the lane is empty again
        biz["platforms"] = {"bluesky": {"id": "at://x"}}
        with self.pool(biz, world):
            self.assertTrue(desk.lane_fallback(world, "bluesky"))
            self.assertFalse(desk.lane_fallback(world, "telegram"))

    def test_the_lane_check_itself_is_unchanged(self):
        self.assertFalse(desk.topic_allowed(self.p("Politics", 10), "bluesky"))


class BlueskyHooksAndTags(unittest.TestCase):
    APPLE = post(id="2026-12-01-1200-1", headlines=["Apple sues Masimo over amended filing"], company="Apple", orgs=["Apple"], topic="Business",
                 dek="Apple is challenging a ruling.", body="Apple filed the amended lawsuit on Monday in federal court in San Jose. It wants damages.")

    def test_no_sentence_from_the_middle_of_the_article(self):
        text = platforms.bluesky_text(self.APPLE)[0]
        self.assertNotIn("amended lawsuit on Monday", text)
        self.assertTrue(text.startswith("Apple sues Masimo over amended filing"))

    def test_the_cover_claim_leads_and_the_added_line_follows(self):
        p = dict(self.APPLE, cover="Apple takes Masimo to court again", contribution={
            "type": "why", "label": "Why it matters", "text": "Apple faces an import ban on its watches in the case."})
        text = platforms.bluesky_text(p)[0]
        self.assertTrue(text.startswith("Apple takes Masimo to court again\n\nWhy it matters: Apple faces"))
        self.assertLessEqual(len(text), 300)

    def test_image_post_text_takes_the_dek_not_the_body(self):
        text = platforms.bluesky_video_text(dict(self.APPLE, dek="Apple is challenging a ruling that bars imports of its watches."))[0]
        self.assertIn("challenging a ruling", text)
        self.assertNotIn("San Jose", text)

    def test_investing_only_on_a_story_about_investing(self):
        cases = {  # ids: Ford 2026-12-01-1251-2, Samsung 0738-3, Singapore Airlines 1656-2
            "Ford to end car production in Germany, cutting 2,300 jobs": ("Business", "Ford", ""),
            "US trade panel orders import limits on some Samsung phones over Maxell patent": ("Business", "Samsung", ""),
            "Singapore Airlines approves $935 million investment in Air India": ("Business", "Air India", ""),
        }
        for head, (topic, co, _) in cases.items():
            tag = platforms.bluesky_tag(post(headlines=[head], topic=topic, company=co))
            self.assertNotEqual(tag, "Investing", head)
        self.assertEqual(platforms.bluesky_tag(post(headlines=["Ford to end car production in Germany"], topic="Business", company="Ford")), "ford")
        self.assertEqual(platforms.bluesky_tag(post(headlines=["Samsung plans to show a robot"], topic="Business", company="")), "")
        self.assertEqual(platforms.bluesky_tag(post(headlines=["Nvidia shares fall 4% as investors sell chip stocks"], topic="Business")), "Investing")
        self.assertEqual(platforms.bluesky_tag(post(headlines=["Oil prices rise as OPEC cuts output"], topic="Economy")), "Markets")
        self.assertEqual(platforms.bluesky_tag(post(headlines=["China advises citizens against investing in the country"], topic="Economy")), "")
        self.assertEqual(platforms.bluesky_tag(post(headlines=["Senate re-elects its leader"], topic="Politics")), "")


class ThreadsCopy(unittest.TestCase):
    def test_surname_alone_is_written_in_full_once(self):
        p = post(headlines=["Estonia closes its Friendship Bridge border crossing with Russia"], person="Kristen Michal",  # 2026-12-01-1359-1
                 dek="Michal suggests other countries could follow Estonia's lead.", body="")
        text = platforms.threads_text(p)
        self.assertIn("Kristen Michal suggests", text)
        self.assertEqual(text.count("Kristen Michal"), 1)

    def test_full_name_already_there_or_company_surname_untouched(self):
        self.assertEqual(platforms.full_name_first(post(person="Andy Burnham"), "Andy Burnham says AI is at a tipping point"),
                         "Andy Burnham says AI is at a tipping point")
        self.assertEqual(platforms.full_name_first(post(person="Doug Ford", company="Ford"), "Ford to end car production"),
                         "Ford to end car production")
        self.assertEqual(platforms.full_name_first(post(person="Jensen Huang"), "Nvidia's Huang is due before committees"),
                         "Nvidia's Jensen Huang is due before committees")

    def test_no_two_lines_open_with_the_same_name(self):  # 2026-12-01-0959-3
        p = post(headlines=["Burnham tells Parliament Britain needs global AI guardrails"], person="Andy Burnham",
                 dek="Burnham says AI is at a tipping point.", body="Burnham warns of significant potential for harm. Burnham also asks for rules.")
        text = platforms.threads_text(p)
        self.assertLessEqual(text.count("Burnham"), 2)
        self.assertNotIn("Burnham says", text)
        self.assertNotIn("Burnham warns", text)

    def test_an_edgar_figure_never_rides_on_a_hearing(self):  # 2026-12-01-1216-1
        row = {"kind": "filing", "text": "Nvidia reported revenue of $96.22 billion for the quarter ended Jul 26, 2026.",
               "label": "SEC EDGAR", "url": "https://www.sec.gov/x", "evidence": "SEC EDGAR"}
        hearing = post(headlines=["Nvidia's Huang is due before House committees in closed-door sessions"], company="Nvidia",
                       dek="Jensen Huang will meet the House Foreign Affairs and Intelligence committees.")
        results = post(headlines=["Nvidia revenue beats forecasts on data-centre demand"], company="Nvidia", dek="Nvidia reported strong quarterly sales.")
        self.assertFalse(contribution.filer_named(row, hearing))
        self.assertTrue(contribution.filer_named(row, results))
        stored = dict(hearing, contribution={"type": "primary", "label": "From the filing", "text": row["text"],
                                             "source": "SEC EDGAR", "url": row["url"]})
        self.assertEqual(contribution.line(stored), "")
        self.assertNotIn("revenue of $96.22", platforms.threads_text(stored))

    def test_threads_attaches_the_card_whatever_came_before(self):
        src = Path(platforms.__file__).read_text()
        self.assertNotIn('platform_formats("threads")', src)


class InstagramTags(unittest.TestCase):
    def tags(self, **kw):
        s = {"company": "", "person": "", "orgs": [], "topic": "Business", "headline": "x"}
        s.update(kw)
        return desk.hashtags({"headline": s["headline"]}, s)

    def test_company_tags_lose_the_legal_ending(self):
        self.assertEqual(desk._tag("L3Harris Technologies"), "#l3harris")
        self.assertEqual(desk._tag("Toyota Motor Corporation"), "#toyota")
        self.assertEqual(desk._tag("The Boeing Company"), "#boeing")
        self.assertEqual(desk._tag("Samsung Electronics"), "#samsung")
        self.assertEqual(desk._tag("Technologies"), "#technologies")  # nothing left to strip: kept
        self.assertEqual(desk._tag("International Business Machines Corporation"), "")

    def test_no_tag_is_longer_than_the_cap(self):
        for name in ("L3Harris Technologies", "Hans-Christian Ostermann", "Associated Press", "Federal Reserve Bank of New York"):
            for person in (False, True):
                self.assertLessEqual(len(desk._tag(name, person)), desk.TAG_MAX + 1)

    def test_a_person_with_a_long_name_is_tagged_by_surname(self):  # 2026-12-01-2133-1
        self.assertEqual(desk._tag("Chuck Schumer", person=True), "#schumer")
        self.assertEqual(desk._tag("Donald Trump", person=True), "#donaldtrump")
        self.assertEqual(desk._tag("Pedro Sánchez", person=True), "#sanchez")
        self.assertEqual(self.tags(person="Chuck Schumer", headline="Senate Democrats re-elect Chuck Schumer as their leader")[0], "#schumer")

    def test_hashtags_use_the_short_company_tag(self):
        got = self.tags(company="L3Harris Technologies", orgs=["L3Harris Technologies"], headline="L3Harris wins a $2 billion Army contract")
        self.assertEqual(got[0], "#l3harris")


if __name__ == "__main__":
    unittest.main()
