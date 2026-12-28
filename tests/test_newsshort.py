import re
import unittest
from pathlib import Path
from unittest import mock

from aidaily import newsshort as N


def words(text, step=0.3, t0=0.0):
    return [(w, t0 + i * step, t0 + i * step + step * 0.8) for i, w in enumerate(text.split())]


class CaptionRuns(unittest.TestCase):
    def test_no_caption_crosses_a_text_card(self):
        words = [("friends", 1.0, 1.4), ("card", 2.0, 2.4), ("Von", 3.0, 3.2), ("der", 3.2, 3.4)]
        self.assertEqual([[w[0] for w in r] for r in N.runs_of(words, [(1.9, 2.9)])], [["friends"], ["Von", "der"]])

    def test_a_full_stop_inside_the_quote_marks_ends_the_caption(self):
        got = N.chunks([("as", 0, 1), ("friends.\u201d", 1, 2), ("She", 2, 3), ("left.", 3, 4)])
        self.assertEqual([[w[0] for w in c] for c in got], [["as", "friends.\u201d"], ["She", "left."]])


class Captions(unittest.TestCase):
    def test_a_chunk_never_passes_two_lines_of_the_column(self):
        w = words("Democratic lawmakers are pressing for answers over $345 million deposited in that account.")
        for c in N.chunks(w):
            self.assertLessEqual(len(" ".join(x[0] for x in c)), N.CHUNK_CHARS)
            for line in N.lines_of(c):
                self.assertLessEqual(len(" ".join(line)), N.LINE_CHARS + 8)  # a single long word may pass by a few letters

    def test_a_sentence_end_closes_a_chunk(self):
        out = N.chunks(words("One two. Three four."))
        self.assertEqual([[x[0] for x in c] for c in out], [["One", "two."], ["Three", "four."]])

    def test_a_caption_does_not_end_on_a_word_that_leans_on_the_next(self):
        w = words("We pay Israel for many years a lot of money, so they won't need money from the United States anymore.")
        self.assertEqual([" ".join(x[0] for x in c) for c in N.chunks(w)],
                         ["We pay Israel for many years", "a lot of money,", "so they won't need money", "from the United States anymore."])

    def test_the_spoken_domain_is_written_as_the_address(self):
        out = N.chunks(words("see boardread dot news now"))
        self.assertIn("boardread.news", [x[0] for c in out for x in c])


class Timeline(unittest.TestCase):
    def test_sentences_follow_each_other_with_a_gap_and_the_words_carry_the_offset(self):
        spoken = [(Path("a.mp3"), words("Hello there."), 2.0), (Path("b.mp3"), words("Second one."), 1.5)]
        starts, w, total = N.timeline(spoken)
        self.assertEqual(starts, [N.LEAD, N.LEAD + 2.0 + N.GAP])
        self.assertAlmostEqual(w[0][1], N.LEAD)
        self.assertAlmostEqual(w[2][1], starts[1])
        self.assertAlmostEqual(total, starts[1] + 1.5 + N.TAIL)


class Camera(unittest.TestCase):
    def test_a_face_sits_in_the_upper_half(self):
        _, _, a, _ = N.move_for(0.5, 0.2)
        self.assertGreater(a[1], 0.2)  # the window centre sits below the face
        self.assertLess(a[1], 0.5)

    def test_a_place_keeps_its_centre(self):
        _, _, a, _ = N.move_for(0.5, 0.4, face=False)
        self.assertEqual(a[1], 0.4)

    def test_every_picture_comes_closer_at_the_same_speed(self):
        for seconds in (2.5, 3.0, 5.0):
            for fx, fy in ((.5, .3), (.02, .9), (.98, .05)):      # a subject at the very edge too: a pan there used to stand still
                z0, z1, a, b = N.slow_push(N.move_for(fx, fy), seconds)
                self.assertAlmostEqual((z1 / z0 - 1) / seconds, N.PUSH_PER_SECOND)
                self.assertEqual(a, b)

    def test_the_window_only_ever_closes_in_and_stays_inside_the_picture(self):
        from aidaily import briefmotion as BM
        cw, ch = 4320, 2880
        for fx, fy in ((.5, .3), (.02, .9), (.98, .05)):
            first, last = BM.window_path(cw, ch, N.H, N.slow_push(N.move_for(fx, fy), 4), N.W)
            self.assertTrue(0 <= first[0] <= last[0] < last[1] <= first[1] <= cw, (fx, fy))
            self.assertTrue(0 <= first[2] <= last[2] < last[3] <= first[3] <= ch, (fx, fy))

    def test_the_camera_runs_at_one_speed(self):
        """No easing and no per-frame clamp in either camera: every corner is a linear function of the frame number."""
        from aidaily import briefmotion as BM, cardvideo as CV
        for chain in (BM.camera(4320, 2880, N.H, N.slow_push(N.move_for(.9, .1), 4), 4, N.W), CV.camera(3000, 2000, 1350, .9, .1)):
            for bad in ("pow(", "max(", "min("):
                self.assertNotIn(bad, chain)


class SentenceSplit(unittest.TestCase):
    def test_a_middle_initial_ends_no_sentence_in_any_video(self):
        from aidaily import autoshort, reelcard, shortforms, spoken
        text = "Senator Adam B. Schiff wants a vote. It costs more. $5 billion is at stake."
        for split in (autoshort.sentences_of, reelcard._sentences, shortforms._sentences, spoken.sentences):
            self.assertEqual(split(text), ["Senator Adam B. Schiff wants a vote.", "It costs more.", "$5 billion is at stake."], split.__module__)


class Layers(unittest.TestCase):
    def test_a_layer_at_zero_is_on_from_the_first_frame(self):
        chain, _ = N.layer_chain(2, "x", 0.0, 4.0)
        self.assertNotIn("fade=t=in", chain)
        chain, _ = N.layer_chain(2, "x", 1.0, 4.0)
        self.assertIn("fade=t=in", chain)

    def test_text_stays_above_the_players_bottom_zone(self):
        self.assertLessEqual(N.CAP_BOTTOM, N.SAFE_BOTTOM - 60)
        self.assertLessEqual(1560, N.SAFE_BOTTOM)  # the credit line's bottom edge

    def test_the_headline_page_has_no_box(self):
        html = N.headline_layer("A headline", "World")
        self.assertNotIn("background:#", html.split("<body>")[1])

    def test_cuts_land_on_word_starts_and_every_shot_follows_the_last(self):
        sentences = [{"text": "Hook line.", "shots": [{"pic": 0}]},
                     {"text": "A longer sentence here now.", "shots": [{"pic": 1}, {"pic": 2}]}]
        spoken = [(Path("a.mp3"), words("Hook line."), 2.0), (Path("b.mp3"), words("A longer sentence here now.", 0.5), 3.0)]
        starts, w, total = N.timeline(spoken)
        plan = N.shot_plan(sentences, starts, spoken, total)
        self.assertEqual([p["pic"] for p in plan], [0, 1, 2])
        self.assertEqual(plan[0]["t0"], 0.0)
        self.assertEqual(plan[2]["t1"], total)
        word_starts = [a for _, a, _ in w]
        self.assertTrue(any(abs(plan[2]["t0"] + 0.05 - x) < 1e-6 for x in word_starts))
        for a, b in zip(plan, plan[1:]):
            self.assertEqual(a["t1"], b["t0"])


class Pace(unittest.TestCase):
    def test_a_shot_is_never_split_into_two_framings_of_its_picture(self):
        plan = [{"pic": 0, "t0": 0.0, "t1": 6.0, "first": True}, {"pic": 1, "t0": 6.0, "t1": 12.0, "first": True}]
        self.assertEqual([p["pic"] for p in N.split_long(plan, [{}, {}], [("w", t, t + 0.2) for t in range(12)])], [0, 1])

    def test_lines_that_share_a_picture_are_one_beat_with_no_re_cut(self):
        plan = [{"pic": 0, "t0": 0.0, "t1": 3.0, "first": True}, {"pic": 1, "t0": 3.0, "t1": 6.0}, {"pic": 1, "t0": 6.0, "t1": 9.0},
                {"pic": 1, "t0": 9.0, "t1": 12.0, "callout": ("$300M", "")}, {"pic": 2, "t0": 12.0, "t1": 15.0}]
        out = N.merge_runs(plan)
        self.assertEqual([(p["pic"], p["t0"], p["t1"]) for p in out], [(0, 0.0, 3.0), (1, 3.0, 12.0), (2, 12.0, 15.0)])
        self.assertEqual(out[1]["callout"], ("$300M", ""))             # the figure stays, and finds its number inside the longer beat


class SilentDesign(unittest.TestCase):
    def test_a_text_beat_is_held_one_second_per_four_words_and_never_under_two_and_a_half(self):
        self.assertEqual(N.read_seconds(" ".join(["w"] * 16)), 4.0)
        self.assertEqual(N.read_seconds("Three short words"), N.MIN_READ)
        self.assertEqual(N.read_seconds(" ".join(["w"] * 20)), 5.0)
        self.assertEqual(N.read_seconds(" ".join(["w"] * 24)), N.MAX_READ)          # no picture is held longer than the video gate allows (5 s)

    def test_the_wordmark_sits_below_the_players_own_header(self):
        html = N.base_layer("Photo: X")
        self.assertIn(f"top:{N.WORDMARK_TOP}px", html)
        self.assertGreaterEqual(N.WORDMARK_TOP, 330)             # Instagram's account name and "Original audio", YouTube Shorts' top bar
        self.assertNotIn("top:112px", html)

    def test_the_fades_are_a_shallow_neutral_shade_that_only_thins_toward_the_picture(self):
        fades = re.findall(r"linear-gradient\(to (top|bottom),(.*?)\)\">", N.base_layer("Photo: X"))
        self.assertEqual({d for d, _ in fades}, {"top"})   # one shade, running up from the bottom
        for _, stops in fades:
            dark = [1.0 if a == "#000" else float(a.rsplit(",", 1)[1][:-1]) for a in re.findall(r"#000|rgba\([^)]*\)", stops)]
            self.assertGreaterEqual(dark[0], .5)
            self.assertLessEqual(dark[0], .85)
            self.assertEqual(dark, sorted(dark, reverse=True))
            self.assertEqual(dark[-1], 0)

    def test_a_code_drawn_card_has_no_fade_to_grey_the_figure(self):
        self.assertNotIn("linear-gradient", N.base_layer("", fade=False))


class FacesStayClear(unittest.TestCase):
    """Words and cards lie under the chin (owner, 28 Dec 2026)."""

    def test_the_chin_ends_above_the_line_and_the_picture_stays_full_width(self):
        for sw, sh, top, chin in ((1200, 1500, .10, .72), (1600, 2400, .05, .95), (3000, 2000, .15, .60), (900, 1600, .30, .45)):
            for limit in (N.CHIN_MAX, N.CARD_CHIN):
                x, y, w, h = N.face_place(sw, sh, (top, chin), .5, limit)
                self.assertGreaterEqual(y, -min(top * h, N.MOVE_UP) - 1)   # the head is never cut
                if chin * (h) - min(top * h, N.MOVE_UP) <= limit:
                    self.assertLessEqual(y + chin * h, limit + 2, (sw, sh, top, chin, limit))
                self.assertLessEqual(x, 0)
                self.assertGreaterEqual(x + w, N.W)
                self.assertLessEqual(y, 0)

    def test_no_card_starts_above_the_chin_or_names_its_own_kind(self):
        self.assertGreater(N.CARD_TOP, N.CARD_CHIN)
        for html in (N.type_layer("A fact."), N.callout_layer("16%", "of firms")):
            self.assertIn(f"top:{N.CARD_TOP}px", html)
        src = Path(N.__file__).read_text()
        for label in ("THE NUMBER", "THE CHANGE", "THE PLACE", "THE DETAIL", "WHAT HAPPENED"):
            self.assertNotIn(label, src)


class Wordmark(unittest.TestCase):
    def test_near_black_on_a_light_corner_white_on_a_dark_one_and_no_shade(self):
        self.assertEqual((N.ink_on(0.8), N.ink_on(0.02)), (N.NEAR_BLACK, "#fff"))
        self.assertNotIn("gradient", N.mark_html(64, "#fff"))

    def test_under_the_words_when_the_head_fills_both_corners(self):
        with mock.patch("aidaily.focus.detect_face", return_value=(.5, .26, .75)), mock.patch.object(N, "luminance", return_value=.5):
            self.assertEqual(N.mark_place("x.png")[2], N.MARK_BELOW)
        with mock.patch("aidaily.focus.detect_face", return_value=None), mock.patch.object(N, "luminance", side_effect=lambda p, box, q=.5: q):
            self.assertEqual(N.mark_place("x.png")[2], N.MARK_BELOW)   # lettering behind both corners
        with mock.patch("aidaily.focus.detect_face", return_value=(.75, .3, .25)), mock.patch.object(N, "luminance", return_value=.01):
            self.assertEqual(N.mark_place("x.png"), (N.LEFT, "#fff", N.WORDMARK_TOP))

    def test_a_hyphenated_name_never_breaks(self):
        from aidaily import cards
        self.assertIn("pro-\u2060Netanyahu", N.curly("a pro-Netanyahu rally"))
        self.assertIn("pro-\u2060Netanyahu", cards.glue("a pro-Netanyahu rally"))


class CodeDrawnBeats(unittest.TestCase):
    """A code-drawn beat is a designed frame: never empty, never fully black (except a fade shorter than 0.3 s), the type large."""

    @staticmethod
    def _stats(path, t):
        import re
        import subprocess
        r = subprocess.run(["ffmpeg", "-loglevel", "error", "-ss", f"{t}", "-i", str(path), "-frames:v", "1", "-vf", "signalstats,metadata=print:file=-", "-f", "null", "-"],
                           capture_output=True, text=True)
        out = r.stdout + r.stderr
        return {k: float(re.search(rf"lavfi\.signalstats\.{k}=([\d.]+)", out).group(1)) for k in ("YAVG", "YMAX")}

    def test_a_figure_beat_is_never_empty_and_counts_up(self):
        import tempfile
        with tempfile.TemporaryDirectory() as t:
            mp4 = N.figure_beat(t, "$300M", "Settlement figure", 3.0, "fig")
            for at_ in (0.4, 0.9, 1.5, 2.4):                 # every sampled frame outside the first fade has content
                st = self._stats(mp4, at_)
                self.assertGreater(st["YAVG"], 8, at_)        # not black
                self.assertGreater(st["YMAX"], 200, at_)      # white type is on it
            self.assertNotEqual(self._stats(mp4, 0.3)["YAVG"], self._stats(mp4, 2.4)["YAVG"])   # the number grows: the frame changes

    def test_a_type_card_fills_the_frame_with_large_white_type_on_a_dark_ground(self):
        import subprocess
        import tempfile
        with tempfile.TemporaryDirectory() as t:
            bg = N.card_background(t)
            layer = Path(t) / "type.png"
            N.CV.shoot_layer(N.type_layer("Party leader Kemi Badenoch and shadow chancellor Andrew Griffith are seeking to regain support.", "THE DETAIL"), layer, N.W, N.H)
            out = Path(t) / "card.png"
            subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(bg), "-i", str(layer), "-filter_complex", "[0][1]overlay", str(out)], check=True)
            st = self._stats(out, 0)
            self.assertGreater(st["YAVG"], 12)                 # the charcoal ground and the type: not a near-empty black field
            self.assertGreater(st["YMAX"], 220)
            ground = self._stats(bg, 0)
            self.assertGreater(ground["YAVG"], 8)              # even with no type the ground is not black


class MotionGraphics(unittest.TestCase):
    @staticmethod
    def _frames(path, fps=10, crop=None):
        import re
        import subprocess
        vf = (f"crop={crop}," if crop else "") + f"fps={fps},signalstats,metadata=print:file=-"
        r = subprocess.run(["ffmpeg", "-loglevel", "error", "-i", str(path), "-vf", vf, "-f", "null", "-"], capture_output=True, text=True)
        out = []
        for b in (r.stdout + r.stderr).split("frame:")[1:]:
            out.append((float(re.search(r"pts_time:([\d.]+)", b).group(1)), float(re.search(r"YAVG=([\d.]+)", b).group(1)), float(re.search(r"YMAX=([\d.]+)", b).group(1))))
        return out

    def test_a_bar_for_a_change_grows_and_is_never_empty(self):
        import tempfile
        with tempfile.TemporaryDirectory() as t:
            mp4 = N.bars_beat(t, "4.6%", "4.85%", 3.5, "bars")
            fr = self._frames(mp4)
            self.assertGreater(len(fr), 30)
            for at_, ya, ym in fr:
                self.assertGreater(ya, 8, at_)
                self.assertGreater(ym, 200, at_)             # the wordmark and the figures are on every frame
            self.assertNotEqual(fr[0][1], fr[-1][1])          # the bars grow: the picture changes

    def test_the_bars_fill_the_lower_frame_and_the_small_one_stays_visible_with_an_extreme_ratio(self):
        import subprocess
        import tempfile
        with tempfile.TemporaryDirectory() as t:
            mp4 = N.bars_beat(t, "60,000", "3,000", 4.0, "bars", labels=("PREVIOUS", "REVISED"))
            # the lower two thirds are not empty: white bars and the numbers stand in them
            low = self._frames(mp4, fps=4, crop="1080:960:0:960")
            for at_, ya, ym in low[4:]:
                self.assertGreater(ym, 200, at_)
            last = Path(t) / "last.png"
            subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-sseof", "-0.2", "-i", str(mp4), "-frames:v", "1", str(last)], check=True)
            # a patch inside the small (new) bar, at the left of its row, is the data colour: a bar, not a sliver
            r = subprocess.run(["ffmpeg", "-loglevel", "info", "-i", str(last), "-vf", f"crop={N.BAR_MIN - 20}:30:{N.LEFT + 6}:{N.BAR_ROWS[1] + 50},signalstats,metadata=print",
                                "-frames:v", "1", "-f", "null", "-"], capture_output=True, text=True)
            u = float(re.search(r"UAVG=([\d.]+)", r.stdout + r.stderr).group(1))
            self.assertLess(u, 80)                               # yellow: little blue
            self.assertGreaterEqual(N.BAR_MIN, 60)

    def test_the_change_line(self):
        self.assertEqual(N.change_line("60,000", "3,000"), "\u221295%")
        self.assertEqual(N.change_line("2.9%", "3.2%"), "+0.3 pts")
        self.assertEqual(N.change_line("100", "107"), "+7.0%")
        self.assertEqual(N.change_line("up", "3"), "")

    def test_the_numbers_count_up_with_their_format(self):
        self.assertEqual(N._scaled("60,000", 0.5), "30,000")
        self.assertEqual(N._scaled("$3.2bn", 1.0), "$3.2bn")
        self.assertEqual(N._scaled("4.85%", 0.0), "0.00%")

    def test_a_bar_needs_two_numbers(self):
        import tempfile
        with tempfile.TemporaryDirectory() as t:
            self.assertIsNone(N.bars_beat(t, "up", "4.85%", 3.0, "x"))

    def test_a_map_pin_closes_in_on_the_place_and_is_never_empty(self):
        import tempfile
        ring = [(-10, 45), (5, 45), (5, 58), (-10, 58), (-10, 45)]
        with tempfile.TemporaryDirectory() as t:
            mp4 = N.map_beat(t, 51.5, -0.1, "London", 3.5, "map", rings=[ring])
            for at_, ya, ym in self._frames(mp4):
                self.assertGreater(ya, 8, at_)
                self.assertGreater(ym, 200, at_)

    def test_no_frame_of_the_silent_design_is_empty_at_any_beat_change(self):
        """Sampled every 0.1 s, so a gap of a tenth of a second at a cut (a text layer faded out before its beat ended) would show."""
        import subprocess
        import tempfile
        with tempfile.TemporaryDirectory() as t:
            tmp = Path(t)
            gray = tmp / "g.jpg"
            subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i", "color=c=0x606870:s=3000x2000", "-frames:v", "1", str(gray)], check=True)
            ground = N.card_background(tmp)
            end = N.end_card(tmp)
            pics = [{"path": gray, "credit": "Photo: X, CC0", "fx": .5, "fy": .5, "face": False, "place": "Place"},
                    {"path": ground, "credit": "", "fx": .5, "fy": .5, "face": False, "card": True, "kind": "card"},
                    {"path": end, "credit": "", "fx": .5, "fy": .5, "face": False, "card": True, "kind": "card"}]
            spec = {"headline": "A headline for the card", "topic": "Business", "pics": pics, "beats": [
                {"kind": "headline", "pic": 0},
                {"kind": "text", "pic": 1, "text": "First complete sentence that sits on the type card.", "kicker": "WHAT HAPPENED"},
                {"kind": "text", "pic": 1, "text": "Second complete sentence follows straight after it.", "kicker": "THE DETAIL"},
                {"kind": "end", "pic": 2}]}
            info = N.build_silent(spec, tmp / "o.mp4", tmp / "w")
            frames = self._frames(tmp / "o.mp4", fps=10, crop="1080:860:0:640")   # the middle of the frame, where the type is: the wordmark alone does not count
            self.assertGreater(len(frames), 60)
            start = info["beats"][1][0] + 0.1                                # from the first type card on (the headline card ends in a short fade over its photo)
            for at_, ya, ym in frames:
                if at_ >= start:
                    self.assertGreater(ym, 200, (at_, info["beats"]))    # white type in the type zone on every frame, at every cut


class StatCard(unittest.TestCase):
    def test_the_card_stays_a_few_seconds_after_its_number_not_for_the_rest_of_a_long_beat(self):
        w = [("The", 5.0, 5.2), ("flights", 5.2, 5.6), ("2027", 8.0, 8.5), ("start", 8.5, 8.9)]
        c0, c1 = N.callout_window({"callout": ("2027", ""), "t0": 3.0, "t1": 25.0}, w, 22.0)
        self.assertAlmostEqual(c0, 4.9)
        self.assertAlmostEqual(c1 - c0, N.CALLOUT_SECONDS)
        self.assertLessEqual(c1, 21.9)

    def test_a_card_near_the_end_of_a_beat_never_runs_past_it(self):
        c0, c1 = N.callout_window({"callout": ("5%", ""), "t0": 0.0, "t1": 4.0}, [("5%", 3.5, 3.8)], 4.0)
        self.assertLessEqual(c1, 3.9)


class NoRepeats(unittest.TestCase):
    """The owner's rule (8 Dec 2026): the same picture is never in two beats running, and its label shows once per run."""

    def _render(self, n_pics, lines):
        import subprocess
        import tempfile
        tmp = tempfile.mkdtemp()
        pics = []
        for i in range(n_pics):
            f = Path(tmp) / f"p{i}.jpg"
            subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i", f"color=c=0x40{i}050:s=3000x2000", "-frames:v", "1", str(f)], check=True)
            pics.append({"path": f, "credit": "Photo: X, CC0", "fx": .5, "fy": .5, "place": f"Place {i}", "file": "File photo, 2023", "face": False})
        texts = [f"Sentence number {i} has some words in it." for i in range(lines)]
        spec = {"id": "x", "headline": "h", "topic": "t", "pics": pics, "sentences": [{"text": t, "shots": [{"pic": min(i, n_pics - 1)}]} for i, t in enumerate(texts)]}
        beats, jobs = [], []
        spoken = [(Path("a.mp3"), words(t, 0.3, 0.0), 3.0) for t in texts]

        def fake_beat(t, name, ph, move, seconds, timed):
            beats.append(Path(ph["canvas"]).name)
            return Path(t) / f"{name}.mp4"

        def fake_shoot(t, js):
            jobs.extend(n for n, _ in js)
            return {n: Path(n) for n, _ in js}
        with mock.patch.object(N, "speak_all", return_value=spoken), mock.patch.object(N, "mix"), mock.patch.object(N, "shoot_all", side_effect=fake_shoot), \
                mock.patch.object(N.BM, "canvas", side_effect=lambda src, out, wh, ww=1080: (2160, 2880)), mock.patch.object(N, "beat_video", fake_beat), \
                mock.patch.object(N, "caption_stream"), mock.patch.object(N, "assemble"), mock.patch.object(N, "cached_cutout", return_value=None):
            info = N.build(spec, Path(tmp) / "o.mp4", "k", tmp=Path(tmp) / "w", keep=True)
        return info, beats, jobs

    def test_captions_are_hidden_while_a_text_card_is_on_screen(self):
        import subprocess
        import tempfile
        tmp = tempfile.mkdtemp()
        files = []
        for i in range(3):
            f = Path(tmp) / f"p{i}.jpg"
            subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i", "color=c=0x405060:s=3000x2000", "-frames:v", "1", str(f)], check=True)
            files.append(f)
        pics = [{"path": files[0], "credit": "Photo: X, CC0", "fx": .5, "fy": .5, "place": "Place", "face": False},
                {"path": files[1], "credit": "", "fx": .5, "fy": .5, "face": False, "card": True, "type_text": "The card text itself", "kicker": "THE DETAIL"},
                {"path": files[2], "credit": "Photo: Y, CC0", "fx": .5, "fy": .5, "place": "Other", "face": False}]
        texts = ["First sentence has words in it.", "Second sentence is on the card.", "Third sentence is back on the photo."]
        spec = {"id": "x", "headline": "h", "topic": "t", "pics": pics, "sentences": [{"text": t_, "shots": [{"pic": i}]} for i, t_ in enumerate(texts)]}
        spoken = [(Path("a.mp3"), words(t_, 0.3, 0.0), 3.0) for t_ in texts]
        captured = {}
        with mock.patch.object(N, "speak_all", return_value=spoken), mock.patch.object(N, "mix"), \
                mock.patch.object(N, "shoot_all", side_effect=lambda t_, js: {n: Path(n) for n, _ in js}), \
                mock.patch.object(N.BM, "canvas", side_effect=lambda src, out, wh, ww=1080: (2160, 2880)), \
                mock.patch.object(N, "beat_video", lambda t_, name, ph, move, seconds, timed: Path(t_) / f"{name}.mp4"), \
                mock.patch.object(N, "caption_stream", side_effect=lambda t_, w, total, hidden=(): captured.setdefault("w", [x for r in N.runs_of(w, hidden) for x in r])), \
                mock.patch.object(N, "assemble"), mock.patch.object(N, "cached_cutout", return_value=None):
            info = N.build(spec, Path(tmp) / "o.mp4", "k", tmp=Path(tmp) / "w", keep=True)
        card = info["beats"][1]                                     # sync_cards redraws it with the words being spoken, so its index is a new one
        self.assertNotIn(card[2], (0, 2))
        for _, a, _ in captured["w"]:
            self.assertFalse(card[0] <= a < card[1], (a, card))     # no caption word starts while the card is up
        self.assertTrue(captured["w"])                              # and the photo's lines still have theirs

    def test_no_two_consecutive_beats_share_a_picture_file(self):
        for n_pics, lines in ((1, 5), (2, 6), (3, 6), (6, 6)):
            _, beats, _ = self._render(n_pics, lines)
            self.assertGreaterEqual(len(beats), 1)
            for a, b in zip(beats, beats[1:]):
                self.assertNotEqual(a, b, (n_pics, lines, beats))

    def test_a_story_with_one_picture_never_holds_it_past_the_limit(self):
        """One picture over a whole narration is what the video gate refuses; the hold is cut with cards of the words being spoken."""
        info, beats, _ = self._render(1, 5)
        self.assertGreater(len(beats), 1)
        self.assertTrue(all(b - a <= N.HOLD + 1e-6 for a, b, *_ in info["beats"]), info["beats"])
        self.assertEqual(info["beats"][-1][1], info["seconds"])

    def test_the_label_shows_once_per_picture_run(self):
        info, beats, jobs = self._render(2, 6)
        straps = [j for j in jobs if j.startswith("strap")]
        self.assertEqual(len(straps), 1)                              # the hook's label is in its credit line; the other picture is named once, not on each return
        self.assertEqual(len([j for j in jobs if j.startswith("base")]), len(info["beats"]))


class Logos(unittest.TestCase):
    def test_the_variant_follows_the_wall_and_a_single_variant_is_kept(self):
        self.assertEqual(N.pick_logo(40, "white.svg", "dark.svg"), "white.svg")
        self.assertEqual(N.pick_logo(200, "white.svg", "dark.svg"), "dark.svg")
        self.assertEqual(N.pick_logo(200, "white.svg", None), "white.svg")

    def test_luma_behind_a_box_is_read_from_the_frame(self):
        import subprocess
        import tempfile
        png = Path(tempfile.mkdtemp()) / "f.png"
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i", "color=c=white:s=200x100", "-frames:v", "1", str(png)], check=True)
        self.assertGreater(N.backdrop_luma(png, (10, 10, 50, 20)), 200)

    def test_logo_has_no_pool_or_shadow(self):
        img = N.logo_layer("/tmp/x.svg", "left:0").split("<img")[1]
        self.assertNotIn("shadow", img)
        self.assertNotIn("gradient", img)
        self.assertNotIn("<div", img)


class Labels(unittest.TestCase):
    def test_every_picture_older_than_the_story_is_a_file_photo(self):
        self.assertEqual(N.file_label("2015-02-20 14:10"), "File photo, 2015")
        self.assertEqual(N.file_label("2026-04-30"), "File photo, Apr 2026")
        self.assertEqual(N.file_label("between 1980 and 2006"), "File photo")
        self.assertIsNone(N.file_label("2026-12-06"))

    def test_the_name_line_comes_from_the_picture_so_every_shot_of_it_carries_it(self):
        pic = {"who": "Todd Blanche", "role": "US attorney general", "file": "File photo, Mar 2025"}
        self.assertEqual(N.shot_strap(pic), ("Todd Blanche", "US attorney general"))

    def test_under_a_figure_the_place_is_not_named(self):
        pic = {"place": "White House ballroom construction", "file": "File photo, Jun 2026"}
        self.assertIsNone(N.shot_strap(pic, callout=True))   # nor the age of the picture: the caption says it is from the archive
        self.assertEqual(N.shot_strap(pic)[0], "White House ballroom construction")

    def test_a_place_picture_names_the_place_and_never_a_person(self):
        self.assertEqual(N.shot_strap({"place": "Memorial Circle", "file": "File photo, Sep 2026"}), ("Memorial Circle", ""))
        self.assertIsNone(N.shot_strap({}))

    def test_protected_phrases_are_not_split_across_captions(self):
        w = [(t, i * 0.3, i * 0.3 + 0.2) for i, t in enumerate("Todd Blanche said so on ABC's This Week on Sunday.".split())]
        for c in N.chunks(w):
            text = " ".join(x[0] for x in c)
            self.assertNotIn(text, ("Todd Blanche said so on ABC's", "This Week on Sunday."))
        joined = [" ".join(x[0] for x in c) for c in N.chunks(w)]
        self.assertTrue(any("ABC's This Week" in j for j in joined))

    def test_a_phrase_is_not_split_across_the_two_lines_either(self):
        c = [(t, 0, 1) for t in "the money went to a National Park Service account".split()]
        for line in N.lines_of(c):
            text = " ".join(line)
            self.assertNotEqual(text.split()[-1], "National")
            self.assertNotEqual(text.split()[0], "Service")


class HeadFrame(unittest.TestCase):
    def test_a_head_with_room_above_is_kept_whole_with_headroom_to_the_last_frame(self):
        head = (.45, .3, .65, .7)  # plenty of picture above it
        z0, z1, (cx, cy), _ = N.head_move(head, (3000, 2000))
        self.assertGreaterEqual(N.head_headroom(head, (3000, 2000)), N.HEAD_TOP - 0.005)
        self.assertGreaterEqual(z0, 1.0)
        from aidaily import briefmotion as BM
        k = max(N.W * N.ZM / 3000, N.H * N.ZM / 2000)
        cw, ch = 3000 * k, 2000 * k
        _, (x0, x1, y0, y1) = BM.window_path(cw, ch, N.H, N.slow_push(N.head_move(head, (3000, 2000)), N.MAX_READ), N.W)
        self.assertTrue(x0 < head[0] * cw and head[2] * cw < x1 and y0 < head[1] * ch and head[3] * ch < y1)

    def test_a_head_under_the_top_edge_needs_the_ground_extended(self):
        head = (.45, .05, .65, .46)
        self.assertLess(N.head_headroom(head, (3000, 2000)), N.HEAD_TOP)

    def test_a_small_head_is_not_blown_up_past_the_picture_s_resolution(self):
        z0, _, _, _ = N.head_move((.45, .30, .53, .47), (2048, 1366))
        self.assertLessEqual(z0, 2048 * 0.375 / N.MIN_WINDOW_PX * 1.01)

    def test_a_tall_head_zooms_out_to_fit(self):
        z0, _, _, _ = N.head_move((.3, .0, .7, .8), (2000, 3000))
        self.assertEqual(z0, 1.0)


class OtherFaces(unittest.TestCase):
    def test_a_window_is_shifted_sideways_until_no_other_face_is_in_it(self):
        size = (3000, 2000)
        head = (.50, .20, .62, .55)
        mv = N.head_move(head, size)
        other = (.30, .15, .49, .45)  # a face just left of the head
        self.assertFalse(N.clear_of_others(mv, [other], size))
        shifted = N.shift_clear(mv, head, [other], size)
        self.assertIsNotNone(shifted)
        wx0, _, wx1, _ = N.window_box(shifted, size)
        self.assertLessEqual(wx0, head[0])
        self.assertGreaterEqual(wx1, head[2])
        self.assertTrue(N.clear_of_others(shifted, [other], size))

    def test_when_no_window_can_hold_the_whole_head_without_the_other_face_the_rule_says_so(self):
        size = (3000, 2000)
        head = (.50, .20, .62, .55)
        mv = N.head_move(head, size)
        self.assertIsNone(N.shift_clear(mv, head, [(.45, .15, .53, .45)], size))  # the other face overlaps the head itself

    def test_a_picture_with_no_other_face_is_left_alone(self):
        mv = N.head_move((.3, .2, .5, .5), (3000, 2000))
        self.assertEqual(N.shift_clear(mv, (.3, .2, .5, .5), [], (3000, 2000)), mv)


class NeverStops(unittest.TestCase):
    def _spec(self, tmp):
        import subprocess
        paths = []
        for i, c in enumerate(("red", "green", "blue")):
            f = Path(tmp) / f"p{i}.jpg"
            subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i", f"color=c={c}:s=3000x2000", "-frames:v", "1", str(f)], check=True)
            paths.append(f)
        pics = [{"path": paths[0], "credit": "c", "fx": .5, "fy": .4, "who": "A", "head": (.50, .20, .62, .55), "others": [(.45, .15, .53, .45)]},
                {"path": paths[1], "credit": "c", "fx": .5, "fy": .5, "who": "B", "solo": True},
                {"path": paths[2], "credit": "c", "fx": .5, "fy": .5, "place": "A place", "face": False}]
        return {"id": "x", "headline": "h", "topic": "t", "pics": pics, "sentences": [
            {"text": "Hook line.", "shots": [{"pic": 0}]}, {"text": "More words here now.", "shots": [{"pic": 1}]}]}

    def _build(self, spec, tmp):
        seen = {}

        def fake_beat(t, name, ph, move, seconds, timed):
            seen[name] = (ph["canvas"].name, seconds)
            return Path(t) / f"{name}.mp4"
        spoken = [(Path("a.mp3"), words("Hook line."), 2.0), (Path("b.mp3"), words("More words here now.", 0.5), 3.0)]
        with mock.patch.object(N, "speak_all", return_value=spoken), mock.patch.object(N, "mix"), \
                mock.patch.object(N, "shoot_all", side_effect=lambda t, jobs: {n: Path(n) for n, _ in jobs}), \
                mock.patch.object(N.BM, "canvas", side_effect=lambda src, out, wh, ww=1080: (2160, 2880)), \
                mock.patch.object(N, "beat_video", fake_beat), mock.patch.object(N, "caption_stream"), mock.patch.object(N, "assemble"), \
                mock.patch.object(N, "cached_cutout", return_value=None):
            return N.build(spec, Path(tmp) / "o.mp4", "k", tmp=Path(tmp) / "w", keep=True), seen

    def test_no_clear_window_and_no_cutout_still_ends_in_a_finished_render_with_the_next_picture(self):
        import tempfile
        tmp = tempfile.mkdtemp()
        spec = self._spec(tmp)
        info, seen = self._build(spec, tmp)
        self.assertEqual(len(seen), len(info["beats"]))        # every shot was built: the render finished
        self.assertNotEqual(info["beats"][0][2], 0)             # the unclear picture was dropped from the hook

    def test_with_no_spare_picture_a_place_picture_is_used(self):
        import tempfile
        tmp = tempfile.mkdtemp()
        spec = self._spec(tmp)
        spec["pics"].pop(1)  # the next eligible picture is gone; the story's place picture remains
        spec["sentences"][1]["shots"][0]["pic"] = 1
        info, _ = self._build(spec, tmp)
        self.assertEqual(info["beats"][0][2], 1)               # the place picture, never the unclear face


class FlickrOwner(unittest.TestCase):
    WT = "{{FlickreviewR|status=pass|author=Senate Democrats|sourceurl=https://www.flickr.com/photos/sdmc/27720474940/|reviewdate=2016-07-01|reviewlicense=cc-by-2.0|reviewer=X}}"

    def test_the_reviewed_flickr_owner_is_read_from_the_licence_review(self):
        self.assertEqual(N.flickr_owner(self.WT), "Senate Democrats")
        self.assertEqual(N.flickr_owner("no review here"), "")

    def test_the_credit_prefers_the_reviewed_owner_over_the_author_field(self):
        self.assertEqual(N.reviewed_credit("Photo: United States Senate, CC BY 2.0, via Wikimedia Commons", self.WT),
                         "Photo: Senate Democrats, CC BY 2.0, via Wikimedia Commons")
        self.assertEqual(N.reviewed_credit("Photo: Senate Democrats, CC BY 2.0, via Wikimedia Commons", self.WT),
                         "Photo: Senate Democrats, CC BY 2.0, via Wikimedia Commons")
        self.assertEqual(N.reviewed_credit("Photo: X, Public domain", ""), "Photo: X, Public domain")

    def test_a_group_picture_without_marked_faces_is_treated_as_unclear(self):
        import tempfile
        spec = {"pics": [{"path": "a", "group": True, "who": "A"}, {"path": "b", "who": "B", "solo": True}]}
        plan = [{"pic": 0, "t0": 0, "t1": 3}]
        with mock.patch.object(N, "cached_cutout", return_value=None):
            N.resolve_unclear(plan, spec, tempfile.mkdtemp())
        self.assertEqual(plan[0]["pic"], 1)


class Opening(unittest.TestCase):
    """28 Dec 2026: a portrait that may not open the video took the place of an unclear one, in the last step that swaps pictures."""

    def opening(self, *pics, text="Paul Martin has died at 88."):
        import tempfile
        tmp = tempfile.mkdtemp()
        spec = {"pics": list(pics), "sentences": [{"text": text}, {"text": "Mark Carney called him a great Canadian."}]}
        plan = [{"pic": 0, "t0": 0, "t1": 2, "sentence": 0, "first": True}, {"pic": 1, "t0": 2, "t1": 5, "sentence": 1, "first": True}]
        with mock.patch.object(N, "cached_cutout", return_value=None), mock.patch.object(N, "head_plan", return_value=("p", (1, 1, (.5, .5), (.5, .5)), False)):
            plan = N.keep_opening(N.resolve_unclear(plan, spec, tmp), spec, 2, tmp)
        return [spec["pics"][sh["pic"]] for sh in plan]

    MARTIN = {"path": "a", "who": "Paul Martin", "kind": "person", "opens": True}   # no marked face: nobody can say which head is his
    CARNEY = {"path": "b", "who": "Mark Carney", "kind": "person", "opens": False, "solo": True}

    def test_a_portrait_that_may_not_open_never_replaces_an_unclear_one(self):
        first, second = self.opening(dict(self.MARTIN), dict(self.CARNEY))
        self.assertNotIn("who", first)
        self.assertTrue(first["card"])
        self.assertEqual(second["who"], "Mark Carney")

    def test_a_picture_that_may_open_is_taken_first(self):
        first = self.opening(dict(self.MARTIN), dict(self.CARNEY), {"path": "c", "kind": "place", "place": "Ottawa", "opens": True})[0]
        self.assertEqual(first["path"], "c")

    def test_pictures_without_the_mark_open_as_before(self):
        self.assertEqual(self.opening({"path": "a", "who": "A", "solo": True}, {"path": "b", "who": "B", "solo": True})[0]["path"], "a")


class NamedShots(unittest.TestCase):
    def _resolve(self, pics, order):
        import tempfile
        plan = [{"pic": i, "t0": k, "t1": k + 1, "sentence": k, "first": True} for k, i in enumerate(order)]
        with mock.patch.object(N, "cached_cutout", return_value=None), mock.patch.object(N, "head_plan", return_value=("p", (1, 1, (.5, .5), (.5, .5)), False)):
            N.resolve_unclear(plan, {"pics": pics}, tempfile.mkdtemp())
        return [sh["pic"] for sh in plan]

    def test_a_named_picture_nobody_has_checked_for_other_faces_is_not_used(self):
        pics = [{"path": "a", "who": "Trump"}, {"path": "b", "who": "Trump", "solo": True}]
        self.assertEqual(self._resolve(pics, [0]), [1])

    def test_a_named_picture_with_its_other_faces_marked_is_kept(self):
        pics = [{"path": "a", "who": "Trump", "head": (.3, .4, .4, .5), "others": [(.1, .4, .27, .5)]}, {"path": "b", "who": "Trump", "solo": True}]
        self.assertEqual(self._resolve(pics, [0]), [0])

    def test_a_picture_is_not_shown_twice_when_another_eligible_one_is_unused(self):
        pics = [{"path": "k", "place": "Kremlin"}, {"path": "c", "place": "CIA"}, {"path": "x", "place": "Elsewhere"}]
        self.assertEqual(self._resolve(pics, [0, 1, 0]), [0, 1, 2])

    def test_the_storys_footage_returns_and_is_never_swapped_for_a_still(self):
        pics = [{"path": "clip.jpg", "clip": {"path": "c.mp4", "seconds": 24.0}}, {"path": "c", "place": "CIA"}, {"path": "x", "place": "Elsewhere"}]
        self.assertEqual(self._resolve(pics, [0, 1, 0, 2, 0]), [0, 1, 0, 2, 0])

    def test_a_hook_framed_twice_in_a_row_is_one_use_and_stays(self):
        pics = [{"path": "k", "place": "Kremlin"}, {"path": "c", "place": "CIA"}]
        self.assertEqual(self._resolve(pics, [0, 0, 1]), [0, 0, 1])

    def test_with_every_picture_spent_the_picture_on_screen_stays_and_the_old_one_does_not_return(self):
        pics = [{"path": "k", "place": "Kremlin"}, {"path": "c", "place": "CIA"}]
        self.assertEqual(self._resolve(pics, [0, 1, 0]), [0, 1, 1])

    def test_schumer_like_run_each_picture_is_one_contiguous_run(self):
        pics = [{"path": "a", "who": "S", "solo": True}, {"path": "b", "place": "Albany"}, {"path": "c", "place": "Capitol"}]
        out = self._resolve(pics, [0, 1, 1, 1, 2, 1, 1, 0, 2])
        runs = [out[0]] + [x for p, x in zip(out, out[1:]) if x != p]
        self.assertEqual(len(runs), len(set(runs)), out)

    def test_ratcliffe_like_run_the_kremlin_does_not_come_back(self):
        pics = [{"path": "r", "who": "R", "solo": True}, {"path": "p", "who": "P", "solo": True}, {"path": "k", "place": "Kremlin"},
                {"path": "c", "place": "CIA"}, {"path": "q", "who": "P", "solo": True}]
        out = self._resolve(pics, [0, 1, 2, 3, 4, 2, 4])
        runs = [out[0]] + [x for p, x in zip(out, out[1:]) if x != p]
        self.assertEqual(len(runs), len(set(runs)), out)

    def test_a_returning_picture_is_replaced_by_the_one_on_screen_with_no_second_framing(self):
        import tempfile
        pics = [{"path": "k", "place": "K", "move": "push"}, {"path": "c", "place": "C", "move": "drift_r"}]
        plan = [{"pic": i, "t0": n, "t1": n + 1, "sentence": n, "first": True} for n, i in enumerate([0, 1, 0])]
        with mock.patch.object(N, "cached_cutout", return_value=None):
            N.resolve_unclear(plan, {"pics": pics}, tempfile.mkdtemp())
        self.assertEqual([sh["pic"] for sh in plan], [0, 1, 1])
        self.assertNotIn("z", plan[2])                         # no "same picture, new framing"


class CalloutTiming(unittest.TestCase):
    WORDS = [("Schumer", 0.0, .4), ("is", .4, .5), ("76.", .5, 1.0), ("He", 1.2, 1.3), ("first", 1.3, 1.6), ("won", 1.6, 1.8), ("office", 1.8, 2.2), ("in", 2.2, 2.3), ("1974,", 2.3, 2.9)]

    def test_the_figure_lands_on_the_spoken_number_not_on_the_words_before_it(self):
        sh = {"callout": ("1974", "Assembly seat"), "t0": 0.0, "t1": 4.0}
        self.assertAlmostEqual(N.callout_start(sh, self.WORDS), 2.2)

    def test_a_dollar_figure_matches_its_digits(self):
        sh = {"callout": ("$345M", "In donations"), "t0": 10.0, "t1": 14.0}
        self.assertAlmostEqual(N.callout_start(sh, [("over", 10.5, 10.7), ("$345", 11.0, 11.5), ("million", 11.5, 12.0)]), 0.9)

    def test_no_matching_word_starts_with_the_shot(self):
        sh = {"callout": ("1974", "x"), "t0": 0.0, "t1": 4.0}
        self.assertEqual(N.callout_start(sh, [("hello", 1.0, 1.5)]), 0.1)


class Credits(unittest.TestCase):
    def test_an_extended_or_composited_picture_is_credited_as_edited(self):
        self.assertEqual(N.credit_with_edit("Photo: X, Public domain, via Wikimedia Commons", True), "Photo: X, Public domain, via Wikimedia Commons. Edited")
        self.assertEqual(N.credit_with_edit("Photo: X, CC BY 4.0. Edited", True), "Photo: X, CC BY 4.0. Edited")
        self.assertEqual(N.credit_with_edit("Photo: X", False), "Photo: X")


class Voice(unittest.TestCase):
    def test_acronyms_are_spelled_for_the_voice_and_folded_back_for_the_screen(self):
        voiced, counts = N.respell("CNBC and The Guardian reported.")
        self.assertEqual(voiced, "C N B C and The Guardian reported.")
        spoken_words = [(t, i * 0.2, i * 0.2 + 0.1) for i, t in enumerate(voiced.split())]
        shown = N.to_display(spoken_words, "CNBC and The Guardian reported.", counts)
        self.assertEqual([x[0] for x in shown], ["CNBC", "and", "The", "Guardian", "reported."])
        self.assertAlmostEqual(shown[0][2], spoken_words[3][2])

    def test_ratcliffe_is_told_to_say_its_t(self):
        self.assertEqual(N.respell("Ratcliffe expects")[0], "Rat-cliff expects")

    def test_a_token_count_the_voice_changed_is_left_alone(self):
        w = [("only", 0, 1)]
        self.assertEqual(N.to_display(w, "two words", [1, 1]), w)

    def test_apostrophes_are_curly_on_screen(self):
        self.assertEqual(N.curly("Schumer won't seek"), "Schumer won\u2019t seek")
        self.assertIn("\u2019", N.headline_layer("It's here", "World"))


class MotionFrames(unittest.TestCase):
    def test_a_moving_card_draws_one_frame_per_video_frame(self):
        """Owner, 12 Dec 2026: the Toronto map zoom stepped (14 drawings over 2 s at 30 fps). Every moving card draws count*FPS frames."""
        from aidaily import newsshort as N
        for count in (0.5, 1.2, 1.4, 2.0):
            self.assertEqual(N._motion_steps(count), round(count * N.FPS))
        import inspect
        src = inspect.getsource(N)
        self.assertNotRegex(src, r"steps(, count)? = 14\b")


class SamePlace(unittest.TestCase):
    def test_pictures_of_one_place_in_a_row_become_one_beat(self):
        """Owner, 12 Dec 2026: four Capitol photos in a row, each at its own scale, read as the building zooming in and out."""
        from aidaily import newsshort as N
        pics = [{"place": "United States Senate"}, {"place": "United States Senate"}, {"who": "Chuck Schumer", "place": "United States Senate"},
                {"place": "United States Senate"}]
        plan = [{"pic": 0, "t0": 0, "t1": 2.5}, {"pic": 1, "t0": 2.5, "t1": 5.0}, {"pic": 2, "t0": 5.0, "t1": 7.0}, {"pic": 3, "t0": 7.0, "t1": 9.0}]
        out = N.merge_runs(plan, pics)
        self.assertEqual([(s["pic"], s["t0"], s["t1"]) for s in out], [(0, 0, 5.0), (2, 5.0, 7.0), (3, 7.0, 9.0)])
        self.assertEqual(len(N.merge_runs(plan)), 4)  # without the pictures, only the same picture merges

    def test_a_run_of_one_place_stays_within_the_cap(self):
        from aidaily import newsshort as N
        pics = [{"place": "Capitol"}] * 4
        plan = [{"pic": i, "t0": 2.5 * i, "t1": 2.5 * (i + 1)} for i in range(4)]
        out = N.merge_runs(plan, pics)
        self.assertTrue(all(s["t1"] - s["t0"] <= N.SAME_PLACE_MAX for s in out))
        self.assertEqual(len(out), 2)


if __name__ == "__main__":
    unittest.main()
