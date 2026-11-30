import json
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

from aidaily import diff, sourcewatch, tdm

T0 = datetime(2026, 11, 30, 2, tzinfo=timezone.utc)


def server(pages):
    """A fake GET over {url: (status, headers, body)}; anything else is unreachable."""
    calls = []

    def get(url, timeout=15):
        calls.append(url)
        return pages.get(url, (0, {}, ""))
    get.calls = calls
    return get


class Declarations(unittest.TestCase):
    def test_the_three_ways_a_publisher_reserves(self):
        self.assertEqual(tdm.check("a.example", server({"https://a.example/.well-known/tdmrep.json":
                                                        (200, {}, json.dumps([{"location": "/news/*", "tdm-reservation": 1}]))})),
                         ("tdmrep.json", True))
        self.assertEqual(tdm.check("b.example", server({"https://b.example/": (200, {"TDM-Reservation": "1"}, "<html>")})), ("header", True))
        self.assertEqual(tdm.check("c.example", server({"https://c.example/": (200, {}, '<meta content="1" name="tdm-reservation">')})),
                         ("meta", True))

    def test_a_refusal_still_carries_the_header(self):
        self.assertEqual(tdm.check("g.example", server({"https://g.example/": (403, {"tdm-reservation": "1"}, "")})), ("header", True))

    def test_a_zero_or_a_broken_file_is_no_reservation(self):
        self.assertEqual(tdm.check("d.example", server({"https://d.example/.well-known/tdmrep.json":
                                                        (200, {}, json.dumps([{"location": "/*", "tdm-reservation": 0}])),
                                                        "https://d.example/": (200, {"tdm-reservation": "0"}, "<html>")})), ("", True))
        self.assertEqual(tdm.check("e.example", server({"https://e.example/.well-known/tdmrep.json": (200, {}, "<html>not json"),
                                                        "https://e.example/": (200, {}, "<html>")})), ("", True))

    def test_a_domain_that_refuses_scripts_is_unknown_and_tried_again_the_next_night(self):
        self.assertEqual(tdm.check("h.example", server({"https://h.example/.well-known/tdmrep.json": (403, {}, ""),
                                                        "https://h.example/": (403, {}, "")})), ("", False))
        self.assertEqual(tdm.check("f.example", server({})), ("", False))
        p = Path(tempfile.mkdtemp()) / "tdm.json"
        with mock.patch.object(tdm, "path", return_value=p):
            get = server({})
            st = tdm.refresh({"h.example"}, T0, get, lambda *_: None)
            self.assertEqual(tdm.unreadable_domains(st), {"h.example"})
            n = len(get.calls)
            tdm.refresh({"h.example"}, T0 + timedelta(hours=25), get, lambda *_: None)
            self.assertGreater(len(get.calls), n)

    def test_a_subdomain_falls_under_its_reserved_parent_and_www_is_ignored(self):
        doms = {"example.com"}
        self.assertTrue(tdm.is_reserved("https://www.example.com/a", doms))
        self.assertTrue(tdm.is_reserved("https://news.example.com/a", doms))
        self.assertFalse(tdm.is_reserved("https://example.org/a", doms))
        self.assertFalse(tdm.is_reserved("https://notexample.com/a", doms))


class Record(unittest.TestCase):
    def setUp(self):
        self.p = Path(tempfile.mkdtemp()) / "tdm.json"
        self.patch = mock.patch.object(tdm, "path", return_value=self.p)
        self.patch.start()
        self.addCleanup(self.patch.stop)

    def test_refresh_logs_a_newly_reserved_domain_and_rechecks_only_after_a_week(self):
        get = server({"https://r.example/": (200, {"tdm-reservation": "1"}, ""),
                      "https://o.example/.well-known/tdmrep.json": (404, {}, ""), "https://o.example/": (200, {}, "<html>")})
        lines = []
        st = tdm.refresh({"r.example", "o.example"}, T0, get, lines.append)
        self.assertEqual(tdm.reserved_domains(st), {"r.example"})
        self.assertEqual(st["r.example"]["how"], "header")
        self.assertEqual(len([x for x in lines if "r.example" in x]), 1)
        self.assertEqual(json.loads(self.p.read_text())["o.example"]["reserved"], False)
        n = len(get.calls)
        tdm.refresh({"r.example", "o.example"}, T0 + timedelta(days=3), get, lines.append)
        self.assertEqual(len(get.calls), n)  # nothing rechecked within the week
        tdm.refresh({"r.example"}, T0 + timedelta(days=8), server({}), lines.append)
        self.assertNotIn("r.example", tdm.reserved_domains())
        self.assertIn("no longer", lines[-1])

    def test_drop_leaves_out_reserved_items_and_says_how_many(self):
        items = [{"url": "https://www.r.example/1", "title": "a"}, {"url": "https://r.example/2", "title": "b"},
                 {"url": "https://o.example/3", "title": "c"}]
        lines = []
        self.assertEqual([i["title"] for i in tdm.drop(items, {"r.example"}, lines.append)], ["c"])
        self.assertIn("2 from r.example", lines[0])
        self.assertEqual(len(tdm.drop(items, set(), lines.append)), 3)


class Consumers(unittest.TestCase):
    def setUp(self):
        self.p = Path(tempfile.mkdtemp()) / "tdm.json"
        self.p.write_text(json.dumps({"r.example": {"reserved": True, "how": "tdmrep.json", "checked": T0.isoformat()}}))
        self.patch = mock.patch.object(tdm, "path", return_value=self.p)
        self.patch.start()
        self.addCleanup(self.patch.stop)

    def test_sourcewatch_never_fetches_or_fingerprints_a_reserved_page(self):
        fetched = []

        class F:
            def page(self, url):
                fetched.append(url)
                return "<p>Prices rose by 4.2 percent over the year to October, the office said on Tuesday.</p>"
        post = {"id": "p1", "headlines": ["x"], "body": "4.2", "source_urls": [], "created": T0.isoformat(), "status": "published"}
        out = Path(tempfile.mkdtemp()) / "sw.json"
        sourcewatch.run(T0, F(), out, {"https://r.example/a": [post], "https://o.example/b": [post]})
        st = json.loads(out.read_text())
        self.assertEqual(fetched, ["https://o.example/b"])
        self.assertTrue(st["urls"]["https://r.example/a"]["reserved"])
        self.assertNotIn("fp", st["urls"]["https://r.example/a"])
        self.assertIn("fp", st["urls"]["https://o.example/b"])

    def test_a_page_whose_markup_reserves_is_dropped_unread_and_its_domain_recorded(self):
        class F:
            def page(self, url):
                return '<meta name="tdm-reservation" content="1"><p>Prices rose by 4.2 percent over the year, the office said.</p>'
        post = {"id": "p1", "headlines": ["x"], "body": "4.2", "source_urls": [], "created": T0.isoformat(), "status": "published"}
        out = Path(tempfile.mkdtemp()) / "sw.json"
        with mock.patch("builtins.print"):
            sourcewatch.run(T0, F(), out, {"https://m.example/a": [post]})
        self.assertNotIn("fp", json.loads(out.read_text())["urls"]["https://m.example/a"])
        self.assertIn("m.example", tdm.reserved_domains())

    def test_the_source_diff_skips_a_reserved_outlet(self):
        class F:
            def page(self, url):
                return "<p>" + "Prices rose by 4.2 percent over the year to October, the office said. " * 5 + "</p>"
        got = diff.gather(["https://r.example/a", "https://o.example/b"], F())
        self.assertEqual([g["url"] for g in got], ["https://o.example/b"])


if __name__ == "__main__":
    unittest.main()
