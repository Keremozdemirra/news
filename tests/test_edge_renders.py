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


class Sizes(unittest.TestCase):
    # test_a_figure_with_spaces_keeps_its_size_and_a_long_one_is_capped (the pack card's figure through T.card, 205/250 px) is
    # gone: v3 sets a cover figure only when the headline states it and it fits (feedlayouts._figure, at most 9 characters),
    # and its size is capped by the card's width (test_cover_system: the figure never touches the right margin).
    def test_the_story_number_over_a_photo_is_capped_by_its_longest_run(self):
        size = lambda page: int(re.findall(r'class="num" style="font-size:(\d+)px;font-weight:800', page)[0])  # noqa: E731
        short = size(T.story_number("2.5 billion won", H90, "1 Dec", photo="file:///p.jpg", credit=CREDIT))
        long = size(T.story_number("$1,234,567,890", H90, "1 Dec", photo="file:///p.jpg", credit=CREDIT))
        self.assertLessEqual(long * 0.75 * 14, 936)
        self.assertGreaterEqual(short, long)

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

    def test_a_scaled_column_keeps_its_logo_bare_and_visible(self):
        # the scaled column is zoomed as one block: its logo (set bare, no tile) must stay a logo the gate can see
        logo = Path(self.tmp.name) / "logo.png"
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i", "color=c=blue:s=300x100", "-frames:v", "1",
                        str(logo)], check=True)
        page = T.story_company(logo.as_uri(), "Microsoft", [("1 Dec", H90 + " " + H90)] * 3, "1 Dec", self.photo.as_uri(), CREDIT)
        self.assertIn("data-shrink", page)
        self.assertIn("data-logo", page)
        self.assertFalse([p for p in gate.check(page, "story") if "logo" in p])

    def test_a_word_wider_than_the_frame_breaks(self):
        pages = {"company": (T.story_company("", WORD, [("1 Dec", WORD)], "1 Dec"), "story"),
                 "cover": (covers.cover({"headline": WORD, "topic": "World"}, f"{WORD} rules", H90, self.photo.as_uri(),
                                        CREDIT), "reel"),
                 "cover_type": (covers.cover({"headline": WORD, "topic": "World"}, WORD.upper(), WORD, when="1 Dec 2026"),
                                "reel")}
        for name, (page, fmt) in pages.items():
            with self.subTest(frame=name):
                self.assert_clean(page, fmt)

    # Regression (found 2 Dec 2026, fixed the same day): T.story_list with a lead photo sets its credit at 18 px; gate.check says "photo credit at 18 px,
    # below 22" (gate.CREDIT_MIN) on every story frame of that kind, so the desk would hold it.
    def test_a_long_word_in_the_list_frame_with_its_lead_photo_passes_the_gate(self):
        page = T.story_list("Top five", [f"{WORD} rules on budget"] + [H90] * 4, "1 Dec", lead_photo=self.photo.as_uri(), lead_credit=CREDIT)
        self.assert_clean(page, "story")

    def test_a_label_over_a_bright_photo_carries_its_own_shade_and_never_holds_the_frame(self):
        """7 Dec 19:40: "TOP 5" over pink blossoms read 3.2:1 and the gate held the Top 5. The label now sits on a soft dark shade of its
        own, so even a white picture at that height passes for the label."""
        white = Path(self.tmp.name) / "white.jpg"
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i", "color=c=0xffffff:s=1600x1200", "-frames:v", "1", str(white)], check=True)
        page = T.story_list("Top 5", ["Court hears a challenge"] + [H90] * 4, "7 Dec", lead_photo=white.as_uri(), lead_credit=CREDIT, kicker="Top 5")
        png = Path(self.tmp.name) / "bright.png"
        render.shoot(page, png, 1080, 1920)
        problems = gate.check(page, "story", png)
        self.assertEqual([p for p in problems if "'Top 5'" in p], [])

    def test_a_proper_name_never_splits_over_two_lines(self):
        from aidaily import storyfamily as SF
        got = SF.names_together("US Supreme Court hears parents' challenge to Washington State youth policy")
        self.assertIn("Washington\u00a0State", got)
        self.assertIn("Supreme\u00a0Court", got)
        self.assertIn("John\u00a0Walsh", SF.names_together("Accenture fires John Walsh"))
        self.assertNotIn("\u00a0", SF.names_together("Tesla ends merger talks with SpaceX"))  # one capitalised word is not a name
        self.assertIn("Washington\u00a0State", T.story_list("T", ["US Supreme Court hears a Washington State case"] * 3, "7 Dec"))

    def light_and_dark(self, frame, file_):
        """The gate's "logo does not show" problems of a cover carrying a near-white and a near-black logo, in one frame."""
        svg = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 300 100"><rect x="10" y="20" width="280" height="60" fill="{}"/></svg>'
        pages, covers = {}, {}
        for name, colour in (("light", "#fafafa"), ("dark", "#0b2a6b")):   # a dark mark with a colour of its own (a plain black one is left off under a headline that names the company)
            logo = Path(self.tmp.name) / f"{name}.svg"
            logo.write_text(svg.format(colour))
            s = {"title": "Acme opens a plant", "headline": "Acme opens a plant", "topic": "Business", "category": "news",
                 "source": "Reuters", "outlets": ["Reuters"], "timeline": [0], "published": "2026-12-01T09:00:00+00:00",
                 "company": "Acme", "_frame": frame,
                 "_assets": {"photo": self.photo.as_uri(), "credit": CREDIT, "file": file_, "kind": "company",
                             "logo": logo.as_uri(), "backer": "", "logos": [logo.as_uri()], "logo_names": ["Acme"],
                             "alt": "", "ticker": None}}
            page = T.card(s)
            png = Path(self.tmp.name) / f"{frame}-{name}.png"
            render.shoot(page, png, 1080, 1350)
            covers[name] = page
            pages[name] = [p for p in gate.check(page, "feed", png) if "a logo does not show on its ground" in p]
        return pages, covers

    def test_a_light_logo_is_left_off_the_field(self):
        # the window family stands the logo on the field (T.FIELD, white): a near-white mark would vanish there, and the gate
        # would hold the card for it ("a logo does not show on its ground"). It is left off instead (cards.logo_ok)
        pages, covers = self.light_and_dark("window", "Factory floor.jpg")
        self.assertNotIn("data-logo", covers["light"])
        self.assertIn("data-logo", covers["dark"])
        self.assertEqual((pages["light"], pages["dark"]), ([], []))

    def test_a_dark_logo_stands_on_the_label_of_a_plate_cover(self):
        pages, covers = self.light_and_dark("plate", "Acme plant.jpg")
        self.assertEqual(pages["dark"], [])
        self.assertIn("data-logo", covers["dark"])

    # a near-white mark does not show on the paper label of a plate cover (the gate: "a logo does not show on its ground"),
    # and a logo is never recoloured: it is left off (cards.logo_ok)
    def test_a_light_logo_is_left_off_the_label_of_a_plate_cover(self):
        pages, covers = self.light_and_dark("plate", "Acme plant.jpg")
        self.assertNotIn("data-logo", covers["light"])
        self.assertEqual(pages["light"], [])


if __name__ == "__main__":
    unittest.main()
