"""What makes the three games feel slow or cheap on a phone, pinned so it does not come back.

Measured 27 Nov on a 4x throttled CPU at 390 px: Topfloor dropped 73% of its opening frames while 30,000 names were
parsed on the page's thread, Face the Figure fetched 7 MB of balance frames and the scene jumped at every result,
Tickerflip's two hall backdrops were 3.4 MB of PNG.
"""
import json, re, unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
GAMES = ROOT / "games"
SLUGS = ("topfloor", "tickerflip", "face-the-figure")


def without_hover_media(css):
    """The stylesheet with every @media (hover: hover) block cut out."""
    out, i = [], 0
    for m in re.finditer(r"@media\s*\(hover:\s*hover\)[^{]*\{", css):
        if m.start() < i:
            continue
        depth, j = 1, m.end()
        while depth and j < len(css):
            depth += {"{": 1, "}": -1}.get(css[j], 0); j += 1
        out.append(css[i:m.start()]); i = j
    return "".join(out) + css[i:]


class Weight(unittest.TestCase):
    def test_no_game_ships_a_png(self):
        for slug in SLUGS:
            self.assertEqual([p.name for p in (GAMES / slug / "assets").rglob("*.png")], [], slug)

    def test_a_game_without_its_data_and_share_image_is_small(self):
        # code, style and markup: what a visitor fetches before the day's data
        for slug in SLUGS:
            size = sum(p.stat().st_size for p in (GAMES / slug).rglob("*") if p.is_file() and p.suffix in (".js", ".css", ".html"))
            self.assertLessEqual(size, 120 * 1024, f"{slug}: {size // 1024} KB")

    def test_render_sources_are_not_copied_to_the_site(self):
        src = (ROOT / "aidaily" / "play.py").read_text()
        skip = src[src.index("SKIP = "):src.index("\n", src.index("SKIP = "))]
        self.assertIn('"frames"', skip)
        self.assertIn('"png"', skip)

    def test_every_picture_a_stylesheet_names_exists(self):
        for slug in SLUGS:
            for css in (GAMES / slug / "css").glob("*.css"):
                for ref in re.findall(r'url\("?(\.\./assets/[^")]+)"?\)', css.read_text()):
                    self.assertTrue((css.parent / ref).resolve().exists(), f"{slug}: {ref}")


class System(unittest.TestCase):
    """Kerem, 27 Nov, after seeing both: the flat site system. Paper and ink, the site's two type families, no
    rendered art, no gradients or shadows, motion on transform and opacity alone."""
    def css(self, slug):
        return re.sub(r"/\*.*?\*/", "", next((GAMES / slug / "css").glob("*.css")).read_text(), flags=re.S)

    def test_only_the_sites_type_families_and_its_own_font_files(self):
        for slug in SLUGS:
            css = self.css(slug)
            fams = set(re.findall(r'font-family:\s*"([^"]+)"', css))
            self.assertEqual(fams, {"Libre Franklin", "Newsreader", "Franklin Fallback"}, slug)
            for url in re.findall(r'url\("([^"]+\.woff2[^"]*)"\)', css):
                self.assertTrue(url.startswith("/fonts/"), f"{slug}: {url}")       # the files the site already serves and caches
            self.assertFalse((GAMES / slug / "assets" / "fonts").exists(), slug)

    def test_no_rendered_art_no_shadow_no_blur_no_radius(self):
        for slug in SLUGS:
            css = self.css(slug)
            self.assertFalse((GAMES / slug / "assets" / "art").exists(), slug)
            self.assertFalse((GAMES / slug / "art").exists(), slug)
            for banned in ("drop-shadow", "blur(", "gradient", "backdrop-filter", "text-shadow"):
                self.assertNotIn(banned, css, f"{slug}: {banned}")
            for m in re.finditer(r"box-shadow:\s*([^;]+);", css):
                self.assertTrue(all(part.strip().startswith("inset") for part in m.group(1).split(",")), f"{slug}: {m.group(0)}")   # a flat inset rule, never a cast shadow
            for m in re.finditer(r"border-radius:\s*([^;]+);", css):
                self.assertEqual(m.group(1).strip(), "0", f"{slug}: {m.group(0)}")

    def test_motion_is_transform_and_opacity_and_short(self):
        for slug in SLUGS:
            css = self.css(slug)
            for m in re.finditer(r"transition:\s*([^;]+);", css):
                for part in m.group(1).split(","):
                    prop = part.split()[0]
                    self.assertIn(prop, ("transform", "opacity", "none"), f"{slug}: {m.group(0)}")
                    ms = re.search(r"(\d+)ms", part)
                    if ms: self.assertLessEqual(int(ms.group(1)), 250, f"{slug}: {m.group(0)}")
            for body in re.findall(r"@keyframes\s+\w+\s*\{((?:[^{}]*\{[^{}]*\})*)", css):
                for prop in re.findall(r"([a-z-]+)\s*:", re.sub(r"[\d%a-z, ]+\{", "", body)):
                    self.assertIn(prop, ("transform", "opacity"), f"{slug}: keyframes animate {prop}")
            self.assertIn("prefers-reduced-motion", css, slug)

    def test_the_page_has_no_frame_loop_for_its_clock(self):
        page = (GAMES / "topfloor" / "js" / "topfloor.js").read_text()
        clock = page[page.index("function clockRun"):page.index("function onClock")]
        self.assertNotIn("requestAnimationFrame", clock)
        self.assertIn(".animate(", clock)


class Lists(unittest.TestCase):
    """Topfloor's answer lists are read and searched in a worker."""
    def test_the_page_never_parses_a_list(self):
        page = (GAMES / "topfloor" / "js" / "topfloor.js").read_text()
        self.assertNotIn("match.js", page)
        self.assertNotIn(".entries.", page)
        self.assertIn("lists.worker.js", page)
        worker = (GAMES / "topfloor" / "js" / "lists.worker.js").read_text()
        self.assertIn('from "./match.js"', worker)


class Touch(unittest.TestCase):
    def test_hover_styles_are_for_pointers_that_hover(self):
        # a finger leaves :hover on what it tapped; on a phone that looked like a key still held down
        for slug in SLUGS:
            for css in (GAMES / slug / "css").glob("*.css"):
                left = without_hover_media(re.sub(r"/\*.*?\*/", "", css.read_text(), flags=re.S))
                self.assertNotIn(":hover", left, f"{slug}/{css.name}")


class ShareDate(unittest.TestCase):
    """The link preview carries the puzzle's number and date. Pillow draws it at build time and only there."""
    def test_pillow_is_pinned_for_the_build_and_imported_nowhere_else(self):
        req = [l.strip().rstrip("\\").strip() for l in (ROOT / "requirements-build.txt").read_text().splitlines()
               if l.strip() and not l.startswith("#") and not l.strip().startswith("--hash=")]
        self.assertEqual(len(req), 1)
        self.assertRegex(req[0], r"^Pillow==\d+\.\d+\.\d+$")
        site = (ROOT / ".github" / "workflows" / "site.yml").read_text()
        self.assertIn("--require-hashes -r requirements-build.txt", site)
        self.assertNotRegex(site, r"requirements-build\.txt\s*\|\|")  # fail closed: a failed install fails the build
        users = [p.name for p in (ROOT / "aidaily").glob("*.py") if re.search(r"^\s*(from PIL|import PIL)", p.read_text(), re.M)]
        # site.py: the photos' WebP copies (webp_set); pagecards.py: the pages' share cards, cut from the sheets the site build
        # draws (site.yml and webcheck.yml install requirements-build.txt before they build); liveverify.py and qa.py: the
        # frames they read back and judge (their workflows install requirements-build.txt, publish.yml's QA gate step does
        # before it runs)
        self.assertEqual(sorted(users), ["liveverify.py", "pagecards.py", "play.py", "qa.py", "site.py"])
        for name in users:
            src = (ROOT / "aidaily" / name).read_text()
            self.assertNotRegex(src, r"(?m)^(from PIL|import PIL)")      # inside a function: a machine without it still builds

    def test_the_card_is_dated_and_the_preview_url_changes_with_the_day(self):
        try:
            from PIL import Image
        except ImportError:
            self.skipTest("Pillow is not installed")
        import shutil, sys, tempfile
        sys.path.insert(0, str(ROOT))
        from aidaily import play
        with tempfile.TemporaryDirectory() as tmp:
            dest = Path(tmp) / "topfloor"
            shutil.copytree(GAMES / "topfloor", dest, ignore=shutil.ignore_patterns("*.py", "lists"))
            before = Image.open(dest / "assets" / "share.jpg").convert("RGB")
            self.assertTrue(play.dated_share("topfloor", dest))
            after = Image.open(dest / "assets" / "share.jpg").convert("RGB")
            self.assertEqual(after.size, (1200, 630))
            box = (60, 496, 600, 536)                                     # where the date line is set
            self.assertNotEqual(list(before.crop(box).getdata()), list(after.crop(box).getdata()))
            day = json.loads((dest / "assets" / "data" / "today.json").read_text())["date"]
            html = (dest / "index.html").read_text()
            self.assertEqual(html.count(f"/assets/share.jpg?d={day}\""), 2)
            self.assertNotIn("/assets/share.jpg\"", html)

    def test_no_today_file_leaves_the_card_as_it_is(self):
        import shutil, sys, tempfile
        sys.path.insert(0, str(ROOT))
        from aidaily import play
        with tempfile.TemporaryDirectory() as tmp:
            dest = Path(tmp) / "g"; (dest / "assets").mkdir(parents=True)
            shutil.copy(GAMES / "topfloor" / "assets" / "share.jpg", dest / "assets" / "share.jpg"); (dest / "index.html").write_text("x")
            size = (dest / "assets" / "share.jpg").stat().st_size
            self.assertFalse(play.dated_share("g", dest))
            self.assertEqual((dest / "assets" / "share.jpg").stat().st_size, size)


class Palette(unittest.TestCase):
    """Kerem, 27 Nov: a mistake must look like one. One set of result colours for the three games, muted and flat."""
    def block(self, slug):
        css = next((GAMES / slug / "css").glob("*.css")).read_text()
        start = css.index("/* the result colours, one set")
        return css[start:css.index(".hc {", start)]

    @staticmethod
    def contrast(a, b):
        def lum(h):
            ch = [int(h[i:i + 2], 16) / 255 for i in (1, 3, 5)]
            r, g, bl = [c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4 for c in ch]
            return 0.2126 * r + 0.7152 * g + 0.0722 * bl
        hi, lo = sorted((lum(a), lum(b)), reverse=True)
        return (hi + 0.05) / (lo + 0.05)

    def test_the_three_games_share_one_palette(self):
        blocks = {slug: self.block(slug) for slug in SLUGS}
        self.assertEqual(len(set(blocks.values())), 1)
        for name in ("--ok:", "--near:", "--out:", "--bad:", "--top:", '[data-hc="1"]'):
            self.assertIn(name, blocks["topfloor"], name)

    def test_every_fill_carries_white_letters_and_every_word_reads_on_its_page(self):
        b = self.block("topfloor")
        light, dark, hc, hc_dark = [dict(re.findall(r"(--[a-z-]+):\s*(#[0-9a-f]{6})", part)) for part in (
            b[b.index(":root {"):b.index("@media")], b[b.index("@media"):b.index(".app[data-hc")],
            b[b.index(".app[data-hc"):b.rindex("@media")], b[b.rindex("@media"):])]
        for name in ("--ok", "--near", "--out", "--bad", "--top"):
            self.assertGreaterEqual(self.contrast(light[name], "#ffffff"), 4.5, name)             # white letters on the fill, and the word on paper
        self.assertGreaterEqual(self.contrast(dark["--out"], "#ffffff"), 4.5)
        for name, tone in dark.items():
            if name.endswith("-fg"):
                self.assertGreaterEqual(self.contrast(tone, "#121212"), 4.5, name)                # the word on a dark page
        for name in ("--ok", "--near", "--top"):
            self.assertGreaterEqual(self.contrast(hc[name], "#ffffff"), 4.5, "high contrast " + name)
        for name, tone in hc_dark.items():
            self.assertGreaterEqual(self.contrast(tone, "#121212"), 4.5, "high contrast dark " + name)

    def test_right_and_wrong_have_their_colours_in_every_game(self):
        ftf = (GAMES / "face-the-figure" / "css" / "ftf.css").read_text()
        self.assertIn(".verdict-tag.no { background: var(--bad);", ftf)
        self.assertIn(".pips li.ok { background: var(--ok);", ftf)
        self.assertIn(".row.bad .tile", (GAMES / "tickerflip" / "css" / "tickerflip.css").read_text())
        top = (GAMES / "topfloor" / "css" / "topfloor.css").read_text()
        for cls in (".t0 {", ".t3 {", ".t4 {", ".tx {"):
            self.assertIn(cls, top)
        for slug in SLUGS:
            self.assertIn('id="hc"', (GAMES / slug / "index.html").read_text(), slug)


class Theme(unittest.TestCase):
    """Kerem, 29 Nov: the site was light and Topfloor opened dark. A game takes the reader's stored theme (br:theme) from
    the site's own theme.js, in the head and not deferred, so it is set before the first paint; the device decides only
    when no script ran."""
    def test_every_game_loads_the_site_theme_script_before_its_stylesheet(self):
        for slug in SLUGS:
            page = (GAMES / slug / "index.html").read_text()
            tag = '<script src="/assets/theme.js"></script>'
            self.assertIn(tag, page, slug)
            self.assertLess(page.index(tag), page.index('rel="stylesheet"'), slug)
            self.assertLess(page.index(tag), page.index("</head>"), slug)

    def test_dark_colours_follow_data_theme_and_the_device_only_without_it(self):
        for slug in SLUGS:
            css = next((GAMES / slug / "css").glob("*.css")).read_text()
            self.assertIn(':root[data-theme="dark"] { color-scheme: dark; --paper:', css, slug)
            self.assertIn(':root[data-theme="light"] { color-scheme: light; }', css, slug)
            for line in css.splitlines():
                if "prefers-color-scheme" in line:
                    self.assertIn(":root:not([data-theme])", line, f"{slug}: {line[:80]}")
