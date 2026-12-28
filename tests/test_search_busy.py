"""Wikimedia's "too busy" answer is not "no photo" (28 Dec 2026)."""
import io
import json
import unittest
from unittest import mock

from aidaily import entities as E

BUSY = {"error": {"code": "cirrussearch-too-busy-error", "info": "Search is currently too busy."}}
GOOD = {"query": {"search": [{"title": "File:A.jpg"}]}}


class Busy(unittest.TestCase):
    def setUp(self):
        for d in (E.THROTTLED, E.INFO_AHEAD):
            self.enterContext(mock.patch.dict(d, clear=True))
        self.enterContext(mock.patch.dict(E.SLEPT, {"s": 0.0}))

    def ask(self, answers):
        rows = iter(answers)
        with mock.patch.dict(E.FB_CACHE, {"on": False}), mock.patch.object(E.time, "sleep") as nap, \
                mock.patch.object(E.urllib.request, "urlopen", side_effect=lambda *a, **k: io.BytesIO(json.dumps(next(rows)).encode())):
            return E._search("x"), nap.call_count

    def test_a_busy_search_is_asked_again(self):
        self.assertEqual(self.ask([BUSY, BUSY, GOOD]), ([{"title": "File:A.jpg"}], 2))

    def test_a_search_that_stays_busy_gives_no_rows_and_no_error(self):
        self.assertEqual(self.ask([BUSY] * 4), ([], 3))

    def test_a_throttled_commons_costs_a_long_list_its_budget_at_most(self):
        """The whole way through fresh_photo: 90 files, every request answered 429."""
        import urllib.error
        naps, asked = [], []

        def refuse(req, **kw):
            asked.append(req.full_url)
            raise urllib.error.HTTPError(req.full_url, 429, "Too Many Requests", {}, None)
        with mock.patch.dict(E.FB_CACHE, {"on": False}), mock.patch.object(E.time, "sleep", naps.append), \
                mock.patch.object(E, "candidates", return_value=[f"Ann Lee {i}.jpg" for i in range(90)]), \
                mock.patch.object(E.urllib.request, "urlopen", side_effect=refuse):
            self.assertEqual(E.fresh_photo([("Ann Lee", True)], set()), (None, "", ""))
        self.assertLessEqual(sum(naps), E.SLEEP_BUDGET)
        # the batch and its retries, then one question after each full pause that still fits the budget
        self.assertLessEqual(len(asked), 4 + E.SLEEP_BUDGET // E.THROTTLE_REST)

    def test_a_slow_host_ends_the_search_in_time(self):
        """Not refused, only slow: 15 s an answer, or a body that trickles in. All subjects together stay inside one limit."""
        now = {"t": 1000.0}
        asked = []

        class Trickle(io.BytesIO):
            def read1(self, n=-1):
                now["t"] += 10
                return b" "

        def slow(req, timeout=None, **kw):
            asked.append(timeout)
            if len(asked) % 2:
                now["t"] += timeout
                raise TimeoutError("timed out")
            return Trickle()
        with mock.patch.dict(E.FB_CACHE, {"on": False}), mock.patch.dict(E.CLOCK, {"spent": 0.0}), \
                mock.patch.object(E.time, "monotonic", lambda: now["t"]), \
                mock.patch.object(E.time, "sleep", side_effect=lambda s: now.update(t=now["t"] + s)), \
                mock.patch.object(E, "candidates", side_effect=lambda text, *a, **k: [f"{text} {i}.jpg" for i in range(90)]), \
                mock.patch.object(E.urllib.request, "urlopen", side_effect=slow):
            with E.photo_clock():
                for who in ("Ann Lee", "Bo Chan", "Cy Dorn"):
                    self.assertEqual(E.fresh_photo([(who, True)], set()), (None, "", ""))
            n = len(asked)
            with E.photo_clock(), self.assertRaises(E.SearchOver):
                E._get("https://commons.wikimedia.org/w/api.php?x=1")
        self.assertEqual(len(asked), n)   # nothing is asked once the time is up
        self.assertLessEqual(now["t"] - 1000, E.PHOTO_SECONDS + 10)
        self.assertTrue(all(0 < t <= 15 for t in asked))

    def test_a_wait_that_does_not_fit_ends_the_search_and_says_so(self):
        busy = E.urllib.error.HTTPError("u", 429, "Too Many Requests", {}, None)
        with mock.patch.dict(E.FB_CACHE, {"on": False}), mock.patch.dict(E.CLOCK, {"spent": E.PHOTO_SECONDS - 1.0}), \
                mock.patch.dict(E.THROTTLED, {}), mock.patch.object(E.time, "sleep") as nap, \
                mock.patch.object(E.urllib.request, "urlopen", side_effect=busy), E.photo_clock():
            self.assertRaises(OSError, E._get, "https://example.org/a")
            nap.assert_not_called()
            self.assertTrue(E.unfinished("no picture of the story's subject"))
            self.assertFalse(E.unfinished("title gate: too long"))

    def test_ninety_files_cost_three_requests(self):
        def page(req, **kw):
            names = E.urllib.parse.parse_qs(E.urllib.parse.urlsplit(req.full_url).query)["titles"][0].split("|")
            return io.BytesIO(json.dumps({"query": {"pages": {str(i): {"title": n, "imageinfo": [{"url": n}]} for i, n in enumerate(names)}}}).encode())
        with mock.patch.dict(E.FB_CACHE, {"on": False}), mock.patch.object(E.urllib.request, "urlopen", side_effect=page) as net:
            E.look_ahead([f"Ann Lee {i}.jpg" for i in range(120)], 2560)
            self.assertEqual(net.call_count, 3)
            self.assertEqual(E._commons_info("Ann Lee 89.jpg", width=2560)["url"], "File:Ann Lee 89.jpg")
            self.assertEqual(net.call_count, 3)


if __name__ == "__main__":
    unittest.main()
