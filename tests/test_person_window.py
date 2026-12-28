"""A person's photo in the window with no face box ends where the words begin (JD Vance, arms crossed, 28 December)."""
import re
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from aidaily import cards, focus


class Window(unittest.TestCase):
    def test_a_portrait_with_no_face_box_is_drawn_above_the_words(self):
        jpg = Path(tempfile.mkdtemp()) / "p.jpg"
        jpg.write_bytes(b"x")
        a = {"photo": jpg.as_uri(), "kind": "person", "file": "Portrait.jpg", "credit": "Photo: A, CC0"}
        story = {"headline": "Vance and Bessent send Iran letter", "person": "JD Vance", "topic": "Politics"}
        with mock.patch.object(cards, "_dims", return_value=(2470, 3200)), mock.patch.object(focus, "detect_face", return_value=None), \
                mock.patch.object(cards, "fade_room", return_value=(900, 900)), mock.patch.object(cards.T, "assets", return_value=a):
            html = cards.sharp_cover(story, a, story["headline"], False, "window")
        width = int(re.search(r"data-photo [^>]*?width:(\d+)px", html).group(1))
        self.assertLessEqual(width * 3200 / 2470, 901)


if __name__ == "__main__":
    unittest.main()
