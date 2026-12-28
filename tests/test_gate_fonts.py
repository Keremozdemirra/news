import json
import unittest
from unittest import mock

from aidaily import gate


def dom(fonts):
    return f'<body data-gate="{json.dumps({"fonts": fonts}).replace(chr(34), "&quot;")}">'


class Fonts(unittest.TestCase):
    def measure(self, *loads):
        with mock.patch.object(gate.R, "chrome", side_effect=[dom(f) for f in loads]) as chrome:
            return gate.measure("<body></body>", "feed")["fonts"], chrome.call_count

    def test_one_failed_load_is_measured_again(self):
        self.assertEqual(self.measure(["Libre Franklin"], []), ([], 2))

    def test_a_font_that_is_missing_twice_is_still_reported(self):
        self.assertEqual(self.measure(["Libre Franklin"], ["Libre Franklin"]), (["Libre Franklin"], 2))

    def test_a_loaded_page_is_measured_once(self):
        self.assertEqual(self.measure([]), ([], 1))


if __name__ == "__main__":
    unittest.main()
