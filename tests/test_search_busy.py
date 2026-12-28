"""Wikimedia's "too busy" answer is not "no photo" (28 Dec 2026)."""
import io
import json
import unittest
from unittest import mock

from aidaily import entities as E

BUSY = {"error": {"code": "cirrussearch-too-busy-error", "info": "Search is currently too busy."}}
GOOD = {"query": {"search": [{"title": "File:A.jpg"}]}}


class Busy(unittest.TestCase):
    def ask(self, answers):
        rows = iter(answers)
        with mock.patch.dict(E.FB_CACHE, {"on": False}), mock.patch.object(E.time, "sleep") as nap, \
                mock.patch.object(E.urllib.request, "urlopen", side_effect=lambda *a, **k: io.BytesIO(json.dumps(next(rows)).encode())):
            return E._search("x"), nap.call_count

    def test_a_busy_search_is_asked_again(self):
        self.assertEqual(self.ask([BUSY, BUSY, GOOD]), ([{"title": "File:A.jpg"}], 2))

    def test_a_search_that_stays_busy_gives_no_rows_and_no_error(self):
        self.assertEqual(self.ask([BUSY] * 4), ([], 3))


if __name__ == "__main__":
    unittest.main()
