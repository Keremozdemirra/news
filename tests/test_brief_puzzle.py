"""The brief's "Today's puzzle" block shows the teaser only when this build can draw it (play.can_draw)."""
import unittest
from datetime import date
from unittest import mock

from aidaily import play, sitepages


class BriefPuzzle(unittest.TestCase):
    def test_the_teaser_is_linked_only_when_it_will_exist(self):
        day = date(2026, 11, 30)
        with mock.patch.object(play, "can_draw", return_value=True):
            self.assertIn("/assets/teaser.jpg?d=2026-11-30", sitepages.puzzle_module(day))
        with mock.patch.object(play, "can_draw", return_value=False):
            h = sitepages.puzzle_module(day)
            self.assertNotIn("teaser.jpg", h)
            self.assertIn("Play it", h)          # the block itself stays: name, line and link
            self.assertTrue(h.endswith("</aside>"))

    def test_can_draw_needs_pillow_and_the_font(self):
        with mock.patch("importlib.util.find_spec", return_value=None):
            self.assertFalse(play.can_draw())
        with mock.patch.object(play, "SHARE_FONT", play.GAMES_DIR / "_fonts" / "missing.ttf"):
            self.assertFalse(play.can_draw())


if __name__ == "__main__":
    unittest.main()
