"""The 2026-11-30 craft review of every post of the last 24 hours: each fault it found, held by a fixed check.

Wrong-sport and wrong-subject photos, a send-this ask from another section, a broken hashtag, a headline broken
after a hyphen, a slide two fifths empty, a dek that only names its subject, one newsroom listed twice, one stand-in
photo on three posts, a container ship behind a referendum."""
import re
import unittest
from datetime import datetime, timedelta, timezone
from unittest import mock

from aidaily import broll, copy, desk, entities, scenes
from aidaily import templates as T

BASE = {"headlines": ["Camille Rast wins Killington World Cup slalom"], "topic": "Sport", "body": "Rast won by 0.09 seconds.",
        "dek": "Rast beats Colturi by 0.09 seconds after a strong second run on Sunday.", "photo_file": "x.jpg",
        "credit": "Photo: A", "created": "2026-11-30T12:00:00+00:00", "caption": "Camille Rast wins\n\n#sport"}


def on(**flags):
    return mock.patch.dict(desk.CONFIG["growth"], flags)


class Hashtags(unittest.TestCase):
    def test_an_accent_folds_instead_of_dropping_the_letter(self):
        self.assertEqual(desk._tag("Pedro Sánchez"), "#pedrosanchez")
        self.assertEqual(desk._tag("Hernández"), "#hernandez")

    def test_sport_has_a_section_tag(self):
        self.assertEqual(desk.CONFIG["topic_tags"]["Sport"], "#sport")


class SendAsk(unittest.TestCase):
    def test_a_ski_race_is_not_sent_to_someone_who_follows_markets(self):
        with on(send_prompt=True):
            line = desk.send_line({"headline": "Camille Rast wins Killington World Cup slalom"}, {"topic": "Sport"})
        self.assertEqual(line, "Send this to a colleague who follows sport.")

    def test_a_club_or_party_is_not_a_company_to_cover(self):
        with on(send_prompt=True):
            for co, head, topic in (("England", "England beat Australia", "Sport"),
                                    ("Saudi-led coalition", "Saudi-led coalition strikes Houthi sites", "World"),
                                    ("Compass", "Compass survey finds 22%", "Politics")):
                line = desk.send_line({"headline": head}, {"topic": topic, "company": co})
                self.assertNotIn("covers", line, head)

    def test_a_company_name_ending_in_a_stop_does_not_double_it(self):
        with on(send_prompt=True):
            line = desk.send_line({"headline": "Maharashtra State Electricity Distribution Co. files for IPO"},
                                  {"topic": "Business", "company": "Maharashtra State Electricity Distribution Co."})
        self.assertNotIn("..", line)
        self.assertTrue(line.endswith("Co."))

    def test_the_audit_holds_a_foreign_ask_on_a_new_post(self):
        for ask in ("Send this to a colleague who follows markets.", "Send this to a colleague who covers England."):
            post = dict(BASE, caption=f"Rast wins\n\n{ask}\n\n#sport")
            self.assertTrue(any("send ask" in p for p in desk.craft_problems(post, post["headlines"][0])), ask)
        ok = dict(BASE, caption="Rast wins\n\nSend this to a colleague who follows sport.\n\n#sport")
        self.assertEqual(desk.craft_problems(ok, ok["headlines"][0]), [])

    def test_posts_queued_before_the_review_are_not_held_for_it(self):
        old = dict(BASE, created="2026-11-29T12:00:00+00:00", caption="x\n\nSend this to a colleague who follows markets.")
        self.assertFalse(any("send ask" in p for p in desk.audit(old)))


class BrokenText(unittest.TestCase):
    def test_a_doubled_stop_in_the_caption_holds_the_post(self):
        post = dict(BASE, caption="Rast wins\n\nSend this to a colleague who covers Maharashtra Co..\n\n#sport")
        self.assertTrue(any("gap where a word is missing" in p and "caption" in p for p in desk.audit(post)))

    def test_a_hole_in_the_headline_holds_the_post(self):
        post = dict(BASE, headlines=["Rast wins the slalom as ."])
        self.assertTrue(any(p.startswith("headline has a gap") for p in desk.audit(post)))

    def test_an_ellipsis_and_a_decimal_are_not_holes(self):
        post = dict(BASE, caption="Rast wins by 0.09 seconds... and more\n\n#sport")
        self.assertFalse(any("gap where" in p for p in desk.audit(post)))


class IdleDek(unittest.TestCase):
    def test_a_dek_that_only_names_its_subject_is_cut(self):
        for dek in ("Ashland is listed in New York.", "Pedro Sánchez is the sitting prime minister.",
                    "Samsung created a robotics division recently.",
                    "BlackRock Inc.'s Japan team gave the view on Japanese government bonds."):
            c = {"dek": dek}
            self.assertTrue(copy.drop_idle_dek(c), dek)
            self.assertEqual(c["dek"], "")

    def test_a_dek_with_a_fact_stays(self):
        for dek in ("The Iran-backed Houthis say they will hit key ports.", "Astrobase targets its first orbital launch in 2029.",
                    "Demonstrators led by Buddhist monks accuse the court of an anti-Buddhist ruling on the Rohingya."):
            c = {"dek": dek}
            self.assertFalse(copy.drop_idle_dek(c), dek)
            self.assertEqual(c["dek"], dek)

    def test_the_audit_holds_one_that_slipped_through(self):
        post = dict(BASE, dek="Ashland is listed in New York.")
        self.assertTrue(any("dek says nothing" in p for p in desk.craft_problems(post, post["headlines"][0])))


class Newsrooms(unittest.TestCase):
    def test_one_newsroom_under_two_section_names_is_listed_once(self):
        out = desk.outlets({"source": "CNBC"}, {"outlets": ["CNBC Investing", "Reuters", "BBC", "BBC Sport"]})
        self.assertEqual(out, ["CNBC", "Reuters", "BBC"])

    def test_the_audit_holds_a_caption_that_lists_one_twice(self):
        post = dict(BASE, caption="x\n\nReported by CNBC; CNBC Investing.\n\n#sport")
        self.assertTrue(any("listed twice" in p for p in desk.craft_problems(post, post["headlines"][0])))


class SportPhotos(unittest.TestCase):
    def test_a_ski_world_cup_is_not_a_football_match(self):
        data = scenes.load()
        self.assertEqual(scenes.sport_of("Camille Rast wins Killington World Cup slalom, Shiffrin finishes third", data), "")
        self.assertEqual(scenes.entries("Rast wins Killington World Cup slalom", "Sport", data, sport=True), [])
        self.assertEqual(scenes.sport_of("Man City to write to Pro Ref over VAR decisions against Arsenal", data), "football")

    def test_a_t20_series_is_cricket(self):
        self.assertEqual(scenes.sport_of("England beat Australia by seven runs to win T20 series", scenes.load()), "cricket")

    def test_a_club_or_country_name_alone_finds_no_signpost_or_cathedral(self):
        for f in ("Public Right of Way Sign, West Berksire, England, United Kingdom.jpg",
                  "Barcelona Cathedral Interior - Severus of Barcelona by Bartolome Ordonez 1519.jpg"):
            self.assertIsNone(entities.GROUND.search(f), f)
        for f in ("Riazor stadium.jpg", "Estadio Camp Nou 2019.jpg", "Adelaide Oval (23183793744).jpg"):
            self.assertIsNotNone(entities.GROUND.search(f), f)


class SceneReuse(unittest.TestCase):
    def test_a_scene_used_a_few_hours_ago_is_not_used_again(self):
        now = datetime.now(timezone.utc)
        self.assertTrue(scenes._recent({"a.jpg": (now - timedelta(hours=2)).isoformat()}, "a.jpg"))
        self.assertFalse(scenes._recent({"a.jpg": (now - timedelta(hours=20)).isoformat()}, "a.jpg"))
        self.assertFalse(scenes._recent({}, "a.jpg"))
        self.assertFalse(scenes._recent({"a.jpg": "garbled"}, "a.jpg"))

    def test_photo_skips_the_recent_file_and_returns_none_when_it_was_the_only_one(self):
        item = {"file": "UK Polling Booth 2011.JPG", "alt": "booths"}
        now = datetime.now(timezone.utc).isoformat()
        with mock.patch.object(scenes, "entries", return_value=[[item]]), \
                mock.patch.object(entities, "_commons_info") as info:
            got = scenes.photo("Spain votes in a general election", "Politics", set(), {item["file"]: now}, fetch=True)
        info.assert_not_called()
        self.assertEqual(got, (None, "", "", ""))


class Hyphens(unittest.TestCase):
    def test_a_compound_and_a_scoreline_keep_both_halves_on_one_line(self):
        out = T.t("Maddison scores twice as Tottenham beat 10-man Sunderland 2-0")
        self.assertIn("10-⁠man", out)
        self.assertIn("2-⁠0", out)
        self.assertEqual(out.replace("⁠", ""), "Maddison scores twice as Tottenham beat 10-man Sunderland 2-0")

    def test_a_dash_between_spaces_is_left_alone(self):
        self.assertEqual(T.t("a - b"), "a - b")


class Footage(unittest.TestCase):
    def test_one_weak_word_does_not_put_a_container_ship_behind_a_referendum(self):
        for head in ("Swiss exit poll suggests voters approved looser arms export rules",
                     "Louisiana port authority resumes $400 million financing for Hyundai-Posco mill"):
            self.assertEqual([c["id"] for c in broll.load()["clips"] if broll.fits(c, head)], [], head)

    def test_a_shipping_story_still_gets_the_ship(self):
        ids = [c["id"] for c in broll.load()["clips"] if broll.fits(c, "Container shipping rates jump as ports clog")]
        self.assertIn("container-ship-at-sea", ids)


class ShortSlide(unittest.TestCase):
    def story(self):
        return {"headline": "Hanwha Life's overseas units supply about 17% of net profit", "title": "x", "topic": "Business",
                "published": "2026-11-29T10:00:00+00:00", "source": "The Korea Herald", "category": "business",
                "_assets": {"logo": "", "logos": [], "logo_names": [], "photo": "", "kind": "", "credit": "", "file": ""}}

    def test_fill_lets_a_short_report_grow_to_the_slide(self):
        body = "Hanwha Life Insurance is a key insurance arm of Hanwha Group."
        normal = T.detail(self.story(), body, ["The Korea Herald"])
        grown = T.detail(self.story(), body, ["The Korea Herald"], fill=True)
        self.assertEqual(re.search(r'data-max="(\d+)"', normal).group(1), "68")
        self.assertEqual(re.search(r'data-max="(\d+)"', grown).group(1), "120")


if __name__ == "__main__":
    unittest.main()
