"""Post design v3, end to end: the markup contract of every cover layout in both families (the plate over a photo that fills the
card, and the window on the field that a photo which may not be covered keeps), headline and photo edge cases rendered once each
in Chrome and passed through the gate, the margin ring of covers, slides and a story frame, the cut-out module, and the desk's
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


def bare(html):
    """The page without its scripts, which the card's markup is followed by."""
    return re.sub(r"<script.*?</script>", "", html, flags=re.S)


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

    def common(self, s, layout, html, photos):
        """What every cover says, whichever family it is in."""
        plate = photos and "data-lockup" in html     # render 5: the wordmark is plain white type top left, not a tab
        self.assertEqual(html.count('class="tab"'), 0 if plate else 1)
        self.assertEqual(html.count('class="fdmark'), 1 if plate else 0)
        self.assertEqual(html.count("data-photo"), photos)
        self.assertEqual(cards.visual(s, layout), "photo" if photos else cards.visual(s, layout))
        self.assertIn("<h1", html)
        self.assertIn("data-fill", html)                      # the headline grows into its room (feedlayouts.FIT)
        self.assertEqual([c["file"] for c in FL.credits(s, layout)] != [], photos > 0)
        text = visible(html)
        self.assertNotRegex(text, rf"\b\d{{1,2}}\s+{MONTHS}\b")     # no date on a cover
        self.assertNotRegex(text, rf"\b{MONTHS}\s+\d{{1,2}}\b")
        self.assertNotRegex(text, DAYS)
        self.assertNotIn("2026", text)
        # the black fade and the small grey label of a photo cover (render 5) are the one place a gradient and capitals stand
        for never in ("Reported by", "newsrooms", "newsroom", "border-radius", "box-shadow", "data-chip", "data-badge", "Backed by",
                      *(() if plate else ("gradient", "text-transform:uppercase"))):
            self.assertNotIn(never, re.sub(r"<style>.*?</style>", "", bare(html), flags=re.S))   # the markup; the sheet holds the fade's classes
        self.assertEqual(sum(1 for t in re.findall(r'data-credit', html)), 1 if photos else 0)




    def test_split_and_place_are_two_fills_and_label_only_a_name_the_headline_lacks(self):
        for name, headline, who in (("split", "Trump says he asked Putin to pull back", []),                   # both named: no name in the label
                                    ("split", "Two leaders met in Geneva on Monday", ["Donald Trump", "Vladimir Putin"]),
                                    ("split", "Trump says he met the Russian leader", ["Vladimir Putin"]),     # the second only
                                    ("place", "Trump says he asked Putin to pull back", [])):
            s = dict(self.layouts()[name][0], headline=headline, title=headline, dek="Donald Trump and Vladimir Putin met in Geneva.")
            html = FL.html(s, name)
            with self.subTest(layout=name, headline=headline):
                self.assertEqual(html.count('class="fill"'), 2)
                halves = [int(w) for w in re.findall(r'class="fill" style="left:\d+px;top:0;width:(\d+)px;height:1350px"', html)]
                self.assertEqual(len(halves), 2)
                self.assertLessEqual(abs(halves[0] - halves[1]), 2)
                self.assertEqual(sum(halves) + cards.GAP, cards.W)
                inner = re.search(r'<div class="fdtop c-meta" data-text>([^<]*)</div>', html).group(1)   # "Topic" or "Topic · Names"
                self.assertEqual(inner.split(" · ", 1)[1] if " · " in inner else "", " and ".join(who))
                self.assertEqual(html.count("data-lockup"), 1)
                self.assertEqual(html.count("data-credit>"), 1)


    def test_the_credit_says_archive_and_edited_for_cc_by(self):
        std = FIX["std"]
        html = FL.html(story("Nvidia opens a plant in Arizona", std), "photo")
        credit = re.search(r'data-credit>(.*?)</div>', html).group(1)
        self.assertTrue(credit.startswith("Archive photo from before this event."), credit)
        self.assertTrue(credit.endswith(", edited"), credit)   # one form on a cover: ", edited" after the licence
        s = story("Nvidia opens a plant in Arizona", std)
        s["_assets"]["credit"] = PD
        credit = re.search(r'data-credit>(.*?)</div>', FL.html(s, "photo")).group(1)
        self.assertTrue(credit.startswith("Archive photo from before this event."))
        self.assertNotIn("edited", credit.lower())
        # two photos: the archive line says so in the plural, and "Edited" stands once
        pair = [("Donald Trump", shot(std, "A.jpg")), ("Vladimir Putin", shot(std, "B.jpg"))]
        two = story("Trump says he asked Putin to pull back", std, "person", {"portrait": None, "scene": None, "pair": pair}, person="Donald Trump")
        credit = re.search(r'data-credit>(.*?)</div>', FL.html(two, "split")).group(1)
        self.assertTrue(credit.startswith("Archive photos from before this event."), credit)
        self.assertEqual(credit.lower().count("edited"), 1)

    def test_a_person_the_headline_does_not_name_is_named_on_a_label(self):
        # the face is read as the person the words name: any other person is named on a paper label at the top left
        s = story("Estonia closes its Friendship Bridge border crossing with Russia", FIX["square"], "person", person="Kristen Michal",
                  dek="Prime Minister Kristen Michal said the crossing would stay closed.")
        html = FL.html(s, "photo")
        self.assertEqual(cards.framing(s, "photo"), "plate")
        self.assertRegex(html, r'<div class="fdtop c-meta" data-text>[^<]*· Kristen Michal</div>')    # in the small grey label above the headline
        self.assertNotIn("<b>", html)                           # no longer bold text before the credit
        self.assertNotIn("Kristen Michal.", re.search(r"data-credit>(.*?)</div>", html).group(1))
        named = story("Estonia's Michal says the border crossing stays closed", FIX["square"], "person", person="Kristen Michal")
        self.assertNotIn("Kristen Michal</div>", FL.html(named, "photo"))
        self.assertNotIn("<b>", FL.html(named, "photo"))

    def test_a_company_photo_has_no_name_label_and_its_logo_stands_top_right_only_if_the_picture_is_its_own(self):
        s = story("Nvidia opens a plant in Arizona", FIX["std"], company="Nvidia")
        self.assertNotIn("Nvidia</div>", FL.html(s, "photo"))
        s["_assets"].update(logos=[FIX["logo_a"]], logo_names=["Nvidia"], logo_meta=[{}], file="Nvidia headquarters.jpg")
        html = FL.html(s, "photo")
        self.assertEqual(html.count("data-logo"), 1, "the premises' own logo stands top right, under the slide counter's zone")
        self.assertNotIn("data-logo", html.split("data-lockup", 1)[1])   # none in the text block: it would say the name twice
        # premises whose file does not carry the company's name are not justified as its own: no logo
        s["_assets"]["file"] = "Own premises.jpg"
        self.assertNotIn("data-logo", FL.html(s, "photo"))
        # a photo of the company's own sign says the name already
        s["_assets"]["file"] = "Nvidia store sign.jpg"
        self.assertNotIn("data-logo", FL.html(s, "photo"))
        # a person's photo carries the subject's logo only beside a head the cover can place: this test frame has none to find,
        # and a logo is never set where it might lie on a face
        p = story("Nvidia's Huang opens a plant in Arizona", FIX["std"], "person", person="Jensen Huang", company="Nvidia")
        p["_assets"].update(logos=[FIX["logo_a"]], logo_names=["Nvidia"], logo_meta=[{}], file="Jensen Huang 2024.jpg")
        self.assertEqual(FL.html(p, "photo").count("data-logo"), 0)

    def test_at_most_one_logo_stands_on_a_photo_cover(self):
        marks = []
        for name, fill in (("wide-a", "#c33"), ("wide-b", "#3c3")):   # two different files: the dedupe keeps one per image
            f = Path(_TMP.name) / f"{name}.svg"
            f.write_text(f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 900 60"><rect width="900" height="60" fill="{fill}"/></svg>')
            marks.append(f.as_uri())
        s = story("Amazon and Microsoft sign a cloud deal worth billions", FIX["std"], company="Amazon")
        s["_assets"].update(logos=marks, logo_names=["Amazon", "Microsoft"], logo_meta=[{}, {}], file="Amazon Seattle campus.jpg")
        html = FL.html(s, "photo")
        self.assertEqual(html.count("data-logo"), 1)                       # two logos over one building said it was both companies'
        self.assertNotIn('class="who', html)                               # no label row any more: the name is in the grey label

    def test_a_scene_whose_subject_lies_low_puts_the_text_at_the_top_and_a_person_or_company_never_does(self):
        scene = story("Skyline at dusk over the bay", FIX["std"], "scene")
        company = story("Nvidia opens a plant in Arizona", FIX["std"], "company")
        person = story("Estonia closes its crossing", FIX["std"], "person", person="Kristen Michal")
        for low, st, top in ((True, scene, True), (False, scene, False), (True, company, False), (True, person, False)):
            with mock.patch.object(cards, "low_subject", return_value=low), self.subTest(low=low, kind=st["_assets"]["kind"]):
                at = f"top:{cards.MY + 84}px" if top else "bottom:72px"
                self.assertIn(f'data-lockup data-col style="left:72px;right:72px;{at};height:{cards.FADE_BOX}px">', FL.html(st, "photo"))
        # no logo when the text is at the top: the wordmark and the text are there
        scene["_assets"].update(logos=[FIX["logo_a"]], logo_names=["Nvidia"], logo_meta=[{}], file="Nvidia headquarters.jpg")
        with mock.patch.object(cards, "low_subject", return_value=True):
            html = FL.html(scene, "photo")
        self.assertNotIn("data-logo", html)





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
case("accented_label", "EU trade ministers met in Brussels on Monday", kind="person", person="Maroš Šefčovič",
     dek="Trade chief Maroš Šefčovič said talks would go on.")
case("accented_label_stroke", "Paris Masters final ends in straight sets", kind="person", person="Novak Đoković",
     dek="Novak Đoković took the title in Paris.")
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


SMALL = ("tiny_photo", "very_wide_photo")   # fixtures too small for full bleed: 120x90, and 2000x600 (enlarged 2.25 times)


def build_case(name, frame=None):
    """The story, layout and "has a picture" of an edge case; frame "window" draws it in the window family (the plate is the default)."""
    s, layout, visual = CASES[name]()
    if frame:
        s["_frame"] = frame
    if name == "two_logos":
        s["_assets"].update(logos=[FIX["logo_a"], FIX["logo_b"]], logo_names=["Amazon", "Microsoft"], logo_meta=[{}, {}], file="Amazon Seattle campus.jpg")
    if name == "breaking_scoreline":
        s["score"] = desk.CONFIG["breaking_score"]
    return s, layout, visual


class WordmarkUnderTheWords(unittest.TestCase):
    def test_the_words_of_a_reel_stand_higher_when_the_wordmark_is_under_them(self):
        from aidaily import reelcard as RC
        story = {"headline": "Greaves reaches last 16", "title": "Greaves reaches last 16", "topic": "Sport", "dek": "", "body": ""}
        height = lambda s, part: int(re.search(r'data-col style="[^"]*height:(\d+)px', RC.layer(s, "lower", part)).group(1))
        under = dict(story, _mark=(RC.LEFT, "#fff", 1436))
        for part in ("head", "meta", "fact"):
            self.assertEqual(height(story, part) - height(under, part), RC.MARK_CLEAR)
            self.assertEqual(height(dict(story, _mark=(RC.LEFT, "#fff", RC.MARK_Y)), part), height(story, part))


@unittest.skipUnless(HAVE, "needs ffmpeg and Chrome")
class EdgeCovers(unittest.TestCase):
    """Each edge case is rendered once in Chrome and must pass every gate rule (margins, contrast, fonts, faces, credit, a visual)."""

    def setUp(self):
        p = mock.patch.object(T, "domain", return_value="boardread.news")
        p.start()
        self.addCleanup(p.stop)

    def run_case(self, name, extra=None, frame=None):
        s, layout, visual = build_case(name, frame)
        html = FL.html(s, layout)
        # a pictured cover is a plate over a photo that fills the card unless a window is asked for
        # (a photo it would enlarge more than cards.FULL_BLEED_SCALE to fill the card keeps its window)
        want = "plate" if visual and frame != "window" and name not in SMALL else "window"
        self.assertEqual(cards.framing(s, layout) if visual else want, want, name)
        self.assertTrue("data-lockup" in html, name)   # every cover, whatever its framing, has the one words block
        key = f"{name}-{frame}" if frame else name
        problems = checked(key, html, "feed", s, layout, require_visual=visual)
        self.assertEqual(problems, [], key)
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
                html = self.run_case(name)
                self.assertNotIn('class="who', html)             # the headline names the person: no label

    def test_an_accented_name_on_the_label(self):
        # the headline does not name the person, so the grey label above it does, with its carons and its stroke through the d
        for name, label in (("accented_label", "Maroš Šefčovič"), ("accented_label_stroke", "Novak Đoković")):
            with self.subTest(case=name):
                html = self.run_case(name)
                self.assertRegex(html, rf'<div class="fdtop c-meta" data-text>[^<]*· {label}</div>')

    def test_a_right_to_left_name_inside_an_english_headline(self):
        self.run_case("right_to_left")

    def test_typographers_quotes(self):
        html = self.run_case("typographer_quotes")
        self.assertIn("“no legal weight”", html)
        self.assertNotIn("&#x27;", html)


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

    # The window family is kept for photos the plate may not cover; each of these is one render of it


    def test_a_wide_photo_that_fills_the_card_takes_the_plate(self):
        # 1400 x 900 is enlarged 1.5 times: within cards.FULL_BLEED_SCALE
        s, layout, _ = build_case("no_logo")
        self.assertEqual(cards.framing(s, layout), "plate")
        self.run_case("no_logo")



    def test_a_portrait_photo(self):
        self.run_case("portrait_photo")


    def test_two_logos(self):
        html = self.run_case("two_logos")
        self.assertEqual(html.count("data-logo"), 1)             # one logo, for the company the picture is of: two over one building
        # said it was both companies' (Tencent's towers, 2 Dec 2026)

    def test_no_logo(self):
        html = self.run_case("no_logo")
        self.assertNotIn("data-logo", html)

    def test_a_solemn_headline(self):
        self.run_case("solemn")

    def test_a_breaking_scoreline(self):
        html = self.run_case("breaking_scoreline")
        self.assertEqual(html.count('class="tab"'), 0)
        self.assertRegex(html, r'<div class="fdtop c-meta" data-text>Breaking · ')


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
            "number_slide": T.number_slide(s),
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
        # the plate family (the default) and, for a few, the window family: both keep the 72 px margin round their type
        for name, frame in (("ninety_characters", None), ("german_compound", None), ("figure_with_currency_unit", None), ("two_logos", None),
                            ("very_wide_photo", None), ("breaking_scoreline", None), ("accented_label", None),
                            ("ninety_characters", "window"), ("figure_with_currency_unit", "window"), ("two_logos", "window")):
            s, layout, visual = build_case(name, frame)
            key = f"{name}-{frame}" if frame else name
            with self.subTest(cover=key):
                self.scan(key, FL.html(s, layout), story_=s, layout=layout)

    def test_a_cover_without_a_picture_keeps_its_margins(self):
        s, layout, _ = build_case("no_photo")
        png, m = rendered("no_photo", FL.html(s, layout))
        self.assertEqual(gate.margin_ink(png, m, "feed"), [])
        self.assertLessEqual(ring(png, m, hex_rgb(T.FIELD))[0], GLYPH_SLACK)

    def test_a_solemn_cover_keeps_its_margin_on_paper(self):
        s, layout, _ = build_case("solemn", "window")
        self.scan("solemn-window", FL.html(s, layout), T.FIELD, story_=s, layout=layout)

    def test_a_solemn_plate_cover_keeps_its_margin(self):
        s, layout, _ = build_case("solemn")
        self.scan("solemn", FL.html(s, layout), cards.GROUND, story_=s, layout=layout)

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
        html = T.story_list("Last 12<br>hours", ["Fed holds rates", "ECB picks president", "Nvidia halts chips"], "29 Nov",
                            lead_photo=FIX["std"], lead_credit=CREDIT, kicker="Last 12 hours")
        # a photo with too few pixels is drawn at its own size: the rest of the side margin is the story's black
        self.scan("frame_list", html, ground="#000000", fmt="story")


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


class Details(unittest.TestCase):
    """Small rules of the system that need no browser."""

    def test_a_figure_is_tied_to_the_word_it_counts(self):
        # "more than 15 / votes against Schumer" (the third panel of 2 Dec 2026): no line ends on a number whose unit opens the next
        nb = "\u00a0"
        for text, want in (("Van Hollen says he has more than 15 votes against Schumer", f"more than 15{nb}votes against"),
                           ("Apple's suit says OpenAI took at least 481 trade secrets", f"481{nb}trade secrets"),
                           ("Fund raises $4.2 billion for chips", f"$4.2{nb}billion for"),
                           ("Inflation falls to 2.1% in November", f"2.1%{nb}in November"),
                           ("FAA chief links faulty cable to Nov. 13 ground stop", f"Nov.{nb}13 ground stop"),       # a month keeps its day,
                           ("Eight countries ask for votes by March 2027", f"March{nb}2027"),                       # or its year,
                           ("Nvidia sold more chips in 2026 after export rules eased", "in 2026 after export"),      # a year is not tied forward,
                           ("G7 leaders meet over COVID-19 response", "G7 leaders meet over COVID-19 response"),   # a name with a digit is left alone
                           ("Tributes to Warren Buffett", "Tributes to Warren Buffett")):
            self.assertIn(want, cards.glue(text), text)
            self.assertEqual(cards.glue(text).replace(nb, " "), text)           # nothing else changes
        self.assertEqual(cards.glue(""), "")
        self.assertEqual(cards.glue(None), "")



    def test_the_headline_fit_knows_the_steps(self):
        fit = FL.FIT
        self.assertIn("h.dataset.steps", fit)
        self.assertIn("Math.floor(s*0.985)", fit)                 # each step a hair under its number, like every fitted size
        self.assertIn("col.dataset.grow", fit)                    # a plate grows only when no step fits
        self.assertIn("0.4*h.clientWidth", fit)                   # a last line under four tenths of the measure: the lines are evened out
        self.assertIn("h1[data-even]{text-wrap:pretty}", FL.html(story("Fed holds rates", FIX["std"]), "photo"))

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


@unittest.skipUnless(HAVE, "needs ffmpeg and Chrome")
class Steps(unittest.TestCase):
    """The headline on a rendered cover (render 5): one of the fade's sizes, ending on one line, so the
    headlines sit at one height across a grid."""

    SIZES = (86, 78, 70, 63, 55)      # 88, 80, 72, 64 and 56 px, each set 1.5 percent under its number (feedlayouts.FIT)

    def cover(self, key, title, frame=""):
        s = story(title, FIX["std"])
        if frame:
            s["_frame"] = frame
        html = FL.html(s, "photo")
        _, m = rendered("steps-" + key, html)
        head = max(m["text"], key=lambda t: t["fs"])
        self.assertFalse([t for t in m["text"] if "Photo:" in t["t"] or t["t"].startswith("boardread.news")])   # photo, headline, wordmark: nothing at the foot
        return round(head["fs"]), {"y2": head["y2"]}, head

    def test_a_short_line_is_set_large_and_a_full_headline_small_on_the_same_foot_row(self):
        got = [self.cover(k, t) for k, t in (("short", "Fed holds rates"), ("mid", "Burnham wants global AI guardrails"),
                                             ("full", "FAA chief links bad router installation and faulty cable to Nov. 13 ground stop"))]
        sizes = [g[0] for g in got]
        self.assertEqual(sizes[0], self.SIZES[0])
        self.assertEqual(sizes, sorted(sizes, reverse=True))
        for fs, foot, _ in got:
            self.assertIn(fs, self.SIZES)
            self.assertAlmostEqual(foot["y2"], cards.H - cards.MB, delta=24)           # every headline ends on one line

    def test_a_headline_that_needs_a_fourth_line_steps_down_to_the_reserve_in_the_same_block(self):
        fs, foot, head = self.cover("four", "Prime Minister says the government will not withdraw the controversial tax reform before the vote")
        self.assertLessEqual(fs, self.SIZES[3])
        self.assertAlmostEqual(foot["y2"], cards.H - cards.MB, delta=24)
        self.assertLess(head["y1"], cards.H - cards.MB)

    def test_a_last_line_of_one_word_is_evened_out_and_full_lines_are_left(self):
        _, _, short = self.cover("orphan", "Van Hollen says he has more than 15 votes against Schumer")
        self.assertLess(short["x2"] - short["x1"], 0.99 * cards.FADE_MEASURE)           # "Schumer" alone: the lines are balanced
        _, _, full = self.cover("full", "FAA chief links bad router installation and faulty cable to Nov. 13 ground stop")
        self.assertGreater(full["x2"] - full["x1"], 0.8 * cards.FADE_MEASURE)



class Framing(unittest.TestCase):
    """cards.framing(): which family a cover is drawn in. No browser: the face finder and the plate's room are mocked."""

    def pictured(self, **assets):
        s = story("Nvidia opens a plant in Arizona", "file:///x/p.jpg", **{k: v for k, v in assets.items() if k == "kind"})
        s["_assets"].update({k: v for k, v in assets.items() if k != "kind"})
        return s

    def test_a_plain_picture_takes_the_plate(self):
        with mock.patch.object(cards, "fade_room", return_value=(840.0, True)):
            self.assertEqual(cards.framing(self.pictured(), "photo"), "plate")
            self.assertEqual(cards.framing(self.pictured(), "number"), "plate")



    def test_a_pair_is_always_two_plates_whatever_the_picture(self):
        with mock.patch.object(cards, "fade_room", return_value=(840.0, False)):
            for layout in ("split", "place"):
                self.assertEqual(cards.framing(self.pictured(untouched=True), layout), "plate", layout)

    def test_a_photo_too_small_to_fill_the_card_keeps_the_window(self):
        # enlarged more than cards.FULL_BLEED_SCALE it would show its pixels
        with mock.patch.object(cards, "fade_room", return_value=(840.0, True)), mock.patch.object(cards, "_path", return_value="/x/p.jpg"):
            for dims, want in (((1080, 1350), "plate"), ((1000, 1350 / 1.5), "plate"), ((600, 700), "window"), ((1080 / 1.7, 1350 / 1.7), "window")):
                with mock.patch.object(cards.focus, "jpeg_size", return_value=dims):
                    self.assertEqual(cards.framing(self.pictured(), "photo"), want, dims)
                    self.assertEqual(cards.framing(dict(self.pictured(), _frame="plate"), "photo"), "plate", dims)   # forced, whatever its size

    def test_an_unknown_forced_value_is_ignored(self):
        with mock.patch.object(cards, "fade_room", return_value=(840.0, True)):
            self.assertEqual(cards.framing(dict(self.pictured(), _frame="banner"), "photo"), "plate")


class FadeRoom(unittest.TestCase):
    """cards.fade_room(): where the grey label above the headline begins, which the photo is placed for, and whether the head
    can stay above it. The finder is mocked: a photo 1000 px square fills the card at 1350 px and cannot move, so a head at
    (cx, cy, w) has its centre cy * 1350 px down and is w * 1350 * 1.3 px tall."""

    A = {"photo": "file:///x/p.jpg", "kind": "person", "file": "A.jpg"}

    def room(self, face, title="Estonia closes its crossing", kind="person", dims=(1000, 1000)):
        a = dict(self.A, kind=kind)
        with mock.patch.object(cards, "_path", return_value="/x/p.jpg"), mock.patch.object(cards.focus, "jpeg_size", return_value=dims), \
                mock.patch.object(cards.focus, "detect_face", return_value=face):
            return cards.fade_room({"person": "A"}, a, title)

    def test_a_scene_or_company_always_has_room_and_the_label_begins_by_the_lines_the_headline_takes(self):
        short, ok = self.room(None, "Fed holds rates", "company")
        long_, ok2 = self.room(None, "Prime Minister says the government will not withdraw the controversial tax reform before the vote", "company")
        self.assertTrue(ok and ok2)
        self.assertGreater(short, long_)                       # more lines: the block is deeper and the label begins higher
        self.assertLess(long_, cards.H - cards.MB - cards.FADE_CREDIT - 52)

    def test_a_head_that_stays_above_the_label_fits_and_one_that_cannot_does_not(self):
        self.assertTrue(self.room((0.5, 0.30, 0.18))[1])         # a head in the upper third
        self.assertFalse(self.room((0.5, 0.5, 0.38))[1])        # a head low in a photo that cannot move: its chin would lie under the headline


class GateRules(unittest.TestCase):
    """The gate's two new rules, on measurement dicts (no browser): a plate may reach the chin and never the mouth, and a clear
    sky inside a photo that fills the width is the picture and not an empty band."""

    FACE = [380, 150, 700, 560]          # a head: the box ends just under the mouth (gate.MEASURE: centre + 0.8 radius)

    def m(self, plate):
        photo = {"x1": 0, "y1": 0, "x2": 1080, "y2": 1350, "kind": "person", "lettering": False, "cutout": False, "face": self.FACE,
                 "src": "file:///x.jpg", "drawn": [0, 0, 1080, 1350]}
        return {"text": [], "photos": [photo], "plates": [{"x1": 72, "y1": plate[0], "x2": 1008, "y2": plate[1]}]}

    def test_a_plate_under_the_chin_passes(self):
        self.assertEqual(gate.face_problems(self.m((self.FACE[3] + 4, 1290))), [])

    def test_a_plate_over_the_chin_fails(self):
        # the face box is the whole head: a plate that reaches the chin counts as a cut face
        self.assertEqual(gate.face_problems(self.m((self.FACE[3] - 20, 1290))), ["type over the face: a plate"])
        self.assertTrue(gate.face_problems(self.m((self.FACE[3] - 60, 1290))))   # over the mouth
        self.assertTrue(gate.face_problems(self.m((300, 1290))))                 # over the nose and the eyes, the same

    def test_a_plate_over_a_person_photo_with_no_face_found_is_held_at_a_lower_share_of_skin_than_type(self):
        # a face the finder missed: the chin and lip under a plate are a small share of its area (Estonia, 2 Dec 2026)
        m = self.m((300, 1290))
        m["photos"][0]["face"] = None
        m["text"] = [{"t": "Estonia closes", "x1": 72, "y1": 300, "x2": 780, "y2": 700, "fs": 88}]
        for share, plate_fails, text_fails in ((0.05, False, False), (0.20, True, False), (0.50, True, True)):
            with mock.patch.object(gate, "skin_share", return_value=share):
                found = gate.face_problems(m)
            self.assertEqual(any("a plate" in p for p in found), plate_fails, share)
            self.assertEqual(any("Estonia" in p for p in found), text_fails, share)
        self.assertLess(gate.SKIN_UNDER_PLATE, gate.SKIN_UNDER_TEXT)

    def test_a_plate_that_ends_above_the_head_passes(self):
        # a lockup at the top of a picture whose head stands lower
        self.assertEqual(gate.face_problems(self.m((40, self.FACE[1] - 6))), [])
        self.assertTrue(gate.face_problems(self.m((40, self.FACE[1] + 30))))

    @unittest.skipUnless(shutil.which("ffmpeg"), "needs ffmpeg")
    def test_a_clear_sky_in_a_full_width_photo_is_not_an_empty_band(self):
        with tempfile.TemporaryDirectory() as tmp:
            png = Path(tmp) / "sky.png"
            subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i", "color=c=0x9ec5e8:s=1080x1350", "-frames:v", "1", str(png)], check=True)
            self.assertGreater(gate.dead_space(png, "feed"), gate.DEAD)                      # nothing in it at all: all empty
            self.assertEqual(gate.dead_space(png, "feed", [(0, 1350)]), 0)                   # the photo covers every row
            part = gate.dead_space(png, "feed", [(0, 900)])                                  # only the rows under it are empty
            self.assertAlmostEqual(part, 450 / 1350, delta=0.03)
            # through gate.check: a photo as wide as the card covers its rows, a window narrower than 90 percent of it does not
            for x1, x2, empty in ((0, 1080, False), (72, 1008, True)):
                m = dict(SocialGate.M, visuals=1, photos=[{"x1": x1, "y1": 0, "x2": x2, "y2": 1350, "kind": "", "lettering": False,
                                                           "cutout": False, "face": None, "src": "", "drawn": [x1, 0, x2 - x1, 1350]}])
                with mock.patch.object(gate, "measure", return_value=m):
                    problems = gate.check("<html>", "feed", png, None, "photo", "")
                self.assertEqual(any("empty band" in p for p in problems), empty, (x1, x2, problems))


@unittest.skipUnless(HAVE, "needs ffmpeg and Chrome")
class GateMeasuresTheChin(unittest.TestCase):
    """The page's own face box, measured in Chrome once: the whole head, chin included, so no plate may stand on the chin."""

    def test_the_measured_face_box_ends_at_the_chin(self):
        s = story("Estonia closes its crossing with Russia", FIX["square"], "person", person="Kristen Michal", _frame="plate")
        with mock.patch.object(T, "domain", return_value="boardread.news"), \
                mock.patch.object(cards.focus, "detect_face", return_value=(0.5, 0.3, 0.2)):
            html = FL.html(s, "photo")
        self.assertIn('data-face="0.500,0.300,0.200"', html)
        m = gate.measure(html, "feed")
        ph = next(p for p in m["photos"] if p.get("face"))
        x, y, w, h = ph["drawn"]
        rad, cy = 0.2 * w / 2, y + 0.3 * h
        self.assertAlmostEqual(ph["face"][3], cy + rad * 1.3, delta=1.5)    # the chin, 1.3 radii under the centre
        self.assertAlmostEqual(ph["face"][1], max(ph["y1"], cy - rad * 1.3), delta=1.5)
        for top, covered in ((ph["face"][3] - 30, True), (ph["face"][3] - 4, True), (ph["face"][3] + 6, False)):
            probe = dict(m, text=[], plates=[{"x1": 72, "y1": top, "x2": 1008, "y2": 1290}])
            self.assertEqual(bool(gate.face_problems(probe)), covered, top)


class DeskRetriesTheWindow(unittest.TestCase):
    """desk._card: a plate cover that fails the gate is drawn again as the window, before any other layout is tried."""

    def run_card(self, gate_results):
        """(layout, gate calls, the story) of desk._card with the render and the gate mocked."""
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        img = Path(tmp.name)
        s = story("Nvidia opens a plant in Arizona", "file:///x/p.jpg")
        seen = []

        def gate_(page, png, st, lay, prev, *a, **kw):
            seen.append((lay, st.get("_frame"), "data-lockup" in page))
            return gate_results[len(seen) - 1]

        def shoot(page, png, w, h):
            Path(png).write_bytes(b"png")

        def jpg(png):
            out = Path(png).with_suffix(".tmp.jpg")
            out.write_bytes(b"jpg")
            return out
        with mock.patch.object(desk, "_gate", side_effect=gate_), mock.patch.object(desk.R, "shoot", side_effect=shoot), \
                mock.patch.object(desk.R, "jpeg", side_effect=jpg), mock.patch.object(FL, "choose", return_value="photo"), \
                mock.patch.object(cards, "fade_room", return_value=(840.0, True)), mock.patch.object(FL, "photo_fit", return_value="high"):
            lay, _ = desk._card(img, {}, s, "")
        return lay, seen, s

    def test_a_plate_that_fails_is_tried_again_in_its_window(self):
        lay, seen, s = self.run_card([["type over the face: a plate"], []])
        self.assertEqual(lay, "photo")                               # the same layout, not another one
        self.assertEqual(seen, [("photo", None, True), ("photo", "window", True)])   # the window is the same words block under a smaller, sharp photo
        self.assertEqual(s["_frame"], "window")                      # the card that went out is the window

    def test_a_plate_that_passes_is_not_retried(self):
        lay, seen, s = self.run_card([[]])
        self.assertEqual((lay, len(seen)), ("photo", 1))
        self.assertNotIn("_frame", s)

    def test_a_window_that_fails_too_gives_the_window_up_and_goes_on_to_the_next_layout(self):
        lay, seen, s = self.run_card([["a"], ["b"], []])
        self.assertEqual(lay, "type")
        self.assertNotIn("_frame", s)                                # the forced frame is dropped again: the other layouts start clean
        self.assertEqual([x[0] for x in seen], ["photo", "photo", "type"])
        self.assertEqual([x[1] for x in seen[:2]], [None, "window"])


if __name__ == "__main__":
    unittest.main()
