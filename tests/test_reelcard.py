"""The 9:16 video card's layouts: the text stays off the subject, consecutive Reels differ, the fact comes from the dek."""
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from aidaily import cardvideo as CV
from aidaily import reelcard as RC
from aidaily import render
from aidaily import templates as T
from test_desk import Tmp

HAVE = shutil.which("ffmpeg") and (Path(render.CHROME).exists() if render.CHROME.startswith("/") else shutil.which(render.CHROME))
WIDE = (3840, 2560)  # a landscape photo: a 9:16 crop takes its full height, so fy maps straight onto the frame
STORY = {"title": "South Korean banks' net profit rises 2.1% to 21.5 trillion won",
         "headline": "South Korean banks' net profit rises 2.1% to 21.5 trillion won",
         "dek": "South Korean banks earned more in the third quarter. Net profit of 20 banks rose 500 billion won from 21 "
                "trillion won a year earlier on higher interest income.",
         "topic": "Business", "outlets": ["The Korea Herald", "Yonhap", "Reuters"], "source": "The Korea Herald"}


class Where(unittest.TestCase):
    def test_a_face_keeps_the_text_off_it(self):
        # the face margin is 380 px on this 9:16 frame, so a head a fifth of the way down already reaches the lower places:
        # only a head high in the frame leaves the lower ones, and a head low in it the upper ones
        high = RC.allowed(WIDE, (0.5, 0.1), face=True)
        self.assertIn("lower", high)
        self.assertNotIn("top", high)
        low = RC.allowed(WIDE, (0.5, 0.8), face=True)
        self.assertIn("top", low)
        self.assertNotIn("lower", low)
        self.assertEqual(RC.allowed(WIDE, (0.5, 0.2), face=True), ["lower"])   # a head in the upper part leaves the lower fade
        # a head in the middle of the frame leaves neither place free: the words stay on the lower fade, the darkest part
        self.assertEqual(RC.allowed(WIDE, (0.5, 0.5), face=True), ["lower"])

    def test_the_face_margin_is_measured_on_the_frame(self):
        for fy in (0.1, 0.2, 0.8, 0.9):   # a face with a free place: no place it is given has the face in its span
            y, m = RC.subject_y(*WIDE, 0.5, fy), RC.face_margin(WIDE, None)
            for name in RC.allowed(WIDE, (0.5, fy), face=True):
                a, b = RC.GEO[name]["span"]
                self.assertTrue(b < y - m or a > y + m, f"{name} at fy={fy}")

    @unittest.skipUnless(shutil.which("ffmpeg"), "needs ffmpeg")
    def test_a_scene_puts_the_text_over_its_quieter_half(self):
        with tempfile.TemporaryDirectory() as tmp:
            # flat grey above, noise below: the quiet half is the top
            p = Path(tmp) / "p.jpg"
            subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i", "color=gray:s=1600x1200", "-f", "lavfi",
                            "-i", "nullsrc=s=1600x600,geq=random(1)*255:128:128", "-filter_complex",
                            "[1:v]format=rgb24[n];[0:v][n]overlay=0:600", "-frames:v", "1", str(p)], check=True)
            got = RC.allowed((1600, 1200), (0.5, 0.4), face=False, path=p)
            self.assertEqual(got, ["top"])  # the sky, not the scaffolding: the Spain election Reel of 27 Nov

    def test_a_close_up_head_keeps_the_text_off_its_chin(self):
        # a head 56% of the photo's height, centred at 36%: the chin reaches far below the point
        self.assertNotIn("top", RC.allowed((2211, 2929), (0.5, 0.36), face=True, head=0.56))
        self.assertIn("lower", RC.allowed((2211, 2929), (0.5, 0.15), face=True, head=0.28))
        self.assertGreater(RC.face_margin((2211, 2929), 0.56), RC.face_margin((2211, 2929), 0.28))

    def test_footage_allows_every_layout(self):
        self.assertEqual(RC.allowed(None, None, False), list(RC.PLACES))

    def test_the_next_reel_takes_another_layout(self):
        for seed in ("a", "b", "c", "2026-11-27-0641-3"):
            first = RC.pick(seed, RC.LAYOUTS)
            self.assertEqual(RC.pick(seed, RC.LAYOUTS), first)  # deterministic
            self.assertNotEqual(RC.pick(seed, RC.LAYOUTS, avoid=first), first)
        self.assertEqual(RC.pick("a", ["lower"], avoid="lower"), "lower")  # nothing else fits: it repeats


class Says(unittest.TestCase):
    def test_the_fact_is_a_dek_sentence_the_headline_lacks_and_its_figure_is_in_it(self):
        big, line = RC.fact(STORY)
        self.assertIn(line, STORY["dek"])
        self.assertEqual(big, "500B won")
        self.assertIn("500 billion won", line)

    def test_no_dek_no_fact_and_the_headline_holds_longer(self):
        s = dict(STORY, dek="")
        self.assertEqual(RC.fact(s), ("", ""))
        parts, total = RC.plan(s)
        self.assertEqual([p[0] for p in parts], ["base", "meta", "head", "source", "end"])
        self.assertEqual(parts[2][2], RC.HEAD_ALONE)

    def test_a_dek_that_restates_the_headline_is_skipped(self):
        s = dict(STORY, dek="South Korean banks' net profit rises 2.1% to 21.5 trillion won.")
        self.assertEqual(RC.fact(s), ("", ""))

    def test_source_line_names_the_newsrooms_only_when_the_meta_line_does_not(self):
        self.assertEqual(RC.source_line(STORY), "Reported by The Korea Herald, Yonhap and Reuters")
        self.assertEqual(RC.source_line(dict(STORY, outlets=["The Korea Herald"])), "")
        self.assertEqual(RC.source_line(dict(STORY, primary="OpenAI blog")), "Announced by OpenAI")

    def test_plan_order_and_length(self):
        parts, total = RC.plan(STORY)
        self.assertEqual([p[0] for p in parts], ["base", "meta", "head", "fact", "source", "end"])
        for (_, a_in, a_out), (_, b_in, _) in zip(parts[2:], parts[3:]):
            self.assertAlmostEqual(a_out, b_in)  # each beat hands over to the next
        self.assertLessEqual(total, 15)
        self.assertAlmostEqual(total, parts[-1][1] + RC.END_SECONDS)


@unittest.skipUnless(HAVE, "needs ffmpeg and Chrome")
class SafeArea(unittest.TestCase):
    def test_every_text_layer_of_every_layout_stays_in_the_safe_area(self):
        from test_safe_area import bbox
        with tempfile.TemporaryDirectory() as tmp:
            photo = Path(tmp) / "p.jpg"
            subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i", "testsrc2=s=1600x1200", "-frames:v", "1",
                            str(photo)], check=True)
            s = dict(STORY, headline="Taiwan votes Saturday in local elections as officials warn of China interference over "
                                     "the island's referendum", published="2026-11-27T08:00:00+00:00",
                     _assets={"photo": photo.as_uri(), "credit": "Photo: K. Zirkel, CC BY 4.0, via Wikimedia Commons",
                              "file": "P.jpg", "kind": "photo", "logos": []})
            for name in RC.LAYOUTS:
                for part in ("base", "meta", "head", "fact", "source"):
                    png = Path(tmp) / f"{name}-{part}.png"
                    page = RC.layer(s, name, part)
                    if part == "base":  # the mark, the logo and the credit row only: the fades run edge to edge
                        page = page.replace("</body>", '<style>.c-grad,[style*="box-shadow"],[data-bleed]{visibility:hidden}</style></body>')
                    CV.shoot_layer(page, png, CV.W, CV.HEIGHT["reel"])
                    try:
                        x1, y1, x2, y2 = bbox(png)
                    except IndexError:  # a layer with nothing on it (the band layouts' meta: the tab is on the base)
                        self.assertTrue(part == "meta" and not RC.framed(name), f"{name}/{part} is empty")
                        continue
                    where = f"{name}/{part}"
                    # the player crops ~54 px a side on a tall phone: 120 px leaves ~6% of the screen; 880 clears the buttons
                    self.assertGreaterEqual(x1, 112, where)
                    self.assertLessEqual(x2, 885, f"{where} reaches x={x2}")
                    self.assertLessEqual(y2, CV.HEIGHT["reel"] - max(T.REEL_SAFE_BOTTOM, 380), f"{where} reaches y={y2}")
                    self.assertGreaterEqual(y1, 200, where)
                    if part == "head" and RC.GEO[name]["band"] != (0, CV.HEIGHT["reel"]):
                        b0, b1 = RC.GEO[name]["band"]
                        self.assertTrue(y2 < b0 or y1 > b1, f"{where}: the headline sits on the photo band")


class Desk(Tmp):
    def test_instagram_no_reel_without_a_photo_or_footage(self):
        # Kerem, 2026-11-29: every post in video form carries video or a photo, on every platform
        from aidaily import desk
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(CV, "eligible", return_value=""), \
                mock.patch.object(CV, "photo_fits", return_value=False), mock.patch.object(CV, "build") as build:
            self.assertIsNone(desk.make_video(dict(STORY, _assets={}), Path(tmp), "new", shape="reel"))
        build.assert_not_called()

    def test_instagram_a_reel_the_gate_set_on_black_is_dropped(self):
        from aidaily import desk
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(CV, "eligible", return_value=""), \
                mock.patch.object(CV, "photo_fits", return_value=True), mock.patch.object(CV, "reel_layout", return_value="top"), \
                mock.patch.object(CV, "build_gated", side_effect=lambda s, out, *a, **k: (Path(out).write_bytes(b"x") and Path(out), "plain")):
            self.assertIsNone(desk.make_video(dict(STORY, _assets={}), Path(tmp), "new", shape="reel"))
            self.assertFalse((Path(tmp) / "video.mp4").exists())

    def test_every_platform_refuses_a_video_with_no_picture(self):
        from aidaily import desk, platforms
        post = {"id": "p", "headlines": ["H"], "credit": "Photo: x, CC BY 4.0", "photo_file": "f.jpg",
                "video": {"shape": "reel", "file": "video.mp4", "cover": "cover.jpg", "spec": [], "headline": "H",
                          "photo_file": "f.jpg", "credit": "Photo: x, CC BY 4.0", "layout": "plain"}}
        self.assertIn("video shows no photo or footage", desk.video_problems(post))
        cfg = dict(desk.CONFIG.get("video") or {}, on=True, platforms={n: True for n in ("facebook", "bluesky", "threads", "telegram")})
        with mock.patch.dict(desk.CONFIG, {"video": cfg}):
            for name in ("facebook", "bluesky", "threads", "telegram"):
                self.assertIsNone(platforms.video_for(post, name), name)
            ok = dict(post, video=dict(post["video"], layout="top"))
            self.assertNotIn("video shows no photo or footage", desk.video_problems(ok))
        self.assertTrue(desk.check_video(dict(post)))  # Instagram: the stills go instead

    def test_a_reel_records_its_layout_and_the_next_avoids_it(self):
        from aidaily import desk
        self.write_post("old", video={"shape": "reel", "file": "video.mp4", "layout": "photo-top"})
        seen = {}

        def fake_build(story, out, shape="card", seconds=8, footage=None, layout=None, cover_html=None):
            seen.update(shape=shape, seconds=seconds, layout=layout)
            Path(out).write_bytes(b"x")
            return Path(out)
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.object(CV, "eligible", return_value=""), mock.patch.object(CV, "photo_fits", return_value=True), mock.patch.object(CV, "build", side_effect=fake_build), \
                mock.patch.object(CV, "cover"), mock.patch.object(CV, "audit_file", return_value=[]), \
                mock.patch.object(CV, "focus", return_value=(0.5, 0.5)), \
                mock.patch.object(CV, "reel_layout", side_effect=lambda s, seed, footage=False, avoid=None: (seen.update(avoid=avoid), "top")[1]):
            rec = desk.make_video(dict(STORY, _assets={}), Path(tmp), "new", shape="reel")
        self.assertEqual(seen["avoid"], "photo-top")
        self.assertEqual((rec["layout"], seen["layout"]), ("top", "top"))
        self.assertEqual(rec["seconds"], RC.plan(STORY)[1])

    def test_the_carousel_card_keeps_its_one_layout(self):
        from aidaily import desk
        seen = {}

        def fake_build(story, out, shape="card", seconds=8, footage=None, layout=None, cover_html=None):
            seen.update(layout=layout, seconds=seconds)
            Path(out).write_bytes(b"x")
            return Path(out)
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.object(CV, "eligible", return_value=""), mock.patch.object(CV, "build", side_effect=fake_build), \
                mock.patch.object(CV, "cover"), mock.patch.object(CV, "audit_file", return_value=[]), \
                mock.patch.object(CV, "focus", return_value=(0.5, 0.5)), mock.patch.object(CV, "photo_fits", return_value=True):
            rec = desk.make_video(dict(STORY, _assets={}), Path(tmp), "new", shape="card")
        self.assertIsNone(seen["layout"])
        self.assertNotIn("layout", rec)


class V3Contract(unittest.TestCase):
    ASSETS = {"photo": "file:///p.jpg", "credit": "Photo: A. Roe, CC0, via Wikimedia Commons", "file": "p.jpg", "kind": "photo", "logos": []}

    def test_the_structures_that_keep_the_old_geometry_paint_no_dark_look(self):
        for name in ("check", "plain"):
            for part in ("base", "meta", "head", "fact", "source", "end"):
                html = RC.layer(dict(STORY, _assets=self.ASSETS), name, part)
                for bad in ("rgba(", "border-radius", "linear-gradient", "#fff;", '"#fff"', "#c8102e", "#9aa0a8", "#3a3a3a"):
                    self.assertNotIn(bad, html, f"{name}/{part}")

    def test_a_face_that_fills_the_frame_leaves_the_words_on_the_lower_fade(self):
        self.assertEqual(RC.allowed(WIDE, (0.5, 0.5), face=True), ["lower"])

    def test_the_older_layout_names_draw_as_lower(self):
        s = dict(STORY, _assets=self.ASSETS)
        for old in ("middle", "photo-top", "photo-bottom"):
            self.assertEqual(RC.layer(s, old, "head"), RC.layer(s, "lower", "head"), old)
        self.assertEqual(RC.pick("a", ["middle"]), "lower")

    def test_a_reel_is_full_bleed_white_franklin_on_a_fade_with_no_plate_no_tab_no_serif(self):
        s = dict(STORY, _assets=self.ASSETS)
        for name in RC.PLACES:
            self.assertEqual(RC.GEO[name]["band"], (0, RC.H), name)
            for part in ("base", "meta", "head", "fact", "source", "end"):
                html = RC.layer(s, name, part)
                for bad in ("data-plate", 'class="tab', 'class="serif', "box-shadow", "#FFD", "#ffd"):
                    self.assertNotIn(bad, html, f"{name}/{part}")
            self.assertIn("linear-gradient", RC.layer(s, name, "base"), name)               # the fade is on the base, under every beat
            self.assertIn('class="c-head fdh"', RC.layer(s, name, "head"), name)             # the headline in Libre Franklin 800 (.fdh)
            self.assertIn("boardread.", RC.layer(s, name, "base"), name)
            self.assertIn("boardread.news", RC.layer(s, name, "base"), name)

    def test_the_figure_of_the_fact_beat_is_white_not_the_page_ink(self):
        html = RC.layer(dict(STORY, _assets=self.ASSETS), "lower", "fact")
        figure = re.search(r'<div class="num"[^>]*>', html)
        self.assertIsNotNone(figure)
        self.assertIn("color:#fff", figure.group(0))   # the page's own colour is ink: a figure left unset sat dark behind the line (Rice Reel, 8 Dec)

    def test_the_marks_stand_in_the_safe_band(self):
        html = RC.layer(dict(STORY, _assets=self.ASSETS), "lower", "base")
        self.assertIn(f"left:{RC.LEFT}px;top:{RC.MARK_Y}px", html)       # "boardread." top left, 262 px down
        self.assertIn(f"bottom:{RC.H - RC.SAFE_BOTTOM}px", html)          # the foot row ends on the players' safe line, y 1500
        self.assertGreaterEqual(RC.MARK_Y, RC.SAFE_TOP)

    def test_the_end_frame_is_the_picture_under_a_darker_fade_not_a_flat_field(self):
        html = RC.layer(dict(STORY, _assets=self.ASSETS), "lower", "end")
        self.assertIn("rgba(0,0,0,.62)", html)
        self.assertNotIn(f"background:{T.FIELD}", html.split("</style>", 1)[1])

    def test_the_breaking_label_leads_the_headline_of_a_reel(self):
        s = dict(STORY, _assets=self.ASSETS)
        with mock.patch.object(T, "breaking", return_value=True):
            self.assertIn("Breaking \u00b7 ", RC.layer(s, "lower", "meta"))

    def test_the_base_layer_carries_the_credit(self):
        s = dict(STORY, _assets=self.ASSETS)
        for name in ("lower", "photo-top"):
            self.assertIn("data-credit", RC.layer(s, name, "base"), name)

    def test_the_logo_stands_beside_the_head_and_keeps_inside_the_safe_band(self):
        from aidaily import cards, focus as F
        s = dict(STORY, person="Jane Roe", company="Acme", _assets=dict(self.ASSETS, kind="person"))
        with mock.patch.object(cards, "_subject_logo", return_value=("file:///l.svg", "Acme")), \
                mock.patch.object(CV, "photo_path", return_value="p.jpg"), mock.patch.object(CV, "probe_size", return_value=(2000, 3000)), \
                mock.patch.object(CV, "reel_focus", return_value=(0.3, 0.2, True, 0.25)), mock.patch.object(F, "detect_face", return_value=(0.3, 0.2, 0.18)), \
                mock.patch.object(RC, "_tone_under", return_value=0.2), mock.patch.object(cards, "_logo_tone", side_effect=lambda u: 0.9 if "white" in u else 0.0), \
                mock.patch.object(cards, "_white_variant", return_value="file:///l-white.svg"), mock.patch.object(T, "_aspect", return_value=2.5), \
                mock.patch.object(cards, "_logo_credit", return_value="Logo: Acme, public domain"):
            img, credit = RC.logo(s)
        self.assertIn("data-logo", img)
        self.assertIn("l-white.svg", img)                   # a dark wall: the white variant
        x1 = float(re.search(r"left:(\d+)px", img).group(1))
        w = float(re.search(r"width:(\d+)px", img).group(1))
        self.assertGreaterEqual(x1, RC.LEFT)
        self.assertLessEqual(x1 + w, RC.RIGHT + 1)
        self.assertEqual(credit, "Logo: Acme, public domain")

    def test_a_variant_that_still_does_not_contrast_is_not_drawn(self):
        from aidaily import cards, focus as F
        s = dict(STORY, person="Jane Roe", company="Acme", _assets=dict(self.ASSETS, kind="person"))
        with mock.patch.object(cards, "_subject_logo", return_value=("file:///l.svg", "Acme")), \
                mock.patch.object(CV, "photo_path", return_value="p.jpg"), mock.patch.object(CV, "probe_size", return_value=(2000, 3000)), \
                mock.patch.object(CV, "reel_focus", return_value=(0.3, 0.2, True, 0.25)), mock.patch.object(F, "detect_face", return_value=(0.3, 0.2, 0.18)), \
                mock.patch.object(RC, "_tone_under", return_value=0.2), mock.patch.object(cards, "_logo_tone", return_value=0.0), \
                mock.patch.object(cards, "_white_variant", return_value="file:///l-black-parts.svg"), mock.patch.object(T, "_aspect", return_value=2.5):
            self.assertEqual(RC.logo(s), ("", ""))   # the white variant is still dark on the dark wall: nothing unreadable is shown

    def test_no_logo_for_footage_or_a_story_without_one(self):
        from aidaily import cards
        s = dict(STORY, _assets=dict(self.ASSETS, kind="person"))
        self.assertEqual(RC.logo(dict(s, _footage=True)), ("", ""))
        with mock.patch.object(cards, "_subject_logo", return_value=None), mock.patch.object(CV, "photo_path", return_value="p.jpg"):
            self.assertEqual(RC.logo(s), ("", ""))


class FaceAnywhere(unittest.TestCase):
    def test_a_face_counts_even_when_the_story_names_no_person(self):
        from aidaily import focus as F
        s = {"headline": "Musinsa profit jumps", "_assets": {"file": "Model.jpg", "kind": "company"}}
        with mock.patch.object(CV, "photo_path", return_value="p.jpg"), mock.patch.object(CV, "probe_size", return_value=(1000, 1500)), \
                mock.patch.object(F, "detect_face", return_value=(0.6, 0.2, 0.4)):
            fx, fy, face, head = CV.reel_focus(s)
        self.assertTrue(face)
        self.assertEqual((fx, fy), (0.6, 0.2))
        self.assertGreater(head, 0)


class CardVideoFit(Tmp):
    def test_no_card_video_for_a_photo_that_does_not_show_the_story(self):
        from aidaily import desk
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(CV, "eligible", return_value=""), \
                mock.patch.object(CV, "photo_fits", return_value=False), mock.patch.object(CV, "build") as build:
            self.assertIsNone(desk.make_video(dict(STORY, _assets={}), Path(tmp), "x", shape="card"))
        build.assert_not_called()

    def test_the_video_credit_is_set_larger_than_the_still_card(self):
        s = dict(STORY, _assets={"photo": "file:///p.jpg", "credit": "Photo: A, CC0, via Wikimedia Commons", "file": "p.jpg",
                                 "kind": "person", "logos": []})
        with mock.patch.object(T, "layout", return_value="photo"):
            self.assertIn("font-size:22px!important", CV.layer_html(s, "card", "base"))


class Gated(unittest.TestCase):
    def test_a_reel_that_fails_the_gate_tries_the_other_place_then_is_given_up(self):
        calls = []

        def build(story, out, shape="card", seconds=8, footage=None, layout=None, cover_html=None):
            calls.append(layout)
            if layout != "plain":
                raise CV.GateFail("text in the app's zone")
            return Path(out)
        with mock.patch.object(CV, "build", side_effect=build):
            self.assertEqual(CV.build_gated({}, "x.mp4", "reel", layout="lower")[1], "plain")
        self.assertEqual(calls, ["lower", "top", "plain"])
        with mock.patch.object(CV, "build", side_effect=CV.GateFail("still bad")), self.assertRaises(CV.GateFail):
            CV.build_gated({}, "x.mp4", "reel", layout="plain")

    @unittest.skipUnless(HAVE, "needs ffmpeg and Chrome")
    def test_text_under_the_buttons_or_on_the_wordmark_fails(self):
        s = dict(STORY, headline="Short headline", published="2026-11-27T08:00:00+00:00",
                 _assets={"photo": "", "credit": "Photo: K. Zirkel, CC BY 4.0, via Wikimedia Commons", "file": "P.jpg",
                          "kind": "person", "logos": []})
        base = RC.layer(s, "lower", "base")
        low = RC._wrap('<div style="position:absolute;left:120px;top:1700px;font-size:60px">Under the caption</div>')
        with self.assertRaises(CV.GateFail):
            CV.gate_pages([(base, 0, None, "base"), (low, 0, 3, "text")])
        CV.gate_pages([(base, 0, None, "base"), (RC.layer(s, "lower", "head"), 0, 3, "text")])  # the real headline passes


if __name__ == "__main__":
    unittest.main()
