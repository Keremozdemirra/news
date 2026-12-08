"""Telegram quiz polls and automatic Trial Reels for new layouts. No network: openers and clients are fakes."""
import json
import unittest
from datetime import timedelta
from unittest import mock

from aidaily import desk, platforms
from test_platforms import Env, Fake, post

_growth = mock.patch.dict(desk.CONFIG["growth"], {k: False for k in desk.CONFIG["growth"] if isinstance(desk.CONFIG["growth"][k], bool)})


def setUpModule():
    _growth.start()


def tearDownModule():
    _growth.stop()


def question():
    a, b = post(id="a", figure="$300B"), post(id="b", figure="$80B")
    return {"type": "bigger", "first": (a, ("OpenAI", "valuation", None, 300)), "second": (b, ("Anthropic", "valuation", None, 80)),
            "options": ["OpenAI valuation", "Anthropic valuation"], "answer": 0, "posts": [a, b]}


class QuizCall(Env):
    def test_send_poll_is_a_silent_quiz_with_the_answer(self):
        opener = Fake({"sendPoll": {"ok": True, "result": {"message_id": 7, "chat": {"username": "chan"}}}})
        got = platforms.Telegram(opener=opener).quiz("Which is bigger?", ["A", "B"], 1, "x" * 400)
        body = json.loads(opener.seen[0].data)
        self.assertEqual((body["type"], body["correct_option_ids"], body["correct_option_id"]), ("quiz", [1], 1))
        self.assertEqual(body["options"], [{"text": "A"}, {"text": "B"}])
        self.assertTrue(body["disable_notification"] and body["is_anonymous"])
        self.assertEqual(len(body["explanation"]), 200)
        self.assertEqual(got, {"id": "7", "url": "https://t.me/chan/7"})
    def test_reveal_is_a_silent_reply_to_the_poll(self):
        opener = Fake({"sendMessage": {"ok": True, "result": {"message_id": 8}}})
        got = platforms.Telegram(opener=opener).quiz_reveal("7", "<b>Answer</b>")
        body = json.loads(opener.seen[0].data)
        self.assertEqual(body["reply_parameters"]["message_id"], 7)
        self.assertTrue(body["disable_notification"])
        self.assertEqual((body["parse_mode"], got), ("HTML", {"id": "8"}))

    def test_stop_poll_returns_the_tally(self):
        opener = Fake({"stopPoll": {"ok": True, "result": {"total_voter_count": 5, "options": [{"voter_count": 4}, {"voter_count": 1}]}}})
        got = platforms.Telegram(opener=opener).quiz_votes("7")
        self.assertEqual(json.loads(opener.seen[0].data)["message_id"], 7)
        self.assertEqual(got, {"total": 5, "options": [4, 1]})

    def test_find_quiz_reads_the_preview_and_fails_closed(self):
        page = ('<div class="tgme_container"><div data-post="chan/4"><div class="tgme_widget_message_poll_question">Which is bigger?</div>'
                '<time datetime="%s"></time></div></div>' % desk.now().isoformat()).encode()
        tg = platforms.Telegram(opener=Fake({"t.me/s/chan": page}))
        got = tg.find_quiz(desk.now() - timedelta(hours=1), "Which is bigger?")
        self.assertEqual(got["id"], "4")
        self.assertIsNone(tg.find_quiz(desk.now() + timedelta(hours=1), "Which is bigger?"))
        with self.assertRaises(platforms.PlatformError):
            platforms.Telegram(opener=Fake({"t.me/s/chan": b"<html>moved</html>"})).find_quiz(desk.now(), "Which is bigger?")


    def test_text_names_companies_and_gives_both_figures_after(self):
        q, opts, ans, why = desk.telegram_quiz_text(question())
        self.assertEqual((q, opts, ans), ("Which is bigger?", ["OpenAI valuation", "Anthropic valuation"], 0))
        self.assertIn("OpenAI: $300B. Anthropic: $80B.", why)
        self.assertLessEqual(len(why), 200)
        self.assertNotIn("$", " ".join(opts))


class DailyQuiz(Env):
    def setUp(self):
        super().setUp()
        self.sent = []
        outer = self

        class TG:
            def quiz(self_, *a):
                outer.sent.append(a)
                return {"id": "9", "url": "https://t.me/chan/9"}

            def find_quiz(self_, since, question):
                return outer.live

            def quiz_votes(self_, qid):
                outer.stopped.append(qid)
                return {"total": 5, "options": [4, 1]}

            def quiz_reveal(self_, qid, text):
                outer.replies.append((qid, text))
                return {"id": "10"}
        self.live, self.stopped, self.replies = None, [], []
        self.factories = {"telegram": TG}
        t = desk.now().replace(hour=14, minute=0)
        self.extra = [mock.patch.object(desk, "now", lambda: t), mock.patch.object(desk, "pick_bigger", lambda d, w: question()),
                      mock.patch.object(desk, "_published", lambda h: []),
                      mock.patch.dict(desk.CONFIG["growth"], {"telegram_quiz": True, "telegram_quiz_hour": 13,
                                                              "telegram_quiz_reveal_hour": 19})]
        for p in self.extra:
            p.start()

    def tearDown(self):
        for p in self.extra:
            p.stop()
        super().tearDown()

    def test_sent_once_a_day(self):
        desk.telegram_quiz(self.factories)
        desk.telegram_quiz(self.factories)
        self.assertEqual(len(self.sent), 1)
        self.assertEqual(json.loads((desk.STATE / "tgquiz.json").read_text())["id"], "9")

    def test_off_by_default_and_before_its_hour(self):
        with mock.patch.dict(desk.CONFIG["growth"], {"telegram_quiz": False}):
            desk.telegram_quiz(self.factories)
        with mock.patch.dict(desk.CONFIG["growth"], {"telegram_quiz_hour": 20}):
            desk.telegram_quiz(self.factories)
        self.assertEqual(self.sent, [])

    def test_same_pair_is_not_asked_again_within_two_weeks(self):
        desk.telegram_quiz(self.factories)
        tomorrow = desk.now() + timedelta(days=1)
        with mock.patch.object(desk, "now", lambda: tomorrow):
            desk.telegram_quiz(self.factories)
        self.assertEqual(len(self.sent), 1)

    def test_no_pair_marks_nothing(self):
        with mock.patch.object(desk, "pick_bigger", lambda d, w: None):
            desk.telegram_quiz(self.factories)
        self.assertFalse((desk.STATE / "tgquiz.json").exists())

    def test_with_no_bigger_pair_the_company_quiz_goes_instead_and_no_question_is_said(self):
        """30 Nov-1 Dec 2026: pick_bigger found no pair in 48 posts (no post had a money figure of one kind), so the poll,
        switched on since 30 Nov, never went out and no run said why."""
        p = post(id="c", headlines=["Nvidia halts chip shipments to China"], company="Nvidia", figure="20%")
        company = {"type": "company", "title": "Guess the company", "question": "___ halts chip shipments to China",
                   "options": ["AMD", "Nvidia", "Intel", "Qualcomm"], "answer": 1, "posts": [p]}
        import io
        from contextlib import redirect_stdout
        with mock.patch.object(desk, "pick_bigger", lambda d, w: None), mock.patch.object(desk, "pick_company", lambda d, r, w: None), \
             mock.patch.object(desk, "pick_fill", lambda d, r: None), redirect_stdout(io.StringIO()) as out:
            desk.telegram_quiz(self.factories)
        self.assertIn("telegram quiz not sent: no question", out.getvalue())
        self.assertEqual(self.sent, [])
        with mock.patch.object(desk, "pick_bigger", lambda d, w: None), mock.patch.object(desk, "pick_company", lambda d, r, w: company):
            desk.telegram_quiz(self.factories)
        question_, opts, ans, why = self.sent[0]
        self.assertEqual(question_, "Guess the company: ___ halts chip shipments to China")
        self.assertEqual((opts, ans), (["AMD", "Nvidia", "Intel", "Qualcomm"], 1))
        self.assertLessEqual(len(why), 200)
        with self.reveal_at(19):
            desk.telegram_quiz_reveal(self.factories)
        self.assertIn("Answer: Nvidia", self.replies[0][1])
        self.assertIn("/s/c/", self.replies[0][1])

    def test_a_failed_send_is_not_retried(self):
        class Bad:
            def quiz(self_, *a):
                raise platforms.PlatformError("telegram sendPoll: HTTP 400")
        for _ in range(2):
            desk.telegram_quiz({"telegram": Bad})
        self.assertIn("error", json.loads((desk.STATE / "tgquiz.json").read_text()))
        desk.telegram_quiz(self.factories)
        self.assertEqual(self.sent, [])

    def test_a_poll_already_in_the_channel_is_recorded_not_sent_again(self):
        self.live = {"id": "4", "url": "https://t.me/chan/4"}
        desk.telegram_quiz(self.factories)
        self.assertEqual(self.sent, [])
        self.assertEqual(json.loads((desk.STATE / "tgquiz.json").read_text())["id"], "4")

    def test_an_unreadable_channel_sends_and_marks_nothing(self):
        outer = self

        class Blind(self.factories["telegram"]):
            def find_quiz(self_, since, question):
                raise platforms.PlatformError("telegram channel page: HTTP 500")
        desk.telegram_quiz({"telegram": Blind})
        self.assertEqual(self.sent, [])
        self.assertFalse((desk.STATE / "tgquiz.json").exists())

    def reveal_at(self, hour):
        t = desk.now().replace(hour=hour, minute=0)
        return mock.patch.object(desk, "now", lambda: t)

    def test_answer_waits_for_its_hour_then_goes_once_as_a_reply_with_sources_and_play_link(self):
        desk.telegram_quiz(self.factories)
        with self.reveal_at(15):
            desk.telegram_quiz_reveal(self.factories)
        self.assertEqual(self.replies, [])
        with self.reveal_at(19):
            desk.telegram_quiz_reveal(self.factories)
            desk.telegram_quiz_reveal(self.factories)
        self.assertEqual(len(self.replies), 1)
        qid, text = self.replies[0]
        self.assertEqual(qid, "9")
        self.assertIn("Answer: OpenAI valuation", text)
        self.assertIn("OpenAI: $300B", text)
        self.assertIn("/s/a/", text)
        self.assertIn("/s/b/", text)
        self.assertIn("/play/", text)
        self.assertEqual(self.stopped, ["9"])
        self.assertEqual(json.loads((desk.STATE / "tgquiz-votes.json").read_text())[0]["options"], [4, 1])
        self.assertEqual(json.loads((desk.STATE / "tgquiz.json").read_text())["revealed"], "10")

    def test_no_answer_for_a_poll_that_was_never_sent_or_with_the_switch_off(self):
        with self.reveal_at(20):
            desk.telegram_quiz_reveal(self.factories)
            desk.telegram_quiz(self.factories)
            with mock.patch.dict(desk.CONFIG["growth"], {"telegram_quiz": False}):
                desk.telegram_quiz_reveal(self.factories)
        self.assertEqual(self.replies, [])

    def test_a_failed_stop_does_not_hold_back_the_answer(self):
        class NoStop(self.factories["telegram"]):
            def quiz_votes(self_, qid):
                raise platforms.PlatformError("telegram stopPoll: HTTP 400")
        desk.telegram_quiz(self.factories)
        with self.reveal_at(19):
            desk.telegram_quiz_reveal({"telegram": NoStop})
        self.assertEqual(len(self.replies), 1)
        self.assertIn("votes_error", json.loads((desk.STATE / "tgquiz.json").read_text()))

    def test_a_failed_reply_is_not_retried(self):
        class NoReply(self.factories["telegram"]):
            def quiz_reveal(self_, qid, text):
                raise platforms.PlatformError("telegram sendMessage: HTTP 400")
        desk.telegram_quiz(self.factories)
        with self.reveal_at(19):
            for _ in range(2):
                desk.telegram_quiz_reveal({"telegram": NoReply})
            desk.telegram_quiz_reveal(self.factories)
        self.assertEqual(self.replies, [])


class ReelTrial(Env):
    def reel(self, i, layout):
        self.stored(post(id=f"r{i}", video={"shape": "reel", "layout": layout, "file": "v.mp4", "cover": "c.jpg"}))

    def test_named_layout_always_trial(self):
        with mock.patch.dict(desk.CONFIG["video"], {"trial": "SS_PERFORMANCE", "trial_all": False, "trial_layouts": ["plain"], "trial_new_layout_runs": 0}):
            self.assertEqual(desk.reel_trial("plain"), "SS_PERFORMANCE")
            self.assertEqual(desk.reel_trial("split"), "")

    def test_new_layout_is_tried_until_it_has_enough_runs(self):
        with mock.patch.dict(desk.CONFIG["video"], {"trial": "SS_PERFORMANCE", "trial_all": False, "trial_layouts": [], "trial_new_layout_runs": 2}):
            self.assertEqual(desk.reel_trial("split"), "SS_PERFORMANCE")
            self.reel(1, "split")
            self.assertEqual(desk.reel_trial("split"), "SS_PERFORMANCE")
            self.reel(2, "split")
            self.assertEqual(desk.reel_trial("split"), "")
            self.assertEqual(desk.reel_trial("photo"), "SS_PERFORMANCE")

    def test_no_strategy_or_no_layout_means_a_normal_reel(self):
        with mock.patch.dict(desk.CONFIG["video"], {"trial": "", "trial_all": False, "trial_layouts": ["plain"], "trial_new_layout_runs": 3}):
            self.assertEqual(desk.reel_trial("plain"), "")
        with mock.patch.dict(desk.CONFIG["video"], {"trial": "MANUAL", "trial_all": False, "trial_new_layout_runs": 3}):
            self.assertEqual(desk.reel_trial(None), "")


if __name__ == "__main__":
    unittest.main()
