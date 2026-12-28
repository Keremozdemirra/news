import pathlib
import tempfile
import unittest
from unittest import mock

from aidaily import cards, focus, templates


class Pos(unittest.TestCase):
    def setUp(self):
        templates._POS.clear()
        self.path = pathlib.Path(tempfile.mkdtemp()) / "p.jpg"
        self.path.write_bytes(b"first")

    def test_a_new_photo_at_the_same_path_is_looked_at_again(self):
        with mock.patch.object(focus, "jpeg_size", return_value=(2000, 1000)), \
                mock.patch.object(focus, "for_post", side_effect=[((0.2, 0.5), True), ((0.8, 0.5), True)]):
            first = templates._pos(self.path.as_uri(), 1080, 1350)
            self.path.write_bytes(b"another photo")
            self.assertNotEqual(templates._pos(self.path.as_uri(), 1080, 1350), first)

    def test_a_scene_and_a_person_do_not_share_one_focal_point(self):
        with mock.patch.object(focus, "jpeg_size", return_value=(2000, 1000)), \
                mock.patch.object(focus, "detect_face", return_value=(0.8, 0.3, 0.2)):
            scene = templates._pos(self.path.as_uri(), 1080, 1350, {"scene": True})
            person = templates._pos(self.path.as_uri(), 1080, 1350, {"person": "A Person"})
        self.assertNotEqual(scene, person)

    def test_a_portrait_in_a_story_frame_keeps_its_height(self):
        with mock.patch.object(templates, "_pos", return_value="63% 0%"):
            self.assertEqual(templates._story_pos(self.path.as_uri(), 1080, 848), "63% 28%")
            self.assertEqual(templates._story_pos(self.path.as_uri(), 1080, 848, False), "63% 0%")

    def test_a_photo_moves_sideways_only_when_that_clears_the_words(self):
        from aidaily import gate
        with mock.patch.object(focus, "jpeg_size", return_value=(1400, 1400)), \
                mock.patch.object(gate, "skin_share", side_effect=lambda uri, drawn, box: 0.9 + drawn[0] / 100000):
            self.assertTrue(cards._held_high(self.path.as_uri(), "50% 45%").startswith("50.0% "))


if __name__ == "__main__":
    unittest.main()
