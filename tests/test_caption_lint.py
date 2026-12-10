"""The caption lint (aidaily/captionlint.py), WP11a. Every case is a post of the queue of 26 Nov to 2 Dec 2026 (the id is in the
comment): the accent-stripped tag of 1741-1, the 22-character tag of 2011-1, the "covers Hyundai" ask of 0906-1, the ask under
Warren Buffett's tribute (0825-1), the one-tag captions, the old "Boardread" spelling of 1028-1."""
import unittest
from unittest import mock

import json

from aidaily import captionlint as CL, desk, platforms
from test_desk import FakeIG, Tmp

AI = "Written by AI from named newsrooms."


def setUp_growth(case):
    p = mock.patch.dict(desk.CONFIG["growth"], {"keyword_caption": True, "caption_ai_line": True, "threads_question": False,
                                                 "threads_reply_line": False, "send_prompt": True})
    p.start()
    case.addCleanup(p.stop)


def post(**kw):
    base = {"id": "2026-12-01-0000-1", "headlines": ["Headline"], "dek": "", "body": "", "topic": "Business", "company": "", "person": "",
            "orgs": [], "ticker": None, "logo_names": [], "status": "queued", "caption": ""}
    base.update(kw)
    return base


def cap(*blocks):
    return "\n\n".join(blocks)


# 2026-11-29-1741-1: published with the accent dropped from the tag
SANCHEZ = post(id="2026-11-29-1741-1", topic="Politics", person="Pedro Sánchez",
               headlines=["Spain's election turnout reaches a record 67.7% at 6 p.m. local time"],
               dek="Spanish voters are giving their verdict on Prime Minister Pedro Sánchez in a general election on Sunday.",
               caption=cap("Spain's election turnout reaches a record 67.7% at 6 p.m. local time", "Pedro Sánchez · Politics",
                           "Polls close two hours later.", "Reported by France 24; Politico Europe.",
                           "Send this to a colleague who follows policy.", "#politics #pedrosnchez #elections", AI))
# 2026-12-01-2011-1: a 21-character tag
L3 = post(id="2026-12-01-2011-1", topic="Tech", company="L3Harris Technologies", person="Bryan Bedford",
          headlines=["FAA chief says bad router installation caused Nov. 13 nationwide ground stop"],
          dek="L3Harris Technologies, which maintains the system, said Monday that an incompatibility overwhelmed the network.",
          caption=cap("FAA chief says bad router installation caused Nov. 13 nationwide ground stop",
                      "L3Harris Technologies, Bryan Bedford · Tech", "L3Harris Technologies said Monday.", "Reported by CNBC.",
                      "Send this to a colleague who follows tech.", "#tech #l3harristechnologies", AI))
# 2026-12-02-0825-1: one tag, and an ask under a tribute that names no death
BUFFETT = post(id="2026-12-02-0825-1", topic="Business", company="Berkshire Hathaway", person="Warren Buffett", orgs=["Berkshire Hathaway"],
               headlines=["Business leaders pay tribute to Warren Buffett"],
               dek="Bill Gates, Tim Cook, Jamie Dimon and Melinda French Gates remember his investment wisdom, generosity and humility.",
               body="The tributes describe the lasting personal impact he had on people who knew him.",
               share_for="if you hold Berkshire Hathaway or follow investing",
               caption=cap("Business leaders pay tribute to Warren Buffett", "Berkshire Hathaway",
                           "Bill Gates, Tim Cook, Jamie Dimon and Melinda French Gates remember his investment wisdom.",
                           "Reported by Mint; Fortune.", "Send this on if you hold Berkshire Hathaway or follow investing.", "#buffett", AI))
# 2026-11-29-0906-1: "covers Hyundai" on a port story
HYUNDAI = post(id="2026-11-29-0906-1", topic="Business", company="Hyundai",
               headlines=["Louisiana port authority resumes $400 million financing for Hyundai-Posco mill"],
               dek="The $5.8 billion electric arc furnace project is meant to start commercial operations by 2029.",
               caption=cap("Louisiana port authority resumes $400 million financing for Hyundai-Posco mill", "Hyundai · Business",
                           "The $5.8 billion project is meant to start commercial operations by 2029.", "Reported by The Korea Herald.",
                           "Send this to a colleague who covers Hyundai.", "#business #hyundai", AI))
# 2026-11-30-1028-1: the brand spelled "Boardread" in a lane line
MORGAN = post(id="2026-11-30-1028-1", topic="Markets", company="Morgan Stanley", person="Michael Wilson", lane="Markets",
              ticker={"exchange": "NYSE", "symbol": "MS"}, logo_names=["Morgan Stanley"],
              headlines=["Morgan Stanley's Wilson says investors should buy US stocks now"],
              dek="Morgan Stanley strategists see a rally because the Fed is unlikely to raise rates by as much as markets expect.",
              caption=cap("Morgan Stanley's Wilson says investors should buy US stocks now",
                          "Morgan Stanley (NYSE: MS), Michael Wilson · Markets", "Strategists see a rally.", "Reported by Bloomberg.",
                          "Boardread · Markets", "#markets #morganstanley", AI))


def setUpModule():
    gate = mock.patch.dict(desk.CONFIG["growth"], {"qa_gate": False})   # no post here carries a verdict; the gate has tests/test_qa.py
    gate.start()
    unittest.addModuleCleanup(gate.stop)


class Tags(unittest.TestCase):
    def setUp(self):
        setUp_growth(self)

    def test_accent_stripped_tag_is_mangled_and_mended_to_the_folded_name(self):
        self.assertTrue(any("#pedrosnchez is mangled" in x for x in CL.problems(SANCHEZ)))
        text, fixes = CL.repair(SANCHEZ)
        self.assertIn("#pedrosanchez", text)
        self.assertNotIn("#pedrosnchez", text)
        self.assertEqual(CL.problems(SANCHEZ, text), [])

    def test_a_tag_over_18_characters_is_dropped_and_the_short_name_stands_in(self):
        self.assertTrue(any("#l3harristechnologies is 21" in x for x in CL.problems(L3)))
        text, _ = CL.repair(L3)
        self.assertNotIn("#l3harristechnologies", text)
        self.assertIn("#l3harris", text)
        self.assertEqual(CL.problems(L3, text), [])

    def test_a_caption_with_one_tag_gets_three_from_its_own_story(self):
        self.assertIn("1 hashtags, not 3 to 5", CL.problems(BUFFETT))
        text, _ = CL.repair(BUFFETT)
        found = CL.tags(text)
        self.assertEqual(found[0], "#buffett")
        self.assertTrue(3 <= len(found) <= 5 and all(len(t) <= 18 for t in found), found)

    def test_more_than_five_and_repeated_tags_are_cut(self):
        p = post(headlines=["Stocks edge higher"], caption=cap("Stocks edge higher", "#a1 #b2 #c3 #d4 #e5 #f6 #A1", AI), topic="Markets")
        text, _ = CL.repair(p)
        self.assertEqual(len(CL.tags(text)), 5)
        self.assertEqual(len({t.lower() for t in CL.tags(text)}), 5)

    def test_caption_without_any_tag_gets_a_tag_line_above_the_ai_line(self):
        p = post(headlines=["Stocks edge higher as yields ease"], topic="Markets", caption=cap("Stocks edge higher as yields ease", "Body.", AI))
        text, _ = CL.repair(p)
        self.assertEqual(text.splitlines()[-1], AI)
        self.assertEqual(text.splitlines()[-3][:1], "#")
        self.assertEqual(CL.problems(p, text), [])

    def test_the_writer_gives_three_to_five_tags_none_over_18_for_every_topic(self):
        for topic in desk.CONFIG["topic_tags"]:
            for s in ({"topic": topic}, {"topic": topic, "company": "L3Harris Technologies", "person": "Pedro Sánchez"},
                      {"topic": topic, "company": "Palestinian Authority", "orgs": ["World Economic Forum"]}):
                got = desk.hashtags({"headline": "Pedro Sánchez and L3Harris Technologies, World Economic Forum on tariffs"}, s)
                self.assertTrue(desk.TAGS_MIN <= len(got) <= desk.TAGS_MAX, (topic, got))
                self.assertTrue(all(len(t) <= 18 for t in got), got)
                self.assertEqual(len(set(got)), len(got))
        self.assertEqual(desk.hashtags({"headline": "Pedro Sánchez wins"}, {"topic": "Politics", "person": "Pedro Sánchez"})[0], "#sanchez")  # not #snchez

    def test_the_topic_forms_are_all_short_enough(self):
        for table in (desk.TOPIC_ALT, desk.TOPIC_THIRD, desk.CONFIG["topic_tags"]):
            for t in table.values():
                self.assertLessEqual(len(t), 18, t)


class Asks(unittest.TestCase):
    def setUp(self):
        setUp_growth(self)

    def test_covers_template_is_dropped_never_reworded(self):
        self.assertTrue(any("covers Hyundai" in x for x in CL.problems(HYUNDAI)))
        text, fixes = CL.repair(HYUNDAI)
        self.assertNotIn("Send this", text)
        self.assertNotIn("covers", text)
        self.assertIn("Written by AI", text)

    def test_no_ask_under_a_tribute_that_names_no_death(self):
        # 2026-12-02-0825-1: "Send this on if you hold Berkshire Hathaway" under tributes to Warren Buffett
        self.assertTrue(desk.no_ask(BUFFETT["headlines"][0], BUFFETT["dek"]))
        self.assertTrue(desk.solemn(BUFFETT))
        self.assertTrue(any("is not this story's own" in x for x in CL.problems(BUFFETT)))
        text, _ = CL.repair(BUFFETT)
        self.assertNotIn("Send this", text)
        self.assertEqual(desk.send_line({"headline": BUFFETT["headlines"][0]}, {"dek": BUFFETT["dek"], "topic": "Business",
                                                                                 "share_for": BUFFETT["share_for"]}), "")

    def test_the_writer_writes_no_ask_for_a_tribute(self):
        m = {"headline": BUFFETT["headlines"][0], "source": "Mint", "url": "https://x"}
        s = {**CL.view(BUFFETT), "linkedin_post": BUFFETT["body"], "outlets": ["Mint"]}
        self.assertNotIn("Send this", desk.caption(m, s))

    def test_a_writers_reason_that_passes_stays(self):
        p = post(id="2026-12-02-0750-1", topic="Business", company="Gold Fields", headlines=["Gold Fields raises the cash part of its bid for Northern Star Resources"],
                 dek="The revised offer values the miner at $25.23 billion.", share_for="if you hold Northern Star or Gold Fields shares",
                 caption=cap("Gold Fields raises the cash part of its bid for Northern Star Resources", "Gold Fields · Business", "Body.",
                             "Send this on if you hold Northern Star or Gold Fields shares.", "#goldfields #business #companies", AI))
        self.assertEqual(CL.problems(p), [])

    def test_a_section_line_belongs_to_its_own_section(self):
        # three Sport posts carried "Send this to a colleague who follows markets" (2026-11-28); since 8 Dec 2026 no generic ask is
        # written at all, only the old team lines under their own section and the old closing line stay recognised
        for line, topic, ok in (("Send this to a colleague who follows markets.", "Markets", False),
                                ("Send this to a colleague who follows markets.", "Sport", False),
                                ("Send this to whoever on your team watches the markets.", "Markets", True),
                                ("Send this to whoever on your team watches the markets.", "Sport", False),
                                ("Follow for the news that moves business.", "Sport", True),
                                ("Follow for business news.", "Sport", False),
                                ("Send this to a colleague who tracks the economy.", "Sport", False)):
            self.assertEqual(CL.ask_ok(post(topic=topic, headlines=["Stocks edge higher"]), line), ok, (line, topic))

    def test_an_old_company_ask_is_never_valid(self):
        for line in ("Send this to whoever on your team covers Macy's.", "Send this to a colleague who covers Vox."):
            self.assertFalse(CL.ask_ok(post(topic="Politics", company="Vox", headlines=["Vox likely to win"]), line))


class Lines(unittest.TestCase):
    def setUp(self):
        setUp_growth(self)

    def test_brand_spelling_and_lane_row(self):
        self.assertTrue(any("'Boardread'" in x for x in CL.problems(MORGAN)))
        text, _ = CL.repair(MORGAN)
        self.assertIn("BoardRead · Markets", text)
        self.assertNotIn("Boardread", text)
        self.assertEqual(CL.problems(MORGAN, text), [])

    def test_a_lane_row_without_a_lane_is_stray_and_dropped(self):
        p = dict(MORGAN, lane=None)
        self.assertTrue(any("stray brand line" in x for x in CL.problems(p)))
        self.assertNotIn("BoardRead", CL.repair(p)[0])

    def test_addresses_and_handles_are_not_misspellings(self):
        for text in ("Sources: https://boardread.news/s/x", "Follow @boardread", "boardread.news"):
            self.assertEqual(CL._BRAND.findall(text), [], text)
        self.assertEqual(CL._BRAND.findall("Written by BoardRead"), ["BoardRead"])
        self.assertEqual(CL._BRAND.findall("on Board Read today"), ["Board Read"])

    def test_the_name_and_topic_line_is_always_there(self):
        # 0959-3 "Andy Burnham" and 2011-1 "Bryan Bedford" had no topic, 0750-1 had no line (audit IGC-10)
        p = post(id="2026-12-02-0750-1", topic="Business", company="Gold Fields", headlines=["Gold Fields raises the cash part of its bid"],
                 caption=cap("Gold Fields raises the cash part of its bid", "Body.", "#goldfields #business #companies", AI))
        self.assertIn("no 'Gold Fields · Business' line under the headline", CL.problems(p))
        text, _ = CL.repair(p)
        self.assertEqual(text.splitlines()[:3], ["Gold Fields raises the cash part of its bid", "", "Gold Fields · Business"])
        q = dict(p, person="Andy Burnham", caption=cap("Gold Fields raises the cash part of its bid", "Andy Burnham", "Body.", "#a1 #b2 #c3", AI))
        text, _ = CL.repair(q)
        self.assertEqual(text.splitlines()[2], "Gold Fields, Andy Burnham · Business")
        self.assertEqual(text.count("Andy Burnham"), 1)

    def test_a_story_that_names_nobody_needs_no_line(self):
        p = post(topic="Markets", headlines=["Stocks edge higher as yields ease"],
                 caption=cap("Stocks edge higher as yields ease", "Body.", "#markets #investing #stockmarket", AI))
        self.assertEqual(CL.problems(p), [])

    def test_the_ai_line_comes_last_and_is_added_when_missing(self):
        p = post(topic="Markets", headlines=["Stocks edge higher as yields ease"], caption=cap("Stocks edge higher as yields ease", "Body.", "#markets #investing #stockmarket"))
        self.assertIn("the AI line is not the last line", CL.problems(p))
        self.assertEqual(CL.repair(p)[0].splitlines()[-1], AI)
        with mock.patch.dict(desk.CONFIG["growth"], {"caption_ai_line": False}):
            self.assertEqual(CL.problems(p), [])

    def test_repair_is_idempotent_and_leaves_a_clean_caption_alone(self):
        for p in (SANCHEZ, L3, BUFFETT, HYUNDAI, MORGAN):
            once, _ = CL.repair(p)
            self.assertEqual(CL.repair(p, once), (once, []), p["id"])
        clean = CL.repair(L3)[0]
        self.assertEqual(CL.repair(dict(L3, caption=clean)), (clean, []))

    def test_other_kinds_get_only_the_universal_checks(self):
        chart = post(kind="data", headlines=["Chart"], caption="Chart of yields\n\nSource: ECB\n\nChart drawn and written by AI from the series named above.")
        self.assertEqual(CL.problems(chart), [])
        self.assertEqual(CL.problems(dict(chart, caption=chart["caption"].replace("ECB", "ECB Boardread"))), ["brand spelled 'Boardread'"])

    def test_a_feed_post_with_no_caption_is_a_problem_a_chart_post_is_not(self):
        self.assertEqual(CL.problems(post(caption="")), ["no caption"])
        self.assertEqual(CL.problems(post(caption="", kind="data")), [])


class WriterPassesItsOwnLint(unittest.TestCase):
    def setUp(self):
        setUp_growth(self)

    def test_the_writers_captions_pass_on_the_audits_cases(self):
        import importlib.util
        from pathlib import Path
        spec = importlib.util.spec_from_file_location("e_gates_recovery", Path(desk.HERE) / "scripts" / "scorecard_checks" / "e_gates_recovery.py")
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        self.assertEqual(mod._lint_probe(desk, CL), [])


class Payloads(unittest.TestCase):
    def setUp(self):
        setUp_growth(self)
        self.p = dict(BUFFETT, id="2026-12-02-0825-1", headlines=["Stocks edge higher as yields ease"], dek="Yields eased on Tuesday.", topic="Markets",
                      company="", person="", orgs=[], share_for="", score=9.5, cards=["card.jpg"])

    def test_every_platform_text_the_desk_composes_carries_the_ai_line_but_bluesky_label(self):
        for name in platforms.NAMES:
            self.assertEqual(platforms.payload_problems(self.p, name), [], name)

    def test_a_text_without_the_ai_line_fails_and_bluesky_is_exempt(self):
        self.assertEqual(CL.payload_problems(self.p, "threads", "Stocks edge higher"), ["no AI line"])
        self.assertEqual(CL.payload_problems(self.p, "bluesky", "Stocks edge higher"), [])
        self.assertEqual(CL.payload_problems(self.p, "telegram", f"<b>Stocks</b>\n{AI}"), [])

    def test_mangled_long_tags_brand_and_asks_fail_in_a_payload(self):
        out = CL.payload_problems(dict(SANCHEZ), "threads", f"Pedro Sánchez #pedrosnchez #l3harristechnologies Boardread\nSend this to a colleague who covers Vox.\n{AI}")
        self.assertEqual(len(out), 4, out)

    def test_cross_post_sends_nothing_that_fails_the_lint(self):
        sent = []
        client = mock.Mock()
        client.post.side_effect = lambda p: sent.append(p) or {"id": "1", "url": "u"}
        del client.find
        p = dict(self.p, status="published", published="2026-12-02T08:00:00+00:00")
        with mock.patch.dict(desk.CONFIG["platforms"], {"threads": True}), mock.patch.object(desk, "social_allowed", return_value=True), \
                mock.patch.object(desk, "platform_skip", return_value=""), mock.patch.object(desk, "platform_cooldown", return_value=None), \
                mock.patch.object(desk, "_save"), mock.patch.object(platforms, "payload_problems", return_value=["no AI line"]):
            desk.cross_post(p, "x", factories={"threads": lambda: client}, names=["threads"])
        self.assertEqual(sent, [])
        self.assertNotIn("threads", p.get("platforms", {}))


class ThreadsQuestion(unittest.TestCase):
    def setUp(self):
        setUp_growth(self)
        g = mock.patch.dict(desk.CONFIG["growth"], {"threads_question": True})
        g.start()
        self.addCleanup(g.stop)

    def p(self, topic, **kw):
        for i in range(40):  # the question goes on every second post, by a hash of the id
            q = post(**{"id": f"2026-12-01-{i:04d}-1", "topic": topic, "headlines": ["Stocks edge higher"], **kw})
            if platforms.zlib.crc32(q["id"].encode()) % 2 == 0:
                return q

    def test_the_garbled_lines_of_pc06_never_go_out(self):
        # desk.json: Politics and World "What should the next report on this answer?" went out on 6 of 27 Threads posts
        for topic in ("Politics", "World"):
            self.assertEqual(platforms.threads_question(self.p(topic)), "")

    def test_every_configured_question_is_either_reviewed_or_withheld(self):
        for topic, line in desk.CONFIG["threads_questions"].items():
            got = platforms.threads_question(self.p(topic))
            self.assertIn(got, ("", line))
            self.assertEqual(got == line, CL.question_ok(line), (topic, line))
        self.assertTrue(all(q.endswith("?") for q in CL.QUESTIONS_OK))

    def test_no_question_under_a_death_or_a_tribute(self):
        self.assertEqual(platforms.threads_question(self.p("Markets", headlines=["Warren Buffett dies at 96"])), "")
        q = self.p("Business")
        q["headlines"] = ["Business leaders pay tribute to Warren Buffett"]
        self.assertEqual(platforms.threads_question(q), "")
        q["headlines"] = ["Stocks edge higher"]
        self.assertEqual(platforms.threads_question(q), "Does your own company see the same thing?")


class ThreadsReplyRetry(unittest.TestCase):
    """PC-09: 2026-11-30-0843-2 has threads reply_error HTTP 400 subcode 4279047 'invalid link attachment' and no reply."""

    def setUp(self):
        setUp_growth(self)
        from datetime import datetime, timezone
        self.now = datetime(2026, 12, 2, 12, tzinfo=timezone.utc)
        n = mock.patch.object(desk, "now", return_value=self.now)
        n.start()
        self.addCleanup(n.stop)
        s = mock.patch.object(desk, "social_allowed", return_value=True)
        s.start()
        self.addCleanup(s.stop)
        self.saved = []
        sv = mock.patch.object(desk, "_save", lambda path, post: self.saved.append(dict(post)))
        sv.start()
        self.addCleanup(sv.stop)
        self.post = post(id="2026-11-30-0843-2", headlines=["Amazon announces AI word processor and spreadsheet apps to rival Microsoft"],
                         status="published", published="2026-12-01T09:00:00+00:00", sources=["Reuters"],
                         platforms={"threads": {"id": "18000", "url": "u", "reply_error": "HTTP 400: {subcode 4279047 invalid link attachment}"}})
        self.client = mock.Mock()
        self.client.reply.return_value = {"id": "r1"}

    def run_it(self, post=None):
        with mock.patch.object(desk, "posts", return_value=[(post or self.post, "x")]), mock.patch("builtins.print"), \
                mock.patch("aidaily.outlets.newsrooms", return_value=["Reuters"]):
            return desk.retry_threads_replies({"threads": lambda: self.client})

    def test_a_refused_reply_is_sent_once_as_plain_text(self):
        self.assertEqual(self.run_it(), 1)
        to, text = self.client.reply.call_args.args
        self.assertEqual(to, "18000")
        self.assertTrue(text.startswith("Sources: Reuters."), text)
        slot = self.post["platforms"]["threads"]
        self.assertEqual((slot["reply"], slot["reply_plain"], slot["reply_retries"]), ({"id": "r1"}, True, 1))
        self.assertNotIn("reply_error", slot)
        self.assertEqual(self.run_it(), 0)  # done means done: a rerun sends nothing
        self.assertEqual(self.client.reply.call_count, 1)

    def test_a_reply_that_failed_any_other_way_is_left_to_a_person(self):
        self.post["platforms"]["threads"]["reply_error"] = "HTTP 500: server error"
        self.assertEqual(self.run_it(), 0)
        self.client.reply.assert_not_called()

    def test_a_refused_retry_is_tried_twice_at_most_and_a_marker_stops_a_second_send(self):
        self.client.reply.side_effect = platforms.PlatformError("HTTP 400: refused")
        for _ in range(4):
            self.assertEqual(self.run_it(), 0)
        self.assertEqual(self.client.reply.call_count, desk.REPLY_RETRY_MAX)
        slot = self.post["platforms"]["threads"]
        slot.update(reply_retries=0, reply_attempted="2026-12-02T11:00:00+00:00")  # a send that may have gone out
        self.assertEqual(self.run_it(), 0)
        self.assertEqual(self.client.reply.call_count, desk.REPLY_RETRY_MAX)

    def test_old_posts_and_posts_with_a_reply_are_left_alone(self):
        old = dict(self.post, published="2026-11-20T09:00:00+00:00")
        self.assertEqual(self.run_it(old), 0)
        done = dict(self.post, platforms={"threads": {"id": "1", "reply": {"id": "r"}}})
        self.assertEqual(self.run_it(done), 0)
        self.client.reply.assert_not_called()

    def test_no_secret_no_retry(self):
        def missing():
            raise platforms.Missing("THREADS_TOKEN")
        with mock.patch.object(desk, "posts", return_value=[(self.post, "x")]):
            self.assertEqual(desk.retry_threads_replies({"threads": missing}), 0)
        self.assertEqual(self.saved, [])


# 2026-11-26-1907-5: a lead that ends in a quote mark; the "#news" tag the send strips counted toward the three
KUSHNER = post(id="2026-11-26-1907-5", topic="World", person="Jared Kushner",
               headlines=["Jared Kushner says Gaza can be built into 'something new'"],
               dek="Jared Kushner says the 'good thing' about Israel's war on Gaza is that it can be built into 'something new.'",
               caption=cap("Jared Kushner says Gaza can be built into 'something new'",
                           "Jared Kushner says the 'good thing' about Israel's war on Gaza is that it can be built into 'something new.'",
                           "Reported by Al Jazeera; Axios.", "Send this to whoever on your team tracks global risk.", "#worldnews #kushner #news"))
# 2026-11-26-2312-2: the old line names a person the record's fields do not
RODGERS = post(id="2026-11-26-2312-2", topic="Sport", company="Steelers",
               headlines=["Steelers owner Rooney backs McCarthy after Rodgers interview"],
               caption=cap("Steelers owner Rooney backs McCarthy after Rodgers interview", "Aaron Rodgers · Sport",
                           "Steelers owner Art Rooney II reacted to Wednesday's interview.", "Reported by ESPN.", "#sport #steelers #nfl", AI))


class Review(unittest.TestCase):
    """The independent review of 2 Dec 2026: #news, letters NFKD cannot fold, a lead taken for the old name line."""

    def setUp(self):
        setUp_growth(self)

    def test_a_caption_that_has_three_tags_only_with_news_is_mended_before_the_send_strips_it(self):
        self.assertIn("2 hashtags, not 3 to 5", CL.problems(KUSHNER))  # counted as it goes out
        text, fixes = CL.repair(KUSHNER)
        self.assertNotIn("#news", text.lower())
        sent = desk.with_ai_line(desk.drop_news_tag(text))
        self.assertEqual(CL.problems(KUSHNER, sent), [])
        self.assertGreaterEqual(len(CL.tags(sent)), 3)

    def test_the_lead_is_kept_and_the_name_line_is_inserted(self):
        text, _ = CL.repair(KUSHNER)
        self.assertIn(KUSHNER["dek"], text)
        self.assertIn("Jared Kushner · World", text)
        q = post(person="Pedro Sánchez", headlines=["Spain votes"], topic="Politics",
                 caption=cap("Spain votes", "Is Pedro Sánchez the winner?", "Reported by France 24.", "#politics #spain #election", AI))
        self.assertIn("Is Pedro Sánchez the winner?", CL.repair(q)[0])

    def test_an_old_name_line_keeps_the_names_it_carried(self):
        text, _ = CL.repair(RODGERS)
        self.assertIn("Steelers, Aaron Rodgers · Sport", text)
        self.assertEqual(CL.problems(RODGERS, text), [])
        self.assertEqual(CL.repair(RODGERS, text)[0], text)  # idempotent

    def test_an_old_line_that_already_has_the_writers_names_is_not_rewritten(self):
        p = post(topic="Markets", company="Nvidia", headlines=["Nvidia climbs"],
                 caption=cap("Nvidia climbs", "Nvidia, Jensen Huang · Markets", "Reported by CNBC.", "#markets #nvidia #stocks", AI))
        self.assertEqual(CL.problems(p), [])

    def test_letters_that_have_no_decomposition_are_transliterated(self):
        for name, tag in (("Ørsted", "#orsted"), ("Bjørn Borg", "#bjornborg"), ("Straße Holdings", "#strasse"), ("Łukasz", "#lukasz"),
                          ("Đoković", "#dokovic"), ("Æon", "#aeon")):
            self.assertEqual(desk._tag(name), tag, name)
        got = desk.hashtags({"headline": "Ørsted halts a wind project", "id": ""}, view_of(post(topic="Business", company="Ørsted")))
        self.assertIn("#orsted", got)
        self.assertNotIn("#rsted", got)

    def test_the_lint_flags_and_mends_a_tag_the_old_code_wrote_from_such_a_name(self):
        p = post(topic="Business", company="Ørsted", headlines=["Ørsted halts a wind project"],
                 caption=cap("Ørsted halts a wind project", "Ørsted · Business", "Reported by Reuters.", "#business #rsted #wind", AI))
        self.assertTrue(any("#rsted is mangled" in x for x in CL.problems(p)))
        text, _ = CL.repair(p)
        self.assertIn("#orsted", text)
        self.assertEqual(CL.problems(p, text), [])

    def test_a_rank_in_running_text_is_not_a_hashtag(self):
        self.assertEqual(CL.tags("the #1 seed beats the #5 seed #sport #5g"), ["#sport", "#5g"])

    def test_a_caption_cut_short_by_the_2200_limit_fails_the_lint_on_the_sent_form(self):
        long_lead = " ".join(["word"] * 430)
        p = post(topic="Markets", company="Nvidia", headlines=["Nvidia climbs"],
                 caption=cap("Nvidia climbs", "Nvidia · Markets", long_lead, "#markets #nvidia #stocks", AI))
        self.assertEqual(CL.problems(p), [])
        sent = desk.with_ai_line(p["caption"])
        self.assertTrue(CL.problems(p, sent))  # the send gate holds this instead of posting it


def view_of(p):
    return CL.view(p)


class KwIG(FakeIG):
    def post_carousel(self, urls, caption, **kw):
        self.posted.append(urls)
        return "m1", "https://instagram.com/p/x"


class SendGate(Tmp):
    """publish() lints the caption once more as it will be sent: #news stripped and the 2200 limit applied."""

    def setUp(self):
        super().setUp()
        setUp_growth(self)

    def put(self, caption):
        return self.write_post("a", headlines=["Nvidia climbs"], topic="Markets", company="Nvidia", caption=caption)

    def test_a_caption_the_send_would_cut_below_three_tags_is_held_not_sent(self):
        long_lead = " ".join(["word"] * 425)
        path = self.put(cap("Nvidia climbs", "Nvidia · Markets", long_lead, "#markets #nvidia #stocks"))  # fits until the AI line joins
        ig = KwIG()
        desk.publish(client=ig)
        got = json.loads(path.read_text())
        self.assertEqual(ig.posted, [])
        self.assertEqual(got["status"], "held")
        self.assertTrue(any("hashtags, not 3 to 5" in x or "2200" in x or "2,200" in x for x in got["held"]), got["held"])

    def test_news_is_dropped_by_the_repair_and_the_post_goes_out_with_three_tags(self):
        path = self.put(cap("Nvidia climbs", "Nvidia · Markets", "Reported by CNBC.", "#markets #news #nvidia", AI))
        ig = KwIG()
        desk.publish(client=ig)
        got = json.loads(path.read_text())
        self.assertEqual(len(ig.posted), 1, got.get("held"))
        self.assertNotIn("#news", got["caption"])
        self.assertGreaterEqual(len(CL.tags(got["caption"])), 3)


if __name__ == "__main__":
    unittest.main()
