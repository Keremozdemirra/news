"""The new formats: nothing is shown that its source does not carry. A quote must be in the article word for word and
attributed to the person; a figure must be printed in the article; a ranking row without a source is dropped; a lesson
whose statement is not in its source, or whose number has no evidence, is not rendered. No network, no Chrome."""
import json
import tempfile
import unittest
from datetime import date, datetime, timezone
from pathlib import Path
from unittest import mock

from aidaily import desk
from aidaily import templates as T
from aidaily.formats import fullbleed as FB
from aidaily.formats import lesson, numbers, quote, ranking, schedule
from aidaily.formats import sourcing as S

PHOTOS = Path(__file__).parent / "fixtures" / "render_baseline" / "photos"
ASSETS = {"logo": "", "backer": "", "ticker": None, "logos": [], "logo_names": [], "logo_meta": [], "kind": "scene",
          "credit": "Photo: Test Author, CC BY 4.0, via Wikimedia Commons", "file": "Test building.jpg", "alt": "",
          "photo": (PHOTOS / "wide.jpg").resolve().as_uri()}
_real_story_of = FB.story_of


def _with_photo(spec, headline):
    """The picker needs the network; the tests give every subject a fixture photo, as the desk's own picker would return it."""
    return dict(_real_story_of(spec, headline), _assets=dict(ASSETS))


def setUpModule():
    global _patch
    _patch = mock.patch.object(FB, "story_of", _with_photo)
    _patch.start()


def tearDownModule():
    _patch.stop()


MARTIN = ("France threatens to block 'Made in Europe' if Korea and Japan are included\n"
          "PARIS — France is ready to rally allies, French Industry Minister Sébastien Martin said Tuesday.\n"
          "“France is not in favor of this extension, France wants Europe to be Europe ... there is a principle of a blocking minority,” Martin said, when asked by POLITICO.\n"
          "“We can’t open the door to Korea one day, Japan the next, Turkey the day after tomorrow — and who knows what other country the day after that,” said Martin, who was briefing reporters.\n"
          "Another sentence of the article that has no quote at all in it, long enough to count.\n")
VOTER = ("Spain's Sanchez steps down after the election defeat\n"
         "Sanchez announced that he would step down as party leader on Sunday evening in Madrid.\n"
         "But 23-year-old Leire told the BBC she felt devastated.\n"
         "“In my view, hatred, violence, and lies have prevailed. Spain needs change, but this was not the change we needed,” she said.\n"
         "Feijoo said “respect is the only response” to Sanchez's resignation.\n"
         "“Spain is turning the page. Now we must only look to the past so we don't repeat it,” he wrote on X.\n")
MERZ = ("Merz urges Ukraine not to widen the war\n"
        "German Chancellor Friedrich Merz on Monday urged Ukraine not to widen the war against Russia, in Rome.\n"
        "Merz reiterated that Ukraine's fight against Russia's full-scale invasion was justified.\n"
        "“If Russia stops fighting, the war is over. If Ukraine stops fighting, Ukraine is over,” he said.\n")
POST = {"id": "2026-12-01-1324-2", "person": "Sébastien Martin", "urls": ["https://www.politico.eu/article/x/"],
        "sources": ["Politico Europe"], "created": "2026-12-01T13:24:00+00:00", "headlines": ["France warns it may block Made in Europe"]}


class Quote(unittest.TestCase):
    def test_a_quote_word_for_word_in_the_article_passes(self):
        q = "We can't open the door to Korea one day, Japan the next, Turkey the day after tomorrow - and who knows what other country the day after that"
        self.assertEqual(S.quote_problems(q, MARTIN, "Sébastien Martin"), [])

    def test_one_changed_word_fails(self):
        q = "We cannot open the door to Korea one day, Japan the next, Turkey the day after tomorrow - and who knows what other country the day after that"
        self.assertIn("the quote is not in the source text word for word", S.quote_problems(q, MARTIN, "Sébastien Martin"))

    def test_a_paraphrase_fails(self):
        self.assertTrue(S.quote_problems("France says it will not let Korea and Japan into the Made in Europe rules", MARTIN, "Sébastien Martin"))

    def test_two_passages_joined_by_an_ellipsis_fail(self):
        q = "France is not in favor of this extension, France wants Europe to be Europe ... there is a principle of a blocking minority"
        self.assertTrue(any("ellipsis" in p for p in S.quote_problems(q, MARTIN, "Sébastien Martin")))

    def test_a_long_quote_fails(self):
        q = " ".join(["word"] * 40)
        self.assertTrue(any("longer than" in p for p in S.quote_problems(q, "x " + q + ", said Martin.", "Martin")))

    def test_the_candidate_is_the_whole_unbroken_utterance(self):
        got = quote.candidates(MARTIN, "Sébastien Martin")
        self.assertEqual(len(got), 1)   # the ellipsis quote is out
        self.assertTrue(got[0][0].startswith("We can’t open the door"))
        self.assertIn(S.norm(got[0][0]), S.norm(MARTIN))   # the card shows the source's own characters

    def test_a_voters_words_are_not_the_persons(self):
        self.assertEqual(quote.candidates(VOTER, "Pedro Sánchez".replace("á", "a")), [])

    def test_another_speakers_words_in_a_story_about_the_person_are_not_the_persons(self):
        self.assertEqual(quote.candidates(VOTER, "Sanchez"), [])

    def test_he_said_counts_when_the_paragraph_before_opens_with_the_name(self):
        got = quote.candidates(MERZ, "Friedrich Merz")
        self.assertEqual(len(got), 1)

    def test_the_role_is_the_title_the_article_gives(self):
        self.assertEqual(S.role_from_text("Sébastien Martin", MARTIN), "French Industry Minister")
        self.assertEqual(S.role_from_text("Friedrich Merz", MERZ), "German Chancellor")

    def test_no_title_in_the_article_means_no_card(self):
        text = "A headline\nAnna Lee spoke.\n“We will build the new bridge before the end of the year,” Lee said.\n"
        with self.assertRaises(S.Unsourced):
            quote.make({**POST, "person": "Anna Lee"}, text)

    def test_make_builds_a_card_with_name_role_date_and_source(self):
        c = quote.make(POST, MARTIN)
        self.assertEqual((c["person"], c["role"], c["date"], c["publisher"]), ("Sébastien Martin", "French Industry Minister", "2026-12-01", "Politico Europe"))
        slides = dict(quote.build(c)["slides"])
        for part in ("Sébastien Martin", "French Industry Minister"):   # the cover names who said it
            self.assertIn(part, slides["quote"])
        for part in ("Sébastien Martin", "French Industry Minister"):
            self.assertIn(part, slides["context"])
        self.assertIn("Source: Politico Europe, 1 Dec 2026", quote.build(c)["caption"])   # where and when: the caption

    def test_a_story_without_a_person_gives_no_card(self):
        with self.assertRaises(S.Unsourced):
            quote.make({**POST, "person": ""}, MARTIN)

    def test_a_story_without_a_source_link_gives_no_card(self):
        with self.assertRaises(S.Unsourced):
            quote.make({**POST, "urls": []}, MARTIN)


ARTICLE = ("Astrobase raises money for rockets\n"
           "The startup has just raised $75 million in fresh funding to take on a hard problem in aerospace.\n"
           "The latest infusion brings the company’s total equity funding to $84 million, the company said.\n"
           "A person familiar with the matter said the round values the startup at close to $500 million post-investment.\n"
           "Astrobase says roughly 80% of the engine is 3D-printed, with most components built in-house.\n"
           "Argentina’s YPF moves ahead with US$24-billion LNG plant\n"
           "The price is above 300,000 yuan (S$58,000) according to the company in an interview.\n")


class Numbers(unittest.TestCase):
    def test_three_figures_each_printed_in_the_source(self):
        d = numbers.make(POST, ARTICLE)
        self.assertEqual([x["figure"] for x in d["figures"]], ["$75 million", "$84 million", "$500 million"])
        for x in d["figures"]:
            self.assertTrue(S.figure_in_text(x["figure"], ARTICLE))
            self.assertIn(x["clause"], ARTICLE)    # the line shown is the source's own, unchanged

    def test_a_figure_the_source_does_not_print_does_not_pass(self):
        self.assertFalse(S.figure_in_text("$750 million", ARTICLE))
        self.assertFalse(S.figure_in_text("$7 million", ARTICLE))   # part of a longer number
        self.assertTrue(S.figure_in_text("$75 million", ARTICLE))

    def test_headlines_related_links_and_conversions_are_not_findings(self):
        figs = [f for f, _, _ in numbers.candidates(ARTICLE)]
        self.assertNotIn("US$24-billion", figs)
        self.assertFalse(any("S$" in f for f in figs))

    def test_fewer_than_three_figures_means_no_card(self):
        with self.assertRaises(S.Unsourced):
            numbers.make(POST, "Title\nThe company raised $75 million in a round that closed on Monday afternoon.\nNothing else happened.\n")

    def test_the_card_names_the_source_and_prints_all_three_figures(self):
        built = numbers.build(numbers.make(POST, ARTICLE))
        for part in ("$75 million", "$84 million", "$500 million"):
            self.assertIn(part, dict(built["slides"])["figures"])
        self.assertIn("Source: Politico Europe", built["caption"])
        self.assertNotIn("Politico Europe", "".join(h for _, h in built["slides"]))


def src(pub="Reuters", d="2026-11-06", url="https://example.com/a"):
    return {"publisher": pub, "title": "t", "date": d, "url": url}


def row(name, num, source="x"):
    return {"name": name, "value_num": num, "value_text": f"${num}B", "note": "note", "source": src() if source == "x" else source}


DS = {"key": "t", "title": "A ranking", "kicker": "Ranking", "lead": "first", "read": "2026-12-01", "foot": "foot",
      "rows": [row("A", 5), row("B", 4), row("C", 3), row("D", 2)]}


class Ranking(unittest.TestCase):
    def test_every_row_with_a_source_is_kept_in_rank_order(self):
        self.assertEqual([r["name"] for r in ranking.rows_of(DS)], ["A", "B", "C", "D"])

    def test_a_row_without_a_source_is_dropped_and_too_few_rows_mean_no_ranking(self):
        ds = {**DS, "rows": DS["rows"][:3] + [row("D", 2, source=None)]}
        with self.assertRaises(S.Unsourced):
            ranking.build(ds)

    def test_a_source_needs_publisher_https_url_and_date(self):
        for bad in ({"publisher": "", "date": "2026-11-06", "url": "https://a.b"}, {"publisher": "R", "date": "", "url": "https://a.b"},
                    {"publisher": "R", "date": "2026-11-06", "url": "http://a.b"}, {"publisher": "R", "date": "soon", "url": "https://a.b"}):
            ds = {**DS, "rows": DS["rows"][:3] + [row("D", 2, source=bad)]}
            with self.assertRaises(S.Unsourced, msg=str(bad)):
                ranking.build(ds)

    def test_the_caption_names_every_rows_publisher_and_date(self):
        ds = {**DS, "rows": [row(n, v, src(f"Pub{n}", f"2026-11-0{v}")) for n, v in (("A", 5), ("B", 4), ("C", 3), ("D", 2))]}
        built = ranking.build(ds)
        self.assertEqual([n for n, _ in built["slides"]], ["cover", "list"])
        for n, v in (("A", 5), ("B", 4), ("C", 3), ("D", 2)):
            self.assertIn(f"{n}: Pub{n}, 2026-11-0{v}", built["caption"])

    def test_the_caption_lists_each_source_with_its_link(self):
        cap = ranking.build(DS)["caption"]
        self.assertIn("Source: Reuters", cap)
        self.assertIn("https://example.com/a", cap)

    def test_the_shipped_valuations_all_have_a_full_source_and_reported_ones_are_marked(self):
        ds = ranking.valuations()
        self.assertGreaterEqual(len(ranking.rows_of(ds)), ranking.MIN_ROWS)
        openai = next(r for r in ds["rows"] if r["name"] == "OpenAI")
        self.assertTrue(openai["reported"])
        built = ranking.build(ds)
        self.assertIn("reported", dict(built["slides"])["list"])

    def test_moves_use_the_publishers_readings_and_drop_a_stale_series(self):
        def series(end, a, b):
            d0 = date.fromisoformat(end).toordinal()
            return [[date.fromordinal(d0 - 31 + i).isoformat(), a if i < 15 else b] for i in range(32)]
        m = {"series": {"brent": series("2026-12-01", 100.0, 80.0), "wti": series("2026-11-01", 100.0, 80.0),
                        "eurusd": series("2026-12-01", 1.10, 1.21)}}
        got = ranking.moves(m, date(2026, 12, 1))
        names = [r["name"] for r in got["rows"]]
        self.assertEqual(names, ["Brent", "EUR/USD"])   # WTI ends a month ago: not "now"
        self.assertAlmostEqual(got["rows"][0]["delta"], -20.0, places=1)
        self.assertTrue(all(S.source_ok(r["source"]) for r in got["rows"]))


def fake(texts):
    return lambda url: texts.get(url, "")


LESSON = {"id": "l", "kind": "explainer", "title": "T", "lede": "L", "verified": "2026-12-01",
          "sources": {"a": {"publisher": "ECB", "title": "Page", "date": "2026-12-01", "url": "https://ecb.example/p"}},
          "slides": [{"heading": "Heading one", "body": "A fact in plain words.", "evidence": [{"source": "a", "quote": "The central bank charges interest."}]},
                     {"heading": "Heading two", "body": "A rate of 2.50 applies.", "evidence": [{"source": "a", "quote": "2026 16 Sep. 2.50 2.65"}]}]}
PAGE = "Intro\nThe central bank — charges interest.\nThe central bank charges interest.\n2026\n16 Sep.\n2.50\n2.65\n"
TODAY = date(2026, 12, 1)


def assert_no_photo_twice_in_a_row(case, slides):
    """The owner, 9 Dec 2026: one ECB photo on slides 2, 4 and 5 of an explainer. No two slides in a row show the same photo."""
    import re as _re
    srcs = [set(_re.findall(r'<img data-photo[^>]*?src="([^"]+)"', html)) for _, html in slides]
    for i in range(1, len(srcs)):
        case.assertFalse(srcs[i] & srcs[i - 1], f"slides {i} and {i + 1} show the same photo")


class Lesson(unittest.TestCase):
    def test_every_statement_found_in_its_source_passes(self):
        lesson.verify(LESSON, TODAY, fake({"https://ecb.example/p": PAGE}))

    def test_a_quote_the_source_no_longer_carries_fails(self):
        with self.assertRaises(S.Unsourced):
            lesson.verify(LESSON, TODAY, fake({"https://ecb.example/p": "A different page entirely."}))

    def test_a_number_without_evidence_fails(self):
        l = json.loads(json.dumps(LESSON))
        l["slides"][0]["body"] = "A fact about 7 things."
        with self.assertRaises(S.Unsourced):
            lesson.verify(l, TODAY, fake({"https://ecb.example/p": PAGE}))

    def test_a_slide_without_evidence_fails(self):
        l = json.loads(json.dumps(LESSON))
        l["slides"][0]["evidence"] = []
        with self.assertRaises(S.Unsourced):
            lesson.verify(l, TODAY, fake({"https://ecb.example/p": PAGE}))

    def test_a_source_that_cannot_be_read_stands_on_a_fresh_stamp_only(self):
        lesson.verify(LESSON, TODAY, fake({}))
        old = {**LESSON, "verified": "2026-09-01"}
        with self.assertRaises(S.Unsourced):
            lesson.verify(old, TODAY, fake({}))

    def test_a_source_without_a_date_fails(self):
        l = json.loads(json.dumps(LESSON))
        l["sources"]["a"]["date"] = ""
        with self.assertRaises(S.Unsourced):
            lesson.verify(l, TODAY, fake({"https://ecb.example/p": PAGE}))

    def test_the_shipped_lessons_are_complete_offline(self):
        for l in lesson.load():
            lesson.verify(l, TODAY, fake({}))      # numbers covered by evidence, every source dated, stamp fresh
            built = lesson.build(l, TODAY, fake({}))
            self.assertTrue(built["slides"][-1][0].startswith("step"))
            self.assertIn("Source: ", built["caption"])
            assert_no_photo_twice_in_a_row(self, built["slides"])

    def test_one_lesson_per_iso_week_in_file_order(self):
        ls = [{"kind": "guide", "id": str(i)} for i in range(3)]
        got = [lesson.pick("guide", date(2026, 12, 7) + (date(2026, 12, 14) - date(2026, 12, 7)) * k, ls)["id"] for k in range(3)]
        self.assertEqual(len(set(got)), 3)


class Schedule(unittest.TestCase):
    def at(self, y, m, d, h, mi=0):
        return datetime(y, m, d, h, mi, tzinfo=timezone.utc)

    def test_the_quote_card_ships_off_and_the_switches_are_booleans(self):
        # quote cards reuse a source's sentences: off until the quotation-rights check; the other four were turned on 2 Dec 2026
        cfg = json.loads((Path(desk.__file__).resolve().parent.parent / "desk.json").read_text())["growth"]
        for name in schedule.SWITCH.values():
            self.assertIsInstance(cfg[name], bool)
        self.assertIs(cfg["format_quote"], False)

    def test_nothing_is_due_with_the_switches_off(self):
        self.assertIsNone(schedule.due(self.at(2026, 12, 1, 17, 5))[0])

    def test_the_planned_format_is_due_inside_its_window_only(self):
        with mock.patch.dict(desk.CONFIG["growth"], {"format_quote": True}), mock.patch.object(desk, "QUEUE", Path(tempfile.mkdtemp())):
            self.assertEqual(schedule.due(self.at(2026, 12, 1, 17, 5))[0], "quote")         # Tuesday 17:00 + 3 h
            self.assertIsNone(schedule.due(self.at(2026, 12, 1, 16, 59))[0])
            self.assertIsNone(schedule.due(self.at(2026, 12, 1, 20, 1))[0])
            self.assertIsNone(schedule.due(self.at(2026, 12, 2, 17, 5))[0])                  # Wednesday plans the explainer

    def test_an_already_queued_format_is_not_due_again(self):
        q = Path(tempfile.mkdtemp())
        t = self.at(2026, 12, 1, 17, 5)
        (q / schedule.pid(t, "quote")).mkdir()
        (q / schedule.pid(t, "quote") / "post.json").write_text("{}")
        with mock.patch.dict(desk.CONFIG["growth"], {"format_quote": True}), mock.patch.object(desk, "QUEUE", q):
            self.assertIsNone(schedule.due(t)[0])

    def test_at_most_one_format_a_day_and_six_a_week(self):
        self.assertEqual(sorted(schedule.PLAN), [0, 1, 2, 3, 4, 5])
        self.assertEqual(sorted(v[0] for v in schedule.PLAN.values()), sorted(["ranking", "ranking", "quote", "numbers", "explainer", "guide"]))

    def guards(self, queued=(), cap=10, published=0, feed=1, cooling=None, last=None):
        t = self.at(2026, 12, 1, 17, 5)
        stack = [mock.patch.object(desk, "paused", return_value=False), mock.patch.object(desk, "cooldown_until", return_value=cooling),
                 mock.patch.object(desk, "posts", return_value=[(p, None) for p in queued]), mock.patch.object(desk, "daily_cap", return_value=cap),
                 mock.patch.object(desk, "published_last_24h", return_value=published), mock.patch.object(desk, "feed_room", return_value=feed),
                 mock.patch.object(desk, "_last_slot", return_value=last)]
        for s in stack:
            s.start()
            self.addCleanup(s.stop)
        return t

    def test_breaking_news_in_the_queue_keeps_the_slot(self):
        t = self.guards(queued=[{"status": "queued", "score": 14.5, "kind": ""}])
        self.assertIsNone(schedule.room(t, "x")[0])

    def test_a_format_never_takes_the_last_places_of_the_cap(self):
        t = self.guards(cap=10, published=9)
        self.assertIsNone(schedule.room(t, "x")[0])

    def test_a_taken_feed_slot_or_a_cooldown_blocks_it(self):
        self.assertIsNone(schedule.room(self.guards(feed=0), "x")[0])

    def test_with_room_it_is_scheduled(self):
        t = self.guards()
        self.assertEqual(schedule.room(t, "x")[0], t)

    def test_queue_writes_a_data_post_that_passes_the_desk_audit_and_a_failed_check_writes_nothing(self):
        q, s = Path(tempfile.mkdtemp()), Path(tempfile.mkdtemp())
        t = self.guards()
        built = ranking.build(DS)
        with mock.patch.object(desk, "QUEUE", q), mock.patch.object(desk, "STATE", s), mock.patch.object(schedule, "content", return_value=(built, [])):
            path = schedule.queue("ranking", t, render=False)
            post = json.loads(path.read_text())
            self.assertEqual((post["kind"], post["format"], post["status"], post["tier"]), ("data", "ranking", "queued", "instagram"))
            self.assertEqual(desk.audit(post), [])
            self.assertEqual(post["cards"], ["cover.jpg", "list.jpg"])
        with mock.patch.object(desk, "QUEUE", q), mock.patch.object(desk, "STATE", s), mock.patch.object(schedule, "content", side_effect=S.Unsourced("no source")):
            self.assertIsNone(schedule.queue("quote", t, render=False))
            self.assertFalse((q / schedule.pid(t, "quote")).exists())

    def test_a_reserved_or_unreadable_source_gives_no_quote(self):
        t = self.at(2026, 12, 1, 17, 5)
        p = {**POST, "status": "published", "created": t.isoformat()}
        with mock.patch.object(desk, "posts", return_value=[(p, None)]), mock.patch.object(desk, "social_allowed", return_value=True), \
                mock.patch.object(desk, "STATE", Path(tempfile.mkdtemp())):
            with self.assertRaises(S.Unsourced):
                schedule._from_story(t, "quote", quote.make, fetch=lambda u: "")

    def test_a_story_is_quoted_once(self):
        t = self.at(2026, 12, 1, 17, 5)
        p = {**POST, "status": "published", "created": t.isoformat()}
        st = Path(tempfile.mkdtemp())
        (st / "formats.json").write_text(json.dumps({"used": {"quote": [p["id"]]}}))
        with mock.patch.object(desk, "posts", return_value=[(p, None)]), mock.patch.object(desk, "social_allowed", return_value=True), \
                mock.patch.object(desk, "STATE", st):
            with self.assertRaises(S.Unsourced):
                schedule._from_story(t, "quote", quote.make, fetch=lambda u: MARTIN)


class FullBleed(unittest.TestCase):
    """The weekly carousels are photo-led in the system of the feed covers and the stories: the cover carries its subject's
    photo, the inner slides another photo of it or none (never the photo of the slide before, 9 Dec 2026), and the foot keeps
    the desk's 72 px margin."""

    def test_a_slide_with_a_photo_carries_its_credit_and_one_without_carries_none(self):
        for name, html in ranking.build(DS)["slides"]:
            has = "<img data-photo" in html
            self.assertEqual("Archive photo from before this event" in html, has, name)
            self.assertEqual("Test Author" in html, has, name)
        self.assertIn("<img data-photo", dict(ranking.build(DS)["slides"])["cover"])

    def test_the_cover_is_the_feed_cover_with_the_format_in_its_label(self):
        cover = dict(ranking.build(DS)["slides"])["cover"]
        self.assertIn("data-lockup", cover)
        self.assertIn("Ranking \u00b7 ", cover)
        self.assertIn("boardread.", cover)
        self.assertIn("boardread.news", cover)

    def test_no_slide_is_text_on_a_flat_plate_and_none_carries_an_accent_or_a_newsroom_count(self):
        for name, html in ranking.build(DS)["slides"]:
            self.assertNotIn("Reported by", html, name)
            self.assertNotRegex(html.lower(), r"#(?:ffc|fd0|f5c|ffb|e8b)", name)   # the yellows of the rejected posts
            self.assertNotIn('class="tab"', html, name)                           # the wordmark's black tab of the old design

    def test_the_foot_row_stands_72_px_from_the_bottom(self):
        _, html = dict(ranking.build(DS)["slides"]).popitem()
        self.assertIn(f"bottom:{FB.MB}px", html)
        self.assertEqual(FB.MB, 72)
        self.assertEqual(FB.MX, 72)

    def test_a_subject_without_a_licensed_photo_is_not_rendered(self):
        with mock.patch.object(FB, "story_of", lambda spec, headline: {"headline": headline, "_assets": {**ASSETS, "photo": "", "file": ""}}):
            with self.assertRaises(S.Unsourced):
                ranking.build(DS)
            with self.assertRaises(FB.NoPhoto):
                FB.pick({"venue": "Nowhere"}, "h", "l")

    def test_a_photo_that_may_not_be_covered_is_not_used_full_bleed(self):
        with mock.patch.object(FB.cards, "framing", return_value="window"):
            with self.assertRaises(FB.NoPhoto):
                FB.pick({"venue": "Somewhere"}, "h", "l")

    def test_the_first_subject_with_a_photo_wins(self):
        calls = []

        def story_of(spec, headline):
            calls.append(spec["venue"])
            return dict(_real_story_of(spec, headline), _assets=dict(ASSETS, photo="" if spec["venue"] == "A" else ASSETS["photo"]))
        with mock.patch.object(FB, "story_of", story_of):
            story, a = FB.pick([{"venue": "A"}, {"venue": "B"}], "h", "Label")
        self.assertEqual(calls, ["A", "B"])
        self.assertEqual(story["cover_label"], "Label")

    def test_a_portrait_cover_gives_way_to_a_place_on_the_inner_slides(self):
        person = ({"headline": "h"}, dict(ASSETS, kind="person"))
        got = FB.inner_pic({"person": "A B", "venue": "Parliament"}, "h", "Quote", person)
        self.assertEqual(got[1]["kind"], "scene")
        self.assertIs(FB.inner_pic({"person": "A B"}, "h", "Quote", person), person)

    def test_with_one_photo_only_the_cover_carries_it(self):
        pic = ({"headline": "h"}, dict(ASSETS, file="a.jpg"))
        with mock.patch.object(FB, "pick", side_effect=FB.NoPhoto("none")):
            got = FB.photos({"venue": "ECB"}, "h", "l", pic, 7)
        self.assertIs(got[0], pic)
        self.assertTrue(all(a is None for _, a in got[1:]))
        self.assertTrue(FB.no_repeat(got))
        html = FB.stage(*got[1], FB.head("Heading", 60), "Explainer \u00b7 1 of 5", spread=True)
        self.assertNotIn("<img data-photo", html)

    def test_other_photos_take_turns_and_never_stand_side_by_side(self):
        pic = ({"headline": "h"}, dict(ASSETS, file="a.jpg"))
        other = ({"headline": "h"}, dict(ASSETS, file="b.jpg"))
        with mock.patch.object(FB, "pick", return_value=other):
            got = FB.photos({"venue": "ECB"}, "h", "l", pic, 7)
        self.assertEqual([a["file"] for _, a in got], ["a.jpg", "b.jpg"] * 3 + ["a.jpg"])
        self.assertTrue(FB.no_repeat(got))
        self.assertFalse(FB.no_repeat([pic, pic]))

    def test_every_carousel_format_keeps_its_photos_apart(self):
        built = ranking.build(DS)
        assert_no_photo_twice_in_a_row(self, built["slides"])

    def test_lessons_name_the_institution_they_explain(self):
        self.assertEqual(lesson.subject({"title": "How an ECB rate decision reaches you"})["venue"], "European Central Bank")
        self.assertIn("Securities", lesson.subject({"title": "How to read a 10-K"})[0]["venue"])

    def test_an_agencys_building_photo_is_not_taken_for_a_portrait(self):
        from aidaily import relevance as R
        for t in ("United States Securities and Exchange Commission headquarters and the Station Place building",
                  "SEC Headquarters Station Place exterior in Washington",
                  "Securities and Exchange Commission office building at 100 F Street"):
            self.assertFalse(R._person_title(t, "place"), t)
        # the picker's own place photo of the agency, filed under the venue's category, with no building word in its title
        self.assertFalse(R._person_title("United States Securities and Exchange Commission (SEC) (55266859043)", "place"))
        self.assertTrue(R._agency_file("United States Securities and Exchange Commission (SEC) (55266859043)", "place"))

    def test_a_person_named_beside_an_agency_still_reads_as_a_portrait(self):
        from aidaily import relevance as R
        for t in ("Chair Gary Gensler at the Securities and Exchange Commission office building",
                  "Commissioner Hester Peirce at the Securities and Exchange Commission headquarters",
                  "SEC Commissioner Hester Peirce at the Commission headquarters",
                  "Gary Gensler at the Securities and Exchange Commission headquarters"):
            self.assertTrue(R._person_title(t, "place"), t)
        self.assertFalse(R._agency_file("SEC Commissioner Hester Peirce official portrait", "place"))
        self.assertFalse(R._agency_file("Securities and Exchange Commission headquarters Gary Gensler", "place"))
        # without a venue resolution and without a place word an agency name alone is not enough
        self.assertTrue(R._person_title("United States Securities and Exchange Commission (SEC) (55266859043)", "company"))

    def test_the_moves_ranking_shows_the_exchange_where_the_benchmark_trades_before_the_department_of_energy(self):
        rows = [{"source": {"publisher": "U.S. Energy Information Administration"}}]
        venues = [x["venue"] for x in ranking.subjects({"rows": []}, rows)]
        self.assertEqual(venues, ["New York Mercantile Exchange", "Forrestal Building"])

    def test_the_slides_pass_the_visual_gate(self):
        """Needs Chrome: the foot is measured at 72 px from the edge and no text lies on a face or runs into the margin."""
        from aidaily import render as R
        from aidaily.formats import render as FR
        if not Path(R.CHROME).exists() and not __import__("shutil").which("google-chrome"):
            self.skipTest("no Chrome")
        files, held = FR.render(ranking.build(DS), tempfile.mkdtemp())
        self.assertEqual(held, [])
        self.assertEqual(len(files), 2)


if __name__ == "__main__":
    unittest.main()
