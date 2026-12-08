"""A story frame draws its photo sharp: fetched wide enough, never enlarged past 1.15x, and no blurred copy of it behind."""
import re
import tempfile
import unittest
from pathlib import Path

from PIL import Image

from aidaily import render, storycover


def layer(size, **kw):
    with tempfile.TemporaryDirectory() as d:
        f = Path(d) / "p.jpg"
        Image.new("RGB", size, (120, 90, 60)).save(f)
        return storycover.photo_layer(f.as_uri(), **kw)


class SharpPhoto(unittest.TestCase):
    def test_a_photo_with_the_pixels_covers_the_frame_with_no_blurred_copy(self):
        html = layer((4000, 2667))
        self.assertIn("object-fit:cover", html)
        self.assertNotIn("blur", html)

    def test_a_zoom_is_lowered_to_what_the_pixels_allow(self):
        # 2900 x 1933 covers 1920 px at 0.99x: a wanted zoom of 1.55 would enlarge it 1.5x, so it is held at 1.15 / 0.99
        self.assertAlmostEqual(storycover.sharp_cover((2900, 1933), 1.55), 1.15 / (1920 / 1933), places=2)
        self.assertEqual(storycover.sharp_cover((2900, 1933), 1.0), 1.0)
        self.assertIsNone(storycover.sharp_cover((1400, 933)))

    def test_a_small_photo_is_never_drawn_past_its_pixels_and_its_ground_is_black(self):
        html = layer((600, 400))
        self.assertIn("width:690px", html)  # 600 x 1.15
        self.assertIn("brightness(.1)", html)
        self.assertNotIn("brightness(.55)", html)

    def test_a_wide_enough_small_photo_runs_edge_to_edge_from_the_top_over_the_dark_ground(self):
        html = layer((1200, 800))
        self.assertIn("width:1080px", html)
        self.assertIn("data-ground", html)

    def test_a_portrait_runs_the_frame_width_from_the_top_with_no_ground(self):
        html = layer((2000, 3000))
        self.assertIn("top:0px;left:0px;width:1080px", html)
        self.assertNotIn("blur", html)

    def test_a_tight_portrait_keeps_its_scale_and_its_sides_melt_into_black(self):
        html = layer((2000, 3000), kind="person", top=330, scale=0.66)
        self.assertIn("width:713px", html)
        self.assertIn("brightness(.1)", html)

    def test_a_cached_copy_narrower_than_the_offered_one_is_fetched_again(self):
        from aidaily import entities
        with tempfile.TemporaryDirectory() as d:
            f = Path(d) / "c.jpg"
            Image.new("RGB", (1600, 1000)).save(f)
            self.assertTrue(entities.stale_cache(f, {"thumbwidth": 3840, "width": 6000}))
            self.assertFalse(entities.stale_cache(f, {"thumbwidth": 1600, "width": 1600}))  # the original is no wider

    def test_thumb_never_enlarges(self):
        with tempfile.TemporaryDirectory() as d:
            src, out = Path(d) / "a.jpg", Path(d) / "b.jpg"
            Image.new("RGB", (800, 600), (10, 20, 30)).save(src)
            render.thumb(src, out, 3200, quality=92)
            with Image.open(out) as im:
                self.assertEqual(im.size, (800, 600))
            Image.new("RGB", (4000, 3000), (10, 20, 30)).save(src)
            render.thumb(src, out, 3200, quality=92)
            with Image.open(out) as im:
                self.assertEqual(max(im.size), 3200)


if __name__ == "__main__":
    unittest.main()
