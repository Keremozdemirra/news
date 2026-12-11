"""Owner, 10 Dec 2026 (two reference posts: photo, headline, wordmark): no photo credit, archive note, newsroom or source line is
drawn on a post's picture or video; the caption carries them."""
import re
import sys
import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from aidaily import templates as T
from aidaily import briefmotion, desk, newsshort, platforms, storycover, trialreel, video, voicedbrief

CC = "Photo: A. Author, CC BY 4.0, via Wikimedia Commons"
FREE = "Photo: B. Author, Public domain, via Wikimedia Commons"
CAPTION = """UK net migration falls

Keir Starmer \u00b7 Politics

Net migration fell.

Reported by BBC; CNBC.
Full article and sources: boardread.news/s/a

Send this on if you follow UK politics.

#uk #politics #migration

Written by AI from named newsrooms."""


class Caption(unittest.TestCase):
    def test_the_credit_stands_under_the_sources_once(self):
        line = desk.photo_line({"credit": CC})
        self.assertEqual(line, "Photo: A. Author, CC BY 4.0, via Wikimedia Commons, edited. Archive photo from before this event.")
        cap = desk.with_photo_line(CAPTION, line)
        rows = cap.split("\n")
        self.assertEqual(rows[rows.index(line) - 1], "Full article and sources: boardread.news/s/a")
        self.assertEqual(desk.with_photo_line(cap, line), cap)
        self.assertEqual(desk.with_photo_line(cap, ""), CAPTION)   # nothing else in the caption moves
        other = desk.photo_line({"credit": FREE})                  # the photo was picked again: the old credit goes
        self.assertNotIn("A. Author", desk.with_photo_line(cap, other))

    def test_a_caption_without_an_article_line_takes_it_above_the_tags(self):
        cap = desk.with_photo_line("Markets close\n\n#economy #data", "Photo: X.")
        self.assertEqual(cap, "Markets close\n\nPhoto: X.\n\n#economy #data")

    def test_a_cover_of_two_photos_names_both_and_a_licensed_logo_is_credited(self):
        line = desk.photo_line({"credit": CC, "photos": [{"credit": CC}, {"credit": FREE}], "logo_names": ["Nvidia", "Amazon"],
                                "logo_meta": [{"name": "Nvidia", "licence": "Apache License 2.0"}, {"name": "Amazon", "licence": "Public domain"}]})
        for part in ("Photos: A. Author", "B. Author, Public domain", "Archive photos", "Logo: Nvidia, Apache 2.0."):
            self.assertIn(part, line)
        self.assertNotIn("Amazon", line)

    def test_a_post_without_a_photo_says_nothing(self):
        self.assertEqual(desk.photo_line({"credit": ""}), "")

    def test_a_voiced_reel_says_so_and_credits_every_picture(self):
        cap = trialreel.with_credits(CAPTION, {"credits": [CC + ", edited", FREE], "narrated": True})
        self.assertIn("CC BY 4.0, via Wikimedia Commons, edited; B. Author", cap)
        self.assertNotIn("edited, edited", cap)
        self.assertIn("Voice: AI.", cap)
        self.assertTrue(cap.endswith("Written by AI from named newsrooms."))


class OtherPlatforms(unittest.TestCase):
    """The same clean card goes to Facebook, Threads, Telegram and Bluesky: their text carries the credit too."""
    POST = {"id": "2026-12-10-1200-1", "headlines": ["Acme cuts 500 jobs"], "dek": "Acme said on Monday it will cut 500 jobs in Ohio.",
            "body": "Acme said on Monday it will cut 500 jobs in Ohio.", "topic": "Business", "sources": ["Reuters"], "photo_file": "a.jpg",
            "credit": "Photo: Gage Skidmore from Peoria, AZ, United States of America, CC BY 2.5, via Wikimedia Commons"}
    LINE = "Archive photo: Gage Skidmore from Peoria, AZ, United States of America, CC BY 2.5, edited."

    def setUp(self):
        # threads_text claims the day's reply line in state/threads-reply-line.json: a scratch state, never the repository's
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        p = mock.patch.object(desk, "STATE", Path(tmp.name))
        p.start()
        self.addCleanup(p.stop)

    def texts(self, post):
        return {"threads": platforms.threads_text(post), "telegram": platforms.telegram_caption(post), "facebook": platforms.facebook_text(post),
                "facebook link": platforms.facebook_link_text(post), "bluesky": platforms.bluesky_text(post)[0],
                "bluesky video": platforms.bluesky_video_text(post)[0]}

    def test_every_text_credits_the_photo_once_and_fits(self):
        room = {"threads": 500, "telegram": 1024, "facebook": 700, "facebook link": 700, "bluesky": 300, "bluesky video": 300}
        for post in (self.POST, {**self.POST, "headlines": ["Acme cuts jobs " * 8], "dek": "Acme will cut 500 jobs in Ohio. " * 40}):
            for name, text in self.texts(post).items():
                with self.subTest(name):
                    self.assertEqual(text.count(self.LINE), 1, text)
                    self.assertLessEqual(platforms._visible(text), room[name])

    def test_no_photo_no_line(self):
        for name, text in self.texts({**self.POST, "credit": "", "photo_file": ""}).items():
            self.assertNotIn("photo", text.lower(), name)
        self.assertNotIn("photo", platforms.threads_text(self.POST, photo=False).lower())

    def test_the_video_posts_link_still_points_at_its_address(self):
        text, facets = platforms.bluesky_video_text(self.POST)
        at = next(f["index"] for f in facets if "uri" in f["features"][0])
        self.assertEqual(text.encode()[at["byteStart"]:at["byteEnd"]].decode(), platforms.story_page(self.POST, "bluesky"))


class Pictures(unittest.TestCase):
    def test_the_brief_names_no_newsroom_and_its_description_credits_every_picture(self):
        frame = "".join(briefmotion.end_frame(["Acme cuts 500 jobs"], "10 December 2026", 9))
        self.assertNotIn("ources", frame)
        post = {"id": "a", "headlines": ["Acme cuts 500 jobs"], "sources": ["Reuters"]}
        info = {"scenes": [{"id": "a", "headline": "Acme cuts 500 jobs", "start": 0.0, "seconds": 20.0, "credit": CC, "credits": [CC, FREE],
                            "data": "Data: ECB statistics."}]}
        text = voicedbrief.metadata(info, date(2026, 12, 10), [post])["snippet"]["description"]
        for part in ("Reported by Reuters", "A. Author, CC BY 4.0", "B. Author", "Data: ECB statistics."):
            self.assertIn(part, text)

    def test_every_page_hides_the_credit(self):
        for head in (T.head(), video.head_css(), newsshort.base_layer(CC)):
            self.assertIn("[data-credit]{display:none}", head)
        self.assertIn("display:none", re.search(r"<div class=a data-credit style=\"([^\"]*)", newsshort.base_layer(CC)).group(1))

    def test_slide_2_names_no_newsroom(self):
        s = {"headline": "Acme cuts 500 jobs", "title": "Acme cuts 500 jobs", "_assets": {}, "topic": "Business"}
        page = T.detail(s, "Acme said on Monday it will cut 500 jobs.", ["Reuters"], so_what="Fewer shops.", source="Filing", figure_line="500 jobs go.")
        for never in ("Reported by", "Source:", "Reuters", "Filing"):
            self.assertNotIn(never, page)

    def test_a_story_keeps_only_the_credit_its_licence_asks_for(self):
        self.assertEqual(storycover.hide_free(CC), "")
        self.assertEqual(storycover.hide_free(FREE), "display:none;")
        self.assertEqual(storycover.hide_free(FREE + " \u00b7 Logo: Nvidia, Apache 2.0"), "")


if __name__ == "__main__":
    unittest.main()
