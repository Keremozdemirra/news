"""A 4 px near-white strip on top of "3 49 David Bedingham.jpg" stood on its card as a white line (28 December)."""
import unittest

from aidaily import border

W, H = 200, 150


def picture(at):
    return bytes(v for y in range(H) for x in range(W) for v in (at(x, y),) * 3)


def busy(x, y):
    return 40 + (x * 7 + y * 13) % 90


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
