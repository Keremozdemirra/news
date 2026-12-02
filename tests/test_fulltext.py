"""WP14: the article text for the writer. Every page here is a synthetic shape written for the test, not a copied article.
Nothing touches the network, the repo's state/ or out/ (the cache and the state directory are temporary)."""
import json
import subprocess
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

from aidaily import copy, desk, fulltext, tdm

T0 = datetime(2026, 12, 2, 9, tzinfo=timezone.utc)
HTML = {"Content-Type": "text/html; charset=utf-8"}


def sentence(i):
    """An invented sentence, different for each i, so no two paragraphs repeat and no run is shared with another test."""
    return (f"Harbour Grain Cooperative {i} told members on Tuesday that wheat shipments through the northern terminal "
            f"rose by {i + 3} percent against the same quarter last year while storage fees stayed flat.")


def paras(n, start=0):
    return "".join(f"<p>{sentence(i)}</p>" for i in range(start, start + n))


def article_page(n=8, extra_head=""):
    return (f"<html><head><title>x</title>{extra_head}</head><body><nav><p>Home markets world tech opinion sign in today now</p></nav>"
            f"<header><h1>Grain shipments rise</h1><p>By A. Writer, staff reporter for the desk this morning</p></header>"
            f"<article>{paras(n)}<figure><img src=a.jpg><figcaption>Grain loaded onto a barge at the terminal on Monday afternoon</figcaption></figure>"
            f"<aside class='related'><p>Related coverage of the grain trade and what traders expect this winter season</p></aside>"
            f"<div class='comments'><p>Great article, I read it twice and sent it to my whole family this evening</p></div>"
            f"<p>All rights reserved. Copyright the publisher of this page and its licensors worldwide</p></article>"
            f"<footer><p>About us contact careers privacy terms advertise with us on this very website</p></footer></body></html>")


class Web:
    """A fake get(): {url: (status, headers, body_text)}; anything else is unreachable. Records every call."""

    def __init__(self, pages):
        self.pages, self.calls = pages, []

    def __call__(self, url, timeout=15, limit=0):
        self.calls.append(url)
        status, headers, body = self.pages.get(url, (0, {}, ""))
        return status, headers, body.encode(), headers.get("Content-Type", "")


class Clock:
    def __init__(self):
        self.t, self.slept = 0.0, []

    def __call__(self):
        return self.t

    def sleep(self, s):
        self.slept.append(s)
        self.t += s


def record(readable=True, reserved=False):
    return {"reserved": reserved, "how": "header" if reserved else "", "readable": readable, "checked": "2026-12-01T02:00:00+00:00"}


OPEN = {"open.example": record(), "shut.example": record(reserved=True), "blind.example": record(readable=False)}
ROBOTS_OK = "User-agent: *\nDisallow: /private/\n"


def session(pages, state=None, clock=None):
    clock = clock or Clock()
    web = Web(pages)
    s = fulltext.Session(get=web, sleep=clock.sleep, clock=clock, state=OPEN if state is None else state)
    return s, web, clock


def site(path="/a", body=None, robots=ROBOTS_OK, headers=None, host="open.example"):
    return {f"https://{host}/robots.txt": (200, {}, robots), f"https://{host}{path}": (200, headers or HTML, body or article_page())}


class Isolated(unittest.TestCase):
    def setUp(self):
        tmp = Path(tempfile.mkdtemp())
        self.addCleanup(lambda: __import__("shutil").rmtree(tmp, ignore_errors=True))
        for p in (mock.patch.object(desk, "STATE", tmp / "state"), mock.patch.object(fulltext, "CACHE_DIR", tmp / "out" / "fulltext"),
                  mock.patch.object(copy, "switch", lambda name: name == "fulltext" or False)):
            p.start()
            self.addCleanup(p.stop)
        (tmp / "state").mkdir()
        self.tmp = tmp
        fulltext.reset()
        self.addCleanup(fulltext.reset)


class Extraction(unittest.TestCase):
    def test_keeps_the_articles_paragraphs_and_drops_the_page_around_them(self):
        ps, _ = fulltext.extract(article_page())
        text = " ".join(ps)
        self.assertEqual(len(ps), 8)
        for junk in ("sign in today", "Great article", "Related coverage", "loaded onto a barge", "About us", "All rights reserved", "By A. Writer"):
            self.assertNotIn(junk, text)
        self.assertIn(sentence(3), text)

    def test_a_page_without_an_article_element_uses_its_other_paragraphs(self):
        ps, _ = fulltext.extract(f"<html><body><div class=wrap><div class=txt>{paras(6)}</div></div><div class=sidebar>{paras(3, 50)}</div></body></html>")
        self.assertEqual(len(ps), 6)

    def test_repeated_paragraphs_count_once_and_unclosed_p_tags_end_at_the_next(self):
        ps, _ = fulltext.extract(f"<article>{paras(2)}{paras(2)}<p>{sentence(9)}<p>{sentence(10)}</article>")
        self.assertEqual(len(ps), 4)

    def test_words_are_capped_at_a_paragraph_edge_or_the_limit(self):
        ps, _ = fulltext.extract(article_page(60))
        text = fulltext.cap_words(ps)
        self.assertEqual(len(text.split()), fulltext.MAX_WORDS_SOURCE)

    def test_markup_without_paragraphs_yields_nothing(self):
        ps, _ = fulltext.extract("<html><body><div>" + " ".join(sentence(i) for i in range(10)) + "</div></body></html>")
        self.assertEqual(ps, [])

    def test_garbage_does_not_raise(self):
        self.assertEqual(fulltext.extract("<p><<>>&&<article><p>")[0], [])
        self.assertEqual(fulltext.extract("")[0], [])


class Paywall(Isolated):
    def read(self, body):
        s, _, _ = session(site(body=body))
        return fulltext.read("https://open.example/a", s)

    def test_structured_data_that_says_not_free(self):
        ld = '<script type="application/ld+json">{"@type":"NewsArticle","isAccessibleForFree":false}</script>'
        self.assertEqual(self.read(article_page(extra_head=ld))[0], "paywall")
        self.assertEqual(self.read(article_page(extra_head=ld.replace("false", '"False"')))[0], "paywall")
        self.assertEqual(self.read(article_page(extra_head=ld.replace("false", "true")))[0], "ok")

    def test_a_paywall_class_or_a_subscribe_line_after_the_text(self):
        self.assertEqual(self.read(article_page().replace("<article>", "<article class='paywall-gate'>"))[0], "paywall")
        self.assertEqual(self.read(article_page().replace("</article>", "<p>Subscribe to continue reading this story and every other one we publish.</p></article>"))[0], "paywall")

    def test_a_teaser_is_thin_not_text(self):
        self.assertEqual(self.read(article_page(2))[0], "thin")


class Eligibility(unittest.TestCase):
    def test_only_a_publisher_read_and_not_reserved(self):
        self.assertEqual(fulltext.eligibility("https://open.example/a", OPEN), "")
        self.assertEqual(fulltext.eligibility("https://www.open.example/a", OPEN), "")
        self.assertEqual(fulltext.eligibility("https://shut.example/a", OPEN), "reserved")
        self.assertEqual(fulltext.eligibility("https://blind.example/a", OPEN), "unknown")
        self.assertEqual(fulltext.eligibility("https://new.example/a", OPEN), "unknown")
        self.assertEqual(fulltext.eligibility("ftp://open.example/a", OPEN), "scheme")
        self.assertEqual(fulltext.eligibility("", OPEN), "scheme")

    def test_a_subdomain_follows_its_parent_domain_record(self):
        self.assertEqual(fulltext.eligibility("https://news.open.example/a", OPEN), "")
        self.assertEqual(fulltext.eligibility("https://news.shut.example/a", OPEN), "reserved")
        self.assertEqual(fulltext.eligibility("https://news.blind.example/a", OPEN), "unknown")

    def test_an_official_source_may_be_read_when_its_status_could_not_be(self):
        with mock.patch.object(tdm, "is_official", lambda d: d.endswith("blind.example"), create=True):
            self.assertEqual(fulltext.eligibility("https://blind.example/a", OPEN), "")
            self.assertEqual(fulltext.eligibility("https://nowhere.example/a", OPEN), "unknown")
            # a declared reservation is never excused
            self.assertEqual(fulltext.eligibility("https://shut.example/a", dict(OPEN, **{"shut.example": record(reserved=True)})), "reserved")

    def test_a_domain_that_main_treats_as_reserved_is_never_read(self):
        with mock.patch.object(tdm, "reserved_domains", lambda state=None: {"open.example"}):
            self.assertEqual(fulltext.eligibility("https://open.example/a", OPEN), "reserved")

    def test_no_fetch_at_all_for_an_ineligible_publisher(self):
        s, web, _ = session({}, OPEN)
        for host in ("shut", "blind", "new"):
            self.assertEqual(fulltext.read(f"https://{host}.example/a", s)[0], "not-eligible-" + ("reserved" if host == "shut" else "unknown"))
        self.assertEqual(web.calls, [])


class Robots(Isolated):
    def test_a_disallowed_path_is_not_fetched(self):
        s, web, _ = session(site("/private/x"))
        self.assertEqual(fulltext.read("https://open.example/private/x", s), ("robots", ""))
        self.assertNotIn("https://open.example/private/x", web.calls)

    def test_a_robots_file_that_cannot_be_read_forbids(self):
        for status in (401, 403, 500, 503, 0):
            s, web, _ = session({"https://open.example/robots.txt": (status, {}, ""), "https://open.example/a": (200, HTML, article_page())})
            self.assertEqual(fulltext.read("https://open.example/a", s)[0], "robots", status)
            self.assertNotIn("https://open.example/a", web.calls)

    def test_no_robots_file_allows(self):
        s, _, _ = session({"https://open.example/robots.txt": (404, {}, ""), "https://open.example/a": (200, HTML, article_page())})
        self.assertEqual(fulltext.read("https://open.example/a", s)[0], "ok")

    def test_the_desks_own_agent_can_be_shut_out_by_name(self):
        s, _, _ = session(site(robots="User-agent: boardread\nDisallow: /\n"))
        self.assertEqual(fulltext.read("https://open.example/a", s)[0], "robots")

    def test_robots_is_read_once_per_host_and_a_url_once_per_run(self):
        pages = site("/a")
        pages["https://open.example/b"] = (200, HTML, article_page())
        s, web, _ = session(pages)
        fulltext.read("https://open.example/a", s)
        fulltext.read("https://open.example/b", s)
        fulltext.read("https://open.example/a", s)
        self.assertEqual(web.calls.count("https://open.example/robots.txt"), 1)
        self.assertEqual(web.calls.count("https://open.example/a"), 1)

    def test_a_crawl_delay_stretches_the_host_delay(self):
        pages = site(robots="User-agent: *\nCrawl-delay: 7\n")
        pages["https://open.example/b"] = (200, HTML, article_page())
        s, _, clock = session(pages)
        fulltext.read("https://open.example/a", s)
        fulltext.read("https://open.example/b", s)
        self.assertGreaterEqual(max(clock.slept), 7 - 0.01)


class Reservations(Isolated):
    def read(self, headers=None, head=""):
        s, _, _ = session(site(headers=dict(HTML, **(headers or {})), body=article_page(extra_head=head)))
        return fulltext.read("https://open.example/a", s)

    def test_header_and_meta_reservations_drop_the_text(self):
        self.assertEqual(self.read({"X-Robots-Tag": "noai, noimageai"}), ("reserved-x-robots-tag", ""))
        self.assertEqual(self.read({"X-Robots-Tag": "googlebot: noai"})[0], "reserved-x-robots-tag")
        self.assertEqual(self.read(head='<meta name="robots" content="index, noai">')[0], "reserved-meta robots")
        self.assertEqual(self.read(head='<meta name="googlebot" content="noimageai">')[0], "reserved-meta robots")
        self.assertEqual(self.read({"tdm-reservation": "1"})[0], "reserved-tdm")
        self.assertEqual(self.read(head='<meta name="tdm-reservation" content="1">')[0], "reserved-tdm")

    def test_ordinary_robots_values_and_a_zero_reservation_do_not(self):
        self.assertEqual(self.read({"X-Robots-Tag": "noarchive"})[0], "ok")
        self.assertEqual(self.read(head='<meta name="robots" content="index, follow, max-image-preview:large">')[0], "ok")
        self.assertEqual(self.read({"tdm-reservation": "0"})[0], "ok")


class Fetching(Isolated):
    def test_text_html_only_and_a_plain_200(self):
        for status, ctype, why in ((200, "application/pdf", "not-html"), (404, "text/html", "http-404"), (200, "application/json", "not-html")):
            s, _, _ = session(site(headers={"Content-Type": ctype}) if status == 200 else {"https://open.example/robots.txt": (200, {}, ROBOTS_OK),
                                                                                           "https://open.example/a": (status, {}, "")})
            self.assertEqual(fulltext.read("https://open.example/a", s)[0], why)

    def test_a_429_or_503_leaves_the_host_alone_for_the_rest_of_the_run(self):
        for status in (429, 503):
            pages = site()
            pages["https://open.example/a"] = (status, {}, "")
            pages["https://open.example/b"] = (200, HTML, article_page())
            s, web, _ = session(pages)
            self.assertEqual(fulltext.read("https://open.example/a", s)[0], "backoff")
            self.assertEqual(fulltext.read("https://open.example/b", s)[0], "backoff")
            self.assertNotIn("https://open.example/b", web.calls)

    def test_a_redirect_must_stay_on_a_publisher_that_passes_every_condition(self):
        pages = site()
        pages["https://open.example/a"] = (301, {"Location": "https://shut.example/x"}, "")
        pages["https://open.example/b"] = (302, {"Location": "/c"}, "")
        pages["https://open.example/c"] = (200, HTML, article_page())
        pages["https://open.example/loop"] = (302, {"Location": "/loop"}, "")
        s, web, _ = session(pages)
        self.assertEqual(fulltext.read("https://open.example/a", s)[0], "redirect-away")
        self.assertEqual(fulltext.read("https://open.example/b", s)[0], "ok")
        self.assertEqual(fulltext.read("https://open.example/loop", s)[0], "redirect-limit")
        self.assertNotIn("https://shut.example/x", web.calls)

    def test_the_host_delay_and_the_per_run_cap(self):
        pages = site("/a")
        pages.update({f"https://open.example/p{i}": (200, HTML, article_page()) for i in range(5)})
        s, _, clock = session(pages)
        for i in range(3):
            fulltext.read(f"https://open.example/p{i}", s)
        self.assertGreaterEqual(clock.t, 2 * fulltext.HOST_DELAY)
        with mock.patch.object(fulltext, "MAX_FETCHES", 3):
            self.assertEqual(fulltext.read("https://open.example/p3", s)[0], "cap")

    def test_the_request_carries_only_the_honest_agent(self):
        seen = {}

        class Opener:
            def open(self, req, timeout=0):
                seen.update(req.header_items())
                raise OSError("stop")
        with mock.patch("urllib.request.build_opener", lambda *h: Opener()):
            self.assertEqual(fulltext.http_get("https://open.example/a")[0], 0)
        self.assertEqual({k.lower() for k in seen}, {"user-agent", "accept"})
        self.assertEqual(seen["User-agent"], fulltext.feeds.UA)


def story(**kw):
    return dict({"title": "Harbour Grain Cooperative reports shipments", "summary": "Wheat shipments rose.", "source": "Open News",
                 "url": "https://open.example/a", "reports": [{"outlet": "Other Wire", "title": "Grain up", "summary": "Shipments rose.",
                                                              "url": "https://open.example/b"}]}, **kw)


class Writer(Isolated):
    def gathered(self):
        pages = site("/a")
        pages["https://open.example/b"] = (200, HTML, article_page(8, ).replace("Harbour Grain", "Valley Grain"))
        s, web, _ = session(pages)
        out = fulltext.gather([story()], session=s, t=T0, log=lambda *_: None)
        return out, web

    def test_gather_fills_the_writers_sources_and_the_gates_see_them(self):
        counts, _ = self.gathered()
        self.assertEqual(counts, {"ok": 2})
        st = story()
        self.assertIn(sentence(4), copy.source_text(st))
        self.assertIn("article text", copy.block([st]))
        self.assertIn(sentence(4), copy.block([st]))
        self.assertIn(sentence(4), copy.check_block([dict(st, linkedin_post="Source: Open News", headline="h", dek="d")])[0])

    def test_a_later_process_finds_the_text_in_the_cache_directory(self):
        self.gathered()
        fulltext.TEXT.clear()
        self.assertIn(sentence(4), copy.source_text(story()))

    def test_switch_off_means_nothing_is_read_or_shown(self):
        self.gathered()
        with mock.patch.object(copy, "switch", lambda name: False):
            self.assertEqual(fulltext.gather([story()], session=session({})[0]), {})
            self.assertNotIn(sentence(4), copy.source_text(story()))
            self.assertNotIn("article text", copy.block([story()]))

    def test_an_unreadable_page_leaves_the_feed_summary(self):
        s, _, _ = session({}, OPEN)
        out = fulltext.gather([story(url="https://shut.example/a", reports=[])], session=s, log=lambda *_: None)
        self.assertEqual(out, {"not-eligible-reserved": 1})
        self.assertEqual(copy.source_text(story(url="https://shut.example/a", reports=[])).strip(),
                         "Harbour Grain Cooperative reports shipments Wheat shipments rose.")

    def test_a_failure_inside_gather_never_stops_the_run(self):
        s, _, _ = session({})
        s.get = mock.Mock(side_effect=RuntimeError("boom"))
        self.assertEqual(fulltext.gather([story()], session=s, log=lambda *_: None), {})

    def test_the_story_text_is_capped(self):
        self.gathered()
        total = len(fulltext.text_for(story()).split())
        self.assertLessEqual(total, fulltext.MAX_WORDS_STORY)

    def test_a_number_only_the_article_holds_passes_the_number_gate_and_one_it_lacks_does_not(self):
        self.gathered()
        c = {"headline": "Grain shipments rise 4 percent at the terminal", "dek": "", "figure": "", "x_post": "", "linkedin_post": ""}
        self.assertEqual([p for p in copy.verify(story(), c) if "numbers not in source" in p], [])
        c["headline"] = "Grain shipments rise 91 percent at the terminal"
        self.assertTrue([p for p in copy.verify(story(), c) if "numbers not in source" in p])


class NoCopy(Isolated):
    def setUp(self):
        super().setUp()
        s, _, _ = session(site("/a"))
        fulltext.gather([story(reports=[])], session=s, t=T0, log=lambda *_: None)
        self.st = story(reports=[])

    def test_a_headline_that_repeats_a_run_of_the_article_is_copied(self):
        run = " ".join(sentence(2).split()[:fulltext_run()])
        self.assertTrue(copy.headline_copied(self.st, run))
        self.assertEqual(copy.headline_copied(self.st, "Terminal wheat volumes climb as storage fees hold"), "")

    def test_a_sentence_that_copies_the_article_is_cut_from_the_dek_and_the_report(self):
        c = {"headline": "Wheat volumes climb", "dek": sentence(5), "x_post": "Wheat volumes climb",
             "linkedin_post": f"Members were told the cooperative moved more wheat this year.\n\n{sentence(6)}\n\nSource: Open News"}
        cut = copy.strip_copied(self.st, c)
        self.assertEqual(len(cut), 2)
        self.assertEqual(c["dek"], "")
        self.assertNotIn(sentence(6), c["linkedin_post"])
        self.assertIn("moved more wheat", c["linkedin_post"])

    def test_a_reworded_fact_stays_and_a_short_quote_is_still_allowed(self):
        c = {"headline": "Wheat volumes climb", "dek": "The cooperative says terminal wheat volumes were up 5 percent on the year.",
             "x_post": "", "linkedin_post": 'A spokesman said "storage fees stayed flat".\n\nSource: Open News'}
        self.assertEqual(copy.strip_copied(self.st, c), [])


def fulltext_run():
    return copy.HEADLINE_FULLTEXT_RUN


class NeverCommitted(Isolated):
    def test_the_cache_directory_is_git_ignored_in_the_real_repo(self):
        root = Path(desk.HERE)
        real = root / "out" / "fulltext" / "0123456789abcdef.txt"
        r = subprocess.run(["git", "check-ignore", "-q", str(real.relative_to(root))], cwd=root)
        self.assertEqual(r.returncode, 0, "out/fulltext/ must be in .gitignore: the repo is public")

    def test_the_shipped_cache_path_is_inside_out(self):
        src = (Path(fulltext.__file__)).read_text()
        self.assertIn('CACHE_DIR = desk.HERE / "out" / "fulltext"', src)

    def test_state_holds_hashes_lengths_and_outcomes_and_no_text(self):
        pages = site("/a")
        s, _, _ = session(pages)
        fulltext.gather([story(reports=[])], session=s, t=T0, log=lambda *_: None)
        raw = fulltext.path().read_text()
        self.assertNotIn("Harbour Grain", raw)
        self.assertNotIn("wheat", raw.lower())
        rec = next(iter(json.loads(raw)["urls"].values()))
        self.assertEqual(set(rec), {"host", "outcome", "words", "sha", "at"})
        self.assertEqual(rec["outcome"], "ok")
        self.assertGreaterEqual(rec["words"], fulltext.MIN_WORDS)

    def test_the_run_log_never_carries_page_text(self):
        lines = []
        s, _, _ = session(site("/a"))
        fulltext.gather([story(reports=[])], session=s, t=T0, log=lines.append)
        self.assertEqual(len(lines), 1)
        self.assertNotIn("wheat", lines[0].lower())

    def test_old_records_are_pruned(self):
        s, _, _ = session(site("/a"))
        fulltext.gather([story(reports=[])], session=s, t=T0, log=lambda *_: None)
        later = datetime(2026, 12, 30, tzinfo=timezone.utc)
        s2, _, _ = session({})
        fulltext.gather([story(url="https://new.example/z", reports=[])], session=s2, t=later, log=lambda *_: None)
        self.assertEqual(len(json.loads(fulltext.path().read_text())["urls"]), 1)


class Measurement(unittest.TestCase):
    def test_stats_per_host(self):
        out = fulltext.stats([("a.example", "ok", 300), ("a.example", "ok", 500), ("a.example", "paywall", 0), ("b.example", "robots", 0)])
        self.assertEqual(out["a.example"], {"tried": 3, "ok": 2, "median_words": 400})
        self.assertEqual(out["b.example"], {"tried": 1, "ok": 0, "median_words": 0})


if __name__ == "__main__":
    unittest.main()
