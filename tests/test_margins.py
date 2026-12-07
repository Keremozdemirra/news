"""Nothing of ours inside 72 px of the sides or the bottom, except a photo running to the edge (scorecard 3a).

Real case: the "$400M" card of 2026-11-29-0906-1 ended at x=1069 of 1080; the 0318-1 end slide's button ended at y=1339 of
1350 because the report grew into the slide's bottom padding while it "fitted"; the data close ran its foot to y=1328 and the
chart's last-point ring to x=1018. The scan renders every layout the desk draws (margin_pages.py) and looks at the pixels.
"""
import shutil
import subprocess
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from aidaily import feedlayouts as FL
from aidaily import gate, render
import margin_pages

HAVE = shutil.which("ffmpeg") and (Path(render.CHROME).exists() if render.CHROME.startswith("/") else shutil.which(render.CHROME))


def png(tmp, name, draw, w=1080, h=1350, ground="0x0d0d0d"):
    """A test card: a flat ground and ffmpeg drawbox filters, e.g. 'drawbox=x=100:y=100:w=50:h=50:color=white:t=fill'."""
    f = Path(tmp) / name
    vf = ",".join(draw) if draw else "null"
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i", f"color=c={ground}:s={w}x{h}", "-vf", vf, "-frames:v", "1", str(f)],
                   check=True)
    return f


@unittest.skipUnless(shutil.which("ffmpeg"), "needs ffmpeg")
class Scan(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def box(self, x, y, w, h):
        return f"drawbox=x={x}:y={y}:w={w}:h={h}:color=white:t=fill"

    def photo(self, x, y, w, h):
        """A picture's worth of texture (a flat patch would be taken for a box, not a photo): a tone that changes along every row."""
        return [f"format=gray,geq=lum='if(between(X,{x},{x + w - 1})*between(Y,{y},{y + h - 1}),60+mod(X*7+Y*13,150),lum(X,Y))'"]

    def test_ink_in_the_margins_is_found_on_all_three_edges(self):
        for label, draw, edge in (("right", self.box(900, 300, 169, 120), "right"), ("left", self.box(60, 300, 200, 120), "left"),
                                  ("bottom", self.box(300, 1300, 200, 40), "bottom")):
            with self.subTest(edge=label):
                got = gate.edge_ink(png(self.tmp.name, f"{label}.png", [draw]), "feed")
                self.assertEqual(len(got), 1, got)
                self.assertIn(f"{edge} edge", got[0])

    def test_the_400m_card_is_caught_at_x_1069(self):
        got = gate.edge_ink(png(self.tmp.name, "a.png", [self.box(300, 400, 770, 280)]), "feed")
        self.assertIn("to 1069", got[0])

    def test_ink_exactly_on_the_margin_line_is_clean(self):
        self.assertEqual(gate.edge_ink(png(self.tmp.name, "a.png", [self.box(72, 72, 936, 1206)]), "feed"), [])

    def test_a_white_page_is_read_against_its_own_ground(self):
        f = png(self.tmp.name, "w.png", ["drawbox=x=100:y=100:w=800:h=60:color=black:t=fill"], ground="white")
        self.assertEqual(gate.edge_ink(f, "feed"), [])
        f = png(self.tmp.name, "w2.png", ["drawbox=x=100:y=1290:w=800:h=40:color=black:t=fill"], ground="white")
        self.assertIn("bottom edge", gate.edge_ink(f, "feed")[0])

    def test_a_photo_that_runs_to_the_edge_is_exempt_by_its_box_or_by_its_rows(self):
        f = png(self.tmp.name, "p.png", self.photo(0, 0, 1080, 760))
        self.assertEqual(gate.edge_ink(f, "feed", [(0, 0, 1080, 760)]), [])
        self.assertEqual(gate.edge_ink(f, "feed"), [])  # a finished JPG: the rows are mostly ink
        # the box exempts the photo, not the type under it
        f = png(self.tmp.name, "p2.png", self.photo(0, 0, 1080, 760) + [self.box(900, 900, 169, 100)])
        self.assertIn("right edge", gate.edge_ink(f, "feed", [(0, 0, 1080, 760)])[0])
        self.assertIn("right edge", gate.edge_ink(f, "feed")[0])

    def test_two_photos_side_by_side_are_exempt_where_they_touch_the_edge(self):
        f = png(self.tmp.name, "s.png", self.photo(0, 0, 538, 713) + self.photo(542, 0, 538, 713))
        self.assertEqual(gate.edge_ink(f, "feed", [(0, 0, 538, 713), (542, 0, 1080, 713)]), [])

    def test_anti_aliasing_is_not_ink(self):
        self.assertEqual(gate.edge_ink(png(self.tmp.name, "a.png", [self.box(1008, 600, 2, 2)]), "feed"), [])

    def test_the_layout_check_reads_text_boxes_with_the_same_margins(self):
        m = {"text": [{"t": "$400M", "x1": 120, "y1": 400, "x2": 1069, "y2": 700, "nest": []},
                      {"t": "Follow", "x1": 98, "y1": 1200, "x2": 385, "y2": 1307, "nest": []},
                      {"t": "fine", "x1": 72, "y1": 720, "x2": 1008, "y2": 1100, "nest": []}], "chips": [], "credits": [], "clipped": []}
        got = gate.layout_problems(m, "feed")
        self.assertEqual(len(got), 2, got)
        self.assertIn("$400M", got[0])
        self.assertIn("Follow", got[1])
        m["text"] = m["text"][2:]
        self.assertEqual(gate.layout_problems(m, "feed"), [])


@unittest.skipUnless(HAVE, "needs ffmpeg and Chrome")
class EveryLayout(unittest.TestCase):
    def test_every_layout_the_desk_draws_keeps_its_ink_out_of_the_margins(self):
        with tempfile.TemporaryDirectory() as tmp:
            pages = margin_pages.pages(tmp, quick=True)

            def one(item):
                label, html, fmt = item
                f = Path(tmp) / f"{abs(hash(label))}.png"
                w, h = gate.size(fmt)
                render.shoot(html, f, w, h)
                # a photo that runs to the edge is allowed in the margins (the gate's own check passes its bleed boxes); the crop of a photo
                # decides which of its pixels lie there, so the page's measured bleed is passed as gate.check does
                return label, gate.edge_ink(f, fmt, gate.measure(html, fmt).get("bleed") or [])

            with ThreadPoolExecutor(4) as ex:
                results = list(ex.map(one, pages))
        self.assertGreater(len(results), 30)
        for label, problems in results:
            with self.subTest(page=label):
                self.assertEqual(problems, [])

    def test_the_figure_of_a_number_card_stays_on_one_line_inside_the_margins(self):
        """The cover estimate set "$400M" at 275 px, 943 px wide in a 936 px column: the M wrapped under "$400"."""
        seen = 0
        for head, fig, _ in margin_pages.CASES[:8]:
            story = margin_pages.story(head, fig, "", "company")
            if not FL._figure(story):
                continue  # a figure the headline does not state is not set large
            seen += 1
            m = gate.measure(FL.html(story, "number"), "feed")
            with self.subTest(figure=fig):
                boxes = [t for t in m["text"] if t["fs"] >= 150]
                self.assertEqual(len(boxes), 1, [t["t"] for t in m["text"]])
                box = boxes[0]
                self.assertLess(box["y2"] - box["y1"], box["fs"] * 1.1, "the figure wrapped onto a second line")
                self.assertGreaterEqual(box["x1"], gate.EDGE - 1)
                self.assertLessEqual(box["x2"], 1080 - gate.EDGE + 1)
        self.assertGreaterEqual(seen, 3)

    def test_the_gate_knows_a_full_photo_cover_from_ink_in_the_margin(self):
        """gate.check measures the page itself: the cover photo is full-bleed and exempt, its text is not."""
        with tempfile.TemporaryDirectory() as tmp:
            photo = margin_pages._photo(tmp, 1600, 1200)
            s = margin_pages.story(margin_pages.CASES[0][0], "$400M", photo, "person")
            page = FL.html(s, "photo")   # post design v3: the photo fills the card under an ink plate
            f = Path(tmp) / "c.png"
            render.shoot(page, f, 1080, 1350)
            m = gate.measure(page, "feed")
            self.assertTrue(any(b[0] <= 1 and b[2] >= 1079 for b in m["bleed"]), m["bleed"])
            self.assertEqual([x for x in gate.check(page, "feed", png=f) if "edge" in x], [])
            # under post design v3 the photo is the whole card, so the pixel scan cannot tell a stray box from the picture
            # anywhere on it; what is ours on a cover is type and the plate, and type in the margin is found by its box
            bad = page.replace("</body>", '<div data-text style="position:absolute;right:10px;top:900px;font:700 40px sans-serif;color:#fff">stray</div></body>')
            render.shoot(bad, f, 1080, 1350)
            self.assertTrue(any("within 72 px of the edge" in x and "stray" in x for x in gate.check(bad, "feed", png=f)))


class Figures(unittest.TestCase):
    def test_a_cover_figure_keeps_its_unit(self):
        from aidaily import covers
        for hook, want in (("LOUISIANA PORT RESUMES $400 MILLION FINANCING", "$400M"), ("Clariant buys Ashland for $4.7 billion", "$4.7B"),
                           ("UK adds £2.2bn to Ajax program", "£2.2bn"), ("29 SEATS UNOPPOSED", "29"), ("Sales rise 5.8% this year", "5.8%"),
                           ("Daiichi raises bid to A$12.40 per share", "A$12.40"), ("No figure here", "")):
            with self.subTest(hook=hook):
                self.assertEqual(covers.key_number(hook, {}), want)


if __name__ == "__main__":
    unittest.main()
