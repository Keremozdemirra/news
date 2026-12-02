"""The dark cover system (grid study 2026-12-01): one signature, the cover headline, a badge from the licensed logo, the
photo never cropped through a sign, a credit that keeps every licence part on one line where it fits."""
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from aidaily import feedlayouts as FL
from aidaily import gate, render
from aidaily import templates as T

HAVE = shutil.which("ffmpeg") and (Path(render.CHROME).exists() if render.CHROME.startswith("/") else shutil.which(render.CHROME))


def photo(w, h, tmp):
    p = Path(tmp) / f"p{w}x{h}.jpg"
    subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-f", "lavfi", "-i", f"testsrc=size={w}x{h}:rate=1", "-frames:v", "1", str(p)], check=True)
    return p


def story(tmp, **kw):
    ph = photo(1400, 900, tmp)
    s = {"headline": "Apple's amended suit accuses OpenAI of taking at least 481 trade secrets", "cover": "Apple says OpenAI took at least 481 trade secrets",
         "title": "x", "dek": "Apple alleges OpenAI took the secrets in a talent raid.", "linkedin_post": "Apple filed on Monday.\n\nSource: Reuters",
         "topic": "Business", "company": "Apple", "published": "2026-12-01T10:00:00+00:00", "source": "Reuters", "outlets": ["Reuters"],
         "_assets": {"photo": ph.as_uri(), "credit": "Photo: Almondox, CC BY 3.0, via Wikimedia Commons", "file": "Apple Infinite Loop.jpg",
                     "kind": "company", "logos": [], "logo_names": [], "logo_meta": [], "logo": "", "backer": "", "ticker": None, "alt": ""}}
    s.update(kw)
    return s


class Cover(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def test_the_cover_sets_the_cover_headline_and_the_signature(self):
        html = FL.cover_card(story(self.tmp.name))
        self.assertIn("Apple says OpenAI took at least 481 trade secrets", html)
        self.assertNotIn("amended suit", html)                 # the full headline stays on the site
        self.assertIn(T.ACCENT, html)                          # one accent: the kicker, its bar, the brand mark's stop
        self.assertIn("text-transform:uppercase", html)        # a small spaced kicker, not shouting headline caps
        self.assertIn("Business", html)
        self.assertIn(T.COVER_BG, html)

    def test_the_badge_stays_on_a_photo_of_the_companys_own_premises(self):
        # the Amazon and Morgan Stanley covers (2 Dec): the photo file names the company, which used to drop its chip
        logo = Path(self.tmp.name) / "logo-apple.svg"
        logo.write_text('<svg xmlns="http://www.w3.org/2000/svg" width="40" height="40"><circle cx="20" cy="20" r="18"/></svg>')
        s = story(self.tmp.name)
        s["_assets"].update(logos=[logo.as_uri()], logo_names=["Apple"], logo_meta=[{"name": "Apple"}], file="Apple Infinite Loop.jpg")
        self.assertIn("data-badge", FL.cover_card(s))
        self.assertEqual(FL._badge(dict(s, company="Microsoft"), s["_assets"]), "")  # never another company's logo alone

    def test_one_badge_per_company(self):
        a = Path(self.tmp.name) / "a.svg"
        b = Path(self.tmp.name) / "b.svg"
        for f in (a, b):
            f.write_text('<svg xmlns="http://www.w3.org/2000/svg" width="40" height="40"><rect width="40" height="40"/></svg>')
        s = story(self.tmp.name, company="Hyundai Motor")
        s["_assets"].update(logos=[a.as_uri(), b.as_uri()], logo_names=["Hyundai Motor", "Hyundai"], logo_meta=[{}, {}])
        self.assertEqual(FL._badge(s, s["_assets"]).count("data-badge"), 1)

    def test_covers_slides_and_formats_share_one_accent(self):
        from aidaily.formats import style
        self.assertEqual(style.ACCENT, T.ACCENT)
        s = story(self.tmp.name)
        for page in (T.detail(s, "Apple filed on Monday.", ["Reuters"]), T.sources_slide(s, ["Reuters", "CNA"])):
            self.assertIn(T.COVER_BG, page)
            self.assertIn(T.ACCENT, page)

    def test_without_a_cover_field_the_full_headline_is_set(self):
        html = FL.cover_card(story(self.tmp.name, cover=""))
        self.assertIn("amended suit accuses OpenAI", html)

    def test_a_wide_photo_of_a_company_is_shown_whole_not_cropped_through_its_sign(self):
        s = story(self.tmp.name)
        h, pos = FL.photo_box(s, s["_assets"])
        self.assertLess(h, FL.PHOTO_H)                          # a box of the photo's own aspect: no side cut
        self.assertEqual(round(1080 / (1400 / 900)), h)
        self.assertEqual(pos, "center")

    def test_an_empty_sky_is_moved_out_of_the_crop(self):
        """Morgan Stanley (2026-11-30): a third of the photo was flat blue sky."""
        sky = Path(self.tmp.name) / "sky.jpg"
        subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-f", "lavfi", "-i", "color=c=0x6fa8ff:s=900x500:r=1",
                        "-f", "lavfi", "-i", "testsrc=size=900x900:rate=1", "-filter_complex", "[0][1]vstack", "-frames:v", "1", str(sky)], check=True)
        busy = photo(900, 1400, self.tmp.name)
        self.assertGreater(FL.empty_top(sky.as_uri()), 0.3)
        self.assertLess(FL.empty_top(busy.as_uri()), 0.1)
        s = story(self.tmp.name)
        s["_assets"] = dict(s["_assets"], photo=sky.as_uri(), kind="scene")
        y = int(FL.photo_box(s, s["_assets"])[1].split()[1].rstrip("%"))
        self.assertGreater(y, 50)                               # the window moved down, off the sky
        s["_assets"] = dict(s["_assets"], photo=busy.as_uri())
        self.assertEqual(FL.photo_box(s, s["_assets"])[1].split()[1], T._pos(busy.as_uri(), 1080, FL.PHOTO_H, {"person": None, "photo_file": None}).split()[1])

    def test_a_person_photo_fills_its_box_on_the_focal_point(self):
        s = story(self.tmp.name)
        s["_assets"]["kind"] = "person"
        self.assertEqual(FL.photo_box(s, s["_assets"])[0], FL.PHOTO_H)

    def test_the_credit_keeps_every_licence_part_and_the_archive_wording(self):
        line = FL.compact_credit([("", {"credit": "Photo: Almondox, CC BY 3.0, via Wikimedia Commons"})])
        self.assertEqual(line, "Archive photo, not from this event. Almondox, CC BY 3.0, Wikimedia Commons. Edited")
        self.assertLessEqual(len(line), 90)
        pd = FL.compact_credit([("", {"credit": "Photo: US Navy, Public domain, via Wikimedia Commons"})])
        self.assertTrue(pd.startswith("Archive photo, not from this event."))
        self.assertNotIn("Edited", pd)                          # only a CC BY credit says it (entities.edited)

    def test_the_badge_is_the_subjects_own_licensed_logo_or_nothing(self):
        s = story(self.tmp.name)
        self.assertEqual(FL._badge(s, s["_assets"]), "")
        logo = Path(self.tmp.name) / "l.svg"
        logo.write_text('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 100"><circle cx="50" cy="50" r="40"/></svg>')
        a = dict(s["_assets"], logos=[logo.as_uri()], logo_names=["Apple"], logo_meta=[{"name": "Apple"}])
        s["_assets"] = a
        self.assertIn("data-badge", FL._badge(s, a))
        # a rival's logo alone never stands for the subject (the Amazon card showed Microsoft's)
        a2 = dict(a, logo_names=["Microsoft"])
        s2 = dict(s, _assets=a2)
        self.assertEqual(FL._badge(s2, a2), "")

    def test_the_photo_free_cover_is_dark_in_the_same_system(self):
        s = story(self.tmp.name)
        s["_assets"] = dict(s["_assets"], photo="", file="", kind="")
        html = FL.text_cover(s)
        for needle in (T.COVER_BG, T.ACCENT, "Apple says OpenAI took at least 481 trade secrets", "text-transform:uppercase"):
            self.assertIn(needle, html)
        self.assertNotIn("Newsreader", html.split("<body>")[1])  # the white serif page is gone

    def test_the_figure_never_touches_the_right_margin(self):
        for fig in ("$45B", "$400M", "$1.2bn", "77,000", "€550M"):
            s = story(self.tmp.name, figure=fig)
            s["_assets"] = dict(s["_assets"], photo="", file="", kind="")
            html = FL.text_cover(s, figure=fig)
            px = int(html.split('class="num"')[1].split("font-size:")[1].split("px")[0])
            self.assertLessEqual(px * 0.66 * len(fig), 1080 - 2 * FL.FEED_SAFE + 1, (fig, px))

    def test_a_face_that_fills_the_frame_is_refused_for_a_story_that_is_not_about_that_person(self):
        """The Estonia card (2026-12-01): the prime minister's eyes and mouth under a border closure."""
        fx = Path(__file__).parent / "fixtures" / "photos" / "tight-portrait.jpg"
        a = {"photo": fx.as_uri(), "file": "Kristen Michal in 2024 (cropped).jpg", "kind": "person", "credit": "Photo: x, CC BY 2.0"}
        unnamed = {"headline": "Estonia closes its Friendship Bridge border crossing with Russia", "person": "Kristen Michal", "_assets": a}
        self.assertTrue(FL._tight_unnamed(unnamed, a))
        self.assertEqual(FL.photo_fit(unnamed), "low")
        named = dict(unnamed, headline="Estonia's Michal says other countries could close borders")
        self.assertFalse(FL._tight_unnamed(named, a))

    @unittest.skipUnless(HAVE, "needs ffmpeg and Chrome")
    def test_the_rendered_cover_passes_the_gate(self):
        s = story(self.tmp.name)
        html = FL.cover_card(s)
        png = Path(self.tmp.name) / "c.png"
        render.shoot(html, png, 1080, 1350)
        self.assertEqual(gate.check(html, "feed", png, s, "photo", ""), [])


class LogoDedupe(unittest.TestCase):
    """Two names, one image: Samsung and Samsung Electronics were cached as two files (1 Dec 2026, two identical badges)."""
    def test_identical_files_under_different_names_make_one_chip_and_one_badge(self):
        with tempfile.TemporaryDirectory() as d:
            svg = '<svg xmlns="http://www.w3.org/2000/svg" width="40" height="40"><circle cx="20" cy="20" r="18"/></svg>'
            other = '<svg xmlns="http://www.w3.org/2000/svg" width="40" height="20"><rect width="40" height="20"/></svg>'
            paths = []
            for name, body in (("samsung.svg", svg), ("samsung-electronics.svg", svg), ("maxell.svg", other)):
                (Path(d) / name).write_text(body)
                paths.append((Path(d) / name).as_uri())
            s = story(d, company="Samsung")
            s["_assets"].update(logos=paths, logo_names=["Samsung", "Samsung Electronics", "Maxell"], logo_meta=[{}, {}, {}])
            # one badge, the story's own company (2e): Maxell is named in type only, whatever the headline says
            self.assertEqual(T.card_logos(s, s["_assets"]), [(paths[0], "Samsung")])
            self.assertEqual(FL._badge(s, s["_assets"]).count("data-badge"), 1)
            self.assertEqual(T.logo_hash(paths[0]), T.logo_hash(paths[1]))
            self.assertNotEqual(T.logo_hash(paths[0]), T.logo_hash(paths[2]))


if __name__ == "__main__":
    unittest.main()
