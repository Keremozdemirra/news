"""Guard (owner, 8 Dec 2026): no image or video frame the desk draws is in the old "post design v3" look.

The approved look is the full-bleed system of cards.plate_cover: a black field, white Libre Franklin, "boardread." as plain
type, no tab box, no serif, no paper, no plate. v3 kept going live through paths that were never the plate cover (the paper
cover for a photo too small to fill the card, the type card, the detail and sources slides, the data carousel, the Today
card, the og:image). This renders every path that can produce a picture that goes out, from fixtures and with no network,
and fails when any page carries

  - the Newsreader face or any serif face,
  - the old wordmark box (the ".tab" class),
  - a light field (paper or grey) as the card's ground,
  - the v3 plate (a box of solid ink or paper that the headline stands in).

Every page of a path is listed in `paths()`, so a new render path added there is held to the same rules; the last test
fails when a module that draws pages is not named in INVENTORY.
"""
import contextlib
import importlib.util
import os
import re
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SPEC = importlib.util.spec_from_file_location("render_baseline_for_guard", ROOT / "scripts" / "render_baseline.py")
RB = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(RB)

SERIF = re.compile(r"Newsreader|Georgia|(?<![-\w])serif\b", re.I)          # "sans-serif" is the fallback of the Franklin stack
TAB = re.compile(r"""class=["'][^"']*\btab\b|\.tab\b|\.tab\{""")
PLATE = re.compile(r"""data-plate|class=["']pl[\s"']|\bplbg\b|\.pl\{|\.pl\s""")
ROOT_BOX = re.compile(r"""<(?:div|section|body)\b[^>]*\bstyle=["']([^"']*width:\s*(?:1080|1200)px;\s*height:\s*\d+px[^"']*)["']""")
BODY_RULE = re.compile(r"body\{([^}]*)\}")
BACKGROUND = re.compile(r"background(?:-color)?:\s*(#[0-9a-fA-F]{3,8}|rgba?\([^)]*\)|[a-z]+)")


def luma(colour):
    """0 to 1 for a CSS colour, or None for one that paints nothing (transparent, none, a gradient or image)."""
    c = colour.strip().lower()
    if c in ("white",):
        return 1.0
    if c in ("black",):
        return 0.0
    m = re.fullmatch(r"#([0-9a-f]{3}|[0-9a-f]{6})", c)
    if m:
        h = m.group(1)
        h = "".join(x * 2 for x in h) if len(h) == 3 else h
        r, g, b = (int(h[i:i + 2], 16) for i in (0, 2, 4))
        return (0.299 * r + 0.587 * g + 0.114 * b) / 255
    m = re.fullmatch(r"rgba?\(\s*(\d+)\s*,\s*(\d+)\s*,\s*(\d+)\s*(?:,\s*([\d.]+)\s*)?\)", c)
    if m and float(m.group(4) or 1) > 0.5:
        r, g, b = (int(m.group(i)) for i in (1, 2, 3))
        return (0.299 * r + 0.587 * g + 0.114 * b) / 255
    return None


def grounds(html):
    """The colours the page paints as its card's ground: the body's, and every page-sized box's (the card root)."""
    out = []
    for style in BODY_RULE.findall(html):
        out += BACKGROUND.findall(style)
    for m in re.finditer(r"""<body\b[^>]*style=["']([^"']*)["']""", html):
        out += BACKGROUND.findall(m.group(1))
    for m in ROOT_BOX.finditer(html):
        out += BACKGROUND.findall(m.group(1))
    return out


def problems(html):
    found = []
    if SERIF.search(html):
        found.append(f"a serif face: {SERIF.search(html).group(0)!r}")
    if TAB.search(html):
        found.append(f"the old wordmark box: {TAB.search(html).group(0)!r}")
    if PLATE.search(html):
        found.append(f"the v3 plate: {PLATE.search(html).group(0)!r}")
    for colour in grounds(html):
        v = luma(colour)
        if v is not None and v > 0.35:
            found.append(f"a light field as the ground: {colour}")
    return found


# ----------------------------------------------------------------- the paths

def photo_files(tmp):
    """Fixture photos of the sizes that choose a framing: a small one (drawn sharp and smaller), one that fills the card, a tall
    portrait."""
    from PIL import Image
    out = {}
    for name, size in (("small", (640, 420)), ("large", (2400, 1600)), ("tall", (900, 1300))):
        path = Path(tmp) / f"{name}.jpg"
        Image.new("RGB", size, (90, 120, 160)).save(path, quality=90)
        out[name] = path.resolve().as_uri()
    return out


def paths(work):
    """[(path name, html)]: every picture the desk draws, one or more pages each, in the fixtures of render_baseline plus the
    framings and the formats it does not hold."""
    from aidaily import cards, covers, datacard, play, reelcard, shortforms, shorts, site, storycover
    from aidaily import templates as T
    from aidaily import feedlayouts as FL
    from aidaily.formats import fullbleed
    out = [(f"baseline/{i}", h) for i, _g, h, _w, _h in RB.cards(work)]
    photos = photo_files(work)
    story = RB.story
    big, small, tall = photos["large"], photos["small"], photos["tall"]

    def mark(name, html):
        out.append((name, html))

    head = "Northwind opens a second plant in Rotterdam as demand for container cranes grows"
    cases = {
        "plate": story(head, big, "company", company="Northwind"),
        "window": story(head, small, "company", company="Northwind"),
        "window-person": story("Ada Lovelace to chair the new standards panel", tall, "person", person="Ada Lovelace"),
        "whole-lettering": story("Northwind store sign stays lit as the chain closes ten shops", small, "company", file_="Northwind shop sign.jpg", company="Northwind"),
        "whole-untouched": story("Press room picture of the pension vote", small, "place"),
        "type": story("Parliament delays the vote on the pension bill until January", topic="Politics"),
        "number": story("Retail sales rose 2.4% in November, the statistics office said", topic="Economy", figure="2.4%"),
        "solemn": story("Former minister dies at 84", big, "person", person="Ada Lovelace"),
        "breaking": story(head, big, "company", company="Northwind", score=99),
    }
    cases["whole-untouched"]["_assets"]["untouched"] = True
    for name, s in cases.items():
        for layout in ("photo", "number", "type", "brief"):
            mark(f"cover/{name}/{layout}", FL.html(s, layout))
        mark(f"cover/{name}/motion", cards.cover(s, "photo", cards.H, motion=True))
        mark(f"cover/{name}/reel-still", cards.cover(s, "photo", cards.TALL))
        for frame in ("plate", "window", "whole"):
            forced = dict(s, _frame=frame)
            mark(f"cover/{name}/forced-{frame}", FL.html(forced, "photo"))
        mark(f"slide/{name}/detail", T.detail(s, "The company trained the model over several months.\nCustomers can reach it from Monday.", ["Reuters", "Bloomberg"],
                                              so_what="Costs stay where they are.", source="Statement", info="London, 1 Dec", figure_line="Sales, November"))
        mark(f"slide/{name}/detail-filled", T.detail(s, "One sentence.", ["Reuters"], fill=True))
        mark(f"slide/{name}/number", T.number_slide(s) or "")
        mark(f"slide/{name}/sources-many", T.sources_slide(s, ["Reuters", "Bloomberg", "Financial Times", "BBC"], cta=True))
        mark(f"slide/{name}/sources-one", T.sources_slide(s, ["Reuters"], cta=True))
        mark(f"story/{name}/frame", T.story_frame(big))
    # the Instagram stories, the hook cover of a Short, the story cover (a one-post story)
    mark("story/cover", storycover.story_cover(big, head, "Business", "Photo: A. Author, CC BY 4.0"))
    mark("story/cover-small", storycover.story_cover(small, head, "Business", "Photo: A. Author, CC BY 4.0"))
    mark("short/hook-cover-photo", covers.cover(cases["plate"], "Northwind opens a second plant", "", big, "Photo: A. Author, CC BY 4.0", "reel"))
    mark("short/hook-cover-nophoto", covers.cover(cases["type"], "Parliament delays the pension vote", "", "", "", "reel"))
    mark("short/today-feed", covers.today_card(["One", "Two", "Three", "Four"], "8 Dec", "feed"))
    mark("short/today-story", covers.today_card(["One", "Two", "Three", "Four"], "8 Dec", "story"))
    # the Reel overlay, the video card layers, the Short's beats and end frame
    s = cases["plate"]
    for name in ("lower", "top"):
        mark(f"reel/overlay-{name}", reelcard.overlay(s, name))
        for part in ("base", "meta", "head", "fact", "source", "end"):
            mark(f"reel/layer-{name}-{part}", reelcard.layer(s, name, part))
    for name in ("plain", "check"):
        for part in ("base", "meta", "head", "fact", "source", "end"):
            mark(f"reel/legacy-{name}-{part}", reelcard.layer(s, name, part))
    mark("short/beat", reelcard.page("lower", shortforms.label("The number") + shortforms.big("2.4%") + shortforms.line("Sales rose in November.")))
    mark("short/beat-plain", reelcard.page("plain", shortforms.label("Number of the day") + shortforms.big("6.6646") + shortforms.chart_svg([("2026-11-01", 1.0), ("2026-11-02", 2.0)])))
    mark("short/end-frame", shorts.end_frame())
    # the share cards: the article's og:image, the number of the day, the games
    p = {"id": "2026-12-01-1000-1", "headlines": [head], "topic": "Business", "sources": ["Reuters"], "categories": ["deal"], "credit": "Photo: A. Author, CC BY 4.0"}
    mark("og/article-photo", site.card_html(p, Path(big[7:])))
    mark("og/article-small-photo", site.card_html(p, Path(small[7:])))
    mark("og/article-no-photo", site.card_html(p))
    from datetime import date
    for slug, *_ in play.GAMES:
        mark(f"og/game-{slug}", play.game_share_html(slug))
    mark("og/games-hub", play.hub_card_html(date(2026, 12, 8), {slug: 5 for slug, *_ in play.GAMES}))
    # the weekly formats' slides (formats/fullbleed.py is the one frame they share)
    pic = (Path(big[7:]).resolve().as_uri(), {"uri": big, "credit": "Photo: A. Author, CC BY 4.0", "file": "A.jpg", "kind": "scene"})
    st = {"title": head, "headline": head, "topic": "Business", "category": "news", "_assets": {"photo": big, "credit": "Photo: A. Author, CC BY 4.0",
          "file": "A.jpg", "kind": "scene", "logo": "", "logos": [], "logo_names": [], "logo_meta": [], "alt": "", "ticker": None}}
    mark("format/cover", fullbleed.cover(st, st["_assets"], head, "Ranking"))
    mark("format/stage", fullbleed.stage(st, st["_assets"], fullbleed.head("A headline", 60) + fullbleed.note("A note."), "Ranking", spread=True))
    return [(n, h) for n, h in out if h]


class NoV3(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix="no-v3-")
        cls.stack = contextlib.ExitStack()
        cls.stack.enter_context(RB.frozen_clock())
        work = Path(cls.tmp).resolve()
        RB.write_fixture_tree(work)
        cls.stack.enter_context(RB.desk_env(work))
        cls.pages = paths(work)

    @classmethod
    def tearDownClass(cls):
        cls.stack.close()
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def test_every_path_is_drawn_and_none_is_empty(self):
        names = {n.split("/")[0] for n, _ in self.pages}
        self.assertTrue({"baseline", "cover", "slide", "story", "short", "reel", "og", "format"} <= names, names)
        self.assertGreaterEqual(len(self.pages), 150)
        for n, h in self.pages:
            self.assertIn("<", h, n)

    def test_no_path_draws_the_v3_look(self):
        bad = {n: problems(h) for n, h in self.pages if problems(h)}
        self.assertEqual(bad, {}, "\n".join(f"{n}: {'; '.join(p)}" for n, p in bad.items()))

    def test_the_detector_sees_each_of_the_four_tells(self):
        self.assertTrue(problems("<style>h1{font-family:'Newsreader',Georgia,serif}</style>"))
        self.assertTrue(problems('<span class="tab">boardread.</span>'))
        self.assertTrue(problems('<div data-card style="width:1080px;height:1350px;background:#ffffff"></div>'))
        self.assertTrue(problems('<div data-card style="width:1080px;height:1350px;background:#dcdcdc"></div>'))
        self.assertTrue(problems("<body>body{margin:0;background:#fff}</body>") or problems("<style>body{margin:0;background:#fff}</style>"))
        self.assertTrue(problems('<div class="pl" data-plate></div>'))
        self.assertFalse(problems("<style>body{font-family:'Libre Franklin',Arial,sans-serif;background:#000}</style>"
                                  '<div data-card style="width:1080px;height:1350px;background:#000"></div>'))

    def test_every_page_stands_on_a_dark_ground(self):
        # the ground is declared somewhere on every page that draws a whole card (a layer over footage is transparent)
        for n, h in self.pages:
            if any(c.strip().lower() == "transparent" for c in grounds(h)):
                continue   # a layer laid over footage or a photo: transparent by design
            found = [luma(c) for c in grounds(h)]
            found = [v for v in found if v is not None]
            self.assertTrue(found, f"{n} declares no ground")
            self.assertLess(max(found), 0.35, n)


class Framings(unittest.TestCase):
    """The three ways a picture sits under the headline when the photo does not simply fill the card (cards.framing)."""

    @classmethod
    def setUpClass(cls):
        NoV3.setUpClass.__func__(cls)
        cls.photos = photo_files(Path(cls.tmp))

    @classmethod
    def tearDownClass(cls):
        NoV3.tearDownClass.__func__(cls)

    def story(self, photo, file_="Own.jpg", **kw):
        return RB.story("Northwind opens a second plant in Rotterdam", photo, "company", file_=file_, company="Northwind", **kw)

    def test_the_render_version_is_six(self):
        from aidaily import templates as T
        self.assertEqual(T.RENDER_VERSION, 6)

    def test_framings(self):
        from aidaily import cards
        self.assertEqual(cards.framing(self.story(self.photos["large"]), "photo"), "plate")
        self.assertEqual(cards.framing(self.story(self.photos["small"]), "photo"), "window")
        self.assertEqual(cards.framing(self.story(self.photos["large"], "Shop sign.jpg"), "photo"), "whole")
        s = self.story(self.photos["large"])
        s["_assets"]["untouched"] = True
        self.assertEqual(cards.framing(s, "photo"), "whole")
        self.assertEqual(cards.framing(RB.story("No picture"), "type"), "")

    def test_a_small_photo_is_never_drawn_past_its_pixels_times_1_15(self):
        from aidaily import cards
        html = cards.cover(self.story(self.photos["small"]), "photo")
        width = int(re.search(r'data-photo[^>]*style="position:absolute;top:\d+px;left:\d+px;width:(\d+)px', html).group(1))
        self.assertLessEqual(width, round(640 * cards.MAX_UPSCALE))
        self.assertIn("data-ground", html)

    def test_a_photo_shown_whole_is_not_cropped_or_covered(self):
        from aidaily import cards
        html = cards.cover(self.story(self.photos["small"], "Shop sign.jpg"), "photo")
        self.assertIn("data-lettering", html)
        tag = re.search(r"<img data-photo[^>]*>", html).group(0)
        self.assertNotIn("object-fit", tag)
        self.assertNotIn("mask", tag)
        self.assertNotIn("c-grad", html)         # no fade over a photo that is shown whole

    def test_no_picture_is_type_on_black_with_the_figure_large(self):
        from aidaily import cards
        html = cards.cover(RB.story("Retail sales rose 2.4% in November", topic="Economy", figure="2.4%"), "number")
        self.assertIn('class="fig num', html)
        self.assertIn("data-fill", html)


class Inventory(unittest.TestCase):
    """A module that writes pages for Chrome is either drawn above or named here with the reason it is not."""
    NOT_DRAWN = {
        # dark receipts of their own (an ink ground, Libre Franklin only), behind switches that are off or built from a live feed
        "revisions.py": "Revision Receipts: #121212 ground, Franklin only; switched on, built from ALFRED vintages",
        "redline.py": "Filing Redline: #121212 ground, Franklin only; switch off",
        "lasttime.py": "Last Time cards: black field (templates tokens); switch off",
        "replay.py": "cross-check replay: black field (templates tokens); switch off",
        "diff.py": "source-diff slide: templates._slide, which the baseline draws; switch off",
        "reel.py": "daily recap Reel: templates.reel_* , which the baseline draws; switch off",
        "video.py": "per-story Reel prototype, not wired; #0a0a0a ground, Franklin only",
        "briefmotion.py": "voiced brief frames: #0a0a0a ground, Franklin only; switch off",
        "voicedbrief.py": "voiced brief: briefmotion frames; switch off",
        "newsshort.py": "Short layers: the cover system's own (fade, white Franklin)",
        "autoshort.py": "Short builder over newsshort",
        "cardvideo.py": "video card layers: cards.cover(motion=True), drawn above",
        "restyle.py": "calls the templates above, writes no markup",
        "ownshort.py": "charts inside Short beats: reelcard.page, drawn above",
        "shortforms.py": "Short structures: reelcard.page, drawn above",
        "storyfamily.py": "story frames: the baseline's story-* pages",
        "aboutstories.py": "the three About stories: storyfamily.stage frames, drawn once on a machine and committed as brand/about/*.jpg",
    }

    def test_every_module_that_shoots_pages_is_drawn_or_explained(self):
        drawn = {"cards.py", "templates.py", "covers.py", "reelcard.py", "datacard.py", "site.py", "play.py", "shorts.py",
                 "storycover.py", "storyfamily.py", "feedlayouts.py", "formats/fullbleed.py"}
        shooters = set()
        for f in (ROOT / "aidaily").glob("*.py"):
            text = f.read_text()
            if re.search(r"\.shoot\(|shoot_layer\(|<!doctype html>", text, re.I):
                shooters.add(f.name)
        unaccounted = sorted(shooters - drawn - set(self.NOT_DRAWN) - {"desk.py", "render.py", "gate.py", "sitepages.py", "status.py", "review.py",
                                                                         "server.py", "offline.py", "views.py", "seo.py"})
        self.assertEqual(unaccounted, [], "a module draws pages that no guard path covers")

    def test_the_old_style_module_is_gone(self):
        self.assertFalse((ROOT / "aidaily" / "formats" / "style.py").exists())

    def test_restyle_writes_no_markup_of_its_own(self):
        text = (ROOT / "aidaily" / "restyle.py").read_text()
        self.assertNotRegex(text, r"<div|<span|<h1|style=")


if __name__ == "__main__":
    unittest.main()
