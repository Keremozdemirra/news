"""Front-page weight (2026-11-30: 836 KB, LCP 3.7 s in CI): WebP at four widths, sizes matched to the shown width,
and the lead photo preloaded before the fonts."""
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from aidaily import site


class Images(unittest.TestCase):
    def test_webp_set_writes_widths_up_to_the_photo_and_never_enlarges(self):
        try:
            from PIL import Image
        except ImportError:
            self.skipTest("Pillow not installed")
        with tempfile.TemporaryDirectory() as d:
            src = Path(d) / "photo.jpg"
            Image.new("RGB", (700, 400), (120, 120, 120)).save(src)
            got = site.webp_set(src, Path(d), "x")
            self.assertEqual(got, [240, 480, 720])
            with Image.open(Path(d) / "x-720.webp") as im:
                self.assertEqual(im.width, 700)  # the 720 slot holds the photo at its own width
            self.assertFalse((Path(d) / "x-960.webp").exists())

    def test_picture_carries_srcset_sizes_and_keeps_the_jpeg(self):
        p = {"id": "a", "_hires": True}
        with mock.patch.dict(site.PHOTOS, {"a": {"dim": (960, 640), "dim_t": (480, 320), "webp": [240, 480, 720, 960]}}):
            big = site.photo_img(p, thumb=False, load="eager")
            thumb = site.photo_img(p, thumb=True)
        self.assertIn('<source type="image/webp" srcset="/img/a-240.webp 240w, /img/a-480.webp 480w, /img/a-720.webp 720w, /img/a-960.webp 960w"', big)
        self.assertIn(f'sizes="{site.SIZES_BIG}"', big)
        self.assertIn('<img src="/img/a.jpg"', big)
        self.assertIn(f'sizes="{site.SIZES_THUMB}"', thumb)
        pre = site.lcp_preload(big)
        self.assertIn('rel="preload" as="image" type="image/webp"', pre)
        self.assertIn('fetchpriority="high"', pre)
        self.assertEqual(site.lcp_preload(thumb), "")  # a lazy photo is never preloaded

    def test_without_webp_the_plain_img_stays(self):
        with mock.patch.dict(site.PHOTOS, {"b": {"dim": (960, 640)}}):
            self.assertTrue(site.photo_img({"id": "b", "_hires": True}, thumb=False).startswith("<img "))


class Bundles(unittest.TestCase):
    def test_a_page_links_one_stylesheet_written_from_its_parts(self):
        with tempfile.TemporaryDirectory() as d, mock.patch.object(site, "OUT", Path(d)):
            h = site.page("T", "<p>x</p>", styles=("views", "reader"))
            self.assertEqual(h.count('rel="stylesheet"'), 1)
            self.assertIn("/assets/site-views-reader.css?v=", h)
            text = (Path(d) / "assets" / "site-views-reader.css").read_text()
            for part in ("site", "views", "reader"):
                self.assertIn((site.ASSETS / f"{part}.css").read_text()[:200], text)


if __name__ == "__main__":
    unittest.main()
