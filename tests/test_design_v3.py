"""Post design v3, end to end: the markup contract of every cover layout, headline and photo edge cases rendered once each in
Chrome and passed through the gate, the margin ring of covers, slides and a story frame, the cut-out module, and the desk's
gate for a social cover. Nothing here needs the network beyond what the other Chrome tests already use (the fonts)."""
import json
import re
import shutil
import stat
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from aidaily import cards, cutout, desk, entities, gate, render
from aidaily import feedlayouts as FL
from aidaily import templates as T

HAVE = shutil.which("ffmpeg") and (Path(render.CHROME).exists() if render.CHROME.startswith("/") else shutil.which(render.CHROME))
CREDIT = "Photo: A. Author, CC BY 4.0, via Wikimedia Commons"
PD = "Photo: US Navy, Public domain, via Wikimedia Commons"

_TMP = None
FIX = {}      # name -> file uri of a fixture photo or logo
RENDERS = {}  # key -> (png path, the gate's measurement): one Chrome render and one measurement per page, shared by tests


def jpeg(name, w, h):
    p = Path(_TMP.name) / f"{name}.jpg"
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i", f"testsrc2=s={w}x{h}", "-frames:v", "1", str(p)], check=True)
    return p.as_uri()


def svg(name, shape):
    p = Path(_TMP.name) / f"{name}.svg"
    p.write_text(f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 200 60"><{shape} fill="#1a3a6b"/></svg>')
    return p.as_uri()


def setUpModule():
    global _TMP
    _TMP = tempfile.TemporaryDirectory()
    if not shutil.which("ffmpeg"):
        return
    for name, (w, h) in {"std": (1400, 900), "tiny": (120, 90), "portrait": (900, 1400), "wide": (2000, 600), "square": (1000, 1000)}.items():
        FIX[name] = jpeg(name, w, h)
    FIX["logo_a"] = svg("logo-a", 'rect x="10" y="10" width="180" height="40"')
    FIX["logo_b"] = svg("logo-b", 'circle cx="100" cy="30" r="28"')


def tearDownModule():
    _TMP.cleanup()


def story(headline, photo="", kind="company", extras=None, **kw):
    """A story the way the desk hands it to a cover: its assets resolved, a licensed photo of the subject (or none)."""
    s = {"title": headline, "headline": headline, "topic": "World", "category": "news", "source": "Reuters", "outlets": ["Reuters"],
         "timeline": [0], "published": "2026-12-01T10:00:00+00:00", "dek": "The report adds a second sentence to the headline.",
         "_assets": {"photo": photo, "credit": CREDIT if photo else "", "file": "Own premises.jpg" if photo else "", "kind": kind if photo else "",
                     "logo": "", "backer": "", "logos": [], "logo_names": [], "logo_meta": [], "alt": "", "ticker": None},
         "_extras": extras or {"portrait": None, "scene": None, "pair": []}}
    s.update(kw)
    return s


def shot(uri, f, credit=CREDIT):
    return {"uri": uri, "credit": credit, "file": f}


def rendered(key, html, fmt="feed"):
    """(png, measurement) of a page, rendered and measured once per key."""
    if key not in RENDERS:
        w, h = gate.size(fmt)
        png = Path(_TMP.name) / f"{re.sub(r'[^a-z0-9]+', '-', key.lower())}.png"
        render.shoot(html, png, w, h)
        RENDERS[key] = (png, gate.measure(html, fmt))
    return RENDERS[key]


def checked(key, html, fmt="feed", story_=None, layout="", require_visual=False):
    """gate.check on the page, reusing the measurement of the render."""
    png, m = rendered(key, html, fmt)
    with mock.patch.object(gate, "measure", return_value=m):
        return gate.check(html, fmt, png, story_, layout, "", require_visual=require_visual)


MONTHS = r"(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*"
DAYS = r"(?:Mon|Tues|Wednes|Thurs|Fri|Satur|Sun)day"


def visible(html):
    """The text a reader sees: the markup without its style, script and tags."""
    return re.sub(r"<[^>]+>", " ", re.sub(r"<(style|script).*?</\1>", "", html, flags=re.S))


class Contract(unittest.TestCase):
    """The markup every cover layout shares (no browser): one tab, one line, a window per photo, the credit, and nothing the
    design removed."""

    REMOVED = ("ACCENT", "COVER_BG", "DK_MUTED", "DK_LINE", "logo_chip", "CHIP_H", "CHIP_PAD", "CHIP_RADIUS", "_logo_block", "_motion_card",
               "_sourceline")
    REMOVED_FL = ("_badge", "cover_card", "text_cover", "photo_box", "empty_top", "_headline_sans", "_headline_fill")
    REMOVED_GATE = ("photo_text_problems", "face_box", "skin_under", "blank_chips")

    def layouts(self):
        """name -> (story, expected data-photo count, expected "visual")"""
        std = FIX["std"]
        pair = [("Donald Trump", shot(std, "Trump.jpg")), ("Vladimir Putin", shot(FIX["portrait"], "Putin.jpg", CREDIT.replace("CC BY 4.0", "CC BY 3.0")))]
        two = story("Trump says he asked Putin to pull back", std, "person", {"portrait": None, "scene": None, "pair": pair}, person="Donald Trump")
        place = story("Trump says he asked Putin to pull back", std, "person",
                      {"portrait": shot(FIX["portrait"], "Trump.jpg"), "scene": shot(std, "Moscow skyline.jpg"), "pair": []}, person="Donald Trump")
        return {"photo": (story("Nvidia opens a plant in Arizona", std), 1, "photo"),
                "number": (story("Alberta raises projected surplus to C$8.5 billion", std, figure="C$8.5 billion"), 1, "photo"),
                "split": (two, 2, "photo"), "place": (place, 2, "photo"),
                "type": (story("Fed holds rates as inflation cools"), 0, ""),
                "brief": (story("Fed holds rates as inflation cools"), 0, ""),
                "number, no picture": (story("Alberta raises projected surplus to C$8.5 billion", figure="C$8.5 billion"), 0, "figure")}

    def test_every_layout_has_the_same_skeleton(self):
        for name, (s, photos, visual) in self.layouts().items():
            layout = name.split(",")[0]
            with self.subTest(layout=name):
                html = FL.html(s, layout)
                self.assertEqual(html.count('class="tab"'), 1)
                self.assertEqual(html.count('class="rule"'), 1)
                self.assertEqual(html.count("data-photo"), photos)
                self.assertEqual(cards.visual(s, layout), visual)
                self.assertIn(T.FIELD, html)
                self.assertIn("<h1", html)
                self.assertIn("data-fill", html)                      # the headline grows into its room (feedlayouts.FIT)
                self.assertEqual([c["file"] for c in FL.credits(s, layout)] != [], photos > 0)
                text = visible(html)
                self.assertNotRegex(text, rf"\b\d{{1,2}}\s+{MONTHS}\b")     # no date on a cover
                self.assertNotRegex(text, rf"\b{MONTHS}\s+\d{{1,2}}\b")
                self.assertNotRegex(text, DAYS)
                self.assertNotIn("2026", text)
                for never in ("Reported by", "newsrooms", "newsroom", "border-radius", "gradient", "box-shadow", "data-chip", "data-badge",
                              "Backed by", "text-transform:uppercase"):
                    self.assertNotIn(never, html)
                self.assertEqual(sum(1 for t in re.findall(r'data-credit', html)), 1 if photos else 0)

    def test_the_credit_says_archive_and_edited_for_cc_by(self):
        std = FIX["std"]
        html = FL.html(story("Nvidia opens a plant in Arizona", std), "photo")
        credit = re.search(r'<div class="cr c-foot" data-credit>(.*?)</div>', html).group(1)
        self.assertTrue(credit.startswith("Archive photo, not from this event."), credit)
        self.assertTrue(credit.endswith(". Edited"), credit)
        s = story("Nvidia opens a plant in Arizona", std)
        s["_assets"]["credit"] = PD
        credit = re.search(r'<div class="cr c-foot" data-credit>(.*?)</div>', FL.html(s, "photo")).group(1)
        self.assertTrue(credit.startswith("Archive photo, not from this event."))
        self.assertNotIn("Edited", credit)
        # two photos: the archive line says so in the plural, and "Edited" stands once
        pair = [("Donald Trump", shot(std, "A.jpg")), ("Vladimir Putin", shot(std, "B.jpg"))]
        two = story("Trump says he asked Putin to pull back", std, "person", {"portrait": None, "scene": None, "pair": pair}, person="Donald Trump")
        credit = re.search(r'data-credit>(.*?)</div>', FL.html(two, "split")).group(1)
        self.assertTrue(credit.startswith("Archive photos, not from this event."), credit)
        self.assertEqual(credit.count("Edited"), 1)

    def test_a_person_the_headline_does_not_name_is_named_before_the_credit(self):
        s = story("Estonia closes its Friendship Bridge border crossing with Russia", FIX["square"], "person", person="Kristen Michal",
                  dek="Prime Minister Kristen Michal said the crossing would stay closed.")
        self.assertIn("<b>Kristen Michal.</b>", FL.html(s, "photo"))
        named = story("Estonia's Michal says the border crossing stays closed", FIX["square"], "person", person="Kristen Michal")
        self.assertNotIn("<b>", FL.html(named, "photo"))

    def test_a_solemn_cover_is_graphite_with_a_greyscale_photo(self):
        s = story("Veteran actor Bob Smith dies at 96", FIX["std"], "person", person="Bob Smith")
        html = FL.html(s, "photo")
        self.assertIn(cards.GRAPHITE, html)
        self.assertIn('class="card sol"', html)
        self.assertNotIn(T.FIELD, re.search(r'data-card style="[^"]*"', html).group(0))
        self.assertIn("grayscale", html)

    def test_a_story_at_the_breaking_bar_gets_a_second_tab(self):
        s = story("Arsenal beat Chelsea 2-1 in stoppage time", FIX["std"], score=desk.CONFIG["breaking_score"])
        html = FL.html(s, "photo")
        self.assertEqual(html.count('class="tab"'), 2)
        self.assertIn(">Breaking<", html)
        self.assertNotIn(">Breaking<", FL.html(story("Arsenal beat Chelsea 2-1 in stoppage time", FIX["std"]), "photo"))

    def test_a_sign_is_never_cropped_and_a_face_is_marked_for_the_gate(self):
        s = story("Verizon buys Fidium", FIX["wide"])
        s["_assets"]["file"] = "Verizon store sign.jpg"
        html = FL.html(s, "photo")
        self.assertIn("data-lettering", html)
        win = re.search(r'class="win" style="left:\d+px;top:(\d+)px;width:(\d+)px;height:(\d+)px"', html)
        self.assertEqual(int(win.group(1)) + int(win.group(3)), cards.LINE_Y)
        self.assertEqual(int(win.group(3)), round(int(win.group(2)) / (2000 / 600)))

    def test_the_removed_names_are_gone(self):
        for name in self.REMOVED:
            self.assertFalse(hasattr(T, name), f"templates.{name}")
        for name in self.REMOVED_FL:
            self.assertFalse(hasattr(FL, name), f"feedlayouts.{name}")
        for name in self.REMOVED_GATE:
            self.assertFalse(hasattr(gate, name), f"gate.{name}")
        self.assertEqual((T.RENDER_VERSION, gate.GATE_VERSION), (3, 4))
        self.assertFalse(T.hook_shown({"headline": "x", "dek": "y"}))

    def test_the_caption_points_to_the_article_and_the_cover_does_not_count_newsrooms(self):
        self.assertEqual(desk.site_line(""), "")
        line = desk.site_line("2026-12-02-1000-1")
        self.assertTrue(line.startswith("Full article and sources: ") and line.endswith("/s/2026-12-02-1000-1"), line)
        self.assertNotIn("https://", line)
        m = {"headline": "Nvidia opens a plant in Arizona", "url": "u", "source": "Reuters"}
        s = {"title": m["headline"], "dek": "It adds.", "outlets": ["Reuters"], "topic": "Tech"}
        with_id = desk.caption(m, s, pid="2026-12-02-1000-1")
        self.assertIn(line, with_id)
        self.assertLess(with_id.index("Reported by"), with_id.index(line))
        self.assertNotIn("Full article and sources", desk.caption(m, s))


CASES = {}


def case(name, headline, photo="std", kind="company", layout="photo", visual=True, check_story=True, **kw):
    """One cover edge case: name, the story's headline, the fixture photo (or none) and the layout it is drawn in."""
    def build():
        uri = FIX.get(photo, "") if photo else ""
        s = story(headline, uri, kind, **kw)
        return s, layout, visual and bool(uri)
    CASES[name] = build


WORD = "Bundesverfassungsgerichtsurteil"
H90 = "Senegal's Faye says the Assembly's budget rejection has no legal weight as IMF loan talks stall"[:90]
H90 = H90 if not H90.endswith(" ") else H90[:-1] + "."
H118 = ("Prime Minister says the government will not withdraw the controversial tax reform despite weeks of protest and two strikes now")[:118]
case("two_words", "Fed holds")
case("ninety_characters", H90)
case("long_118_characters", H118)
case("german_compound", f"{WORD} kippt Reform in Mecklenburg-Vorpommern")
case("sefcovic", "Šefčovič says EU trade ministers met in Brussels", kind="person", person="Maroš Šefčovič")
case("djokovic", "Đoković wins the Paris Masters final in straight sets", kind="person", person="Novak Đoković")
case("erdogan", "Erdoğan says Turkey will host the next summit", kind="person", person="Recep Tayyip Erdoğan")
case("right_to_left", "Saudi crown prince Mohammed bin Salman (محمد بن سلمان) signs the energy deal in Riyadh", kind="person", person="Mohammed bin Salman")
case("typographer_quotes", "Faye says “no legal weight” as IMF talks stall; it’s ‘over’, he adds")
case("figure_with_currency_unit", "Alberta raises projected surplus to C$8.5 billion", layout="number", figure="C$8.5 billion")
case("figure_percent", "Tariffs cut imports by 40% in the first quarter", layout="number", figure="40%", photo="")
case("no_photo", "Fed holds rates as inflation cools", photo="", layout="type")
case("tiny_photo", "Nvidia opens a plant in Arizona", photo="tiny")
case("portrait_photo", "Jensen Huang opens the Nvidia plant in Arizona", photo="portrait", kind="person", person="Jensen Huang")
case("very_wide_photo", "Nvidia opens a plant in Arizona", photo="wide")
case("two_logos", "Amazon and Microsoft sign a cloud deal worth billions", company="Amazon")
case("no_logo", "Nvidia opens a plant in Arizona")
case("solemn", "Veteran actor Bob Smith dies at 96", kind="person", person="Bob Smith")
case("breaking_scoreline", "Arsenal beat Chelsea 2-1 in stoppage time", score=999)


def build_case(name):
    s, layout, visual = CASES[name]()
    if name == "two_logos":
        s["_assets"].update(logos=[FIX["logo_a"], FIX["logo_b"]], logo_names=["Amazon", "Microsoft"], logo_meta=[{}, {}])
    if name == "breaking_scoreline":
        s["score"] = desk.CONFIG["breaking_score"]
    return s, layout, visual


@unittest.skipUnless(HAVE, "needs ffmpeg and Chrome")
class EdgeCovers(unittest.TestCase):
    """Each edge case is rendered once in Chrome and must pass every gate rule (margins, contrast, fonts, faces, credit, a visual)."""

    def setUp(self):
        p = mock.patch.object(T, "domain", return_value="boardread.news")
        p.start()
        self.addCleanup(p.stop)

    def run_case(self, name, extra=None):
        s, layout, visual = build_case(name)
        html = FL.html(s, layout)
        problems = checked(name, html, "feed", s, layout, require_visual=visual)
        self.assertEqual(problems, [], name)
        if extra:
            extra(html)
        return html

    def test_two_words(self):
        self.run_case("two_words")

    def test_ninety_characters(self):
        self.assertEqual(len(H90), 90)
        self.run_case("ninety_characters")

    def test_118_characters(self):
        self.assertEqual(len(H118), 118)
        self.run_case("long_118_characters")

    def test_a_german_compound_breaks_inside_the_card(self):
        self.assertGreaterEqual(len(WORD), 30)
        self.run_case("german_compound")

    def test_non_ascii_names(self):
        for name in ("sefcovic", "djokovic", "erdogan"):
            with self.subTest(case=name):
                self.run_case(name)

    def test_a_right_to_left_name_inside_an_english_headline(self):
        self.run_case("right_to_left")

    def test_typographers_quotes(self):
        html = self.run_case("typographer_quotes")
        self.assertIn("“no legal weight”", html)
        self.assertNotIn("&#x27;", html)

    def test_a_figure_with_a_unit(self):
        html = self.run_case("figure_with_currency_unit")
        self.assertIn(">C$8.5B<", html)

    def test_a_percentage_figure_with_no_photo(self):
        html = self.run_case("figure_percent")
        self.assertIn(">40%<", html)

    # Regression (found 2 Dec 2026, fixed the same day): a cover with no picture ("Fed holds rates as inflation cools", dek "The report adds a second sentence
    # to the headline.", layout type) renders with an empty band of 21 percent of the canvas (gate.DEAD is 15): the headline column
    # above the line is sized for a figure or logos that are not there. The same cover also fails the 15 percent rule in Margins.
    def test_no_photo(self):
        s, layout, _ = build_case("no_photo")
        self.assertEqual(cards.visual(s, layout), "")
        self.run_case("no_photo")

    def test_a_tiny_photo(self):
        self.run_case("tiny_photo")

    def test_a_portrait_photo(self):
        self.run_case("portrait_photo")

    def test_a_very_wide_photo(self):
        self.run_case("very_wide_photo")

    def test_two_logos(self):
        html = self.run_case("two_logos")
        self.assertEqual(html.count("data-logo"), 2)

    def test_no_logo(self):
        html = self.run_case("no_logo")
        self.assertNotIn("data-logo", html)

    def test_a_solemn_headline(self):
        self.run_case("solemn")

    def test_a_breaking_scoreline(self):
        html = self.run_case("breaking_scoreline")
        self.assertEqual(html.count('class="tab"'), 2)


def slides():
    """name -> html of every kind of later slide, each with the data it is given."""
    s = story("Verizon is in talks to buy broadband operator Fidium for about $6 billion", figure="$6B",
              dek="Verizon would pay $6B for the fibre operator, Bloomberg reported.", outlets=["Financial Times", "Bloomberg", "Mint"])
    news = [f"Newsroom {i}" for i in range(1, 10)]
    pts = [(f"2026-1{i // 10}-{i % 10 + 1:02d}", 80 + i * 1.7) for i in range(12)]
    up, down = "▲ 0.0016", "▼ 0.0016"
    close = [("Currencies", [(f"EUR/{c}", f"1.{i}991", up if i % 2 else down, "23 Nov") for i, c in enumerate(("USD", "GBP", "JPY", "TRY", "CHF"))]),
             ("Rates", [("ECB deposit rate", "2.50%", "unchanged", "16 Sep"), ("US 2-year", "4.58%", down, "23 Nov"), ("US 10-year", "4.85%", up, "23 Nov")]),
             ("Energy", [("Brent", "$91.80", up, "20 Nov"), ("WTI", "$82.24", down, "20 Nov"), ("Natural gas", "$3.10", "unchanged", "20 Nov")])]
    return {"detail": T.detail(s, " ".join(["Verizon said the deal would extend its fibre network to millions of homes in New England."] * 6), ["Financial Times", "Bloomberg"], fill=True),
            "number_slide": T.number_slide(s), "sources_3": T.sources_slide(s, news[:3]),
            "sources_9": T.sources_slide(s, news, cta=True),
            "feed_chart": T.feed_chart("Brent", pts, "$80.00 (2 Nov)", "$99.40 (23 Nov)", "Up 24.3% since 2 Nov", "3 weeks", "23 Nov 2026",
                                       "Source: U.S. Energy Information Administration."),
            "feed_close": T.feed_close(close, "23 Nov 2026", "Source: ECB, U.S. Treasury.")}


def ring(png, m, ground, w=1080, h=1350, side=72, top=64):
    """(count, first) of pixels in the outer ring (outside side/top margins) that are not the ground, outside every photo window
    and every data-bleed part of the page."""
    raw = gate._raw(png, w, h)
    assert raw is not None, "the screenshot could not be decoded"
    skip = [(r["x1"] - 1, r["y1"] - 1, r["x2"] + 1, r["y2"] + 1) for r in (m.get("photos") or []) + (m.get("bleeds") or [])]
    bad, first = 0, None
    for y in range(h):
        edge_row = y < top or y >= h - top
        for x in range(w):
            if not edge_row and side <= x < w - side:
                continue
            if any(a <= x < c and b <= y < d for a, b, c, d in skip):
                continue
            i = (y * w + x) * 3
            if max(abs(raw[i + k] - ground[k]) for k in range(3)) > 24:
                bad += 1
                first = first or (x, y)
    return bad, first


GLYPH_SLACK = 40


def hex_rgb(h):
    return tuple(int(h.lstrip("#")[i:i + 2], 16) for i in (0, 2, 4))


@unittest.skipUnless(HAVE, "needs ffmpeg and Chrome")
class Margins(unittest.TestCase):
    """The outer ring of a feed card (72 px at the sides, 64 px top and bottom) holds only the ground, except where the page marks a
    photo or a full-bleed part; and the gate finds nothing wrong with the page."""

    def setUp(self):
        p = mock.patch.object(T, "domain", return_value="boardread.news")
        p.start()
        self.addCleanup(p.stop)

    def scan(self, key, html, ground=T.FIELD, fmt="feed", story_=None, layout=""):
        png, m = rendered(key, html, fmt)
        if fmt == "feed":
            self.assertEqual(gate.margin_ink(png, m, "feed"), [], key)
            bad, first = ring(png, m, hex_rgb(ground))
            # a few antialiased pixels of a glyph's overhang (a serif capital leaves its box by a pixel or two) are not ink in the margin
            self.assertLessEqual(bad, GLYPH_SLACK, f"{key}: {bad} pixels in the margin ring are not the ground, first at {first}")
        else:  # a 9:16 frame: the sides only (its photo runs edge to edge), the top and bottom 250 px are the apps' own
            bad, first = ring(png, m, hex_rgb(ground), 1080, 1920, 72, 0)
            self.assertLessEqual(bad, GLYPH_SLACK, f"{key}: {bad} pixels in the side margins are not the ground, first at {first}")
        self.assertEqual(checked(key, html, fmt, story_, layout), [], key)

    def test_covers(self):
        for name in ("ninety_characters", "german_compound", "figure_with_currency_unit", "two_logos", "very_wide_photo", "breaking_scoreline"):
            s, layout, visual = build_case(name)
            with self.subTest(cover=name):
                self.scan(name, FL.html(s, layout), story_=s, layout=layout)

    def test_a_cover_without_a_picture_keeps_its_margins(self):
        s, layout, _ = build_case("no_photo")
        png, m = rendered("no_photo", FL.html(s, layout))
        self.assertEqual(gate.margin_ink(png, m, "feed"), [])
        self.assertLessEqual(ring(png, m, hex_rgb(T.FIELD))[0], GLYPH_SLACK)

    def test_a_solemn_cover_keeps_its_margin_on_graphite(self):
        s, layout, _ = build_case("solemn")
        self.scan("solemn", FL.html(s, layout), cards.GRAPHITE, story_=s, layout=layout)

    def test_slides(self):
        for name, html in slides().items():
            if name == "feed_chart":
                continue
            with self.subTest(slide=name):
                self.scan(name, html)

    # Regression (found 2 Dec 2026, fixed the same day): T.feed_chart draws the chart svg 936 px wide from x 72 with overflow visible, so the last point's
    # dot (radius 13 plus a 6 px halo) hangs about 19 px past x 1008 into the right margin: 400 ink pixels in the margin ring.
    def test_the_chart_slide_keeps_its_last_point_inside_the_margin(self):
        self.scan("feed_chart", slides()["feed_chart"])

    def test_a_story_frame(self):
        html = T.story_list("Last 12<br>hours.", ["Fed holds rates", "ECB picks president", "Nvidia halts chips"], "29 Nov",
                            lead_photo=FIX["std"], lead_credit=CREDIT, kicker="Last 12 hours")
        self.scan("frame_list", html, fmt="story")


class CutOut(unittest.TestCase):
    """aidaily.cutout: a subject matte, off by default, never trusted when it is a speck or the whole frame."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name)
        self.photo = self.dir / "p.jpg"
        self.photo.write_bytes(b"not really a jpeg, the fake tool never reads it")
        for p in (mock.patch.object(entities, "CACHE", self.dir / "cache"), mock.patch.dict(desk.CONFIG["growth"], {"cutouts": True})):
            p.start()
            self.addCleanup(p.stop)
        (self.dir / "cache").mkdir()

    def alpha_png(self, name, x, y, w, h, size=100):
        """A PNG with alpha: transparent, with an opaque white box of the given pixels."""
        out = self.dir / name
        if not (w and h):  # nothing opaque at all
            w = h = 1
            x = y = size - 1
            cmd = ["-i", f"color=c=black@0:s={size}x{size},format=rgba", "-vf", "format=rgba"]
        else:
            cmd = ["-i", f"color=c=black@0:s={size}x{size},format=rgba", "-f", "lavfi", "-i", f"color=c=white:s={w}x{h},format=rgba",
                   "-filter_complex", f"[0][1]overlay={x}:{y}:format=auto"]
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi"] + cmd + ["-frames:v", "1", str(out)], check=True)
        return out

    def fake_tool(self, body):
        tool = self.dir / "tool.sh"
        tool.write_text("#!/bin/sh\n" + body + "\n")
        tool.chmod(tool.stat().st_mode | stat.S_IXUSR)
        return mock.patch.object(cutout, "_tool", return_value=tool)

    @unittest.skipUnless(shutil.which("ffmpeg"), "needs ffmpeg")
    def test_coverage_and_bbox_read_the_alpha(self):
        half = self.alpha_png("half.png", 0, 0, 100, 50)
        self.assertAlmostEqual(cutout.coverage(half), 0.5, delta=0.03)
        speck = self.alpha_png("speck.png", 10, 10, 10, 10)
        self.assertAlmostEqual(cutout.coverage(speck), 0.01, delta=0.02)
        self.assertEqual(cutout.coverage(self.dir / "missing.png"), 0.0)
        x1, y1, x2, y2 = cutout.bbox(self.alpha_png("box.png", 20, 10, 40, 60))
        for got, want in zip((x1, y1, x2, y2), (0.2, 0.1, 0.6, 0.7)):
            self.assertAlmostEqual(got, want, delta=0.03)

    def test_off_by_default_and_without_a_photo(self):
        with self.fake_tool("exit 1") as tool:
            with mock.patch.dict(desk.CONFIG["growth"], {"cutouts": False}):
                self.assertIsNone(cutout.make(self.photo))
                self.assertFalse(cutout.available())
            tool.assert_not_called()
            self.assertIsNone(cutout.make(self.dir / "absent.jpg"))
            tool.assert_not_called()

    def test_no_provider_here_means_none(self):
        with mock.patch.object(cutout, "_tool", return_value=None):
            self.assertFalse(cutout.available())
            self.assertIsNone(cutout.make(self.photo))

    def test_a_failing_tool_leaves_nothing_behind(self):
        with self.fake_tool("exit 3"):
            self.assertIsNone(cutout.make(self.photo))
        self.assertEqual(list((self.dir / "cache").glob("cut-*.png")), [])

    def test_a_tool_that_writes_nothing(self):
        with self.fake_tool("exit 0"):
            self.assertIsNone(cutout.make(self.photo))

    @unittest.skipUnless(shutil.which("ffmpeg"), "needs ffmpeg")
    def test_a_speck_and_the_whole_frame_are_refused_and_a_subject_is_kept(self):
        for name, box, want in (("speck.png", (10, 10, 10, 10), False), ("everything.png", (0, 0, 100, 100), False),
                                ("subject.png", (20, 10, 50, 80), True)):
            src = self.alpha_png(name, *box)
            with self.subTest(matte=name), self.fake_tool(f'cp "{src}" "$2"'):
                got = cutout.make(self.photo)
                if want:
                    self.assertIsNotNone(got)
                    self.assertTrue(got.exists())
                    self.assertTrue(cutout.MIN_AREA <= cutout.coverage(got) <= cutout.MAX_AREA)
                else:
                    self.assertIsNone(got)
            for stale in (self.dir / "cache").glob("cut-*.png"):  # the next matte is cut from the same photo: start clean
                stale.unlink()

    @unittest.skipUnless(shutil.which("ffmpeg"), "needs ffmpeg")
    def test_a_made_cutout_is_cached_by_the_photos_content(self):
        src = self.alpha_png("subject.png", 20, 10, 50, 80)
        log = self.dir / "runs.log"
        with self.fake_tool(f'echo run >> "{log}"; cp "{src}" "$2"'):
            first = cutout.make(self.photo)
            second = cutout.make(self.photo)
        self.assertEqual(first, second)
        self.assertEqual(log.read_text().split(), ["run"])  # the matte is cut once, then read from the cache
        self.assertEqual(len(list((self.dir / "cache").glob("cut-*.png"))), 1)


class SocialGate(unittest.TestCase):
    """desk._gate with social=True: a cover bound for a social feed must show a picture. Rendering is not needed: the gate's
    measurement is mocked, as in test_gate.Queue."""

    M = {"text": [], "chips": [], "credits": [], "clipped": [], "photos": [], "plates": [], "bleeds": [], "fonts": [], "logos": [],
         "credit_text": [], "all": ""}

    def gate(self, visuals, social=True):
        with mock.patch.object(gate, "measure", return_value=dict(self.M, visuals=visuals)):
            return desk._gate("<html>", None, None, "photo", "", "feed", social=social)

    def test_a_cover_without_a_visual_is_a_problem_for_social_only(self):
        self.assertIn("a cover without a visual", self.gate(0))
        self.assertEqual(self.gate(1), [])
        self.assertNotIn("a cover without a visual", self.gate(0, social=False))

    def test_a_chart_or_a_figure_counts_as_a_visual(self):
        # the page reports data-chart and data-art parts in the same count as photos
        self.assertEqual(self.gate(2), [])

    def test_the_card_step_does_not_demand_one_itself(self):
        """desk._card must not pass require_visual: a cover without a picture is not a gate failure and does not hold the post
        (the queue files it under the web tier instead)."""
        import inspect
        self.assertNotIn("social=True", inspect.getsource(desk._card))
        self.assertNotIn("require_visual", inspect.getsource(desk._card))


if __name__ == "__main__":
    unittest.main()


class Details(unittest.TestCase):
    """Small rules of the system that need no browser."""

    def test_a_wide_head_without_skin_in_its_box_is_not_a_face(self):
        # Tencent's towers at dusk (2 Dec 2026): the finder returned a head 59 percent of the frame wide near the top; 34
        # percent of its box was skin-toned, against 60 to 68 percent on the five real portraits measured that day
        with tempfile.TemporaryDirectory() as tmp:
            photo = Path(tmp) / "hq.jpg"
            photo.write_bytes(b"x")
            for skin, want in ((0.34, False), (0.62, True)):
                with mock.patch.object(FL.focus, "detect_face", return_value=(0.70, 0.06, 0.59)), \
                        mock.patch.object(FL, "_box_skin", return_value=skin):
                    self.assertIs(FL._face(photo.as_uri()), want)
            with mock.patch.object(FL.focus, "detect_face", return_value=(0.5, 0.8, 0.59)):   # low in the frame: never a portrait
                self.assertFalse(FL._face(photo.as_uri()))

    def test_a_dek_that_repeats_the_headline_is_told_from_one_that_adds(self):
        self.assertTrue(cards._repeats("SAP explores 10,000 job cuts, it says.", "SAP explores at least 10,000 job cuts"))
        self.assertFalse(cards._repeats("The software group is the latest to restructure.", "SAP explores at least 10,000 job cuts"))
        self.assertFalse(cards._repeats("", "SAP explores at least 10,000 job cuts"))

    @unittest.skipUnless(shutil.which("ffmpeg"), "needs ffmpeg")
    def test_a_logo_file_with_its_own_pale_ground_is_left_off_the_field(self):
        with tempfile.TemporaryDirectory() as tmp:
            boxed, clear, tile = (Path(tmp) / n for n in ("boxed.png", "clear.png", "tile.png"))
            draw = lambda out, src, vf: subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i", src, "-vf", vf,  # noqa: E731
                                                        "-frames:v", "1", str(out)], check=True)
            draw(boxed, "color=c=white:s=300x100", "drawbox=x=40:y=30:w=220:h=40:color=black:t=fill,format=rgb24")
            draw(clear, "color=c=black@0.0:s=300x100,format=rgba", "drawbox=x=40:y=30:w=220:h=40:color=black:t=fill")
            draw(tile, "color=c=0x1d70b8:s=300x100", "format=rgb24")
            T.logo_on_field.cache_clear()
            self.assertFalse(T.logo_on_field(boxed.as_uri()))   # a white box round the mark
            self.assertTrue(T.logo_on_field(clear.as_uri()))
            self.assertTrue(T.logo_on_field(tile.as_uri()))     # a logo that is its own coloured tile
            self.assertTrue(T.logo_on_field((Path(tmp) / "mark.svg").as_uri()))

    def test_two_logos_share_a_row_and_a_long_pair_is_scaled_to_the_card(self):
        with tempfile.TemporaryDirectory() as tmp:
            def mark(name, w):
                p = Path(tmp) / f"{name}.svg"
                p.write_text(f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w} 100"><rect width="{w}" height="100" fill="#123"/></svg>')
                return p.as_uri()
            for widths in ((300, 280), (620, 560)):
                a, b = mark("a", widths[0]), mark("b", widths[1])
                s = story("Acme and Bolt sign a supply deal", company="Acme")
                s["_assets"].update(logos=[a, b], logo_names=["Acme", "Bolt"])
                html, height = cards.crown(s, s["_assets"], "", False)
                self.assertIn("flex-direction:row", html)
                got = [int(x) for x in re.findall(r'data-logo src="[^"]+" style="width:(\d+)px', html)]
                self.assertEqual(len(got), 2)
                self.assertLessEqual(sum(got) + cards.ROW_GAP, cards.W - 2 * cards.MX)
                self.assertLess(height, 140)

    def test_the_sources_slide_prints_names_and_no_count(self):
        s = story("Verizon is in talks to buy Fidium")
        html = T.sources_slide(s, ["Reuters", "Bloomberg", "Nikkei Asia"])
        text = re.sub(r"<[^>]+>", " ", html.split("</style>", 1)[-1])
        self.assertIn("Reported by", text)
        for name in ("Reuters", "Bloomberg", "Nikkei Asia"):
            self.assertIn(name, text)
        self.assertNotRegex(text, r"\d+ newsrooms")

    def test_a_photo_marked_untouched_keeps_its_own_shape(self):
        # a press-room photo whose terms forbid edits (owner's decision of 2 Dec 2026): shown whole, never cropped
        for size, shape in (((2000, 600), 2000 / 600), ((600, 1200), 0.5)):
            with tempfile.TemporaryDirectory() as tmp, mock.patch.object(cards, "_aspect", return_value=shape):
                s = story("Acme opens a plant in Ohio", photo=(Path(tmp) / "p.jpg").as_uri())
                s["_assets"]["untouched"] = True
                html, _, _ = cards._pictures(s, s["_assets"], "photo", cards.TOP, False)
                w, h = (int(x) for x in re.search(r'class="win" style="left:\d+px;top:\d+px;width:(\d+)px;height:(\d+)px', html).groups())
                self.assertAlmostEqual(w / h, shape, delta=0.01, msg=str(size))
                self.assertLessEqual(w, cards.W - 2 * cards.MX)
                self.assertLessEqual(h, cards.LINE_Y - cards.TOP)

    def test_a_portrait_stands_beside_its_figure_and_a_wide_photo_under_it(self):
        # under a figure set across the card a tight portrait lost its forehead and chin (Spain's turnout, 29 Nov 2026)
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(cutout, "available", return_value=False):
            for shape, beside in ((0.75, True), (1.5, False)):
                with mock.patch.object(cards, "_aspect", return_value=shape):
                    s = story("Spain's election turnout reaches a record 67.7%", photo=(Path(tmp) / "p.jpg").as_uri(), kind="person",
                              person="Pedro Sánchez", figure="67.7%")
                    html = cards.cover(s, "number")
                    w = int(re.search(r'class="win" style="left:\d+px;top:\d+px;width:(\d+)px', html).group(1))
                    fig = re.search(r'class="fig num c-chips"[^>]*style="([^"]+)"', html).group(1)
                    self.assertEqual(w < 500, beside, shape)
                    self.assertEqual("bottom:" in fig, beside, shape)   # beside: the figure stands on the line
                    self.assertIn(">67.7%<", html)
