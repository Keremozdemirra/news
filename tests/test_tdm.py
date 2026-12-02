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
        self.assertIn("r.example", tdm.reserved_domains())  # unreadable now: fail closed, never reopened by a failed read
        self.assertIn("could not be read", lines[-1])
        ok = server({"https://r.example/.well-known/tdmrep.json": (404, {}, ""), "https://r.example/": (200, {}, "<html>")})
        tdm.refresh({"r.example"}, T0 + timedelta(days=10), ok, lines.append)
        self.assertNotIn("r.example", tdm.reserved_domains())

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


class FailClosed(unittest.TestCase):
    """2026-12-02: 15 domains whose reservation could not be read (wsj.com, theinformation.com, ...) were treated as open,
    and 18 live articles credited WSJ or The Information. An unreadable status is now a reservation, except official sources."""
    REAL = {  # records as they stand in state/tdm.json (2026-11-30 nightly run)
        "wsj.com": {"reserved": False, "how": "", "readable": False, "checked": "2026-11-30T23:02:02+00:00"},
        "theinformation.com": {"reserved": False, "how": "", "readable": False, "checked": "2026-11-30T23:02:02+00:00"},
        "feeds.content.dowjones.io": {"reserved": False, "how": "", "readable": False, "checked": "2026-11-30T23:02:02+00:00"},
        "ecb.europa.eu": {"reserved": False, "how": "", "readable": False, "checked": "2026-11-30T23:02:02+00:00"},
        "sec.gov": {"reserved": False, "how": "", "readable": False, "checked": "2026-11-30T23:02:02+00:00"},
        "cnbc.com": {"reserved": False, "how": "", "readable": True, "checked": "2026-11-30T23:02:02+00:00"},
        "france24.com": {"reserved": True, "how": "tdmrep.json", "readable": True, "checked": "2026-11-30T23:02:02+00:00"},
    }

    def test_an_unreadable_publisher_is_reserved_and_an_official_one_is_not(self):
        got = tdm.reserved_domains(self.REAL)
        self.assertEqual(got, {"wsj.com", "theinformation.com", "feeds.content.dowjones.io", "france24.com"})
        self.assertTrue(tdm.is_reserved("https://www.wsj.com/articles/x", got))
        self.assertTrue(tdm.is_reserved("https://www.theinformation.com/articles/y", got))
        self.assertFalse(tdm.is_reserved("https://www.ecb.europa.eu/press/pr/x.en.html", got))
        self.assertFalse(tdm.is_reserved("https://www.sec.gov/news/press-release/1", got))
        self.assertFalse(tdm.is_reserved("https://www.cnbc.com/2026/12/02/a.html", got))

    def test_declared_and_unreadable_are_kept_apart_for_the_log(self):
        self.assertEqual(tdm.declared_domains(self.REAL), {"france24.com"})
        self.assertEqual(tdm.unreadable_domains(self.REAL) - tdm.reserved_domains(self.REAL), {"ecb.europa.eu", "sec.gov"})

    def test_an_official_domain_that_declares_a_reservation_is_still_reserved(self):
        state = {"ecb.europa.eu": {"reserved": True, "how": "header", "readable": True}}
        self.assertEqual(tdm.reserved_domains(state), {"ecb.europa.eu"})

    def test_an_unreadable_recheck_keeps_a_declared_reservation_official_or_not(self):
        t = T0 + timedelta(days=2)
        for d in ("ecb.europa.eu", "paywall.example"):
            state = {d: {"reserved": True, "how": "header", "readable": True, "checked": "2026-11-01T00:00:00+00:00"}}
            tdm.refresh({d}, t, server({}), lambda *_: None, state=state, save=False)
            self.assertEqual(tdm.reserved_domains(state), {d}, d)
            self.assertEqual(state[d]["how"], "header")
            self.assertIs(state[d]["readable"], False)

    def test_official_matches_subdomains_but_not_lookalikes(self):
        self.assertTrue(tdm.is_official("statistik.bundesbank.de"))
        self.assertTrue(tdm.is_official("www.federalreserve.gov"))
        self.assertTrue(tdm.is_official("ons.gov.uk"))
        self.assertFalse(tdm.is_official("notsec.gov"))
        self.assertFalse(tdm.is_official("sec.gov.example.com"))
        self.assertFalse(tdm.is_official("gov"))
        self.assertFalse(tdm.is_official(""))
        self.assertFalse(tdm.is_official(None))

    def test_an_old_record_without_a_readable_field_stays_open(self):
        # records written before the field existed were all reads; only an explicit readable: false is a refusal
        state = {"old.example": {"reserved": False, "how": "", "checked": "2026-11-01T00:00:00+00:00"}}
        self.assertEqual(tdm.reserved_domains(state), set())

    def test_empty_state_reserves_nothing_and_unchecked_names_the_unrecorded(self):
        self.assertEqual(tdm.reserved_domains({}), set())
        self.assertEqual(tdm.unchecked({"wsj.com", "barrons.com", ""}, self.REAL), {"barrons.com"})

    def test_a_later_successful_read_reopens_the_domain(self):
        p = Path(tempfile.mkdtemp()) / "tdm.json"
        p.write_text(json.dumps(self.REAL))
        with mock.patch.object(tdm, "path", return_value=p):
            self.assertIn("wsj.com", tdm.reserved_domains())
            ok = server({"https://wsj.com/.well-known/tdmrep.json": (404, {}, ""), "https://wsj.com/": (200, {}, "<html>")})
            tdm.refresh({"wsj.com"}, T0 + timedelta(days=2), ok, lambda *_: None)
            self.assertNotIn("wsj.com", tdm.reserved_domains())
            tdm.refresh({"theinformation.com"}, T0 + timedelta(days=2), server({}), lambda *_: None)
            self.assertIn("theinformation.com", tdm.reserved_domains())  # still refused: stays reserved

    def test_a_refusing_domain_is_retried_the_next_day_not_the_next_week(self):
        p = Path(tempfile.mkdtemp()) / "tdm.json"
        p.write_text(json.dumps(self.REAL))
        with mock.patch.object(tdm, "path", return_value=p):
            get = server({})
            tdm.refresh({"wsj.com"}, datetime(2026, 12, 1, 23, 30, tzinfo=timezone.utc), get, lambda *_: None)
            self.assertTrue(get.calls)

    def test_drop_removes_the_real_wsj_and_information_items_and_keeps_the_rest(self):
        items = [{"url": "https://www.wsj.com/finance/stocks/a", "title": "Stocks"},
                 {"url": "https://www.theinformation.com/articles/b", "title": "Startup"},
                 {"url": "https://www.sec.gov/news/c", "title": "SEC"},
                 {"url": "https://www.cnbc.com/2026/12/02/d.html", "title": "CNBC"}]
        lines = []
        kept = tdm.drop(items, tdm.reserved_domains(self.REAL), lines.append)
        self.assertEqual([i["title"] for i in kept], ["SEC", "CNBC"])
        self.assertIn("1 from wsj.com", lines[0])

    def test_every_feed_and_linked_domain_in_the_repository_state_is_open_reserved_or_official(self):
        """Nothing sits in the old gap: unreadable, not reserved, not official, and still used."""
        state = json.loads((Path(__file__).resolve().parent.parent / "state" / "tdm.json").read_text())
        reserved = tdm.reserved_domains(state)
        for d, r in state.items():
            if r.get("readable") is False and not r.get("reserved"):
                self.assertEqual(d in reserved, not tdm.is_official(d), d)


if __name__ == "__main__":
    unittest.main()
