"""The cover system (post design v3): the cover headline, a photo in its window that stands on the line, a photo of a sign
never cropped through its lettering, a credit that keeps every licence part on one line, one logo per company."""
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from aidaily import cards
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

    def test_the_cover_sets_the_cover_headline_on_the_field(self):
        html = FL.html(story(self.tmp.name), "photo")
        self.assertIn("Apple says OpenAI took at least 481 trade secrets", html)
        self.assertNotIn("amended suit", html)                 # the full headline stays on the site
        self.assertIn(T.FIELD, html)
        self.assertIn('class="tab"', html)

    def test_without_a_cover_field_the_full_headline_is_set(self):
        html = FL.html(story(self.tmp.name, cover=""), "photo")
        self.assertIn("amended suit accuses OpenAI", html)

    def test_the_subjects_logo_stands_bare_above_the_photo_unless_the_photo_shows_its_sign(self):
        # the Amazon and Morgan Stanley covers (2 Dec): a photo file that names the company shows its sign, so no logo repeats it
        logo = Path(self.tmp.name) / "logo-apple.svg"
        logo.write_text('<svg xmlns="http://www.w3.org/2000/svg" width="40" height="40"><circle cx="20" cy="20" r="18"/></svg>')
        s = story(self.tmp.name)
        s["_assets"].update(logos=[logo.as_uri()], logo_names=["Apple"], logo_meta=[{"name": "Apple"}], file="Cupertino campus.jpg")
        html = FL.html(s, "photo")
        self.assertIn("data-logo", html)                       # no box or tile around it
        self.assertNotIn("border-radius", html)
        s["_assets"]["file"] = "Apple Infinite Loop.jpg"
        self.assertNotIn("data-logo", FL.html(s, "photo"))

    def test_one_logo_per_company(self):
        a = Path(self.tmp.name) / "a.svg"
        b = Path(self.tmp.name) / "b.svg"
        for f in (a, b):
            f.write_text('<svg xmlns="http://www.w3.org/2000/svg" width="40" height="40"><rect width="40" height="40"/></svg>')
        s = story(self.tmp.name, company="Hyundai Motor")
        s["_assets"].update(logos=[a.as_uri(), b.as_uri()], logo_names=["Hyundai Motor", "Hyundai"], logo_meta=[{}, {}])
        self.assertEqual(len(T.card_logos(s, s["_assets"])), 1)
        s["_assets"].update(photo="", file="", kind="")
        self.assertEqual(cards.cover(s, "type").count("data-logo"), 1)

    def test_covers_and_slides_share_the_one_field(self):
        s = story(self.tmp.name)
        for page in (FL.html(s, "photo"), T.detail(s, "Apple filed on Monday.", ["Reuters"]), T.sources_slide(s, ["Reuters", "CNA"])):
            self.assertIn(T.FIELD, page)
            self.assertIn('class="tab"', page)
            self.assertNotIn("gradient", page)

    def test_a_wide_photo_of_a_company_sign_is_shown_whole_not_cropped_through_its_sign(self):
        s = story(self.tmp.name)
        s["_assets"]["file"] = "Verizon store sign.jpg"          # a photo of lettering (gate.LETTERING)
        html = cards.cover(s, "photo")
        win = re.search(r'<div class="win" style="left:(\d+)px;top:(\d+)px;width:(\d+)px;height:(\d+)px"><img data-photo[^>]*data-lettering', html)
        self.assertIsNotNone(win, "a photo of lettering is marked for the gate")
        w, h = int(win.group(3)), int(win.group(4))
        self.assertEqual(h, round(w / (1400 / 900)))            # the window takes the photo's own shape: no side cut
        self.assertEqual(int(win.group(2)) + h, cards.LINE_Y)   # and stands on the line

    def test_a_photo_of_something_else_fills_the_zone(self):
        html = cards.cover(story(self.tmp.name), "photo")       # "Apple Infinite Loop.jpg": no lettering
        self.assertNotIn("data-lettering", html)
        self.assertIn(f"height:{cards.LINE_Y - cards.TOP}px", html)

    def test_the_credit_keeps_every_licence_part_and_the_archive_wording(self):
        line = FL.compact_credit([("", {"credit": "Photo: Almondox, CC BY 3.0, via Wikimedia Commons"})])
        self.assertEqual(line, "Archive photo, not from this event. Almondox, CC BY 3.0, Wikimedia Commons. Edited")
        self.assertLessEqual(len(line), 90)
        pd = FL.compact_credit([("", {"credit": "Photo: US Navy, Public domain, via Wikimedia Commons"})])
        self.assertTrue(pd.startswith("Archive photo, not from this event."))
        self.assertNotIn("Edited", pd)                          # only a CC BY credit says it (entities.edited)

    def test_the_photo_free_cover_is_type_on_the_same_field(self):
        s = story(self.tmp.name)
        s["_assets"] = dict(s["_assets"], photo="", file="", kind="")
        html = cards.cover(s, "type")
        for needle in (T.FIELD, "Apple says OpenAI took at least 481 trade secrets", 'class="tab"', "rule"):
            self.assertIn(needle, html)
        self.assertNotIn("data-photo", html)
        self.assertEqual(cards.visual(s, "type"), "")

    def test_the_figure_never_touches_the_right_margin(self):
        for fig in ("$45B", "$400M", "$1.2bn", "\u20ac550M"):
            s = story(self.tmp.name, figure=fig, headline=f"Apple books {fig} in refunds", cover="")
            s["_assets"] = dict(s["_assets"], photo="", file="", kind="")
            html = cards.cover(s, "number")
            self.assertIn(fig, html)
            m = re.search(r'class="fig num[^"]*"[^>]*style="[^"]*font-size:(\d+)px', html)
            self.assertIsNotNone(m, fig)
            self.assertLessEqual(int(m.group(1)) * 0.58 * len(fig), 1080 - 2 * cards.MX + 1, (fig, m.group(1)))

    def test_a_tight_unnamed_face_is_still_a_fit_for_v3(self):
        """The Estonia card (2026-12-01): v3 keeps type off every face and names the person next to the credit, so the portrait
        is shown ("high") whether or not the headline names them."""
        fx = Path(__file__).parent / "fixtures" / "photos" / "tight-portrait.jpg"
        a = {"photo": fx.as_uri(), "file": "Kristen Michal in 2024 (cropped).jpg", "kind": "person", "credit": "Photo: x, CC BY 2.0"}
        unnamed = {"headline": "Estonia closes its Friendship Bridge border crossing with Russia", "person": "Kristen Michal", "_assets": a}
        self.assertEqual(FL.photo_fit(unnamed), "high")
        self.assertEqual(FL.photo_fit(dict(unnamed, headline="Estonia's Michal says other countries could close borders")), "high")

    def test_a_person_the_headline_does_not_name_is_named_before_the_credit(self):
        fx = Path(__file__).parent / "fixtures" / "photos" / "portrait-clear.jpg"
        a = {"photo": fx.as_uri(), "file": "Kristen Michal in 2024.jpg", "kind": "person", "credit": "Photo: x, CC BY 2.0"}
        s = {"headline": "Estonia closes its Friendship Bridge border crossing with Russia", "person": "Kristen Michal",
             "dek": "Prime Minister Kristen Michal said so.", "_assets": a}
        self.assertIn("<b>Kristen Michal.</b>", cards.cover(s, "photo"))
        s["headline"] = "Estonia's Michal says other countries could close borders"
        self.assertNotIn("<b>", cards.cover(s, "photo"))

    @unittest.skipUnless(HAVE, "needs ffmpeg and Chrome")
    def test_the_rendered_cover_passes_the_gate(self):
        s = story(self.tmp.name)
        html = FL.html(s, "photo")
        png = Path(self.tmp.name) / "c.png"
        render.shoot(html, png, 1080, 1350)
        self.assertEqual(gate.check(html, "feed", png, s, "photo", "", require_visual=True), [])


class LogoDedupe(unittest.TestCase):
    """Two names, one image: Samsung and Samsung Electronics were cached as two files (1 Dec 2026, two identical logos)."""
    def test_identical_files_under_different_names_make_one_logo(self):
        with tempfile.TemporaryDirectory() as d:
            svg = '<svg xmlns="http://www.w3.org/2000/svg" width="40" height="40"><circle cx="20" cy="20" r="18"/></svg>'
            other = '<svg xmlns="http://www.w3.org/2000/svg" width="40" height="20"><rect width="40" height="20"/></svg>'
            paths = []
            for name, body in (("samsung.svg", svg), ("samsung-electronics.svg", svg), ("maxell.svg", other)):
                (Path(d) / name).write_text(body)
                paths.append((Path(d) / name).as_uri())
            s = story(d, company="Samsung")
            s["_assets"].update(logos=paths, logo_names=["Samsung", "Samsung Electronics", "Maxell"], logo_meta=[{}, {}, {}], photo="", file="", kind="")
            self.assertEqual(T.card_logos(s, s["_assets"]), [(paths[0], "Samsung"), (paths[2], "Maxell")])
            self.assertEqual(cards.cover(s, "type").count("data-logo"), 2)
            self.assertEqual(T.logo_hash(paths[0]), T.logo_hash(paths[1]))
            self.assertNotEqual(T.logo_hash(paths[0]), T.logo_hash(paths[2]))


if __name__ == "__main__":
    unittest.main()
