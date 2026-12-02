"""The cover system (post design v3): the cover headline, a photo that fills the card under a plate (or, where it may not be
covered, stands in its window on the line), a photo of a sign never cropped through its lettering, a credit that keeps
every licence part on one line, one logo per company."""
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


# the cover line as a cover sets it: its figure tied to the word it counts (cards.glue), so no line ends on "481"
COVER_LINE = "Apple says OpenAI took at least 481\u00a0trade secrets"


class Cover(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def test_the_cover_sets_the_cover_headline_on_the_plate(self):
        html = FL.html(story(self.tmp.name), "photo")
        self.assertIn(COVER_LINE, html)
        self.assertNotIn("amended suit", html)                 # the full headline stays on the site
        self.assertIn('data-plate', html)                      # a picture fills the card: the field shows only on a window cover
        self.assertIn('data-lockup', html)
        self.assertNotIn('class="win"', html)
        self.assertIn('class="tab"', html)

    def test_the_cover_sets_the_cover_headline_on_the_field_in_a_window(self):
        s = story(self.tmp.name, _frame="window")
        html = FL.html(s, "photo")
        self.assertIn(COVER_LINE, html)
        self.assertIn(T.FIELD, html)
        self.assertIn('class="win"', html)

    def test_without_a_cover_field_the_full_headline_is_set(self):
        html = FL.html(story(self.tmp.name, cover=""), "photo")
        self.assertIn("amended suit accuses OpenAI", html)

    def test_the_subjects_logo_stands_bare_unless_the_photo_shows_its_sign(self):
        # the Amazon and Morgan Stanley covers (2 Dec): a photo of the company's own sign says the name, so no logo repeats it.
        # The window shows the logo with any other photo; the plate only with a photo that is the company's own (its name in
        # the file's name), or a person's: two logos over one building said it was both companies' (Tencent, 2 Dec)
        logo = Path(self.tmp.name) / "logo-apple.svg"
        logo.write_text('<svg xmlns="http://www.w3.org/2000/svg" width="40" height="40"><circle cx="20" cy="20" r="18" fill="#c8102e"/></svg>')
        s = story(self.tmp.name)
        s["_assets"].update(logos=[logo.as_uri()], logo_names=["Apple"], logo_meta=[{"name": "Apple"}])
        for file_, plate, window in (("Cupertino campus.jpg", False, True), ("Apple Infinite Loop.jpg", True, True), ("Apple store sign.jpg", False, False)):
            s["_assets"]["file"] = file_
            for frame, want in (("plate", plate), ("window", window)):
                s["_frame"] = frame
                html = FL.html(s, "photo")
                self.assertEqual("data-logo" in html, want, (file_, frame))
                self.assertNotIn("border-radius", html, (file_, frame))        # no box or tile round it

    def test_a_logo_that_is_the_name_in_dark_letters_is_left_off_a_plate_whose_headline_says_the_name(self):
        # Morgan Stanley, 2 Dec 2026: the firm's black wordmark on a paper label over its tower, under a headline that opens
        # with its name. The third panel read it as the name a third time. A logo with a colour of its own stays
        dark, red, pale = (Path(self.tmp.name) / f"logo-{n}.svg" for n in ("dark", "red", "pale"))
        dark.write_text('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 200 40"><rect width="200" height="40"/></svg>')
        red.write_text('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 200 40"><rect width="200" height="40" fill="#c8102e"/></svg>')
        pale.write_text('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 200 40"><rect width="200" height="40" fill="#fff"/></svg>')
        self.assertEqual([T.logo_look(f.as_uri()) for f in (dark, red, pale)], ["plain", "colour", "light"])
        s = story(self.tmp.name, _frame="plate")
        for f, named, want in ((dark, True, False), (red, True, True), (dark, False, True), (pale, False, False), (pale, True, False)):
            s["_assets"].update(logos=[f.as_uri()], logo_names=["Apple"], logo_meta=[{"name": "Apple"}])
            s["cover"] = "Apple says OpenAI took at least 481 trade secrets" if named else "Suit says OpenAI took at least 481 trade secrets"
            self.assertEqual("data-logo" in FL.html(s, "photo"), want, (f.name, named))
        # a pale mark does not show on paper: it is left off the paper cover too (a logo is never recoloured)
        s["_frame"] = "window"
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
        # the cover with a window stands on the field like the slides; a plate cover is the photo itself
        window = dict(s, _frame="window")
        for page in (FL.html(window, "photo"), T.detail(s, "Apple filed on Monday.", ["Reuters"]), T.sources_slide(s, ["Reuters", "CNA"])):
            self.assertIn(T.FIELD, page)
            self.assertIn('class="tab"', page)
            self.assertNotIn("gradient", page)
        self.assertIn('class="tab"', FL.html(s, "photo"))

    def test_a_wide_photo_of_a_company_sign_is_shown_whole_not_cropped_through_its_sign(self):
        s = story(self.tmp.name)
        s["_assets"]["file"] = "Verizon store sign.jpg"          # a photo of lettering (gate.LETTERING): never a plate over it
        self.assertEqual(cards.framing(s, "photo"), "window")
        html = cards.cover(s, "photo")
        win = re.search(r'<div class="win" style="left:(\d+)px;top:(\d+)px;width:(\d+)px;height:(\d+)px"><img data-photo[^>]*data-lettering', html)
        self.assertIsNotNone(win, "a photo of lettering is marked for the gate")
        w, h = int(win.group(3)), int(win.group(4))
        self.assertEqual(h, round(w / (1400 / 900)))            # the window takes the photo's own shape: no side cut
        self.assertEqual(int(win.group(2)), cards.TOP)          # it hangs under the tab, and the line runs under it
        self.assertIn(f'<div class="rule" data-bleed style="top:{cards.TOP + h}px"></div>', html)

    def test_a_photo_of_something_else_fills_the_zone(self):
        s = story(self.tmp.name, _frame="window")
        html = cards.cover(s, "photo")       # "Apple Infinite Loop.jpg": no lettering
        self.assertNotIn("data-lettering", html)
        self.assertIn(f"height:{cards.LINE_PIC - cards.TOP}px", html)

    def test_a_photo_of_something_else_fills_the_whole_card(self):
        html = cards.cover(story(self.tmp.name), "photo")
        self.assertNotIn("data-lettering", html)
        self.assertIn(f'<div class="fill" style="left:0px;top:0;width:{cards.W}px;height:{cards.H}px">', html)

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
        for needle in (T.FIELD, COVER_LINE, 'class="tab"', "rule"):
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

    def test_a_person_the_headline_does_not_name_is_named_on_a_label(self):
        fx = Path(__file__).parent / "fixtures" / "photos" / "portrait-clear.jpg"
        a = {"photo": fx.as_uri(), "file": "Kristen Michal in 2024.jpg", "kind": "person", "credit": "Photo: x, CC BY 2.0"}
        s = {"headline": "Estonia closes its Friendship Bridge border crossing with Russia", "person": "Kristen Michal",
             "dek": "Prime Minister Kristen Michal said so.", "_assets": a, "_frame": "plate"}
        html = cards.cover(s, "photo")
        self.assertRegex(html, r'<div class="who c-chips" data-text style="[^"]*">Kristen Michal</div>')
        self.assertNotIn("<b>", html)
        s["headline"] = "Estonia's Michal says other countries could close borders"
        self.assertNotIn('class="who', cards.cover(s, "photo"))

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
            # one logo, the story's own company (main's rule 2e): Maxell is named in type only, whatever the headline says
            self.assertEqual(T.card_logos(s, s["_assets"]), [(paths[0], "Samsung")])
            self.assertEqual(cards.cover(s, "type").count("data-logo"), 1)
            self.assertEqual(T.logo_hash(paths[0]), T.logo_hash(paths[1]))
            self.assertNotEqual(T.logo_hash(paths[0]), T.logo_hash(paths[2]))


if __name__ == "__main__":
    unittest.main()
