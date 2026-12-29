"""A 4 px near-white strip on top of "3 49 David Bedingham.jpg" stood on its card as a white line (28 December)."""
import unittest
from unittest import mock

from aidaily import border

W, H = 200, 150


def picture(at):
    return bytes(v for y in range(H) for x in range(W) for v in (at(x, y),) * 3)


def busy(x, y):
    return 40 + (x * 7 + y * 13) % 90


class Mounted(unittest.TestCase):
    def framed(self, at):
        with mock.patch.object(border.focus, "jpeg_size", return_value=(W, H)), \
                mock.patch.object(border.focus, "_decode", return_value=picture(at)):
            return border.framed("x.jpg")

    def test_a_poster_in_a_white_mount_is_refused(self):
        self.assertTrue(self.framed(lambda x, y: busy(x, y) if 15 < x < W - 15 and 10 < y < H - 30 else 252))

    def test_a_thing_photographed_on_white_is_not_a_mount(self):
        # a tilted phone or chip: clear of every side, its outline reaching the far left and right only at its corners
        self.assertFalse(self.framed(lambda x, y: busy(x, y) if abs(x - W // 2) / (W // 2 - 20) + abs(y - H // 2) / (H // 2 - 15) < 1
                                     else 252))

    def test_a_portrait_cut_out_on_white_is_not_a_mount(self):
        self.assertFalse(self.framed(lambda x, y: busy(x, y) if 60 < x < 140 and y > 30 else 252))


class Edges(unittest.TestCase):
    def test_a_light_strip_is_cut_on_the_side_it_is_on(self):
        raw = picture(lambda x, y: 254 if y < 4 else busy(x, y))
        self.assertEqual(border.edges(raw, W, H), (0, 4, 0, 0))

    def test_all_four_edges(self):
        raw = picture(lambda x, y: 0 if min(x, y, W - 1 - x, H - 1 - y) < 3 else 90 + (x * 7 + y * 13) % 90)
        self.assertEqual(border.edges(raw, W, H), (3, 3, 3, 3))

    def test_a_plain_white_sky_is_not_a_border(self):
        raw = picture(lambda x, y: 252 if y < 60 else busy(x, y))
        self.assertEqual(border.edges(raw, W, H), (0, 0, 0, 0))

    def test_a_dark_night_picture_is_left_whole(self):
        raw = picture(lambda x, y: 8 if y < 50 or x % 40 > 3 else 200)
        self.assertEqual(border.edges(raw, W, H), (0, 0, 0, 0))

    def test_a_strip_that_is_not_one_colour_along_its_length_stays(self):
        raw = picture(lambda x, y: 254 if y < 4 and x < W // 2 else busy(x, y))
        self.assertEqual(border.edges(raw, W, H), (0, 0, 0, 0))


if __name__ == "__main__":
    unittest.main()
