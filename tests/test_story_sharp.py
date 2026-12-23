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

    def test_a_list_portrait_too_short_to_cover_runs_the_frame_width_not_a_small_framed_picture(self):
        # Zelensky, 1252 x 1664, 9 Dec 2026: 1.154x to cover, so it was set at 713 px with black round it ("the photo is small")
        from unittest import mock
        with mock.patch.object(storycover.focus, "detect_face", return_value=(0.5, 0.2, 0.16)):
            html = layer((1252, 1664), kind="person", top=330, scale=0.66, roomy=True)
            self.assertIn("width:1080.0px", html)
            self.assertIn("mask-image", html)
            top = float(re.search(r"top:(-?[\d.]+)px", html.split("data-photo")[1]).group(1))
            head = top + (0.2 * 1664 - 0.65 * 0.16 * 1252) * 1080 / 1252
            self.assertGreaterEqual(head, storycover.WORDMARK_TOP + 79)
            # without roomy the old small setting stands (the company file now draws its own band)
            self.assertIn("width:713px", layer((1252, 1664), kind="person", top=330, scale=0.66))

    def test_a_head_running_off_the_photo_top_does_not_set_a_covering_portrait_small(self):
        # Legarda, 1638 x 2048, 9 Dec 2026: a wall portrait read as a head cut by the top edge, so the story was set at 0.86 width
        from unittest import mock
        with mock.patch.object(storycover.focus, "detect_face", return_value=(0.61, 0.17, 0.375)):
            html = layer((1638, 2048), kind="person", top=330, scale=0.86, roomy=True)
            self.assertIn("width:1535.6px", html)  # covers 1080 x 1920
            self.assertIn("left:-227.8px", html)  # no measured head to centre on: the photo's middle
        # elsewhere (no roomy) a tight head whose chin falls below the rows is still set smaller
        with mock.patch.object(storycover.focus, "detect_face", return_value=(0.5, 0.3, 0.55)):
            self.assertIn("width:929px", layer((1638, 2048), kind="person", top=330, scale=0.86))

    def test_a_list_or_person_story_never_sets_a_portrait_small(self):
        # 35 of 78 recent portraits were set at 0.86 or 0.66 width on 9 Dec 2026 ("the photo is small", three times): any head, no
        # head, any portrait shape with at least 720 px across runs the frame's width
        from unittest import mock
        faces = [None, (0.5, 0.2, 0.16), (0.5, 0.35, 0.55), (0.6, 0.17, 0.375), (0.5, 0.4, 1.0), (0.3, 0.6, 0.25)]
        for dims in [(720, 960), (747, 1014), (930, 1140), (1054, 1411), (1500, 2001), (1638, 2048), (1920, 2560), (1920, 3292)]:
            for face in faces:
                with self.subTest(dims=dims, face=face), mock.patch.object(storycover.focus, "detect_face", return_value=face):
                    for scale in (0.66, 0.86):
                        html = layer(dims, kind="person", top=330, scale=scale, roomy=True)
                        width = float(re.search(r"data-photo[^>]*?width:([\d.]+)px", html).group(1))
                        self.assertGreaterEqual(width, 1079.9)

    def test_a_company_file_portrait_runs_the_top_half_at_the_frame_width(self):
        with tempfile.TemporaryDirectory() as d:
            f = Path(d) / "p.jpg"
            Image.new("RGB", (1500, 2000), (120, 90, 60)).save(f)
            html = storycover.band_layer(f.as_uri(), 820)
            self.assertIn("width:1080px", html)
            self.assertIn("transparent 820px", html)
            Image.new("RGB", (600, 800), (120, 90, 60)).save(f)  # 1.8x to the frame's width: too soft
            self.assertIsNone(storycover.band_layer(f.as_uri(), 820))

    def test_a_wide_photo_across_the_top_keeps_its_middle_and_starts_below_the_edge(self):
        with tempfile.TemporaryDirectory() as d:
            f = Path(d) / "p.jpg"
            Image.new("RGB", (1500, 1000), (120, 90, 60)).save(f)
            html = storycover.band_layer(f.as_uri(), 980, "company", top=130)
            self.assertIn("left:-98px;top:130px;width:1275px", html)  # as much cut off on the left as on the right
            Image.new("RGB", (800, 533), (120, 90, 60)).save(f)
            self.assertIsNone(storycover.band_layer(f.as_uri(), 980, "company", top=130))  # 1.6x: too soft

    def test_a_three_row_list_shows_a_company_photo_across_the_top(self):
        from aidaily import storyfamily
        with tempfile.TemporaryDirectory() as d:
            f = Path(d) / "p.jpg"
            Image.new("RGB", (1500, 1000), (120, 90, 60)).save(f)
            page = lambda n, kind: storyfamily.story_list("x", ["A headline"] * n, "1 Dec", lead_photo=f.as_uri(), lead_kind=kind)  # noqa: E731
            self.assertIn("top:130px;width:1425px", page(3, "company"))
            self.assertNotIn("top:130px", page(5, "company"))
            self.assertNotIn("top:130px", page(3, "place"))

    def test_a_cached_copy_narrower_than_the_offered_one_is_fetched_again(self):
        from aidaily import entities
        with tempfile.TemporaryDirectory() as d:
            f = Path(d) / "c.jpg"
            Image.new("RGB", (1600, 1000)).save(f)
            self.assertTrue(entities.stale_cache(f, {"thumbwidth": 3840, "width": 6000}))
            self.assertFalse(entities.stale_cache(f, {"thumbwidth": 1600, "width": 1600}))  # the original is no wider

    def test_a_throttled_download_falls_back_to_1920_then_to_the_cached_copy(self):
        from unittest import mock
        from aidaily import entities
        import io, urllib.error
        info = {"thumburl": "https://x/thumb/a/ab/F.jpg/2560px-F.jpg", "url": "https://x/F.jpg", "thumbwidth": 2560, "width": 6000}
        asked = []

        def get(url, raw=False):
            asked.append(url)
            if "2560px" in url:
                raise urllib.error.HTTPError(url, 429, "Too Many Requests", {}, io.BytesIO())
            return b"\xff\xd8small"
        with tempfile.TemporaryDirectory() as d, mock.patch.object(entities, "CACHE", Path(d)), mock.patch.object(entities, "_get", get):
            p = Path(d) / "img.jpg"
            entities.download_photo(p, info, "F.jpg")  # nothing cached: 2560 throttled, 1920 taken
            self.assertEqual(p.read_bytes(), b"\xff\xd8small")
            self.assertTrue(asked[-1].endswith("1920px-F.jpg"))
            Image.new("RGB", (1600, 1000)).save(p)  # a narrower cached copy: one refetch today, kept when it fails
            before = p.read_bytes()
            asked.clear()
            with mock.patch.object(entities, "_get", lambda u, raw=False: (_ for _ in ()).throw(TimeoutError("t"))):
                entities.download_photo(p, info, "F.jpg")
                self.assertEqual(p.read_bytes(), before)
            with mock.patch.object(entities, "_get", get):
                entities.download_photo(p, info, "F.jpg")  # already tried today: no request at all
            self.assertEqual(asked, [])
            self.assertEqual(p.read_bytes(), before)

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
