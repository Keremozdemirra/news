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

    def test_consecutive_sentences_on_one_picture_make_one_beat(self):
        spec = {"id": "x", "headline": "h", "topic": "t", "pics": [{"path": "p", "credit": "c", "fx": .5, "fy": .5}] * 2,
                "sentences": [{"text": "a.", "pic": 0}, {"text": "b.", "pic": 0}, {"text": "c.", "pic": 1}]}
        seen = {}

        def fake_beat(tmp, name, ph, move, seconds, timed):
            seen[name] = seconds
            return Path(tmp) / f"{name}.mp4"
        spoken = [(Path("a.mp3"), words("a."), 2.0)] * 3
        with mock.patch.object(N, "speak_all", return_value=spoken), mock.patch.object(N, "mix"), \
                mock.patch.object(N, "shoot_all", side_effect=lambda tmp, jobs: {n: Path(n) for n, _ in jobs}), \
                mock.patch.object(N.BM, "canvas", return_value=(2160, 2880)), mock.patch.object(N, "beat_video", fake_beat), \
                mock.patch.object(N, "caption_stream"), mock.patch.object(N, "assemble"):
            info = N.build(spec, "o.mp4", "k", tmp="/tmp/test-newsshort", keep=True)
        self.assertEqual([b[2] for b in info["beats"]], [0, 1])
        self.assertEqual(len(seen), 2)


if __name__ == "__main__":
    unittest.main()
