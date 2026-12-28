"""/og/2026-12-28-2104-1.jpg showed Gates's glasses and nose, /og/2026-12-28-1835-1.jpg Putin's forehead and eyes: a face photo
was cut to 1.91:1 and the headline set over it."""
import re
import unittest
from pathlib import Path
from unittest import mock

from aidaily import site

POST = {"id": "p", "headlines": ["Bill Gates puts more than $10 billion into new nonprofit"]}


class FaceCard(unittest.TestCase):
    def card(self, face, dim=(960, 1280)):
        with mock.patch.dict(site.PHOTOS, {"p": {"dim": dim, "focus": (0.5, 0.3), "face": face}}):
            return site.card_html(POST, Path("/tmp/p.jpg"))

    def test_a_face_stands_beside_the_headline_at_its_full_height(self):
        page = self.card(True)
        self.assertNotIn('class="ph"', page)
        width = int(re.search(r'class="side" src="[^"]+" style="width:(\d+)px', page).group(1))
        self.assertEqual(width, round(630 * 960 / 1280))   # the photo's own shape: nothing is cut at all
        self.assertIn(f"h1{{right:{width + 40}px}}", page)

    def test_a_wide_face_photo_loses_only_its_sides(self):
        self.assertIn("width:600px", self.card(True, dim=(1600, 1000)))

    def test_other_photos_stay_full_bleed(self):
        page = self.card(False, dim=(1600, 1000))
        self.assertIn('class="ph"', page)
        self.assertNotIn('class="side"', page)


if __name__ == "__main__":
    unittest.main()
