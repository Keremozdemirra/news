import unittest
from pathlib import Path
from unittest import mock

from aidaily import newsshort as N


def words(text, step=0.3, t0=0.0):
    return [(w, t0 + i * step, t0 + i * step + step * 0.8) for i, w in enumerate(text.split())]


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
        z0, z1, a, b = N.move_for("push", 0.5, 0.2)
        self.assertGreater(a[1], 0.2)  # the window centre sits below the face
        self.assertLess(a[1], 0.5)
        self.assertEqual((z0 < z1), True)

    def test_a_place_keeps_its_centre(self):
        _, _, a, _ = N.move_for("push", 0.5, 0.4, face=False)
        self.assertEqual(a[1], 0.4)

    def test_pull_ends_wider_than_it_starts(self):
        z0, z1, _, _ = N.move_for("pull", 0.5, 0.2, z=1.0, amt=0.1)
        self.assertGreater(z0, z1)

    def test_a_drift_moves_across(self):
        _, _, a, b = N.move_for("drift_r", 0.5, 0.3, face=False)
        self.assertLess(a[0], b[0])

    def test_unknown_style_is_refused(self):
        with self.assertRaises(ValueError):
            N.move_for("spin", 0.5, 0.5)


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
    def test_a_long_shot_becomes_two_framings_and_a_long_hook_hands_over_to_captions(self):
        pics = [{"move": "push"}, {"move": "drift_r"}]
        plan = [{"pic": 0, "t0": 0.0, "t1": 6.0, "first": True}, {"pic": 1, "t0": 6.0, "t1": 12.0, "first": True}]
        words_ = [("w", t, t + 0.2) for t in range(0, 12)]
        out = N.split_long(plan, pics, words_)
        self.assertEqual([p["pic"] for p in out], [0, 0, 1, 1])
        self.assertLessEqual(out[0]["t1"], N.HOOK_MAX + 0.1)
        self.assertEqual(out[0]["t1"], out[1]["t0"])
        self.assertEqual(out[3]["move"], "push")
        self.assertEqual(len(N.split_long([{"pic": 0, "t0": 0.0, "t1": 3.0, "first": True}], pics, words_)), 1)

    def test_a_hook_that_would_leave_a_flicker_is_cut_earlier_or_kept_whole(self):
        pics = [{"move": "push"}]
        ws = [("w", 2.5, 2.7), ("w", 3.2, 3.4), ("w", 3.9, 4.1)]
        out = N.split_long([{"pic": 0, "t0": 0.0, "t1": 4.4, "first": True}], pics, ws)
        self.assertEqual(len(out), 2)
        self.assertGreaterEqual(out[1]["t1"] - out[1]["t0"], 1.5)
        out = N.split_long([{"pic": 0, "t0": 0.0, "t1": 3.9, "first": True}], pics, [("w", 2.5, 2.7), ("w", 3.2, 3.4)])
        self.assertEqual(len(out), 1)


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
        self.assertEqual(N.shot_strap(pic), ("Todd Blanche", "US attorney general \u00b7 File photo, Mar 2025"))

    def test_under_a_figure_the_place_is_not_named_only_the_file_label(self):
        pic = {"place": "White House ballroom construction", "file": "File photo, Jun 2026"}
        self.assertEqual(N.shot_strap(pic, callout=True), ("File photo, Jun 2026", ""))
        self.assertEqual(N.shot_strap(pic)[0], "White House ballroom construction")

    def test_a_place_picture_names_the_place_and_never_a_person(self):
        self.assertEqual(N.shot_strap({"place": "Memorial Circle", "file": "File photo, Sep 2026"}), ("Memorial Circle", "File photo, Sep 2026"))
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
    def test_a_head_with_room_above_is_kept_whole_with_headroom_and_pulls_out(self):
        head = (.45, .3, .65, .7)  # plenty of picture above it
        z0, z1, (cx, cy), _ = N.head_move(head, (3000, 2000))
        self.assertGreaterEqual(N.head_headroom(head, (3000, 2000)), N.HEAD_TOP - 0.005)
        self.assertGreater(z0, z1)
        self.assertGreaterEqual(z1, 1.0)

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

    def test_a_returning_shot_gets_another_framing_than_the_shot_before(self):
        import tempfile
        pics = [{"path": "k", "place": "K", "move": "push"}, {"path": "c", "place": "C", "move": "drift_r"}]
        plan = [{"pic": i, "t0": n, "t1": n + 1, "sentence": n, "first": True} for n, i in enumerate([0, 1, 0])]
        with mock.patch.object(N, "cached_cutout", return_value=None):
            N.resolve_unclear(plan, {"pics": pics}, tempfile.mkdtemp())
        self.assertEqual(plan[2]["pic"], 1)
        self.assertEqual(plan[2]["move"], "push")             # the shot before drifts; the extension pushes
        self.assertGreater(plan[2]["z"], 1.0)


class CalloutTiming(unittest.TestCase):
    WORDS = [("Schumer", 0.0, .4), ("is", .4, .5), ("76.", .5, 1.0), ("He", 1.2, 1.3), ("first", 1.3, 1.6), ("won", 1.6, 1.8), ("office", 1.8, 2.2), ("in", 2.2, 2.3), ("1974,", 2.3, 2.9)]

    def test_the_figure_lands_on_the_spoken_number_not_on_the_words_before_it(self):
        sh = {"callout": ("1974", "Assembly seat"), "t0": 0.0, "t1": 4.0}
        self.assertAlmostEqual(N.callout_start(sh, self.WORDS), 2.2)

    def test_a_dollar_figure_matches_its_digits(self):
        sh = {"callout": ("$345M", "In donations"), "t0": 10.0, "t1": 14.0}
        self.assertAlmostEqual(N.callout_start(sh, [("over", 10.5, 10.7), ("$345", 11.0, 11.5), ("million", 11.5, 12.0)]), 0.9)

    def test_a_split_shot_keeps_the_figure_on_the_part_that_speaks_its_number(self):
        words = [("Schumer", 5.0, 5.4), ("is", 5.4, 5.5), ("76.", 5.5, 6.0), ("He", 6.2, 6.3), ("first", 6.3, 6.6), ("won", 6.6, 6.8),
                 ("office", 6.8, 7.2), ("in", 7.2, 7.3), ("1974,", 8.3, 8.9), ("to", 9.0, 9.1), ("the", 9.1, 9.2), ("Assembly.", 9.2, 9.8)]
        plan = [{"pic": 0, "t0": 0.0, "t1": 3.0, "sentence": 0}, {"pic": 1, "t0": 3.0, "t1": 10.0, "sentence": 1, "callout": ("1974", "Assembly seat")}]
        out = N.split_long(plan, [{"move": "push"}, {"move": "push"}], words)
        self.assertEqual(len(out), 3)
        self.assertIsNone(out[1].get("callout"))
        self.assertEqual(out[2]["callout"], ("1974", "Assembly seat"))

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


if __name__ == "__main__":
    unittest.main()
