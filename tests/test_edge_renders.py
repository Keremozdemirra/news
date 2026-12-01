"""Edge cases of the story frames, the Short cover and the pack card (renders of 2026-12-01): a long company name with no
logo, five long figures, a word wider than the frame, a figure with spaces, a long figure over a photo."""
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from aidaily import covers, gate, render
from aidaily import templates as T

HAVE = shutil.which("ffmpeg") and (Path(render.CHROME).exists() if render.CHROME.startswith("/") else shutil.which(render.CHROME))
H90 = "Senegal's Faye says Assembly's budget rejection has no legal weight as IMF loan talks stall"
WORD = "Bundesverfassungsgericht"
CREDIT = "Photo: A. Author, CC BY 4.0, via Wikimedia Commons"


def figure_px(page):
    return int(re.search(r'class="num" style="margin-top:52px;font-size:(\d+)px', page).group(1))


class Sizes(unittest.TestCase):
    def test_a_figure_with_spaces_keeps_its_size_and_a_long_one_is_capped(self):
        """The pack card's figure is capped by the card's width, by its longest run without a space: "1hr 59min 30sec"
        wraps at its spaces and stays at 205 px, a 13-digit figure is set small enough to stay on the card."""
        s = {"title": "Sawe's run named moment of the year", "headline": "Sawe's run named moment of the year",
             "topic": "Sport", "category": "news", "source": "Reuters", "outlets": ["Reuters"], "timeline": [0],
             "published": "2026-11-30T09:00:00+00:00",
             "_assets": {"photo": "", "credit": "", "file": "", "kind": "", "logo": "", "backer": "", "logos": [],
                         "logo_names": [], "alt": "", "ticker": None}}
        with mock.patch.object(T, "domain", return_value="boardread.news"):
            self.assertEqual(figure_px(T.card({**s, "figure": "1hr 59min 30sec"})), 205)
            self.assertEqual(figure_px(T.card({**s, "figure": "$4.7B"})), 250)
            self.assertLess(figure_px(T.card({**s, "figure": "$1,234,567,890,123"})) * 0.62 * 18, 936)

    def test_the_story_number_over_a_photo_is_capped_by_its_longest_run(self):
        size = lambda page: int(re.findall(r"font-size:(\d+)px;font-weight:800;line-height:0.84", page)[0])  # noqa: E731
        self.assertEqual(size(T.story_number("2.5 billion won", H90, "1 Dec", photo="file:///p.jpg", credit=CREDIT)), 220)
        self.assertLessEqual(size(T.story_number("$1,234,567,890", H90, "1 Dec", photo="file:///p.jpg", credit=CREDIT)) * 0.75 * 14, 936)

    def test_story_headlines_get_typographers_quotes(self):
        head_ = "Senegal's Faye says \"no\""
        for page in (T.story_list("Top five", [head_] * 5, "1 Dec"), T.story_number("$2.2bn", head_, "1 Dec"),
                     T.story_company("", "O'Brien Ltd", [("1 Dec", head_)], "1 Dec"),
                     T.story_person("file:///p.jpg", "Sinéad O'Connor", head_, CREDIT, "1 Dec"),
                     T.story_numbers([("$2.2bn", head_)], "Week 48")):
            body = page.split("<body>", 1)[1]
            self.assertIn("Senegal\u2019s", body)
            self.assertNotIn("Senegal&#x27;s", body)

    def test_a_panorama_is_not_picked(self):
        """A 4000 x 600 panorama passed the size check; its 1600 px download is 240 px tall, blurred across a card."""
        from aidaily import entities as E
        meta = {"LicenseShortName": {"value": "CC BY 4.0"}, "Artist": {"value": "A"}, "DateTimeOriginal": {"value": "2024-05-01"}}
        info = {"pano.jpg": {"width": 4000, "height": 600, "url": "u", "extmetadata": meta},
                "wide.jpg": {"width": 3000, "height": 1500, "url": "u", "extmetadata": meta}}
        with tempfile.TemporaryDirectory() as d, \
                mock.patch.object(E, "CACHE", Path(d)), \
                mock.patch.object(E, "candidates", return_value=["pano.jpg", "wide.jpg"]), \
                mock.patch.object(E, "_commons_info", side_effect=lambda f, width=None: info[f]), \
                mock.patch.object(E, "_get", return_value=b"jpeg"):
            self.assertEqual(E.fresh_photo([("Bosphorus bridge", False)], set())[2], "wide.jpg")


@unittest.skipUnless(HAVE, "needs ffmpeg and Chrome")
class Frames(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.photo = Path(self.tmp.name) / "p.jpg"
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i", "testsrc2=s=1600x1200", "-frames:v", "1",
                        str(self.photo)], check=True)
        p = mock.patch.object(T, "domain", return_value="boardread.news")
        p.start()
        self.addCleanup(p.stop)

    def assert_clean(self, page, fmt):
        problems = [p for p in gate.check(page, fmt) if "empty band" not in p]
        self.assertEqual(problems, [])

    def test_a_tall_column_is_scaled_down_below_the_top_band(self):
        """A company file with no logo and a long name, and the week in numbers with five long rows, ran up into
        Instagram's top band; the column now scales down as one block."""
        for page in (T.story_company("", "Dangote Petroleum Refinery and Petrochemicals FZE", [("1 Dec", H90)] * 3, "1 Dec"),
                     T.story_numbers([("$68.6B", H90, "", "Up to")] * 5, "Week 48")):
            with self.subTest(page=page[-400:-300]):
                self.assert_clean(page, "story")

    def test_a_scaled_column_keeps_its_logo_chip_to_spec(self):
        # zoom leaves the chip's computed padding as it was: the gate compares it with the chip's own height
        logo = Path(self.tmp.name) / "logo.png"
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i", "color=c=blue:s=300x100", "-frames:v", "1",
                        str(logo)], check=True)
        page = T.story_company(logo.as_uri(), "Microsoft", [("1 Dec", H90 + " " + H90)] * 3, "1 Dec", self.photo.as_uri(), CREDIT)
        self.assertIn("data-shrink", page)
        self.assertFalse([p for p in gate.check(page, "story") if "chip" in p])

    def test_a_word_wider_than_the_frame_breaks(self):
        pages = {"list": (T.story_list("Top five", [f"{WORD} rules on budget"] + [H90] * 4, "1 Dec",
                                       lead_photo=self.photo.as_uri(), lead_credit=CREDIT), "story"),
                 "company": (T.story_company("", WORD, [("1 Dec", WORD)], "1 Dec"), "story"),
                 "cover": (covers.cover({"headline": WORD, "topic": "World"}, f"{WORD} rules", H90, self.photo.as_uri(),
                                        CREDIT), "reel"),
                 "cover_type": (covers.cover({"headline": WORD, "topic": "World"}, WORD.upper(), WORD, when="1 Dec 2026"),
                                "reel")}
        for name, (page, fmt) in pages.items():
            with self.subTest(frame=name):
                self.assert_clean(page, fmt)

    def test_a_light_logo_on_its_white_chip_is_held(self):
        svg = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 300 100"><rect x="10" y="20" width="280" height="60" fill="{}"/></svg>'
        pages = {}
        for name, colour in (("light", "#fafafa"), ("dark", "#111111")):
            logo = Path(self.tmp.name) / f"{name}.svg"
            logo.write_text(svg.format(colour))
            s = {"title": "Acme opens a plant", "headline": "Acme opens a plant", "topic": "Business", "category": "news",
                 "source": "Reuters", "outlets": ["Reuters"], "timeline": [0], "published": "2026-12-01T09:00:00+00:00",
                 "company": "Acme",
                 "_assets": {"photo": self.photo.as_uri(), "credit": CREDIT, "file": "Factory floor.jpg", "kind": "company",
                             "logo": logo.as_uri(), "backer": "", "logos": [logo.as_uri()], "logo_names": ["Acme"],
                             "alt": "", "ticker": None}}
            page = T.card(s)
            png = Path(self.tmp.name) / f"{name}.png"
            render.shoot(page, png, 1080, 1350)
            pages[name] = [p for p in gate.check(page, "feed", png) if "chip shows no logo" in p]
        self.assertTrue(pages["light"])
        self.assertEqual(pages["dark"], [])


if __name__ == "__main__":
    unittest.main()
