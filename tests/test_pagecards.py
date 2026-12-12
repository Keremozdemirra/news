"""The share cards of the pages that are not articles (aidaily/pagecards.py): which page gets which card, what a card
says, whose photo it may carry, and that a build writes the image every page points to."""
import contextlib
import http.server
import io
import json
import os
import re
import shutil
import subprocess
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

os.environ.setdefault("DESK_SITE_OFFLINE", "1")
from aidaily import cards, entities, render, site, templates
from aidaily import pagecards as PC
from test_site_features import Features

HAVE = shutil.which("ffmpeg") and (Path(render.CHROME).exists() if render.CHROME.startswith("/") else shutil.which(render.CHROME))
try:
    from PIL import Image
except ImportError:  # the suite runs without Pillow too: the pixel tests are skipped
    Image = None


def begin(out):
    """Plan cards into `out` whether or not this machine has a browser."""
    PC.stop()
    PC._STATE["out"] = Path(out)
    return True


def jpeg(size=(PC.W, PC.H)):
    """A real JPEG of that size, as the live site would serve a card."""
    buf = io.BytesIO()
    Image.new("RGB", size, (30, 30, 30)).save(buf, "JPEG")
    return buf.getvalue()


class Planning(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.addCleanup(PC.stop)
        self.out = Path(self.tmp.name) / "site"
        (self.out / "img").mkdir(parents=True)
        (self.out / "og").mkdir()
        begin(self.out)

    def html(self, name):
        return PC._STATE["jobs"][name.rsplit("/", 1)[-1]]


class Which(unittest.TestCase):
    def test_an_article_its_sub_pages_and_a_missing_page_get_none(self):
        for path in ("/s/2026-12-01-1000-1/", "/s/2026-12-01-1000-1/history/", "/404.html"):
            self.assertIsNone(PC.spec_for(path, "A title · BoardRead", "A line."), path)

    def test_the_front_page_has_a_card_for_a_day_without_a_number(self):
        self.assertEqual(PC.spec_for("/", "BoardRead: business and world news", "Markets, economy, politics, world, tech and AI."),
                         ("home", "Business and world news", "Markets, economy, politics, world, tech and AI.", "/"))
        self.assertEqual(PC.address("/"), "boardread.news")

    def test_a_page_brings_its_own_title_and_sentence(self):
        self.assertEqual(PC.spec_for("/about/", "About · BoardRead", "What BoardRead is and how the desk works."),
                         ("about", "About", "What BoardRead is and how the desk works.", "/about/"))
        self.assertEqual(PC.spec_for("/revisions/cpi/", "US CPI revisions · BoardRead", "The first print and every later vintage."),
                         ("revisions-cpi", "US CPI revisions", "The first print and every later vintage.", "/revisions/cpi/"))

    def test_a_later_page_of_a_listing_shares_the_first_pages_card(self):
        first = PC.spec_for("/t/ai/", "AI · BoardRead", "Models, chips, products and funding.")
        later = PC.spec_for("/t/ai/page/3/", "AI · page 3 · BoardRead", "Models, chips, products and funding. Page 3 of 3.")
        self.assertEqual(first, later)

    def test_a_set_that_grows_by_the_day_has_one_card(self):
        for a, b in (("/archive/2026-11-26/", "/archive/2026-12-11/page/2/"), ("/brief/2026-11-26/", "/brief/archive/"),
                     ("/paper/2026-11-26/", "/paper/"), ("/card/2026-11-28/", "/card/2026-12-01/"),
                     ("/play/archive/", "/play/archive/2026-12-01/")):
            one, two = PC.spec_for(a, "x · BoardRead", "y"), PC.spec_for(b, "z · BoardRead", "w")
            self.assertEqual(one, two, a)
            self.assertTrue(a.startswith(one[3]), a)   # the address on the card is the set's own, not one day's

    def test_a_deeper_page_of_an_unknown_kind_and_a_page_without_a_title_get_none(self):
        self.assertIsNone(PC.spec_for("/a/b/c/", "Deep · BoardRead", "x"))
        self.assertIsNone(PC.spec_for("/about/", " · BoardRead", "x"))
        self.assertIsNone(PC.spec_for("/about/", "", "x"))


class Words(unittest.TestCase):
    def test_a_card_never_calls_an_article_a_story(self):
        self.assertEqual(PC.said("The week’s top stories on one card."), "The week’s top articles on one card.")
        self.assertEqual(PC.said("A story a day; one story."), "An article a day; one article.")
        self.assertEqual(PC.said("The history of a storyline"), "The history of a storyline")

    def test_no_set_line_says_story(self):
        for _root, title, line in PC.SETS:
            self.assertNotRegex(f"{title} {line}", r"(?i)\bstor(y|ies)\b")

    def test_the_first_sentence_of_a_paragraph(self):
        self.assertEqual(PC.first_sentence("The rate is what banks earn.  The Council sets it. In March 2024 it changed."), "The rate is what banks earn.")
        self.assertEqual(PC.first_sentence("It was 4.5% on 1 Dec. Then it fell."), "It was 4.5% on 1 Dec.")
        self.assertEqual(PC.first_sentence("No full stop"), "No full stop")
        self.assertEqual(PC.first_sentence(""), "")

    def test_a_long_address_is_the_site_alone(self):
        self.assertEqual(PC.address("/t/markets/"), "boardread.news/t/markets")
        self.assertEqual(PC.address("/p/" + "a" * 40 + "/"), "boardread.news")


class Faces(unittest.TestCase):
    def test_the_photos_own_title_must_name_the_entity(self):
        self.assertFalse(PC.names("Tesla", "The SpaceX Factory.jpg"))   # 2026-12-07-1227-1: Tesla ends merger talks with SpaceX
        self.assertFalse(PC.names("Marco Rubio", "Volodymyr Zelensky Official portrait (cropped).jpg", person=True))
        self.assertFalse(PC.names("Alice Huang", "Jensen huang stanford 2026-04-30 009 (cropped).jpg", person=True))
        self.assertTrue(PC.names("Jensen Huang", "Jensen huang stanford 2026-04-30 009 (cropped).jpg", person=True))
        self.assertTrue(PC.names("Kim Jong Un", "Kim Jong-un April 2019 (cropped).jpg", person=True))
        self.assertTrue(PC.names("Pedro Sánchez", "Pedro Sanchez 2023.jpg", person=True))
        self.assertTrue(PC.names("Donald Trump", "Donald J. Trump official portrait.jpg", person=True))
        self.assertTrue(PC.names("Hyundai Motor", "Hyundai Motor America Headquarters Fountain Valley California 2022.jpg"))

    def test_a_name_inside_another_word_or_a_nameless_title_is_no_match(self):
        self.assertFalse(PC.names("Meta", "Metallica live in Oslo.jpg"))
        self.assertFalse(PC.names("Pedro Sánchez", "Obisk španskega predsednika vlade v Sloveniji (53658605930) (cropped).jpg", person=True))
        self.assertFalse(PC.names("Hyundai Motor", "Motor show Hyundai stand.jpg"))   # a company is a phrase, never loose words
        # a person's names stand in their order with one word at most between them: two other people do not add up to one
        self.assertFalse(PC.names("Sam Altman", "Sam Smith and Sarah Altman.jpg", person=True))
        self.assertFalse(PC.names("Donald Trump", "Trump meets Donald Tusk in Warsaw.jpg", person=True))
        self.assertTrue(PC.names("Donald Trump", "Donald John Trump in 2025.jpg", person=True))
        self.assertFalse(PC.names("Donald Trump", "Donald and Melania Trump at the gala.jpg", person=True))
        self.assertFalse(PC.names("", "Anything.jpg"))
        self.assertFalse(PC.names("Tesla", ""))

    def rows(self, out, **kw):
        base = dict(id="a1", company="Northwind", person="", photo_kind="company", photo_file="Northwind headquarters.jpg", _hires=True,
                    credit="Photo: Ada Example, CC BY 4.0, via Wikimedia Commons")
        base.update(kw)
        (Path(out) / "img").mkdir(parents=True, exist_ok=True)
        (Path(out) / "img" / f"{base['id']}.jpg").write_bytes(b"jpg")
        return [base]

    def test_only_an_article_whose_subject_and_photo_are_this_entity_gives_its_photo(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(PC.own_photo("Northwind", self.rows(d), "c", d)[1], Path(d) / "img" / "a1.jpg")
            self.assertEqual(PC.own_photo("Northwind", self.rows(d, photo_file="A harbour crane.jpg"), "c", d), (None, None))
            self.assertEqual(PC.own_photo("Northwind", self.rows(d, company="Southwind"), "c", d), (None, None))
            self.assertEqual(PC.own_photo("Northwind", self.rows(d, photo_kind="scene"), "c", d), (None, None))   # a stand-in picture
            self.assertEqual(PC.own_photo("Northwind", self.rows(d, photo_kind="person"), "c", d), (None, None))  # its chief's face is not the company
            self.assertEqual(PC.own_photo("Northwind", self.rows(d, _hires=False), "c", d), (None, None))        # the page shows no photo either
            for empty in (" ", "Photo:", "Photo:  "):                                                           # nothing to print on the page
                self.assertEqual(PC.own_photo("Northwind", self.rows(d, credit=empty), "c", d), (None, None), empty)
            person = self.rows(d, id="a2", company="", person="Ada Lovelace", photo_kind="person", photo_file="Ada Lovelace portrait.jpg")
            self.assertEqual(PC.own_photo("Ada Lovelace", person, "p", d)[0]["id"], "a2")
            self.assertEqual(PC.own_photo("Grace Hopper", person, "p", d), (None, None))

    def test_the_newest_fitting_article_wins(self):
        with tempfile.TemporaryDirectory() as d:
            rows = self.rows(d, id="new", photo_file="A harbour crane.jpg") + self.rows(d, id="mid") + self.rows(d, id="old")
            self.assertEqual(PC.own_photo("Northwind", rows, "c", d)[0]["id"], "mid")

    def test_the_page_prints_the_credit_the_card_leaves_out(self):
        post = dict(photo_file="Northwind headquarters.jpg", photo_kind="company", credit="Photo: Foto: Ada Example, CC BY 4.0, via Wikimedia Commons")
        line = PC.credit(post)
        self.assertTrue(line.startswith('<p class="meta">Photo in the link preview: Ada Example, <a href="https://creativecommons.org/licenses/by/4.0/'), line)
        self.assertIn('rel="license noopener">CC BY 4.0</a>, via <a href="https://commons.wikimedia.org/wiki/File:Northwind_headquarters.jpg"', line)
        self.assertEqual(line.count("Photo"), 1)          # the label once, and no "Archive photo from before this event"
        self.assertNotIn("Archive", line)
        self.assertIn("&lt;b&gt;", PC.credit(dict(post, credit="Photo: <b>Ada</b>, CC0, via Wikimedia Commons")))
        for none in (None, {}, dict(post, credit=""), dict(post, credit="  "), dict(post, credit="Photo: ")):
            self.assertEqual(PC.credit(none), "")


class Plan(Planning):
    def test_nothing_is_planned_outside_a_build_that_asked(self):
        PC.stop()
        self.assertIsNone(PC.plan("/about/", "About · BoardRead", "What BoardRead is."))
        PC.register("/rankings/x/", "A ranking", rows=[("A", "1")])
        self.assertEqual(PC._STATE["specs"], {})

    def test_a_page_gets_a_card_named_by_what_it_shows(self):
        a = PC.plan("/about/", "About · BoardRead", "What BoardRead is and how the desk works.")
        self.assertRegex(a, r"^/og/page-about-[0-9a-f]{8}\.jpg$")
        self.assertEqual(a, PC.plan("/about/", "About · BoardRead", "What BoardRead is and how the desk works."))
        self.assertNotEqual(a, PC.plan("/about/", "About · BoardRead", "Another sentence."))   # a changed card has a new address
        html = self.html(a)
        for s in (">About</h1>", "What BoardRead is and how the desk works.", "boardread.news/about", ">boardread.</div>"):
            self.assertIn(s, html)

    LOGO = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 120 40"><rect width="120" height="40" fill="#111"/></svg>'
    ROW = dict(id="a1", company="Northwind", photo_kind="company", photo_file="Northwind headquarters.jpg", _hires=True,
               credit="Photo: Ada Example, CC BY 4.0, via Wikimedia Commons")

    def both(self, out, photo=b"jpg one"):
        """The names of a company's logo card and of its photo card, as a build into `out` plans them."""
        (out / "img").mkdir(parents=True, exist_ok=True)
        (out / "img" / "co-northwind.svg").write_text(self.LOGO)
        (out / "img" / "a1.jpg").write_bytes(photo)
        begin(out)
        PC.entity(out, "c", "northwind", "Northwind", [], "/img/co-northwind.svg")
        with mock.patch.object(site, "PHOTOS", {"a1": {"dim": (960, 640), "focus": (0.5, 0.4), "face": False}}):
            PC.entity(out, "c", "southwind", "Northwind", [dict(self.ROW)])
        return PC.plan("/c/northwind/"), PC.plan("/c/southwind/")

    def test_the_name_is_the_same_wherever_the_site_is_built(self):
        # the live site's copy of a card is found by its name: a build in another folder, on another day, must give the same one
        here = self.both(self.out)
        self.assertEqual(here, self.both(Path(self.tmp.name) / "elsewhere" / "site"))
        # a file address writes a space as %20 and an accent as bytes: the folder is the same folder in both spellings
        self.assertEqual(here, self.both(Path(self.tmp.name) / "Kerem Özdemir" / "my site"))
        self.assertEqual(here, self.both(self.out))

    def test_a_new_photo_or_logo_under_the_old_file_name_is_a_new_card(self):
        logo, photo = self.both(self.out)
        self.assertEqual(self.both(self.out, photo=b"jpg two")[0], logo)
        self.assertNotEqual(self.both(self.out, photo=b"jpg two")[1], photo)
        self.LOGO = self.LOGO.replace("#111", "#222")
        self.assertNotEqual(self.both(self.out)[0], logo)

    def test_a_restyled_card_is_a_new_card(self):
        a = PC.plan("/about/", "About · BoardRead", "What BoardRead is.")
        begin(self.out)
        with mock.patch.object(PC, "LOOK", PC.LOOK + 1):
            self.assertNotEqual(a, PC.plan("/about/", "About · BoardRead", "What BoardRead is."))

    def test_a_logo_is_drawn_at_about_the_same_area_whatever_its_shape(self):
        # an svg that states a small size of its own was drawn at that size: Flipkart's mark was 60 px wide (12 Dec 2026)
        def card(box, own=""):
            f = self.out / "img" / "mark.svg"
            f.write_text(f'<svg xmlns="http://www.w3.org/2000/svg" {own} viewBox="0 0 {box}"><rect width="10" height="10" fill="#e33"/></svg>')
            html = PC.text_html("Northwind", logo=f.resolve().as_uri())
            w, h = (int(v) for v in re.search(r'data-logo[^>]*style="width:(\d+)px;height:(\d+)px', html).groups())
            return w, h, int(re.search(r'class="top" style="height:(\d+)px"', html).group(1))
        self.assertEqual(card("100 100"), (114, 114, 114))            # a square mark: the same area, and the band as tall as the mark
        self.assertEqual(card("77 100"), (100, 130, 130))             # Tesla's shape: it had two thirds of the area under a 104 px limit
        self.assertEqual(card("50 100"), (68, 136, 136))              # as tall as a logo gets
        self.assertEqual(card("600 60"), (340, 34, 64))               # a long wordmark: as wide as a logo gets
        self.assertEqual(card("300 100", 'width="30" height="10"'), card("300 100"))
        w, h, _band = card("300 100")
        self.assertAlmostEqual(w * h, PC.LOGO_AREA, delta=600)
        self.assertEqual(PC.text_html("Northwind").count('class="top" style="height:64px"'), 1)

    def test_a_logos_white_copy_is_written_neither_into_the_site_nor_into_the_repo(self):
        before = {p.name for p in entities.CACHE.iterdir()} if entities.CACHE.exists() else set()
        self.both(self.out)
        html = self.html(PC.plan("/c/northwind/"))
        shown = re.search(r'data-logo src="file://([^"]+)"', html).group(1)
        self.assertTrue(Path(shown).exists())
        self.assertIn("-white-", shown)                    # dark letters are drawn white on the black field
        self.assertEqual(sorted(p.name for p in (self.out / "img").iterdir()), ["a1.jpg", "co-northwind.svg"])
        self.assertEqual({p.name for p in entities.CACHE.iterdir()} if entities.CACHE.exists() else set(), before)
        PC.stop()
        self.assertFalse(Path(shown).exists())             # the build's own folder goes with the build

    def test_the_days_of_a_set_share_one_card_and_one_address(self):
        a = PC.plan("/archive/2026-11-26/", "26 November 2026 · BoardRead", "BoardRead articles of 26 November 2026.")
        b = PC.plan("/archive/2026-12-11/page/2/", "11 December 2026 · page 2 · BoardRead", "BoardRead articles of 11 December 2026. Page 2 of 3.")
        self.assertEqual(a, b)
        self.assertEqual(len(PC._STATE["jobs"]), 1)
        self.assertIn("boardread.news/archive<", self.html(a))
        self.assertNotIn("2026-11-26", self.html(a))

    def test_a_ranking_shows_its_title_and_three_rows(self):
        PC.register("/rankings/x/", "The most valuable private AI companies", "Read 1 Dec 2026",
                    rows=[("OpenAI", "$1.25T"), ("Databricks", "$190B"), ("Cognition", "$48B"), ("Fourth & Co", "$1B")])
        html = self.html(PC.plan("/rankings/x/", "ignored · BoardRead", "ignored"))
        for s in ("The most valuable private AI companies", "Read 1 Dec 2026", "OpenAI", "$1.25T", "Cognition", "$48B", 'class="pc rk"'):
            self.assertIn(s, html)
        self.assertNotIn("Fourth", html)
        self.assertEqual(html.count('class="g"'), 3)

    def test_a_registered_page_keeps_its_card_on_its_later_pages(self):
        PC.register("/week/2026-W48/", "Top 10", "Week 48, 2026")
        a = PC.plan("/week/2026-W48/", "Top 10 · 2026-W48 · BoardRead", "The top ten stories of week 48, 2026.")
        self.assertIn(">Top 10</h1>", self.html(a))
        self.assertIn("Week 48, 2026", self.html(a))
        self.assertNotIn("·", re.sub(r"<style>.*?</style>", "", self.html(a), flags=re.S))   # the title's dot once hung at a line's end

    def test_the_cards_words_are_escaped_and_say_articles(self):
        a = PC.plan("/x/", "R&D <b>spend</b> · BoardRead", "The week’s top stories & more.")
        html = self.html(a)
        self.assertIn("R&amp;D &lt;b&gt;spend&lt;/b&gt;", html)
        self.assertIn("top articles &amp; more.", html)
        self.assertNotIn("stories", html)

    def test_a_card_carries_no_credit_and_no_source_line(self):
        photo = self.out / "img" / "a1.jpg"
        photo.write_bytes(b"jpg")
        rows = [dict(id="a1", company="Northwind", photo_kind="company", photo_file="Northwind headquarters.jpg", _hires=True,
                     credit="Photo: Ada Example, CC BY 4.0, via Wikimedia Commons", sources=["Reuters"])]
        with mock.patch.object(site, "PHOTOS", {"a1": {"dim": (960, 640), "focus": (0.5, 0.4), "face": False}}):
            shown = PC.entity(self.out, "c", "northwind", "Northwind", rows)
        self.assertIn("Photo in the link preview: Ada Example, ", shown)   # the page prints what the card leaves out
        html = self.html(PC.plan("/c/northwind/"))
        self.assertIn('class="pc ph"', html)
        self.assertIn(">Northwind</div>", html)
        for word in ("Photo:", "CC BY", "Wikimedia", "Ada Example", "Reuters", "Source", "Reported"):
            self.assertNotIn(word, html)

    def test_a_photo_whose_credit_cannot_be_printed_is_not_shown(self):
        (self.out / "img" / "a1.jpg").write_bytes(b"jpg")
        rows = [dict(id="a1", company="Northwind", photo_kind="company", photo_file="Northwind headquarters.jpg", _hires=True,
                     credit="Photo: Ada Example, CC BY 4.0, via Wikimedia Commons")]
        for fault in (mock.patch.object(PC, "credit", return_value=""), mock.patch.object(PC, "register", return_value=None)):
            begin(self.out)
            with fault, mock.patch.object(site, "PHOTOS", {"a1": {"dim": (960, 640), "focus": (0.5, 0.4), "face": False}}):
                self.assertEqual(PC.entity(self.out, "c", "northwind", "Northwind", rows), "")   # no line for a photo no card shows
            html = PC._STATE["jobs"][PC.plan("/c/northwind/", "Northwind · BoardRead", "x").rsplit("/", 1)[-1]]
            self.assertNotIn("<img", html)
        begin(self.out)
        (self.out / "img" / "co-northwind.svg").write_text(self.LOGO)
        with mock.patch.object(site, "credit_html", side_effect=KeyError("photo_file")), \
                mock.patch.object(site, "PHOTOS", {"a1": {"dim": (960, 640), "focus": (0.5, 0.4), "face": False}}):
            self.assertEqual(PC.entity(self.out, "c", "northwind", "Northwind", rows, "/img/co-northwind.svg"), "")
        spec = PC._STATE["specs"]["/c/northwind/"]
        self.assertIsNone(spec["photo"])
        self.assertTrue(spec["logo"].endswith("/co-northwind.svg"))   # the company keeps its logo card

    def test_a_raster_logo_is_fitted_into_its_box_and_an_svg_fills_it(self):
        # an svg is drawn into the box it is given (Drawn, below); a raster whose size cannot be read must not be stretched to it
        (self.out / "img" / "co-a.svg").write_text(self.LOGO)
        (self.out / "img" / "co-b.webp").write_bytes(b"RIFF....WEBP")
        with mock.patch.object(templates, "logo_on_field", return_value=True), mock.patch.object(cards, "logo_on_black", side_effect=lambda u: (u, "")):
            svg, _ = PC._logo((self.out / "img" / "co-a.svg").as_uri())
            raster, _ = PC._logo((self.out / "img" / "co-b.webp").as_uri())
        self.assertNotIn("object-fit", svg)
        self.assertIn(";object-fit:contain", raster)

    def test_a_company_without_a_fitting_photo_stands_beside_its_logo_and_a_person_alone(self):
        (self.out / "img" / "logo-northwind.svg").write_text('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 120 40"><rect width="120" height="40" fill="#fff"/></svg>')
        self.assertEqual(PC.entity(self.out, "c", "northwind", "Northwind", [], "/img/logo-northwind.svg"), "")
        self.assertEqual(PC.entity(self.out, "p", "ada-lovelace", "Ada Lovelace", []), "")
        co, person = self.html(PC.plan("/c/northwind/")), self.html(PC.plan("/p/ada-lovelace/"))
        self.assertIn("Every BoardRead article about Northwind, newest first.", co)
        self.assertIn("Every BoardRead article that names Ada Lovelace, newest first.", person)
        self.assertEqual(co.count("data-logo"), 1)
        self.assertNotIn("data-logo", person)
        self.assertNotIn("<img", person)


class Shape(unittest.TestCase):
    def card(self, **kw):
        shot = dict(size=(960, 640), focus=(0.5, 0.4), face=False, head=0.0)
        shot.update(kw)
        return PC.photo_html("Ada Lovelace", "/tmp/a.jpg", shot)

    def test_a_wide_scene_fills_the_card(self):
        html = self.card()
        self.assertIn('class="bg"', html)
        self.assertNotIn('class="side"', html)
        x, y = (float(v) for v in re.search(r"object-position:([\d.]+)% ([\d.]+)%", html).groups())
        self.assertTrue(0 <= x <= 100 and 0 <= y <= 100)

    def test_an_upright_portrait_is_set_whole_at_the_right_whatever_the_finder_saw(self):
        # 12 Dec 2026: the finder saw no face in two of four upright portraits, and the card's shape cut them at the brow
        html = self.card(size=(960, 1280), face=True, head=0.0)
        self.assertIn('class="side"', html)
        self.assertNotIn('class="bg"', html)
        w, h = (int(v) for v in re.search(r'class="side"[^>]*width:(\d+)px;height:(\d+)px', html).groups())
        self.assertEqual(h, PC.H)                        # the whole height of the photo is on the card
        self.assertLess(w, PC.W / 2)
        self.assertIn(f"max-width:{PC.W - w - 56 + 60}px", html)   # the name stays left of the face

    def test_a_head_that_would_fill_the_card_is_not_cropped(self):
        self.assertIn('class="side"', self.card(face=True, head=0.5))
        self.assertIn('class="bg"', self.card(face=True, head=0.15))   # a half-length shot fits above the name

    def test_a_photo_too_small_to_fill_the_card_sharp_is_never_blown_up(self):
        html = self.card(size=(500, 400))
        w, h = (int(v) for v in re.search(r'class="side"[^>]*width:(\d+)px;height:(\d+)px', html).groups())
        self.assertLessEqual(w, 500 * PC.SHARP + 1)
        self.assertLessEqual(h, 400 * PC.SHARP + 1)

    def test_a_building_under_a_tall_sky_is_framed_under_the_sky(self):
        # 12 Dec 2026: Meta's and Blue Origin's cards showed sky, their buildings were under the fade
        y = lambda html: float(re.search(r"object-position:[\d.]+% ([\d.]+)%", html).group(1))  # noqa: E731
        plain = y(self.card())
        self.assertEqual(y(self.card(sky=0.5)), 100.0)                      # as far down as the photo's own edge allows
        self.assertGreater(y(self.card(sky=0.3)), plain)
        self.assertLess(y(self.card(sky=0.3)), 100.0)
        self.assertEqual(y(self.card(sky=0.05)), plain)                     # a little sky stays where the wordmark stands
        self.assertEqual(y(self.card(size=(1600, 640), sky=0.5)), 50.0)     # a wide photo has no room to move
        self.assertEqual(y(self.card(face=True, head=0.15, sky=0.5)), y(self.card(face=True, head=0.15)))   # a face is framed by the face

    def test_a_long_name_is_set_smaller(self):
        size = lambda name: int(re.search(r'class="nm" style="font-size:(\d+)px', PC.photo_html(name, "/tmp/a.jpg", dict(size=(960, 640), focus=(0.5, 0.4), face=False, head=0.0))).group(1))  # noqa: E731
        self.assertGreater(size("Nvidia"), size("Alexandria Ocasio-Cortez"))
        self.assertGreater(size("Alexandria Ocasio-Cortez"), size("A very long name of a company that goes on and on"))


@unittest.skipUnless(shutil.which("ffmpeg") and Image, "needs ffmpeg and Pillow")
class Sky(unittest.TestCase):
    """How much of a photo's top is open sky, read from the photo itself."""

    def band(self, *bands):
        """sky_band of a 480x320 photo painted top to bottom: (share of the height, colour or [left colour, right colour])."""
        im, y = Image.new("RGB", (480, 320)), 0
        for share, colour in bands:
            h = round(share * 320)
            left, right = colour if isinstance(colour, list) else (colour, colour)
            im.paste(left, (0, y, 240, y + h))
            im.paste(right, (240, y, 480, y + h))
            y += h
        with tempfile.TemporaryDirectory() as d:
            f = Path(d) / "p.jpg"
            im.save(f, quality=92)
            return PC.sky_band(f, (480, 320))

    BLUE, CLOUD, WALL, TREES, NIGHT = (70, 130, 220), (215, 216, 222), (90, 70, 55), (40, 80, 30), (10, 14, 40)

    def test_blue_sky_and_pale_cloud_over_a_building(self):
        self.assertAlmostEqual(self.band((0.5, self.BLUE), (0.5, self.WALL)), 0.5, delta=0.06)
        self.assertAlmostEqual(self.band((0.2, self.CLOUD), (0.1, self.BLUE), (0.7, self.TREES)), 0.3, delta=0.06)

    def test_a_front_that_fills_part_of_a_row_ends_the_band(self):
        self.assertAlmostEqual(self.band((0.2, self.BLUE), (0.3, [self.BLUE, self.WALL]), (0.5, self.WALL)), 0.2, delta=0.06)

    def test_trees_a_wall_and_a_night_sky_are_no_sky(self):
        for colour in (self.TREES, self.WALL, self.NIGHT):
            self.assertEqual(self.band((1.0, colour)), 0.0, colour)

    def test_a_photo_of_nothing_but_sky_and_one_that_cannot_be_read(self):
        self.assertEqual(self.band((1.0, self.BLUE)), 1.0)
        self.assertEqual(PC.sky_band("/nowhere/photo.jpg", (960, 640)), 0.0)


class Finish(Planning):
    def plan_three(self):
        return [PC.plan(f"/page-{i}/", f"Page {i} · BoardRead", "A line.").rsplit("/", 1)[-1] for i in range(3)]

    def listed(self):
        return json.loads((self.out / "og" / PC.MANIFEST).read_text())["drawn"]

    def test_every_planned_card_is_drawn_and_the_plan_is_cleared(self):
        names = self.plan_three()
        calls = []

        def draw(group, fragments, og):
            calls.append(list(group))
            for n in group:
                (og / n).write_bytes(b"jpg")
        with mock.patch.object(PC, "_sheet", side_effect=draw):
            self.assertEqual(PC.finish(), (3, 0, 0))
        self.assertEqual(calls, [names])                  # one sheet, one browser start
        self.assertEqual(self.listed(), sorted(names))
        self.assertFalse(PC.active())
        self.assertEqual(PC.finish(), (0, 0, 0))

    def test_a_sheet_that_failed_is_drawn_again_card_by_card(self):
        names = self.plan_three()
        calls = []

        def draw(group, fragments, og):
            calls.append(list(group))
            if len(group) == 1:
                (og / group[0]).write_bytes(b"jpg")
        with mock.patch.object(PC, "_sheet", side_effect=draw):
            self.assertEqual(PC.finish(), (3, 0, 0))
        self.assertEqual(calls[0], names)
        self.assertEqual(sorted(c[0] for c in calls[1:]), sorted(names))

    def test_a_card_that_cannot_be_drawn_answers_with_the_default_image_and_is_not_listed(self):
        names = self.plan_three()
        said = io.StringIO()

        def draw(group, fragments, og):
            if names[0] in group and len(group) == 1:
                (og / names[0]).write_bytes(b"jpg")
        with mock.patch.object(PC, "_sheet", side_effect=draw), contextlib.redirect_stdout(said):
            self.assertEqual(PC.finish(), (1, 2, 0))
        for n in names[1:]:
            self.assertGreater((self.out / "og" / n).stat().st_size, 1000)   # the page's og:image points here: it must answer
        self.assertEqual(self.listed(), [names[0]])        # the next build copies only a real drawing
        self.assertIn("::warning::site: 2 of 3 page cards were not drawn", said.getvalue())

    def test_a_browser_that_fails_costs_no_more_than_its_cards(self):
        names = self.plan_three()
        for error in (OSError("no browser"), subprocess.TimeoutExpired("chrome", 20), subprocess.CalledProcessError(134, "chrome")):
            begin(self.out)
            for f in (self.out / "og").iterdir():
                f.unlink()
            self.assertEqual(self.plan_three(), names)
            with mock.patch.object(render, "chrome", side_effect=error) as chrome, contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(PC.finish(), (0, 3, 0))
            self.assertEqual(chrome.call_args.kwargs["tries"], 1)                 # the second try is this module's own, card by card
            self.assertLessEqual(chrome.call_args.kwargs["timeout"], 20)
            self.assertEqual(sorted(p.name for p in (self.out / "og").iterdir()), sorted([*names, PC.MANIFEST]))   # no sheet is left behind

    def test_a_fault_in_planning_a_card_leaves_the_page_its_default_image_and_the_build_going(self):
        said = io.StringIO()
        with mock.patch.object(PC, "text_html", side_effect=RuntimeError("boom")), contextlib.redirect_stdout(said):
            for i in range(5):
                self.assertIsNone(PC.plan(f"/page-{i}/", f"Page {i} · BoardRead", "A line."))
        self.assertEqual(said.getvalue().count("::warning::site: a page card was not planned (plan: RuntimeError: boom)"), 3)   # not one line a page
        self.assertEqual(PC._STATE["jobs"], {})
        self.assertRegex(PC.plan("/page-9/", "Page 9 · BoardRead", "A line."), r"/og/page-page-9-")   # the next page is planned as usual

    def test_a_fault_in_finding_an_entitys_photo_leaves_its_page_a_card_of_words(self):
        with mock.patch.object(PC, "own_photo", side_effect=RuntimeError("boom")), contextlib.redirect_stdout(io.StringIO()):
            self.assertIsNone(PC.entity(self.out, "c", "northwind", "Northwind", [{}]))
        self.assertEqual(PC.credit(None), "")
        html = PC._STATE["jobs"][PC.plan("/c/northwind/", "Northwind · BoardRead", "Every BoardRead article about Northwind, newest first.").rsplit("/", 1)[-1]]
        self.assertIn(">Northwind</h1>", html)
        self.assertNotIn("<img", html)

    def test_a_fault_in_copying_or_drawing_never_ends_the_build(self):
        for broken in ("reuse", "_sheet", "_cut"):
            begin(self.out)
            names = self.plan_three()
            for f in (self.out / "og").iterdir():
                f.unlink()
            said = io.StringIO()
            with mock.patch.object(PC, broken, side_effect=RuntimeError("boom")), mock.patch.object(render, "chrome"), contextlib.redirect_stdout(said):
                self.assertEqual(PC.finish(), (0, 3, 0), broken)
            for n in names:   # every page still has an image to show
                self.assertGreater((self.out / "og" / n).stat().st_size, 1000, broken)
            self.assertEqual(self.listed(), [], broken)
            self.assertIn("::warning::site:", said.getvalue(), broken)
            self.assertFalse(PC.active())

    def test_every_name_a_page_was_given_answers_when_the_list_cannot_be_written(self):
        names = self.plan_three()
        real = Path.write_text

        def write(path, *a, **kw):
            if path.name == PC.MANIFEST:
                raise OSError("disk full")
            return real(path, *a, **kw)

        def draw(group, fragments, og):
            (og / names[0]).write_bytes(b"jpg")
        said = io.StringIO()
        with mock.patch.object(PC, "_sheet", side_effect=draw), mock.patch.object(Path, "write_text", write), contextlib.redirect_stdout(said):
            self.assertEqual(PC.finish(), (0, 3, 0))
        self.assertEqual((self.out / "og" / names[0]).read_bytes(), b"jpg")          # what was drawn stays
        for n in names[1:]:
            self.assertGreater((self.out / "og" / n).stat().st_size, 1000)
        self.assertIn("::warning::site: the page cards were not finished (OSError: disk full)", said.getvalue())
        self.assertFalse(PC.active())

    def test_every_name_answers_whatever_ended_the_making(self):
        names = self.plan_three()
        with mock.patch.object(PC, "_finish", side_effect=RuntimeError("boom")), contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(PC.finish(), (0, 3, 0))
        for n in names:
            self.assertGreater((self.out / "og" / n).stat().st_size, 1000)
        self.assertFalse(PC.active())

    def test_a_card_copied_is_kept_when_the_drawing_fails(self):
        names = self.plan_three()

        def copy(wanted, og):
            (og / names[0]).write_bytes(b"jpg")
            return {names[0]}
        with mock.patch.object(PC, "reuse", side_effect=copy), mock.patch.object(PC, "_sheet", side_effect=RuntimeError("boom")), \
                contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(PC.finish(), (1, 2, 1))
        self.assertEqual(self.listed(), [names[0]])

    def test_the_default_image_is_copied_as_it_is_when_nothing_can_convert_it(self):
        dest = self.out / "og" / "page-x-00000000.jpg"
        with mock.patch("PIL.Image.open", side_effect=OSError("no codec")), mock.patch.object(subprocess, "run", side_effect=FileNotFoundError("ffmpeg")):
            PC._default(dest)
        self.assertEqual(dest.read_bytes(), (site.ASSETS / "og-default.png").read_bytes())

    def test_no_sheet_is_started_once_the_time_for_drawing_is_over(self):
        # the build job has ten minutes and ran 8 to 10 of them on 11 Dec 2026: these cards may never be what ends it
        names = self.plan_three()
        with mock.patch.object(PC, "DRAW_SECONDS", 0), mock.patch.object(PC, "_sheet") as sheet, contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(PC.finish(), (0, 3, 0))
        sheet.assert_not_called()
        self.assertEqual(self.listed(), [])
        self.assertEqual(len(names), 3)

    def test_half_the_cores_draw_sheets_at_once_and_never_more_than_six(self):
        # the site job's runner has four cores: six sheets at once share them there, and one that outruns its time draws nothing
        self.assertEqual([PC._workers(n) for n in (None, 1, 2, 4, 8, 18, 64)], [1, 1, 1, 2, 4, 6, 6])
        self.assertEqual(PC.WORKERS, PC._workers(os.cpu_count()))
        self.plan_three()
        now, most, lock = [0], [0], threading.Lock()

        def draw(group, fragments, og):
            with lock:
                now[0] += 1
                most[0] = max(most[0], now[0])
            time.sleep(0.05)
            for n in group:
                (og / n).write_bytes(b"jpg")
            with lock:
                now[0] -= 1
        with mock.patch.object(PC, "PER_SHEET", 1), mock.patch.object(PC, "WORKERS", 1), mock.patch.object(PC, "_sheet", side_effect=draw):
            self.assertEqual(PC.finish(), (3, 0, 0))
        self.assertEqual(most[0], 1)

    @unittest.skipUnless(Image, "needs Pillow")
    def test_a_cut_that_stops_half_way_leaves_none_of_its_sheet(self):
        names = self.plan_three()

        def half(png, dests):
            dests[0].write_bytes(b"jpg")
            raise OSError("disk")
        with mock.patch.object(render, "chrome"), mock.patch.object(PC, "_cut", side_effect=half):
            PC._sheet(names, ["<section></section>"] * 3, self.out / "og")
        self.assertEqual(list((self.out / "og").iterdir()), [])

    @unittest.skipUnless(Image, "needs Pillow")
    def test_a_sheet_of_another_size_than_its_cards_gives_no_card(self):
        # cut all the same, a short sheet gave black cards under real names, listed as drawn and copied by every later build
        names = self.plan_three()
        og = self.out / "og"

        def shoot(size):
            def chrome(args, out=None, timeout=60, tries=2):
                Image.new("RGB", size, (20, 20, 20)).save(out)
            return chrome
        for size in ((PC.W, PC.H * 2), (PC.W * 2, PC.H * 6), (PC.W, PC.H * 3 + 1)):
            with mock.patch.object(render, "chrome", side_effect=shoot(size)):
                PC._sheet(names, ["<section></section>"] * 3, og)
            self.assertEqual(list(og.iterdir()), [], size)
        with mock.patch.object(render, "chrome", side_effect=shoot((PC.W, PC.H * 3))):
            PC._sheet(names, ["<section></section>"] * 3, og)
        self.assertEqual(sorted(f.name for f in og.iterdir()), sorted(names))
        (og / "not-a-png.png").write_bytes(b"<html>")
        with self.assertRaises(ValueError):
            PC._cut(og / "not-a-png.png", [og / "x.jpg"])

    def test_a_sheet_whose_page_cannot_be_written_costs_its_cards_only(self):
        names = self.plan_three()
        with mock.patch.object(PC, "sheet_html", side_effect=RuntimeError("boom")), mock.patch.object(render, "chrome") as chrome:
            PC._sheet(names, ["<section></section>"] * 3, self.out / "og")
        chrome.assert_not_called()
        self.assertEqual(list((self.out / "og").iterdir()), [])

    @unittest.skipUnless(Image, "needs Pillow")
    def test_a_sheet_is_cut_into_its_cards_top_to_bottom(self):
        sheet = Image.new("RGB", (PC.W, PC.H * 3))
        for i, colour in enumerate(((200, 0, 0), (0, 200, 0), (0, 0, 200))):
            sheet.paste(colour, (0, i * PC.H, PC.W, (i + 1) * PC.H))
        png = self.out / "og" / "sheet.png"
        sheet.save(png)
        dests = [self.out / "og" / f"{c}.jpg" for c in "abc"]
        PC._cut(png, dests)
        for dest, channel in zip(dests, range(3)):
            with Image.open(dest) as im:
                self.assertEqual(im.size, (PC.W, PC.H))
                px = im.getpixel((PC.W // 2, PC.H // 2))
                self.assertEqual(max(range(3), key=lambda c: px[c]), channel)

    def test_no_card_is_planned_without_a_browser(self):
        PC.stop()
        with mock.patch.object(render, "CHROME", "/nowhere/chrome"):
            self.assertFalse(PC.start(self.out))
        self.assertIsNone(PC.plan("/about/", "About · BoardRead", "x"))


@unittest.skipUnless(Image, "needs Pillow")
class Reuse(Planning):
    """A card the live site already serves is copied, not drawn again."""

    def setUp(self):
        super().setUp()
        self.names = [PC.plan(f"/page-{i}/", f"Page {i} · BoardRead", "A line.").rsplit("/", 1)[-1] for i in range(4)]
        self.live = {}
        self.asked = []
        online = mock.patch.dict(os.environ, {"DESK_SITE_OFFLINE": "0"})
        online.start()
        self.addCleanup(online.stop)

    def serve(self, drawn, files):
        self.live = {PC.MANIFEST: json.dumps({"drawn": drawn}).encode(), **files}

    def fetch(self, url, timeout=8, until=None):
        self.assertTrue(url.startswith("https://boardread.news/og/"), url)
        self.assertIsNotNone(until)                        # every request of a build carries the moment the copying ends
        self.asked.append(url.rsplit("/", 1)[-1])
        return self.live.get(url.rsplit("/", 1)[-1])

    def finish(self):
        drawn = []

        def draw(group, fragments, og):
            drawn.extend(group)
            for n in group:
                (og / n).write_bytes(jpeg())
        with mock.patch.object(PC, "_fetch", side_effect=self.fetch), mock.patch.object(PC, "_sheet", side_effect=draw):
            return PC.finish(), drawn

    def test_a_card_the_live_site_lists_is_copied_and_the_rest_are_drawn(self):
        a, b, c, d = self.names
        self.serve([a, b], {a: jpeg(), b: jpeg()})
        got, drawn = self.finish()
        self.assertEqual(got, (4, 0, 2))
        self.assertEqual(drawn, [c, d])
        self.assertEqual(sorted(self.asked), sorted([PC.MANIFEST, a, b]))      # a name that is not listed is never asked for
        self.assertEqual((self.out / "og" / a).read_bytes(), self.live[a])
        self.assertEqual(json.loads((self.out / "og" / PC.MANIFEST).read_text())["drawn"], sorted(self.names))

    def test_a_live_file_that_is_not_a_card_is_drawn_instead(self):
        a, b, c, d = self.names
        self.serve(self.names, {a: jpeg((600, 315)), b: b"<!doctype html><title>Not found</title>", c: b"", d: jpeg()})
        got, drawn = self.finish()
        self.assertEqual(got, (4, 0, 1))
        self.assertEqual(sorted(drawn), sorted([a, b, c]))

    def test_a_live_site_without_a_list_or_with_a_broken_one_costs_one_request(self):
        for listed in (None, b"", b"<html>", b"[1, 2]", b'{"drawn": "page-x.jpg"}', b'{"drawn": [1, null]}', b'{"other": []}'):
            begin(self.out)
            for f in (self.out / "og").iterdir():
                f.unlink()
            names = [PC.plan(f"/page-{i}/", f"Page {i} · BoardRead", "A line.").rsplit("/", 1)[-1] for i in range(4)]
            self.asked = []
            self.live = {n: jpeg() for n in names}
            if listed is not None:
                self.live[PC.MANIFEST] = listed
            got, drawn = self.finish()
            self.assertEqual((got, sorted(drawn), self.asked), ((4, 0, 0), sorted(names), [PC.MANIFEST]), listed)

    def test_an_offline_build_asks_nothing(self):
        self.serve(self.names, {n: jpeg() for n in self.names})
        with mock.patch.dict(os.environ, {"DESK_SITE_OFFLINE": "1"}):
            got, drawn = self.finish()
        self.assertEqual((got, self.asked), ((4, 0, 0), []))
        self.assertEqual(sorted(drawn), sorted(self.names))

    def test_copying_stops_when_its_time_is_over(self):
        self.serve(self.names, {n: jpeg() for n in self.names})
        with mock.patch.object(PC, "FETCH_SECONDS", -1):
            got, drawn = self.finish()
        self.assertEqual(got, (4, 0, 0))
        self.assertEqual(self.asked, [PC.MANIFEST])
        self.assertEqual(sorted(drawn), sorted(self.names))

    def test_a_copy_that_cannot_be_written_whole_is_no_card(self):
        a, b, c, d = self.names
        self.serve(self.names, {n: jpeg() for n in self.names})
        real = Path.write_bytes

        def write(path, data):
            if path.name == a:
                real(path, data[:100])
                raise OSError("disk full")
            return real(path, data)
        with mock.patch.object(PC, "_fetch", side_effect=self.fetch), mock.patch.object(Path, "write_bytes", write):
            got = PC.reuse(self.names, self.out / "og")
        self.assertEqual(got, {b, c, d})
        self.assertFalse((self.out / "og" / a).exists())

    def test_a_body_that_trickles_in_is_given_up_when_the_time_is_over(self):
        class Slow(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                self.send_response(200)
                self.end_headers()
                try:
                    for _ in range(40):
                        self.wfile.write(b"x" * 10)
                        self.wfile.flush()
                        time.sleep(0.1)
                except OSError:
                    pass

            def log_message(self, *a):
                pass
        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Slow)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        t = time.monotonic()
        self.assertIsNone(PC._fetch(f"http://127.0.0.1:{server.server_address[1]}/og/page-a.jpg", until=time.monotonic() + 0.5))
        self.assertLess(time.monotonic() - t, 2.5)          # the whole body would take 4 s, and no single wait ran into the socket's limit

    def test_the_bytes_come_over_http_and_a_missing_file_is_none(self):
        card = jpeg()

        class Live(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                found = self.path == "/og/page-a.jpg"
                self.send_response(200 if found else 404)
                self.end_headers()
                self.wfile.write(card if found else b"not found")

            def log_message(self, *a):
                pass
        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Live)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        base = f"http://127.0.0.1:{server.server_address[1]}/og/"
        self.assertEqual(PC._fetch(base + "page-a.jpg"), card)
        self.assertEqual(PC._fetch(base + "page-a.jpg", until=time.monotonic() + 5), card)
        self.assertIsNone(PC._fetch(base + "page-b.jpg"))
        self.assertIsNone(PC._fetch("http://127.0.0.1:9/og/page-a.jpg", timeout=2))   # nothing listens there
        self.assertIsNone(PC._fetch("not an address"))


class Built(Features):
    """A site built with its page cards: every page that is not an article points at a card of its own, and the file is there."""

    def setUp(self):
        super().setUp()
        self.addCleanup(PC.stop)   # a build that died half way must not leave the next test's pages with cards
        self.plain = self.out
        stub = lambda *a: a[-1].write_bytes(b"jpg") or True  # noqa: E731

        def draw(group, fragments, og):
            for n in group:
                (og / n).write_bytes(b"jpg")

        def photo_of(name, rows, base, out):   # the fixture's articles carry no picture: SAP's newest one is given one
            if name != "SAP":
                return None, None
            (Path(out) / "img").mkdir(parents=True, exist_ok=True)
            (Path(out) / "img" / "sap.jpg").write_bytes(b"jpg")
            return dict(rows[0], photo_file="SAP headquarters.jpg", photo_kind="company",
                        credit="Photo: Ada Example, CC BY 4.0, via Wikimedia Commons"), Path(out) / "img" / "sap.jpg"
        with mock.patch.object(site, "og_image", side_effect=stub), mock.patch.object(site, "share_card", side_effect=stub), \
                mock.patch.object(PC, "start", side_effect=begin), mock.patch.object(PC, "_sheet", side_effect=draw), \
                mock.patch.object(PC, "own_photo", side_effect=photo_of), contextlib.redirect_stdout(io.StringIO()) as said:
            self.out = site.build(self.root / "_site_cards", page_cards=True)
        self.said = said.getvalue()

    def image(self, rel, out=None):
        return re.search(r'og:image" content="([^"]+)"', ((out or self.out) / rel).read_text()).group(1)

    def pages(self):
        for f in sorted(self.out.rglob("*.html")):
            if 'property="og:image"' in f.read_text():
                yield "/" + str(f.relative_to(self.out))

    def test_each_kind_of_page_has_a_card_of_its_own(self):
        seen = {}
        for rel in ("c/sap/index.html", "t/markets/index.html", "about/index.html", "latest/index.html", "archive/index.html",
                    "explain/index.html", "explain/brent-crude/index.html", "standards/index.html", "search/index.html"):
            url = self.image(rel)
            self.assertRegex(url, r"/og/page-[a-z0-9-]+-[0-9a-f]{8}\.jpg$", rel)
            self.assertTrue((self.out / "og" / url.rsplit("/", 1)[-1]).exists(), rel)
            seen[rel] = url
        self.assertEqual(len(set(seen.values())), len(seen))   # no two of them share an image
        self.assertIn("/og/page-c-sap-", seen["c/sap/index.html"])
        self.assertIn("/og/page-explain-brent-crude-", seen["explain/brent-crude/index.html"])

    def test_no_page_but_a_missing_one_keeps_the_default_image(self):
        kept = [p for p in self.pages() if "og-default" in self.image(p.lstrip("/"))]
        self.assertEqual(kept, ["/404.html"])

    def test_every_image_a_page_names_is_in_the_build(self):
        for p in self.pages():
            url = self.image(p.lstrip("/"))
            path = url.split("boardread.news", 1)[-1].split("?", 1)[0]
            self.assertTrue((self.out / path.lstrip("/")).exists(), f"{p} names {url}")

    def test_a_card_says_its_size_to_the_reader_of_the_page(self):
        h = (self.out / "about" / "index.html").read_text()
        self.assertIn('<meta property="og:image:width" content="1200">', h)
        self.assertIn('<meta property="og:image:height" content="630">', h)
        self.assertIn('<meta name="twitter:card" content="summary_large_image">', h)

    def test_an_article_and_a_page_with_its_own_image_keep_theirs(self):
        own = {p: self.image(p.lstrip("/")) for p in self.pages() if "/og/page-" not in self.image(p.lstrip("/")) and p != "/404.html"}
        self.assertTrue(own["/s/2026-11-26-0900-1/index.html"].endswith("/og/2026-11-26-0900-1.jpg"))
        self.assertTrue(all(p.startswith(("/s/", "/play/")) for p in own), sorted(own))

    def test_the_front_page_of_a_day_without_a_number_has_a_card_too(self):
        self.assertIn("/og/page-home-", self.image("index.html"))

    def test_the_pages_of_the_archive_share_one_card(self):
        pages = sorted(p for p in self.pages() if p.startswith("/archive/"))
        self.assertGreaterEqual(len(pages), 2)
        self.assertEqual({self.image(p.lstrip("/")) for p in pages}, {self.image("archive/index.html")})

    def test_the_build_says_how_many_it_made_and_lists_them(self):
        cards = sorted(f.name for f in (self.out / "og").iterdir() if f.name.startswith("page-") and f.suffix == ".jpg")
        self.assertGreater(len(cards), 20)
        self.assertIn(f"site: {len(cards)} page cards, 0 of them copied from the live site\n", self.said)
        self.assertEqual(json.loads((self.out / "og" / PC.MANIFEST).read_text()), {"drawn": cards})

    def test_a_page_whose_card_shows_a_photo_prints_the_photos_credit(self):
        label = "Photo in the link preview:"
        h = (self.out / "c" / "sap" / "index.html").read_text()
        self.assertIn(label + ' Ada Example, <a href="https://creativecommons.org/licenses/by/4.0/" rel="license noopener">CC BY 4.0</a>, via '
                      '<a href="https://commons.wikimedia.org/wiki/File:SAP_headquarters.jpg"', h)
        self.assertLess(h.index("by RSS"), h.index(label))    # under the list, with the page's other small print
        self.assertEqual([p for p in self.pages() if p != "/c/sap/index.html" and label in (self.out / p.lstrip("/")).read_text()], [])
        self.assertNotIn(label, (self.plain / "c" / "sap" / "index.html").read_text())   # no card, no photo, no line

    def test_a_build_that_did_not_ask_draws_none(self):
        self.assertTrue(self.image("about/index.html", self.plain).endswith("/og-default.png"))
        self.assertEqual([f.name for f in (self.plain / "og").iterdir() if f.name.startswith("page-")], [])


# the fixture site is borrowed, its tests are not: they run in their own module, and each costs a site build
for _name in [n for n in vars(Features) if n.startswith("test_") and n not in vars(Built)]:
    setattr(Built, _name, None)
del Features, _name


@unittest.skipUnless(HAVE and Image, "needs Chrome, ffmpeg and Pillow")
class Drawn(Planning):
    """The cards as a browser draws them, read back as pixels."""

    @classmethod
    def setUpClass(cls):
        cls.dir = tempfile.TemporaryDirectory()
        out = Path(cls.dir.name) / "site"
        (out / "img").mkdir(parents=True)
        (out / "og").mkdir()
        assert PC.start(out)
        portrait = out / "img" / "p1.jpg"
        Image.new("RGB", (600, 800), (210, 210, 210)).save(portrait, quality=90)
        wide = out / "img" / "c1.jpg"
        Image.new("RGB", (960, 640), (120, 150, 190)).save(wide, quality=90)
        PC.register("/rankings/x/", "The most valuable private AI companies, by their latest priced round", "Read 1 Dec 2026",
                    rows=[("OpenAI", "$1.25T"), ("Databricks", "$190B"), ("Cognition", "$48B")])
        PC.register("/p/ada/", "Ada Lovelace", photo=portrait, shot=dict(size=(600, 800), focus=(0.5, 0.38), face=True, head=0.0))
        PC.register("/c/northwind/", "Northwind", photo=wide, shot=dict(size=(960, 640), focus=(0.5, 0.4), face=False, head=0.0))
        mark = Path(cls.dir.name) / "co-flip.svg"   # a stated size of another shape than the viewBox, as Flipkart's file has
        mark.write_text('<svg width="1200" height="800" xmlns="http://www.w3.org/2000/svg" viewBox="0 0 330 100">'
                        '<rect width="330" height="100" fill="#fff"/></svg>')
        PC.register("/c/flip/", "Flip", logo=mark.as_uri())
        cls.names = {k: PC.plan(path, title, line).rsplit("/", 1)[-1] for k, path, title, line in (
            ("topic", "/t/markets/", "Markets · BoardRead", "Equities, rates, currencies and commodities."),
            ("bare", "/t/ai/", "AI · BoardRead", ""),
            ("long", "/x/", "Editorial standards and corrections, set out in full for every reader of the site · BoardRead",
             "What a BoardRead article promises and how corrections work, with the dates of every change."),
            ("ranking", "/rankings/x/", "", ""), ("portrait", "/p/ada/", "", ""), ("scene", "/c/northwind/", "", ""),
            ("logo", "/c/flip/", "", ""))}
        with mock.patch.dict(os.environ, {"DESK_SITE_OFFLINE": "1"}):
            cls.result = PC.finish()
        cls.og = out / "og"

    @classmethod
    def tearDownClass(cls):
        PC.stop()
        cls.dir.cleanup()

    def setUp(self):   # the class drew once: nothing is planned per test
        pass

    def ink(self, key, box=None, floor=150):
        """(left, top, right, bottom) of the pixels lighter than `floor`, inside `box`."""
        with Image.open(self.og / self.names[key]) as im:
            self.assertEqual(im.size, (PC.W, PC.H))
            grey = im.convert("L")
            if box:
                grey = grey.crop(box)
            got = grey.point(lambda v: 255 if v > floor else 0).getbbox()
        if got and box:
            got = (got[0] + box[0], got[1] + box[1], got[2] + box[0], got[3] + box[1])
        return got

    def test_every_card_was_drawn(self):
        self.assertEqual(self.result, (len(self.names), 0, 0))

    def test_the_words_keep_the_article_cards_margins(self):
        for key in ("topic", "bare", "long", "ranking"):
            left, top, right, bottom = self.ink(key)
            self.assertGreaterEqual(left, 54, key)
            self.assertGreaterEqual(top, 38, key)
            self.assertLessEqual(right, PC.W - 54, key)
            self.assertLessEqual(bottom, PC.H - 24, key)

    def test_the_address_stands_bottom_right_on_every_card_of_words(self):
        # a ranking had its address bottom left, alone among the cards (second review, 12 Dec 2026)
        for key in ("topic", "bare", "long", "ranking", "logo"):
            left, top, right, bottom = self.ink(key, box=(0, PC.H - 60, PC.W, PC.H))
            self.assertGreater(left, PC.W // 2, key)
            self.assertGreaterEqual(right, PC.W - 62, key)

    def test_a_short_title_is_set_large_with_or_without_a_line_under_it(self):
        # the fit once read a title with no line under it as one that never fits and set it at 39 px
        for key in ("topic", "bare"):
            left, top, right, bottom = self.ink(key, box=(0, 120, PC.W, 560))
            self.assertGreater(bottom - top, 120, key)

    def test_a_long_title_is_shrunk_to_its_room_not_cut(self):
        left, top, right, bottom = self.ink("long", box=(0, 110, PC.W, PC.H))
        self.assertGreater(top, 112)          # it stops under the wordmark
        self.assertLess(self.ink("long", box=(0, 0, PC.W, 110))[3], 100)

    def test_an_upright_portrait_stands_whole_at_the_right_and_the_name_left_of_it(self):
        with Image.open(self.og / self.names["portrait"]) as im:
            grey = im.convert("L")
            right = grey.crop((860, 60, 1160, 300)).resize((1, 1)).getpixel((0, 0))
            left = grey.crop((60, 120, 500, 300)).resize((1, 1)).getpixel((0, 0))
        self.assertGreater(right, 150)        # the photo, not darkened
        self.assertLess(left, 60)             # its dark blurred copy
        name = self.ink("portrait", box=(0, 380, 700, 580), floor=200)
        self.assertGreaterEqual(name[0], 54)
        self.assertLess(name[2], PC.W - 472)  # the name ends before the face begins

    def test_a_logo_fills_the_size_it_was_given_whatever_size_its_file_states(self):
        # Flipkart's mark was drawn a third of its size on 12 Dec 2026: fitted by the 1200x800 its file states, then by its viewBox
        left, top, right, bottom = self.ink("logo", box=(PC.W // 2, 0, PC.W, 150))
        self.assertGreater(right - left, 195)
        self.assertGreater(bottom - top, 58)
        self.assertLessEqual(right, PC.W - 54)

    def test_a_scene_fills_the_card_under_the_fade(self):
        with Image.open(self.og / self.names["scene"]) as im:
            top = im.getpixel((900, 200))
            foot = im.getpixel((900, 600))
        self.assertGreater(top[2], 120)       # the photo
        self.assertLess(max(foot), 20)        # black where the name and the site stand
        name = self.ink("scene", box=(0, 400, 900, 580), floor=200)
        self.assertGreaterEqual(name[0], 54)


if __name__ == "__main__":
    unittest.main()
