"""The cover system (full-bleed, no v3): the cover headline, a photo that fills the card under a black fade (a photo too small
to fill it stands sharp on black, a photo of lettering is shown whole), a photo of a sign never cropped through its lettering,
a credit that keeps every licence part on one line, one logo per company."""
import re
import shutil
import subprocess
import tempfile
import unittest
from unittest import mock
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
        self.assertIn('data-lockup', html)                     # the photo fills the card under a black fade (render 5): no plate, no tab
        self.assertNotIn('data-plate', html)
        self.assertNotIn('class="win"', html)
        self.assertIn('class="fdmark', html)
        self.assertIn('Libre Franklin', html)
        self.assertNotIn('class="tab"', html)

    def test_a_photo_too_small_to_fill_the_card_stands_sharp_on_the_field_with_the_cover_headline(self):
        s = story(self.tmp.name, _frame="window")
        html = FL.html(s, "photo")
        self.assertIn(COVER_LINE, html)
        self.assertIn(T.FIELD, html)
        self.assertIn("data-ground", html)                     # the photo's own blurred colours behind it, on the black field
        self.assertIn("data-photo", html)
        for old in ('class="win"', 'class="tab"', "data-plate"):
            self.assertNotIn(old, html)

    def test_without_a_cover_field_the_full_headline_is_set(self):
        html = FL.html(story(self.tmp.name, cover=""), "photo")
        self.assertIn("amended suit accuses OpenAI", html)

    def test_the_subjects_logo_stands_bare_unless_the_photo_shows_its_sign(self):
        # the Amazon and Morgan Stanley covers (2 Dec): a photo of the company's own sign says the name, so no logo repeats it.
        # Only a photo that fills the card carries the logo, and then only a photo that is the company's own (its name in the
        # file's name), or a person's: two logos over one building said it was both companies' (Tencent, 2 Dec). A photo drawn
        # small or whole has none
        logo = Path(self.tmp.name) / "logo-apple.svg"
        logo.write_text('<svg xmlns="http://www.w3.org/2000/svg" width="40" height="40"><circle cx="20" cy="20" r="18" fill="#c8102e"/></svg>')
        s = story(self.tmp.name)
        s["_assets"].update(logos=[logo.as_uri()], logo_names=["Apple"], logo_meta=[{"name": "Apple"}])
        for file_, plate in (("Cupertino campus.jpg", False), ("Apple Infinite Loop.jpg", True), ("Apple store sign.jpg", False)):
            s["_assets"]["file"] = file_
            for frame, want in (("plate", plate), ("window", False), ("whole", False)):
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
        for f, named, want in ((dark, True, False), (red, True, True), (dark, False, True), (pale, False, True), (pale, True, True)):   # a pale mark stands on the photo (render 5 sets it on a pool)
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
        # every card, the photo cover included, stands on the one black field with the same wordmark and no tab
        for page in (FL.html(s, "photo"), FL.html(dict(s, _frame="window"), "photo"), T.detail(s, "Apple filed on Monday.", ["Reuters"])):
            self.assertIn(T.FIELD, page)
            self.assertIn("boardread.", page)
            self.assertNotIn('class="tab"', page)
            self.assertNotIn("border-radius", page)

    def test_a_wide_photo_of_a_company_sign_is_shown_whole_not_cropped_through_its_sign(self):
        s = story(self.tmp.name)
        s["_assets"]["file"] = "Verizon store sign.jpg"          # a photo of lettering (gate.LETTERING): never a fade over it
        self.assertEqual(cards.framing(s, "photo"), "whole")
        html = cards.cover(s, "photo")
        img = re.search(r'<img data-photo[^>]*data-lettering[^>]*style="position:absolute;left:(\d+)px;top:([\d.]+)px;width:(\d+)px;height:(\d+)px"', html)
        self.assertIsNotNone(img, "a photo of lettering is marked for the gate")
        w, h = int(img.group(3)), int(img.group(4))
        self.assertEqual((int(img.group(1)), w), (0, cards.W))
        self.assertEqual(h, round(w / (1400 / 900)))            # the photo keeps its own shape: no side cut
        self.assertNotIn("object-fit", img.group(0))
        self.assertNotIn("c-grad", html)                        # no fade over it

    def test_a_photo_too_small_to_fill_is_drawn_sharp_over_its_own_blurred_colours(self):
        s = story(self.tmp.name, _frame="window")
        html = cards.cover(s, "photo")       # "Apple Infinite Loop.jpg": no lettering
        self.assertNotIn("data-lettering", html)
        self.assertIn("data-ground", html)
        width = int(re.search(r"width:(\d+)px;height:auto", html).group(1))
        self.assertGreater(width, cards.W)                      # drawn taller than the card's width alone allows, its sides cropped
        self.assertLessEqual(width, round(1400 * cards.MAX_UPSCALE))   # and never past its pixels

    def test_a_photo_of_something_else_fills_the_whole_card(self):
        html = cards.cover(story(self.tmp.name), "photo")
        self.assertNotIn("data-lettering", html)
        self.assertIn(f'<div class="fill" style="left:0px;top:0;width:{cards.W}px;height:{cards.H}px">', html)

    def test_the_credit_keeps_every_licence_part_and_the_archive_wording(self):
        line = FL.compact_credit([("", {"credit": "Photo: Almondox, CC BY 3.0, via Wikimedia Commons"})])
        self.assertEqual(line, "Archive photo from before this event. Almondox, CC BY 3.0, Wikimedia Commons. Edited")
        self.assertLessEqual(len(line), 90)
        pd = FL.compact_credit([("", {"credit": "Photo: US Navy, Public domain, via Wikimedia Commons"})])
        self.assertTrue(pd.startswith("Archive photo from before this event."))
        self.assertNotIn("Edited", pd)                          # only a CC BY credit says it (entities.edited)

    def test_the_photo_free_cover_is_type_on_the_same_field(self):
        s = story(self.tmp.name)
        s["_assets"] = dict(s["_assets"], photo="", file="", kind="")
        html = cards.cover(s, "type")
        for needle in (T.FIELD, COVER_LINE, "fdmark"):
            self.assertIn(needle, html)
        self.assertNotIn('class="tab"', html)
        self.assertNotIn("<img data-photo", html)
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
        self.assertRegex(html, r'<div class="fdtop c-meta" data-text>News · Kristen Michal</div>')   # the name sits in the grey label
        self.assertNotIn("<b>", html)
        s["headline"] = "Estonia's Michal says other countries could close borders"
        self.assertNotIn("Kristen Michal</div>", cards.cover(s, "photo"))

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


def _alpha_png(path, rows):
    """A 96 x 96 RGBA PNG whose alpha is opaque on the (left, right) span given for each row (None: clear)."""
    import struct
    import zlib
    raw = b""
    for r in rows:
        raw += b"\x00" + b"".join(b"\xff\xff\xff\xff" if r and r[0] <= x < r[1] else b"\x00\x00\x00\x00" for x in range(96))
    def chunk(tag, data):
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data))
    Path(path).write_bytes(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", 96, 96, 8, 6, 0, 0, 0))
                           + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b""))


@unittest.skipUnless(shutil.which("ffmpeg"), "needs ffmpeg")
class SceneLogo(unittest.TestCase):
    def test_the_head_is_read_from_the_silhouette_and_the_room_beside_it_from_its_rows(self):
        from aidaily import cutout
        with tempfile.TemporaryDirectory() as tmp:
            png = Path(tmp) / "cut.png"
            # head 30 px wide (x 33 to 63) over rows 6 to 39, then shoulders 80 px wide (x 8 to 88)
            _alpha_png(png, [None] * 6 + [(33, 63)] * 34 + [(8, 88)] * 56)
            top, shoulder, left, right = cutout.head_box(png)
            self.assertAlmostEqual(top, 6 / 96, places=2)
            self.assertAlmostEqual(shoulder, 40 / 96, delta=0.04)
            self.assertAlmostEqual(left, 33 / 96, places=2)
            self.assertAlmostEqual(right, 63 / 96, places=2)
            ext = cutout.row_extent(png, 0.1, 0.3)
            self.assertAlmostEqual(ext[0], 33 / 96, places=2)
            self.assertIsNone(cutout.row_extent(png, 0.0, 0.03))

    def test_every_logo_carries_its_credit(self):
        meta = lambda lic: {"logo_meta": [{"name": "Nvidia", "licence": lic, "creator": "Nvidia"}]}  # noqa: E731
        self.assertEqual(cards._logo_credit(meta("Apache License 2.0"), "Nvidia"), "Logo: Nvidia, Apache 2.0")
        self.assertEqual(cards._logo_credit(meta("Apache License 2.0"), "Nvidia", True), "Logo: Nvidia, Apache 2.0, edited")
        self.assertEqual(cards._logo_credit(meta("Public domain"), "Nvidia"), "Logo: Nvidia, public domain")   # every logo is credited
        self.assertEqual(cards._logo_credit({"logo_meta": [{"name": "TikTok", "licence": "Public domain", "creator": "ByteDance Ltd"}]}, "TikTok"), "Logo: TikTok, public domain")

    def test_the_logo_licence_gate_takes_apache_and_cc_by_but_not_sharealike(self):
        from aidaily import entities, photometa
        for lic, ok in (("Apache License 2.0", True), ("CC BY 4.0", True), ("MIT License", True), ("BSD-3-Clause", True),
                        ("CC BY-SA 4.0", False), ("CC BY-NC 4.0", False), ("GPL", False)):
            self.assertEqual(bool(entities.FREE_LOGO_LICENCE.match(lic)), ok, lic)
        good = {"logo_names": ["Nvidia"], "headlines": ["Nvidia launches a chip"],
                "logo_meta": [{"name": "Nvidia", "source": "free-licence", "licence": "Apache License 2.0", "source_url": "https://commons.wikimedia.org/wiki/File:x.svg"}]}
        self.assertEqual(photometa.logo_problems(good), [])
        bad = dict(good, logo_meta=[dict(good["logo_meta"][0], licence="CC BY-SA 4.0")])
        self.assertTrue(photometa.logo_problems(bad))



class PhotoOfThePerson(unittest.TestCase):
    """A post keeps its stored photo, and a person-kind photo must show the post's person (2026-12-07-1005-2 carried Putin's)."""

    def test_the_title_or_the_depicts_statement_decides_who_a_photo_shows(self):
        from aidaily import entities
        with mock.patch.object(entities, "_depicted_humans", return_value=[]):
            self.assertTrue(entities.photo_is_of("Official Portrait of CIA Director John Ratcliffe.webp", "John Ratcliffe"))
            self.assertIsNone(entities.photo_is_of("IMG_1234.jpg", "John Ratcliffe"))
        with mock.patch.object(entities, "_depicted_humans", return_value=["Vladimir Putin"]):
            self.assertFalse(entities.photo_is_of("Vladimir Putin (08-03-2024).jpg", "John Ratcliffe"))
            self.assertTrue(entities.photo_is_of("Vladimir Putin (08-03-2024).jpg", "Vladimir Putin"))
        with mock.patch.object(entities, "_depicted_humans", return_value=["John Ratcliffe"]):
            self.assertTrue(entities.photo_is_of("IMG_1234.jpg", "John Ratcliffe"))

    def test_a_post_keeps_its_stored_photo_and_never_asks_the_picker(self):
        from aidaily import entities
        s = {"headline": "CIA's Ratcliffe says Putin unlikely to consider peace", "person": "John Ratcliffe", "photo_kind": "person",
             "photo_file": "Official Portrait of CIA Director John Ratcliffe.webp"}
        with mock.patch.object(entities, "stored_photo", return_value=(Path("/x/p.jpg"), "Photo: CIA, Public domain")), \
                mock.patch.object(T, "pick_photo", side_effect=AssertionError("the picker was asked")), \
                mock.patch.object(entities, "logo", return_value=None), mock.patch.object(entities, "_depicted_humans", return_value=[]):
            a = T.assets(s)
        self.assertEqual((a["file"], a["kind"]), (s["photo_file"], "person"))

    def test_a_stored_photo_of_someone_else_is_refused_and_the_picker_takes_over(self):
        from aidaily import entities
        s = {"headline": "CIA's Ratcliffe says Putin unlikely to consider peace", "person": "John Ratcliffe", "photo_kind": "person",
             "photo_file": "Vladimir Putin (08-03-2024).jpg"}
        picked = (Path("/x/q.jpg"), "Photo: CIA, Public domain", "Official Portrait of CIA Director John Ratcliffe.webp", "person", "")
        with mock.patch.object(entities, "stored_photo", side_effect=AssertionError("Putin's photo was fetched")), \
                mock.patch.object(T, "pick_photo", return_value=picked), \
                mock.patch.object(entities, "logo", return_value=None), mock.patch.object(entities, "_depicted_humans", return_value=["Vladimir Putin"]):
            a = T.assets(s)
        self.assertEqual(a["file"], picked[2])


class WhiteVariant(unittest.TestCase):
    def test_the_root_fill_goes_white_and_the_colours_a_mark_names_stay(self):
        with tempfile.TemporaryDirectory() as tmp:
            svg = Path(tmp) / "logo.svg"
            svg.write_text('<svg xmlns="http://www.w3.org/2000/svg" fill="#000" viewBox="0 0 10 10"><path d="M0 0h5v5z"/><path fill="#FF004F" d="M5 5h5v5z"/><path style="fill:black" d="M2 2h1v1z"/></svg>')
            out = Path(cards._white_variant(svg.as_uri()).removeprefix("file://"))
            text = out.read_text()
            self.assertIn('<svg fill="#ffffff"', text)
            self.assertNotIn('fill="#000"', text)
            self.assertIn('fill="#FF004F"', text)
            self.assertIn("fill:#ffffff", text)                     # a part that names black itself goes white too
            self.assertNotIn("fill:black", text)
            png = Path(tmp) / "logo.png"
            png.write_bytes(b"x")
            self.assertEqual(cards._white_variant(png.as_uri()), png.as_uri())   # a raster is whitened by a filter instead


class LogosReadOnBlack(unittest.TestCase):
    """Amazon's letters (#171d27) stood on the black slide as they were and "amazon" was an orange arrow (11 Dec 2026)."""

    def drawn(self, body, name="logo.svg"):
        with tempfile.TemporaryDirectory() as tmp:
            svg = Path(tmp) / name
            svg.write_text(f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 10 10">{body}</svg>')
            uri, css = cards.logo_on_black(svg.as_uri())
            self.assertEqual(css, "")
            return Path(uri.removeprefix("file://")).read_text()

    def test_letters_too_dark_for_black_go_white_and_bright_colours_stay(self):
        for dark in ('fill="#171d27"', 'style="fill:#192830"', "fill='#1428a0'", 'fill="#00f"', 'style="fill:rgb(31, 31, 30)"', 'fill="navy"'):
            text = self.drawn(f'<path {dark} d="M0 0h5v5z"/><path fill="#ff6201" d="M5 5h5v5z"/>')
            fills = [cards._rgb(m.group(2)) for m in cards._FILL.finditer(text)]
            self.assertTrue(all(cards._contrast_on_black(c) >= 3 for c in fills), (dark, text))
            self.assertIn("#ff6201", text)

    def test_dark_letters_beside_a_pale_symbol_are_turned_too(self):
        text = self.drawn('<path fill="#111111" d="M0 0h5v5z"/><path fill="#222222" d="M0 0h5v5z"/><path fill="#ffe9a0" d="M5 5h5v5z"/>'
                          '<!-- #ffffff #ffffff #ffffff #ffffff -->')
        self.assertNotIn("#111111", text)

    def test_a_white_detail_in_a_dark_shape_goes_black_and_a_white_mark_on_a_dark_plate_stays(self):
        keyhole = self.drawn('<path fill="#1A285F" d="M0 0h9v9z"/><path fill="#1A285F" d="M0 0h1v1z"/><path fill="white" d="M2 2h1v1z"/>')
        self.assertIn('fill="#000000" d="M2 2', keyhole)
        plate = self.drawn('<path fill="#11113a" d="M0 0h9v9z"/><path fill="#ffffff" d="M2 2h1v1z"/>')
        self.assertIn("#11113a", plate)

    def test_a_raster_plate_is_not_whitened_into_a_blank_square(self):
        import subprocess
        with tempfile.TemporaryDirectory() as tmp:
            png = Path(tmp) / "logo.png"
            subprocess.run(["ffmpeg", "-loglevel", "error", "-f", "lavfi", "-i", "color=0x1d70b8:s=96x96,drawbox=30:30:30:30:white:fill,format=rgba",
                            "-frames:v", "1", str(png)], check=True)
            for uri, css in (cards.logo_on_black(png.as_uri()), cards.flat_white(png.as_uri())):
                self.assertNotIn("brightness(0)", css)
                opaque, pale, dark = cards._raster_shares(uri.removeprefix("file://"))
                self.assertTrue(0.02 < pale < 0.3, pale)

    def test_a_story_flattens_a_plain_mark_and_keeps_one_with_white_details(self):
        with tempfile.TemporaryDirectory() as tmp:
            plain, hsbc = Path(tmp) / "a.svg", Path(tmp) / "b.svg"
            plain.write_text('<svg viewBox="0 0 9 9"><path fill="#e31019" d="M0 0h5v5z"/></svg>')
            hsbc.write_text('<svg viewBox="0 0 9 9"><path fill="#db0011" d="M0 0h5v5z"/><path fill="#ffffff" d="M1 1h2v2z"/></svg>')
            self.assertIn("invert(1)", cards.flat_white(plain.as_uri())[1])
            self.assertNotIn("invert(1)", cards.flat_white(hsbc.as_uri())[1])


class CutoutCache(unittest.TestCase):
    """Cut-outs are made on a Mac (Vision) and used wherever the cover is drawn: a cut-out in the cache is found by the photo's bytes."""

    def test_a_cut_out_in_the_cache_is_used_without_a_tool_and_a_photo_without_one_gets_none(self):
        from aidaily import cutout, desk
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(cutout, "_cache", return_value=Path(tmp)), \
                mock.patch.object(cutout, "_tool", return_value=None), mock.patch.object(desk, "growth", return_value=True), \
                mock.patch.object(cutout, "coverage", return_value=0.5):
            ph = photo(400, 500, tmp)
            self.assertIsNone(cutout.make(ph))                      # no cut-out and no tool
            cutout.name_for(ph).write_bytes(b"png")
            (Path(tmp) / "cut-other.png").write_bytes(b"x")
            self.assertEqual(cutout.make(ph), cutout.name_for(ph))  # found by the photo's own bytes
            other = Path(tmp) / "other.jpg"
            other.write_bytes(b"another photo")
            self.assertIsNone(cutout.make(other))

    def test_the_switch_off_means_no_cut_out_whatever_the_cache_holds(self):
        from aidaily import cutout, desk
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(cutout, "_cache", return_value=Path(tmp)), \
                mock.patch.object(desk, "growth", return_value=False):
            ph = photo(400, 500, tmp)
            cutout.name_for(ph).write_bytes(b"png")
            self.assertIsNone(cutout.make(ph))


class LogoOnPremises(unittest.TestCase):
    """The company's own building carries its sign: no logo beside it (Costco's store, Amazon's campus, owner 11 Dec 2026)."""

    def test_premises_named_for_the_company_carry_no_logo_and_its_product_does(self):
        self.assertTrue(all(cards.PREMISES.search(f) for f in ("Costco Exterior.jpg", "Amazon Hyderabad Campus.jpg", "Acme plant.jpg")))
        self.assertFalse(any(cards.PREMISES.search(f) for f in ("Tesla Model 3.jpg", "Acme rocket on its pad.jpg")))


class LogoVariant(unittest.TestCase):
    """The variant of a logo is chosen from the wall behind it: no pool, no box, no shadow (owner, 7 Dec 2026)."""

    def logo_html(self, svg, wall):
        with tempfile.TemporaryDirectory() as tmp:
            logo = Path(tmp) / "mark.svg"
            logo.write_text(svg)
            ph = photo(1400, 900, tmp)
            a = {"photo": ph.as_uri(), "file": "Acme rocket on its pad.jpg", "kind": "company", "credit": "Photo: x, CC0", "logos": [logo.as_uri()],
                 "logo_names": ["Acme"], "logo_meta": [{"name": "Acme", "licence": "Public domain"}]}
            s = {"headline": "A new plant opens in Arizona", "company": "Acme", "topic": "Business", "_assets": a}
            with mock.patch.object(cards, "_luma_under", return_value=wall):
                html = cards._scene_logo(s, a, "A new plant opens in Arizona", "50% 50%", None)[0]
            src = re.search(r'data-logo src="file://([^"]+)"', html).group(1)
            return html, Path(src.replace("%20", " ")).read_text()

    def test_a_pale_mark_on_a_light_wall_is_drawn_dark_and_a_dark_mark_on_a_dark_wall_white(self):
        pale = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 200 40"><rect width="200" height="40" fill="#fff"/><path fill="#ff004f" d="M0 0h9v9z"/></svg>'
        dark = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 200 40"><rect width="200" height="40" style="fill:black"/></svg>'
        html, svg = self.logo_html(pale, 0.9)
        self.assertIn('fill="#000000"', svg)
        self.assertIn('fill="#ff004f"', svg)                       # the colour the mark names stays
        html, svg = self.logo_html(dark, 0.05)
        self.assertIn("fill:#ffffff", svg)
        for page in (html,):
            for never in ("radial-gradient", "drop-shadow", "box-shadow", "border-radius"):
                self.assertNotIn(never, page)

    def test_a_mark_that_already_contrasts_with_its_wall_is_left_alone(self):
        dark = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 200 40"><rect width="200" height="40" style="fill:black"/></svg>'
        _, svg = self.logo_html(dark, 0.9)
        self.assertIn("fill:black", svg)


class CreditsAndPortraits(unittest.TestCase):
    def test_an_address_after_the_author_is_not_printed(self):
        from aidaily import entities
        self.assertEqual(entities.clean_credit("Photo: Senate Democrats https://www.flickr.com/photos/sdmc/, CC BY 2.0, via Wikimedia Commons"),
                         "Photo: Senate Democrats, CC BY 2.0, via Wikimedia Commons")
        self.assertEqual(entities.clean_credit("Photo: Jane Doe (https://example.org/jane), CC BY 4.0"), "Photo: Jane Doe, CC BY 4.0")
        # an address alone is still named by its site
        self.assertEqual(entities.clean_credit("Photo: http://www.president.gov.ua/, CC BY 4.0"), "Photo: president.gov.ua, CC BY 4.0")

    def test_without_a_role_entity_the_full_name_finds_official_portraits_first(self):
        from aidaily import entities
        hits = [{"title": "File:" + n} for n in ("John Ratcliffe observing strikes (cropped).jpg", "John Ratcliffe Portrait 114thCong2.jpg",
                                                 "Official Portrait of CIA Director John Ratcliffe.webp", "John Ratcliffe official photo.jpg",
                                                 "Vladimir Putin official portrait.jpg", "John Ratcliffe with Putin portrait.jpg")]
        with mock.patch.object(entities, "_get", return_value={"query": {"search": hits}}), mock.patch.object(entities, "_commons_info", return_value={}):
            got = entities.official_files("John Ratcliffe")
        self.assertEqual(got[:2], ["John Ratcliffe official photo.jpg", "Official Portrait of CIA Director John Ratcliffe.webp"])
        self.assertNotIn("Vladimir Putin official portrait.jpg", got)           # the whole name must be in the title
        self.assertNotIn("John Ratcliffe observing strikes (cropped).jpg", got)  # not a portrait


class CoverLineKeepsMeaning(unittest.TestCase):
    HEAD = "NYT says TikTok's $300 million settlement funded Trump's D.C. projects"
    COVER = "NYT says TikTok's $300 million funded D.C. projects"

    def test_a_cover_line_that_drops_the_person_or_the_nature_of_the_money_gives_way_to_the_full_headline(self):
        story = {"headline": self.HEAD, "cover": self.COVER, "person": "Donald Trump"}
        self.assertEqual(T.cover_title(story), self.HEAD)
        self.assertEqual(T.cover_title(dict(story, person="")), self.HEAD)          # "settlement" alone is enough
        only_person = {"headline": "Trump's team met Putin in Geneva", "cover": "Team met Putin in Geneva", "person": "Donald Trump"}
        self.assertEqual(T.cover_title(only_person), only_person["headline"])

    def test_a_cover_line_that_keeps_both_stands(self):
        story = {"headline": "Attorney General Blanche says DOJ has no evidence Nvidia or Huang broke law",
                 "cover": "Blanche says no evidence Nvidia or Huang broke law", "person": "Jensen Huang"}
        self.assertEqual(T.cover_title(story), story["cover"])
        kept = {"headline": self.HEAD, "cover": "NYT: TikTok's $300 million settlement funded Trump's D.C. projects", "person": "Donald Trump"}
        self.assertEqual(T.cover_title(kept), kept["cover"])


class CurrentRolePortrait(unittest.TestCase):
    HITS = [{"title": "File:" + n} for n in ("John Ratcliffe official photo.jpg", "Official Portrait of CIA Director John Ratcliffe.webp",
                                             "John Ratcliffe Portrait 114thCong2.jpg", "Official portrait of CIA Director John Ratcliffe (2026).jpg")]
    META = {
        "John Ratcliffe official photo.jpg": {"ImageDescription": "John Ratcliffe official photo", "Artist": "Office of the Director of Intelligence",
                                              "Credit": "https://www.odni.gov/files/images/headshots/DNI_John_Ratcliffe.jpg"},
        "Official Portrait of CIA Director John Ratcliffe.webp": {"ImageDescription": "Official portrait of CIA Director John Ratcliffe (Note: The CIA published his official "
                                                                  "portrait using his old portrait as Director of National Intelligence in 2020, then photoshopping the CIA's flag in the background)",
                                                                  "Artist": "CIA"},
        "John Ratcliffe Portrait 114thCong2.jpg": {"ImageDescription": "Portrait of US Rep. John Ratcliffe"},
        "Official portrait of CIA Director John Ratcliffe (2026).jpg": {"ImageDescription": "Official portrait of CIA Director John Ratcliffe", "Artist": "CIA"},
    }

    def offered(self, hits):
        from aidaily import entities
        info = lambda name, **kw: {"extmetadata": {k: {"value": v} for k, v in self.META.get(name, {}).items()}}   # noqa: E731
        with mock.patch.object(entities, "_get", return_value={"query": {"search": hits}}), mock.patch.object(entities, "_commons_info", side_effect=info):
            return entities.official_files("John Ratcliffe", "American CIA director")

    def test_a_photoshopped_composite_is_never_offered_and_a_former_office_portrait_only_for_a_cut_out(self):
        from aidaily import entities
        entities.FORMER_OFFICE.clear()
        # the CIA's "official portrait" is the 2020 DNI photo with the CIA flag edited in; the 2020 headshot has the ODNI seal behind it:
        # the picker offers the headshot last and marks it, so the cover stands it cut out on a dark field (and the picker refuses it
        # where no cut-out exists)
        self.assertEqual(self.offered(self.HITS[:3]), ["John Ratcliffe official photo.jpg", "John Ratcliffe Portrait 114thCong2.jpg"])
        self.assertEqual(entities.FORMER_OFFICE, {"John Ratcliffe official photo.jpg", "John Ratcliffe Portrait 114thCong2.jpg"})

    def test_a_genuine_portrait_of_the_current_office_is_the_only_one_offered(self):
        self.assertEqual(self.offered(self.HITS), ["Official portrait of CIA Director John Ratcliffe (2026).jpg"])

    def test_the_picker_refuses_a_file_whose_description_says_insignia_were_edited_in(self):
        from aidaily import entities
        self.assertTrue(entities.edited_composite({"extmetadata": {"ImageDescription": {"value": "then photoshopping the CIA's flag in the background"}}}))
        self.assertTrue(entities.edited_composite({"extmetadata": {"ImageDescription": {"value": "The seal was edited into the background"}}}))
        self.assertFalse(entities.edited_composite({"extmetadata": {"ImageDescription": {"value": "Official portrait; a flag stands behind him"}}}))

    def test_the_credit_prints_the_agency_by_its_name(self):
        from aidaily import entities
        self.assertEqual(entities.clean_credit("Photo: Office of the Director of Intelligence, Public domain, via Wikimedia Commons"),
                         "Photo: Office of the Director of National Intelligence, Public domain, via Wikimedia Commons")

    def test_a_stored_photo_of_something_else_gives_way_when_the_headline_names_the_person(self):
        from aidaily import entities
        s = {"headline": "NYT says TikTok's $300 million settlement funded Trump's D.C. projects", "cover": "NYT says TikTok's $300 million funded D.C. projects",
             "person": "Donald Trump", "company": "TikTok", "photo_kind": "company", "photo_file": "TikTok Headquarters.jpg"}
        picked = (Path("/x/t.jpg"), "Photo: x, Public domain", "Donald Trump official portrait.jpg", "person", "")
        with mock.patch.object(entities, "stored_photo", side_effect=AssertionError("the stored company photo was kept")), \
                mock.patch.object(T, "pick_photo", return_value=picked), mock.patch.object(entities, "logo", return_value=None):
            self.assertEqual(T.assets(s)["file"], picked[2])


class WordmarkAndFraming(unittest.TestCase):
    def test_a_photo_whose_head_reaches_the_wordmark_is_let_down_under_it(self):
        uri = "file:///x/p.jpg"
        with mock.patch.object(cards, "_path", return_value="/x/p.jpg"), mock.patch.object(cards.focus, "jpeg_size", return_value=(1000, 1350)):
            with mock.patch.object(cards.focus, "detect_face", return_value=(0.30, 0.04, 0.30)):   # a forehead at the card's top left
                self.assertFalse(cards._wordmark_clear(uri, "person", "50% 0%", 0))
                self.assertEqual(cards._headroom(uri, "person", "50% 0%"), cards.HEADROOMS[0] if cards._wordmark_clear(uri, "person", "50% 0%", cards.HEADROOMS[0]) else cards.HEADROOMS[-1])
            with mock.patch.object(cards.focus, "detect_face", return_value=(0.55, 0.40, 0.20)):   # a head lower down and to the right
                self.assertTrue(cards._wordmark_clear(uri, "person", "50% 0%", 0))
                self.assertEqual(cards._headroom(uri, "person", "50% 0%"), 0)

    def test_a_skin_blob_far_to_the_side_or_low_in_the_frame_is_not_a_head_for_placement(self):
        with mock.patch.object(cards, "_path", return_value="/x/p.jpg"), mock.patch.object(cards.focus, "jpeg_size", return_value=(1781, 2396)):
            with mock.patch.object(cards.focus, "detect_face", return_value=(0.85, 0.55, 0.22)):   # a helmeted player's arm
                self.assertIsNone(cards._head("file:///x/p.jpg"))
            with mock.patch.object(cards.focus, "detect_face", return_value=(0.5, 0.3, 0.3)):
                self.assertIsNotNone(cards._head("file:///x/p.jpg"))


class DerivativeLicence(unittest.TestCase):
    def info(self, lic):
        return {"extmetadata": {"LicenseShortName": {"value": lic}, "Artist": {"value": "Gage Skidmore"}, "ImageDescription": {"value": "Donald Trump speaking"}}}

    def test_a_crop_of_a_sharealike_file_is_refused_whatever_it_says_itself(self):
        from aidaily import entities
        crop, parent = "Donald Trump (29273256122) - Cropped.jpg", "Donald Trump (29273256122).jpg"
        self.assertEqual(entities.parent_files(crop, self.info("CC BY 2.5")), [parent])
        infos = {crop: self.info("CC BY 2.5"), parent: self.info("CC BY-SA 2.0")}
        with mock.patch.object(entities, "_commons_info", side_effect=lambda f, **k: infos[f]):
            self.assertTrue(entities.derivative_blocked(crop, infos[crop]))
        infos[parent] = self.info("CC BY 2.0")
        with mock.patch.object(entities, "_commons_info", side_effect=lambda f, **k: infos[f]):
            self.assertFalse(entities.derivative_blocked(crop, infos[crop]))      # a free parent: the crop stands
        self.assertEqual(entities.parent_files("Carson Schwesinger 2025 Browns Camp (cropped).jpg", {}), ["Carson Schwesinger 2025 Browns Camp.jpg"])
        self.assertEqual(entities.parent_files("Donald Trump official portrait.jpg", {}), [])

    def test_the_isolation_helper_names_a_crowd_by_its_title_and_shape(self):
        from aidaily import cutout
        self.assertTrue(cutout.is_crowd("CIA Director John Ratcliffe listens during a meeting (1).jpg", (3000, 2000)))
        self.assertFalse(cutout.is_crowd("John Ratcliffe official photo.jpg", (1440, 1800)))
        self.assertFalse(cutout.is_crowd("Official portrait of a minister.jpg", (3000, 2000)))


class EditedCredit(unittest.TestCase):
    """A photo set on a dark field with its subject cut out, or let down under the wordmark, is edited: the credit says ", edited"."""

    def credit(self, tmp, **patches):
        s = story(tmp, person="John Ratcliffe")
        s["_assets"].update(kind="person", file="John Ratcliffe official photo.jpg", credit="Photo: ODNI, Public domain, via Wikimedia Commons")
        from aidaily import entities
        with mock.patch.object(cards, "_headroom", return_value=patches.get("lowered", 0)), mock.patch.object(entities, "FORMER_OFFICE", patches.get("former", set())):
            html = cards.cover(s, "photo")
        return re.search(r"data-credit>(.*?)</div>", html).group(1)

    def test_a_plain_photo_carries_no_edit_note_and_a_lowered_one_does(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertNotIn("edited", self.credit(tmp).lower())
            self.assertTrue(self.credit(tmp, lowered=112).endswith("via Wikimedia Commons, edited"))

    def test_a_cut_out_on_a_dark_field_says_edited_once(self):
        from aidaily import cutout, entities
        with tempfile.TemporaryDirectory() as tmp:
            cut = Path(tmp) / "cut.png"
            cut.write_bytes(b"png")
            with mock.patch.object(cutout, "make", return_value=cut):
                got = self.credit(tmp, former={"John Ratcliffe official photo.jpg"})
            self.assertTrue(got.endswith("via Wikimedia Commons, edited"), got)
            self.assertEqual(got.lower().count("edited"), 1)


@unittest.skipUnless(shutil.which("ffmpeg"), "needs ffmpeg")
class CropsAndEdges(unittest.TestCase):
    def test_a_silhouette_that_meets_the_top_or_the_head_rows_of_a_side_is_a_cropped_head(self):
        from aidaily import cutout
        with tempfile.TemporaryDirectory() as tmp:
            whole, topped, sided = (Path(tmp) / n for n in ("whole.png", "topped.png", "sided.png"))
            head = [(33, 63)] * 34
            _alpha_png(whole, [None] * 6 + head + [(8, 88)] * 56)             # a head with room above, shoulders to the sides
            _alpha_png(topped, [(33, 63)] * 40 + [(8, 88)] * 56)              # the crown runs off the top
            _alpha_png(sided, [None] * 6 + [(0, 63)] * 34 + [(8, 88)] * 56)   # the head meets the left edge
            self.assertFalse(cutout.touches_edge(whole))
            self.assertTrue(cutout.touches_edge(topped))
            self.assertTrue(cutout.touches_edge(sided))

    def test_a_crop_gives_way_to_its_allowed_parent_when_a_cut_out_can_be_had(self):
        from aidaily import cutout, entities
        crop, parent = "Official Presidential Portrait of President Donald J. Trump (2025) (3x4).jpg", "Official Presidential Portrait of President Donald J. Trump (2025).jpg"
        self.assertTrue(entities.is_crop(crop))
        self.assertFalse(entities.is_crop(parent))
        with mock.patch.object(cutout, "available", return_value=True), mock.patch.object(cutout, "make", return_value=None), \
                mock.patch.object(entities, "stored_photo", return_value=(Path("/x/parent.jpg"), "Photo: Torok, Public domain")):
            self.assertEqual(T.prefer_parent(Path("/x/crop.jpg"), "c", crop, "Donald Trump"), (Path("/x/parent.jpg"), "Photo: Torok, Public domain", parent))
        with mock.patch.object(cutout, "available", return_value=True), mock.patch.object(entities, "stored_photo", return_value=(None, "")):
            self.assertEqual(T.prefer_parent(Path("/x/crop.jpg"), "c", crop, "Donald Trump")[2], crop)       # the parent is not allowed: the crop stays
        with mock.patch.object(cutout, "available", return_value=False):
            self.assertEqual(T.prefer_parent(Path("/x/crop.jpg"), "c", crop, "Donald Trump")[2], crop)       # no cut-out to be had: nothing to fix
        plain = "Carson Schwesinger 2025 Browns Camp (cropped).jpg"
        with mock.patch.object(cutout, "available", return_value=True), mock.patch.object(cutout, "make", return_value=None), \
                mock.patch.object(entities, "stored_photo", return_value=(Path("/x/parent.jpg"), "c")):
            self.assertEqual(T.prefer_parent(Path("/x/c.jpg"), "c", plain, "Carson Schwesinger")[2], plain)    # a plain crop keeps its framing


class MatteEdgeIsDecontaminated(unittest.TestCase):
    """The cut-out's rim must not carry the background's colour: Ratcliffe's jacket edge had a red fringe from the flag behind him
    in the source photo. Checked on the real cut-out (made by the macOS tool, so absent, and skipped, where no Mac made it)."""
    def test_jacket_edge_is_not_red(self):
        from aidaily import cutout
        try:
            from PIL import Image
        except ImportError:
            self.skipTest("Pillow is not installed")
        photo = Path(cutout.ROOT) / "assets" / "cache" / "img-john-ratcliffe-official-photo-jpg.jpg"
        if not photo.exists() or not cutout.name_for(photo, stage=True).exists():
            self.skipTest("the Ratcliffe cut-out is made on a Mac and is not in this cache")
        im = Image.open(cutout.name_for(photo, stage=True)).convert("RGBA")   # the matte for a dark field: that is where the rim is cleaned
        w, h = im.size
        px = im.load()
        red_rim = rim = 0
        # the jacket: below the chin, outside the neck and collar (skin and a lapel pin are legitimately warm there)
        for y in range(int(h * 0.44), h):
            for x in list(range(0, int(w * 0.28))) + list(range(int(w * 0.73), w)):
                r, g, b, a = px[x, y]
                if a <= 40:
                    continue
                # an edge pixel: a transparent pixel within 5 px up, down, left or right
                if not any(0 <= x + dx < w and 0 <= y + dy < h and px[x + dx, y + dy][3] < 20
                           for dx, dy in ((5, 0), (-5, 0), (0, 5), (0, -5), (3, 0), (-3, 0), (0, 3), (0, -3))):
                    continue
                rim += 1
                if r - (g + b) / 2 > 30 and (r + g + b) / 3 < 110:
                    red_rim += 1
        self.assertGreater(rim, 500, "no edge was found: the check looks at the wrong place")
        self.assertLess(red_rim / rim, 0.005, f"{red_rim} of {rim} rim pixels on the jacket are still red-tinted")

    def test_version_changes_the_cache_name(self):
        """A cut-out made before the edge treatment must not be picked up: its name carries the matte version."""
        from aidaily import cutout
        with tempfile.TemporaryDirectory() as d:
            f = Path(d) / "p.jpg"
            f.write_bytes(b"abc")
            with mock.patch.object(cutout, "_cache", return_value=Path(d)):
                a = cutout.name_for(f)
                with mock.patch.object(cutout, "MATTE", "edge-old"):
                    self.assertNotEqual(a, cutout.name_for(f))

class MatteOnItsOwnPhoto(unittest.TestCase):
    """Over its own photo, in the same place and scale, the cut-out is Vision's soft matte: its edge blends into the same background
    and cannot be seen. (The eroded, decontaminated matte is for a subject set on a different background, and shows a rim over the
    photo: Huang's ear and hair got a grey-blue outline when it was used everywhere.) Checked on real cut-outs, which a Mac makes."""

    def _cut(self, name, stage=False):
        from aidaily import cutout
        photo = Path(cutout.ROOT) / "assets" / "cache" / name
        if not photo.exists() or not cutout.name_for(photo, stage=stage).exists():
            self.skipTest("this cut-out is made on a Mac and is not in this cache")
        return photo, cutout.name_for(photo, stage=stage)

    def test_same_photo_composite_has_no_visible_edge(self):
        try:
            from PIL import Image
        except ImportError:
            self.skipTest("Pillow is not installed")
        photo, cut = self._cut("img-jensen-huang-stanford-2026-04-30-008-cropped-jpg.jpg")
        base = Image.open(photo).convert("RGBA")
        top = Image.open(cut).convert("RGBA")
        self.assertEqual(base.size, top.size)
        comp = base.copy()
        comp.alpha_composite(top)
        w, h = base.size
        bp, cp, tp = base.load(), comp.load(), top.load()
        diff = n = 0
        for y in range(2, h - 2, 2):
            for x in range(2, w - 2, 2):
                a = tp[x, y][3]
                if 0 < a < 255 or (a in (0, 255) and any(0 < tp[x + dx, y + dy][3] < 255 for dx, dy in ((2, 0), (-2, 0), (0, 2), (0, -2)))):
                    n += 1
                    diff += sum(abs(bp[x, y][c] - cp[x, y][c]) for c in range(3)) / 3
        self.assertGreater(n, 500, "no matte boundary was found")
        self.assertLess(diff / n, 2.0, f"the soft matte over its own photo moves boundary pixels by {diff / n:.1f} levels on average")

    def test_the_staged_matte_is_a_different_file_and_not_used_over_the_photo(self):
        from aidaily import cutout
        with tempfile.TemporaryDirectory() as d:
            f = Path(d) / "p.jpg"
            f.write_bytes(b"abc")
            with mock.patch.object(cutout, "_cache", return_value=Path(d)):
                self.assertNotEqual(cutout.name_for(f), cutout.name_for(f, stage=True))

    def test_no_isolated_speck_beside_the_subject(self):
        try:
            from PIL import Image
        except ImportError:
            self.skipTest("Pillow is not installed")
        _, cut = self._cut("img-john-ratcliffe-official-photo-jpg.jpg")
        a = Image.open(cut).convert("RGBA").getchannel("A")
        a = a.resize((a.width // 4, a.height // 4))
        w, h = a.size
        px = a.load()
        seen, sizes = set(), []
        for y0 in range(h):
            for x0 in range(w):
                if px[x0, y0] == 0 or (x0, y0) in seen:
                    continue
                stack, size = [(x0, y0)], 0
                seen.add((x0, y0))
                while stack:
                    x, y = stack.pop()
                    size += 1
                    for nx, ny in ((x + 1, y), (x - 1, y), (x, y + 1), (x, y - 1)):
                        if 0 <= nx < w and 0 <= ny < h and px[nx, ny] and (nx, ny) not in seen:
                            seen.add((nx, ny))
                            stack.append((nx, ny))
                sizes.append(size)
        self.assertTrue(sizes)
        self.assertEqual([s for s in sizes if s < max(sizes) * 0.004], [], "a small island of alpha stands apart from the subject")

    def test_background_patch_between_collar_and_neck_is_gone_on_the_stage_matte(self):
        """A patch of the photo's grey wall was caught in the matte between Ratcliffe's collar and neck and showed as a light wedge on
        the dark field. Box and levels are read off this cut-out: the jacket there is dark, the wall was light."""
        try:
            from PIL import Image
        except ImportError:
            self.skipTest("Pillow is not installed")
        _, cut = self._cut("img-john-ratcliffe-official-photo-jpg.jpg", stage=True)
        im = Image.open(cut).convert("RGBA")
        px = im.load()
        light = sum(1 for y in range(934, 972) for x in range(882, 942)
                    if px[x, y][3] > 40 and sum(px[x, y][:3]) / 3 > 125)
        self.assertLess(light, 60, f"{light} light matte pixels (was 536) still stand where the wall was caught")


if __name__ == "__main__":
    unittest.main()
