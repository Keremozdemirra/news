"""Number provenance (desk.json growth.provenance): which figures are traced, what the page shows for them, and what it never shows."""
import os
import re
import unittest
from unittest import mock

os.environ.setdefault("DESK_SITE_OFFLINE", "1")
from aidaily import copy, provenance, site
from test_desk import Tmp
from test_site_features import post

TEXTS = [{"outlet": "Bloomberg", "url": "https://www.bloomberg.com/a", "text": "Fed unlikely to raise rates. Morgan Stanley strategists see the federal funds rate holding at 3.75% through March."},
         {"outlet": "Reuters", "url": "", "text": "The Fed funds rate stays at 3.75%, analysts say. Banks added 10,000 jobs in Texas."}]
CONTEXT = [{"text": "The federal funds rate is 3.75% to 4.00%.", "label": "Federal Reserve via FRED", "url": "https://fred.stlouisfed.org/series/DFEDTARU"}]
HEAD, DEK, BODY = "Fed holds rate at 3.75%", "The Fed funds rate stays put at 3.75%.", "Strategists see the federal funds rate at 3.75%.\nThe sector added 99 jobs."


class Tracing(unittest.TestCase):
    def test_figures_skip_names_dates_years_and_small_counts(self):
        text = "The S&P 500 rose 1.2% on 12 November 2026 after 3 people and 10,000 jobs and $94.93 billion and 5m"
        self.assertEqual([f for *_, f in provenance.figures(text)], ["1.2%", "10,000", "$94.93 billion", "5m"])

    def test_a_figure_a_source_sentence_holds_is_traced_with_its_sentence_outlet_and_primary(self):
        got = provenance.build(HEAD, DEK, BODY, TEXTS, CONTEXT)
        first = got["items"][0]
        self.assertEqual((first["f"], first["s"], first["outlet"], first["url"]), ("h", "3.75%", "Bloomberg", "https://www.bloomberg.com/a"))
        self.assertIn("3.75%", first["quote"])
        self.assertEqual(first["primary"]["label"], "Federal Reserve via FRED")
        self.assertEqual(first["n"], 3)  # Bloomberg, Reuters, and the Fed's own series
        self.assertEqual({(i["f"], i["i"]) for i in got["items"]}, {("h", 0), ("d", 0), ("b", 0)})

    def test_a_figure_no_source_holds_is_left_out(self):
        got = provenance.build("Banks add 99 jobs", "", "The sector added 99 jobs.", TEXTS, [])
        self.assertIsNone(got)

    def test_the_same_number_in_another_sentence_of_the_sources_is_not_a_match(self):
        # "10,000 jobs in Texas" says nothing about a bank cutting 10,000 jobs: the sentences share no two content words
        self.assertIsNone(provenance.build("Lender plans 10,000 cuts", "", "", TEXTS, []))

    def test_unit_and_scale_must_agree(self):
        src = [{"outlet": "AP", "text": "The group raised $40bn in debt for its expansion."}]
        self.assertIsNone(provenance.build("Group raises $40m in debt for expansion", "", "", src, []))
        self.assertIsNotNone(provenance.build("Group raises $40bn in debt for expansion", "", "", src, []))

    def test_a_quote_is_at_most_12_words_and_keeps_the_figure(self):
        long = " ".join(["word"] * 40) + " revenue of 5.2% in the quarter " + " ".join(["more"] * 40)
        q = provenance.quote(long, "5.2%")
        self.assertLessEqual(len(q.replace("…", " ").split()), 12)
        self.assertIn("5.2%", q)
        self.assertTrue(q.startswith("… ") and q.endswith(" …"))
        got = provenance.build("Revenue of 5.2% in the quarter", "", "", [{"outlet": "AP", "text": long}], [])
        self.assertLessEqual(len(got["items"][0]["quote"].replace("…", " ").split()), 12)

    def test_the_clause_that_holds_the_figure_is_the_quote(self):
        s = ("The company, which has struggled with weak demand in Europe for two years, said revenue rose 5.2% "
             "in the quarter, beating what analysts had expected.")
        self.assertEqual(provenance.quote(s, "5.2%"), "… said revenue rose 5.2% in the quarter …")

    def test_a_stored_quote_over_the_cap_is_never_shown(self):
        long_q = " ".join(["word"] * 20) + " 3.75%"
        pg = provenance.Page({"headlines": ["3M gains 3.75%"], "provenance": {"items": [
            {"f": "h", "i": 0, "at": 10, "s": "3.75%", "quote": long_q, "outlet": "AP", "url": ""}]}}, site.E, {})
        self.assertEqual(pg.notes_, [])

    def test_a_primary_only_figure_is_one_source_and_gets_no_confirmed_mark(self):
        got = provenance.build("Rate range is 4.00%", "", "", [], CONTEXT)
        self.assertEqual((got["items"][0]["n"], got["items"][0]["primary"]), (1, None))
        self.assertEqual(got["items"][0]["outlet"], "Federal Reserve via FRED")


class Store(Tmp):
    def setUp(self):
        super().setUp()
        sw = mock.patch.object(copy, "switch", side_effect=lambda n: n == "provenance")
        sw.start()
        self.addCleanup(sw.stop)

    def test_a_story_written_with_the_switch_on_stores_the_trace_and_with_it_off_stores_nothing(self):
        story = {"source": "Bloomberg", "url": "https://www.bloomberg.com/a", "title": "Fed unlikely to raise rates",
                 "summary": "Morgan Stanley strategists see the federal funds rate holding at 3.75% through March.", "reports": [], "context": []}
        self.assertEqual(provenance.for_story(story, HEAD, DEK, BODY)["items"][0]["outlet"], "Bloomberg")
        with mock.patch.object(copy, "switch", return_value=False):
            self.assertIsNone(provenance.for_story(story, HEAD, DEK, BODY))

    def test_the_backfill_traces_published_posts_of_the_last_days_from_the_feed_items_and_writes_them(self):
        from datetime import datetime, timezone
        from aidaily import desk
        now = datetime(2026, 11, 26, 23, 0, tzinfo=timezone.utc)
        with mock.patch.object(desk, "now", return_value=now):
            post(self, "2026-11-26-0900-1", 1, headlines=[HEAD], dek=DEK, body=BODY, source_urls=["https://www.bloomberg.com/a"], sources=["Bloomberg"])
            post(self, "2026-11-10-0900-1", 24 * 16, headlines=[HEAD], dek=DEK, body=BODY, source_urls=["https://www.bloomberg.com/a"], sources=["Bloomberg"])
        feed = {"https://www.bloomberg.com/a": {"title": "Fed unlikely to raise rates",
                                                  "summary": "Morgan Stanley strategists see the federal funds rate holding at 3.75% through March."}}
        got = provenance.backfill(7, items=feed, now=now)
        self.assertEqual((got["posts"], got["traced"]), (1, 1))  # the 16-day-old article is out of the window
        self.assertTrue(desk._load(desk.QUEUE / "2026-11-26-0900-1" / "post.json", {}).get("provenance"))
        self.assertNotIn("provenance", desk._load(desk.QUEUE / "2026-11-10-0900-1" / "post.json", {}))
        self.assertEqual(provenance.backfill(7, items=feed, now=now, write=False)["traced"], 1)  # a second run changes nothing


class Page(Tmp):
    def setUp(self):
        super().setUp()
        self.sw = mock.patch.object(copy, "switch", side_effect=lambda n: n == "provenance")
        self.sw.start()
        self.addCleanup(self.sw.stop)

    def article(self, **kw):
        post(self, "2026-11-26-0900-1", 1, headlines=[HEAD], dek=DEK, body=BODY, sources=["Bloomberg", "Reuters"],
             source_urls=["https://www.bloomberg.com/a", "https://www.reuters.com/b"], provenance=provenance.build(HEAD, DEK, BODY, TEXTS, CONTEXT), **kw)
        rows = site.published()
        return rows[0], rows

    def render(self, **kw):
        p, rows = self.article(**kw)
        return site.story(p, rows, cos={}, counts={"feeds": 1})

    def test_a_traced_figure_is_a_button_in_the_headline_dek_and_body_and_an_untraced_one_is_plain(self):
        h = self.render()
        self.assertEqual(len(re.findall(r'<button type="button" class="pv"', h)), 3)
        self.assertRegex(h, r"<h1>.*<button[^>]*>3\.75%</button>")
        self.assertIn("added 99 jobs", h)
        self.assertNotRegex(h, r"<button[^>]*>99")

    def test_the_note_list_holds_the_quote_both_links_and_the_confirmed_mark(self):
        h = self.render()
        note = re.search(r'<section class="pv-notes".*?</section>', h, re.S).group(0)
        self.assertIn("strategists see the federal funds rate holding at 3.75%", note.lower())
        self.assertIn('href="https://www.bloomberg.com/a"', note)
        self.assertIn("https://fred.stlouisfed.org/series/DFEDTARU", note)
        self.assertIn("Confirmed by 3 sources", note)
        self.assertEqual(note.count("<li "), 1)  # three buttons, one shared note

    def test_the_page_loads_only_its_own_script_and_style_and_no_inline_script(self):
        h = self.render()
        self.assertIn("/assets/provenance.js", h)
        self.assertRegex(h, r'href="/assets/[a-z-]*provenance\.css')  # its own sheet, or the page bundle that includes it
        self.assertNotRegex(h, r"<script(?![^>]*\bsrc=)(?![^>]*ld\+json)[^>]*>")
        self.assertNotRegex(h, r"\son(click|load|error)=")

    def test_the_switch_off_leaves_the_page_as_it_was(self):
        with mock.patch.object(copy, "switch", return_value=False):  # off whatever desk.json says
            h = self.render()
        self.assertNotIn('class="pv"', h)
        self.assertNotIn("pv-notes", h)
        self.assertNotIn("provenance.js", h)

    def test_a_figure_that_no_longer_stands_where_it_was_traced_is_not_shown(self):
        p, rows = self.article()
        p["dek"] = "A new sentence entirely. The Fed funds rate stays put at 3.75%."  # the dek moved: its offset no longer holds
        h = site.story(p, rows, cos={}, counts={"feeds": 1})
        self.assertEqual(len(re.findall(r'<button type="button" class="pv"', h)), 2)

    def test_an_article_with_nothing_traced_carries_no_notes_or_assets(self):
        p, rows = self.article()
        p["provenance"] = None
        h = site.story(p, rows, cos={}, counts={"feeds": 1})
        self.assertNotIn("pv-notes", h)
        self.assertNotIn("provenance.js", h)

    def test_a_note_url_that_is_not_http_is_never_linked(self):
        p, rows = self.article()
        p["provenance"]["items"][0]["url"] = "javascript:alert(1)"
        p["provenance"]["items"][0]["primary"] = {"label": "X", "url": "javascript:alert(2)"}
        h = site.story(p, rows, cos={}, counts={"feeds": 1})
        self.assertNotIn("javascript:", h)

    def test_a_figure_inside_a_company_link_stays_plain_text(self):
        pg = provenance.Page({"headlines": ["3M gains 3.75%"], "provenance": {"items": [{"f": "h", "i": 0, "at": 0, "s": "3M", "quote": "q", "outlet": "AP", "url": ""}]}}, site.E, {})
        out = pg.html("h", 0, "3M gains 3.75%", lambda h: h.replace("3M", '<a class="ent" href="/c/3m/">3M</a>'))
        self.assertNotIn("<button", out)
        self.assertIn('<a class="ent" href="/c/3m/">3M</a>', out)

    def test_the_escaped_text_cannot_carry_markup_through_a_figure_note(self):
        p, rows = self.article()
        p["provenance"]["items"][0]["quote"] = '<img src=x onerror=alert(1)> 3.75%'
        h = site.story(p, rows, cos={}, counts={"feeds": 1})
        self.assertNotIn("<img src=x", h)

    def test_assets_ship_and_their_names_are_in_the_build_list(self):
        for f in provenance.ASSETS:
            self.assertIn(f, site.ASSET_FILES)
            self.assertTrue((site.ASSETS / f).exists())


if __name__ == "__main__":
    unittest.main()
