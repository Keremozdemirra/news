"""The visual gate on known-bad pages: each fails for its own reason, and a good card passes."""
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from aidaily import gate, render
from aidaily import templates as T

HAVE = shutil.which("ffmpeg") and (Path(render.CHROME).exists() if render.CHROME.startswith("/") else shutil.which(render.CHROME))


def page(body, w=1080, h=1350, bg="#fff"):
    return (T.head() + f'<div style="position:relative;width:{w}px;height:{h}px;overflow:hidden;background:{bg};'
            f"font-family:'Libre Franklin',sans-serif\">{body}</div></body></html>")


FILLED = ''.join(f'<div style="position:absolute;left:72px;top:{72 + i * 100}px;font-size:60px">Line {i} of the report</div>' for i in range(12))


@unittest.skipUnless(HAVE, "needs ffmpeg and Chrome")
class GateCase(unittest.TestCase):
    """The temp dir and the shot helper; the subclasses below add their own tests (a subclass of a test class would run its
    parent's tests again)."""
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name)

    def shot(self, html, fmt="feed"):
        png = self.dir / "p.png"
        w, h = gate.size(fmt)
        render.shoot(html, png, w, h)
        return png


@unittest.skipUnless(HAVE, "needs ffmpeg and Chrome")
class Gate(GateCase):
    def test_a_good_card_passes(self):
        html = page(FILLED)
        self.assertEqual(gate.check(html, "feed", self.shot(html)), [])

    def test_text_in_the_slide_counter_zone(self):
        """The OpenAI detail slide put its logo under Instagram's 2/2 pill (2026-11-27)."""
        html = page(FILLED + '<div style="position:absolute;right:20px;top:30px;font-size:30px">2026</div>')
        self.assertTrue(any("zone" in p for p in gate.check(html, "feed")))

    def test_text_off_the_canvas_and_overlapping(self):
        html = page('<h1 style="position:absolute;left:72px;top:400px;margin:0;font-size:150px;white-space:nowrap">Johannesburg listing</h1>'
                    '<div style="position:absolute;left:72px;top:420px;font-size:80px">Over it</div>')
        problems = gate.check(html, "feed")
        self.assertTrue(any("off the canvas" in p for p in problems))
        self.assertTrue(any("overlaps" in p for p in problems))

    def test_a_logo_that_does_not_show_on_its_ground(self):
        """The field is black and a logo is set bare on it (no tile): a light mark shows there, a dark one from Commons leaves a hole."""
        def svg(fill):
            f = tempfile.NamedTemporaryFile("w", suffix=".svg", delete=False, dir=self.dir)
            f.write(f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 270 72"><rect x="60" y="10" width="150" height="52" fill="{fill}"/></svg>')
            f.close()
            return Path(f.name).as_uri()
        for fill, shows in (("#e8e8e8", True), ("#121212", False)):
            html = page(FILLED + f'<div style="position:absolute;left:72px;top:1248px">{T._logo_chip(svg(fill), 110)}</div>', bg=T.FIELD)
            problems = gate.check(html, "feed", self.shot(html))
            self.assertEqual("a logo does not show on its ground" not in problems, shows, (fill, problems))

    def test_a_small_credit(self):
        html = page(FILLED + '<div data-credit style="position:absolute;left:72px;top:1300px;font-size:16px">Photo: A, CC0</div>')
        self.assertTrue(any("credit at 16 px" in p for p in gate.check(html, "feed")))

    def test_an_empty_band(self):
        html = page('<h1 style="position:absolute;left:72px;top:72px;margin:0;font-size:80px">Half a card</h1>'
                    '<div style="position:absolute;left:72px;top:1250px;font-size:30px">boardread.</div>')
        self.assertTrue(any("empty band" in p for p in gate.check(html, "feed", self.shot(html))))

    def test_the_openaire_card_and_a_repeated_layout(self):
        """A logo of an organisation the headline does not name (OpenAIRE on 'OpenAI countersues Apple'), and the same
        layout twice in a row."""
        story = {"headline": "OpenAI countersues Apple for stealing trade secrets",
                 "_assets": {"logo_names": ["OpenAIRE", "Apple"], "photo": "", "kind": "scene"}}
        problems = gate.check(page(FILLED), "feed", None, story, "type", "type")
        self.assertTrue(any("OpenAIRE" in p for p in problems))
        self.assertTrue(any("same layout" in p for p in problems))

    def test_story_and_reel_zones(self):
        story = page('<div style="position:absolute;left:72px;top:1800px;font-size:40px">Under the reply bar</div>', 1080, 1920)
        self.assertTrue(any("zone" in p for p in gate.check(story, "story")))
        reel = page('<div style="position:absolute;left:940px;top:900px;font-size:40px">Like</div>', 1080, 1920)
        self.assertTrue(any("zone" in p for p in gate.check(reel, "reel")))

    def test_text_over_a_face(self):
        html = page(FILLED)
        self.assertTrue(any("face" in p for p in gate.check(html, "feed", face=(60, 60, 600, 600))))


def _jpeg(path, w, h, colour=""):
    """A JPEG of a given size, for a photo the gate reads from disk."""
    # a test pattern: a flat colour would read as an empty band
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i", f"testsrc2=size={w}x{h}", "-frames:v", "1", str(path)],
                   check=True, capture_output=True, timeout=60)
    return Path(path).resolve().as_uri()


PLATE = ('<div data-plate style="position:absolute;left:72px;right:144px;{at};background:#fff;padding:36px 44px">'
         '<h1 style="margin:0;font:600 64px/1.08 serif;color:#121212">{head}</h1>'
         '<div data-credit style="margin-top:16px;font-size:22px;color:#5a5a5a">{credit}</div></div>')


@unittest.skipUnless(HAVE, "needs ffmpeg and Chrome")
class Faces(GateCase):
    """Type and plates against faces, skin and lettering on any layout (audit 2026-12-02, IGC-03 and IGC-07)."""

    def card(self, at, head="Bedford links a router to the ground stop", attrs='data-kind="person" data-face="0.5,0.25,0.4"', credit="Photo: FAA, Public domain"):
        uri = _jpeg(self.dir / "p.jpg", 800, 1000)
        return page(f'<img data-photo {attrs} src="{uri}" style="position:absolute;left:0;top:0;width:1080px;height:1350px;object-fit:cover;object-position:50% 20%">'
                    + PLATE.format(at=at, head=head, credit=credit))

    def test_a_plate_below_the_face_passes_and_one_on_it_fails(self):
        good = self.card("bottom:64px")
        self.assertEqual(gate.check(good, "feed", self.shot(good), story={"person": "Bryan Bedford"}, require_visual=True), [])
        bad = self.card("top:240px")
        self.assertTrue(any("over the face" in p for p in gate.check(bad, "feed")))

    def test_the_face_box_follows_the_crop(self):
        """The same plate is clear of a face high in the photo and on a face the crop moved down under it."""
        low = self.card("bottom:64px", attrs='data-kind="person" data-face="0.5,0.86,0.4"')
        self.assertTrue(any("over the face" in p for p in gate.check(low, "feed")))

    def test_a_face_the_card_does_not_name(self):
        html = self.card("bottom:64px", head="FAA chief links a router to the ground stop")
        self.assertIn("a face the card does not name: Bryan Bedford", gate.check(html, "feed", story={"person": "Bryan Bedford"}))
        self.assertEqual([p for p in gate.check(html, "feed", story={"person": ""}) if "name" in p], [])

    def test_a_plate_over_a_sign(self):
        html = self.card("bottom:64px", attrs='data-kind="company" data-lettering')
        self.assertTrue(any("over lettering" in p for p in gate.check(html, "feed")))

    def test_a_photo_needs_its_credit(self):
        self.assertIn("a photo without its credit", gate.check(self.card("bottom:64px", credit=""), "feed"))


@unittest.skipUnless(HAVE, "needs ffmpeg and Chrome")
class Margins(GateCase):
    def test_a_figure_past_the_margin(self):
        """"$400M" ended 11 px from the right edge of a published card (2026-11-29-0906-1): the box and the ink both tell."""
        html = page('<div style="position:absolute;left:72px;top:100px;font:800 290px/1 \'Libre Franklin\';white-space:nowrap">$400M</div>' + FILLED[300:])
        problems = gate.check(html, "feed", self.shot(html))
        self.assertTrue(any("outside the safe margin" in p for p in problems), problems)
        self.assertTrue(any("ink in the margin" in p for p in problems), problems)

    def test_a_full_bleed_band_and_a_photo_are_not_ink(self):
        uri = _jpeg(self.dir / "p.jpg", 1080, 600, "0x35506B")
        html = page(f'<img data-photo src="{uri}" style="position:absolute;left:0;top:0;width:1080px;height:600px;object-fit:cover">'
                    '<div data-bleed style="position:absolute;left:0;top:600px;width:1080px;height:60px;background:#121212"></div>'
                    '<div style="position:absolute;left:72px;top:700px;font-size:60px">The headline of the card</div>'
                    '<div style="position:absolute;left:72px;top:900px;font-size:60px">A second line of it</div>'
                    '<div data-credit style="position:absolute;left:72px;top:1100px;font-size:22px">Photo: A. Person, CC0</div>')
        self.assertEqual([p for p in gate.check(html, "feed", self.shot(html)) if "margin" in p], [])

    def test_low_contrast_and_a_missing_font(self):
        html = page(FILLED + '<div style="position:absolute;left:72px;top:1250px;font:500 30px \'No Such Face\',sans-serif;color:#b0b0b0">A grey line</div>')
        problems = gate.check(html, "feed", self.shot(html))
        self.assertTrue(any(p.startswith("low contrast") and "A grey line" in p for p in problems), problems)
        self.assertIn("font not loaded: No Such Face", problems)

    def test_a_cover_that_must_carry_a_visual(self):
        html = page(FILLED)
        self.assertIn("a cover without a visual", gate.check(html, "feed", require_visual=True))
        self.assertNotIn("a cover without a visual", gate.check(html, "feed"))


@unittest.skipUnless(HAVE, "needs ffmpeg and Chrome")
class ExtraSlides(unittest.TestCase):
    """The number and sources slides pass the gate before carousel_extended may be switched on: each left a third to
    two thirds of the slide empty (2026-11-27)."""

    def story(self):
        return {"title": "Verizon is in talks to buy broadband operator Fidium for about $6 billion",
                "headline": "Verizon is in talks to buy broadband operator Fidium for about $6 billion", "figure": "$6B",
                "topic": "Business", "category": "business", "source": "Bloomberg", "published": "2026-11-27T18:56:00+00:00",
                "outlets": ["Financial Times", "Bloomberg", "Mint"], "timeline": [0, 0, 0],
                "dek": "Verizon would pay $6B for the fibre operator, Bloomberg reported.",
                "_assets": {"photo": "", "logo": "", "logos": [], "logo_names": [], "credit": "", "file": "", "kind": ""}}

    def test_the_number_slide_passes(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(T, "domain", return_value="boardread.news"):
            for name, html in (("number", T.number_slide(self.story())),):
                png = Path(tmp) / f"{name}.png"
                render.shoot(html, png, 1080, 1350)
                with self.subTest(slide=name):
                    self.assertEqual(gate.check(html, "feed", png), [])


@unittest.skipUnless(HAVE, "needs ffmpeg and Chrome")
class DetailFits(unittest.TestCase):
    def test_a_long_report_with_its_meaning_keeps_the_foot_on_the_slide(self):
        """2026-11-28: the follow and site foot was pushed off the detail slide and the gate held the post. The report
        text now shrinks to fit; the foot is the follow ask only on the last slide."""
        s = ExtraSlides().story()
        body = " ".join(["Verizon said the deal would extend its fibre network to millions of homes in New England."] * 6)
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(T, "domain", return_value="boardread.news"):
            for end in (True, False):
                html = T.detail(s, body, ["Financial Times", "Bloomberg"], so_what="It is Verizon's biggest fibre purchase "
                                "since it bought Frontier, and it lifts its reach in the north-east.", end=end)
                png = Path(tmp) / "d.png"
                render.shoot(html, png, 1080, 1350)
                with self.subTest(end=end):
                    self.assertEqual([x for x in gate.check(html, "feed") if "off the canvas" in x or "clipped" in x], [])
                    self.assertEqual("Follow @boardread" in html, end)


@unittest.skipUnless(HAVE, "needs ffmpeg and Chrome")
class ListStory(unittest.TestCase):
    def test_short_and_long_headlines_both_fill_the_frame_inside_its_bands(self):
        """2026-11-29: three long headlines pushed "Last 12 hours" into Instagram's top band and the gate held it; short
        ones left a third of the frame empty. The rows now grow or shrink in the browser to fill the frame."""
        cases = {"short": ["Fed holds rates", "ECB picks president", "Nvidia halts chips"],
                 "long": ["World Liberty's WLFI token falls about 50% overnight",
                          "Netanyahu offers Eisenkot the first turn in a rotating Israeli premiership",
                          "Washington Post says Iran used SpaceX's Starlink against US forces"]}
        with tempfile.TemporaryDirectory() as tmp:
            for name, heads in cases.items():
                for k in (3, 5):
                    html = T.story_list("Last 12<br>hours", (heads * 2)[:k], "29 Nov", kicker="Last 12 hours")
                    png = Path(tmp) / f"{name}{k}.png"
                    render.shoot(html, png, 1080, 1920)
                    with self.subTest(case=name, rows=k):
                        self.assertEqual(gate.check(html, "story", png), [])


class Queue(unittest.TestCase):
    def test_a_failed_gate_holds_the_post(self):
        from aidaily import desk
        post = {"id": "a", "headlines": ["Lab ships a model"], "topic": "Tech", "gate": ["text off the canvas: 'x'"]}
        self.assertIn("visual gate: text off the canvas: 'x'", desk.audit(post))

    def test_a_split_cover_needs_a_real_photo_on_each_side(self):
        """2026-11-30: Amazon's campus photo beside Microsoft's logo on a panel of white; Kerem: "logolar neden böyle"."""
        from aidaily import feedlayouts as FL
        photo = {"uri": "file:///a.jpg", "credit": "Photo: A, CC0", "file": "A.jpg"}
        story = {"headline": "Amazon and Microsoft talk", "_assets": {"photo": "", "logo_names": [], "kind": ""},
                 "_extras": {"portrait": None, "scene": None, "pair": [("Amazon", photo), ("Microsoft", {"logo": "file:///m.svg"})]}}
        self.assertNotIn("split", FL.fits(story, fetch=False))
        with mock.patch.object(gate, "measure", return_value={"text": [], "chips": [], "credits": [], "clipped": []}):
            self.assertIn("split cover without a real photo on each side", gate.check("<p/>", "feed", None, story, "split", ""))
            story["_extras"]["pair"][1] = ("Microsoft", dict(photo, file="M.jpg"))
            self.assertNotIn("split cover without a real photo on each side", gate.check("<p/>", "feed", None, story, "split", ""))
            self.assertIn("split", FL.fits(story, fetch=False))

    def test_a_sentence_with_a_missing_word_holds_the_post(self):
        """Live on 2026-11-28 (2026-11-27-0736-1): "Analysts describe the scale of the walkovers as ." on a detail slide."""
        from aidaily import desk
        post = {"id": "a", "headlines": ["Sarawak's GPS wins a record 29 state seats unopposed"], "topic": "Politics",
                "body": "Major parties are sitting out the polls. Analysts describe the scale of the walkovers as . A majority takes 42 seats."}
        self.assertTrue(any("gap where a word is missing" in p for p in desk.audit(post)))
        post["body"] = "Major parties are sitting out the polls. A simple majority takes 42 seats, about 2.5% of the vote."
        self.assertFalse(any("gap where a word is missing" in p for p in desk.audit(post)))

    def test_the_fallback_card_drops_the_photo(self):
        from aidaily import feedlayouts as FL
        s = {"headline": "Nvidia opens a plant", "_assets": {"photo": "file:///x.jpg", "file": "X.jpg", "kind": "company"}}
        self.assertEqual(FL.photo_fit(s), "high")
        s["_safe"] = True
        self.assertEqual(FL.photo_fit(s), "low")


class StoryLeadFallback(unittest.TestCase):
    """13 Dec 2026: the wordmark on JD Vance's forehead held the whole "Last 12 hours" frame."""

    def run_queue(self, gates, plain=True):
        from aidaily import desk
        tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, tmp, True)
        shot = []
        html = desk._with_plain("<photo>", (lambda: "<type>") if plain else None, {"lead_photo": "x.jpg" if plain else ""})
        with mock.patch.object(desk, "QUEUE", tmp / "q"), mock.patch.object(desk, "MEDIA", tmp / "m"), \
             mock.patch.object(desk, "posts", return_value=[]), \
             mock.patch.object(desk.R, "shoot", side_effect=lambda h, png, w, hh: shot.append(h)), \
             mock.patch.object(desk.R, "jpeg"), mock.patch.object(Path, "unlink"), \
             mock.patch.object(desk, "_gate", side_effect=gates):
            path = desk._queue_story("2026-12-13-last12", html, "Last 12 hours", refs=[], photo_of="P1")
        return desk._load(path, {}), shot

    def test_a_refused_lead_photo_goes_as_type(self):
        post, shot = self.run_queue([["type over the face"], []])
        self.assertEqual(shot, ["<photo>", "<type>"])
        self.assertEqual(post["status"], "queued")
        self.assertNotIn("photo_of", post)

    def test_type_that_fails_too_is_held(self):
        post, _ = self.run_queue([["type over the face"], ["text off the canvas"]])
        self.assertEqual(post["status"], "held")
        self.assertIn("visual gate: text off the canvas", post["held"])

    def test_a_frame_with_no_photo_is_held_as_before(self):
        post, shot = self.run_queue([["text off the canvas"]], plain=False)
        self.assertEqual((post["status"], shot), ("held", ["<photo>"]))


if __name__ == "__main__":
    unittest.main()
