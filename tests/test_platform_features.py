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
        self.factories = {"telegram": TG}
        t = desk.now().replace(hour=14, minute=0)
        self.extra = [mock.patch.object(desk, "now", lambda: t), mock.patch.object(desk, "pick_bigger", lambda d, w: question()),
                      mock.patch.object(desk, "_published", lambda h: []),
                      mock.patch.dict(desk.CONFIG["growth"], {"telegram_quiz": True, "telegram_quiz_hour": 13})]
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

    def test_a_failed_send_is_not_retried(self):
        class Bad:
            def quiz(self_, *a):
                raise platforms.PlatformError("telegram sendPoll: HTTP 400")
        for _ in range(2):
            desk.telegram_quiz({"telegram": Bad})
        self.assertIn("error", json.loads((desk.STATE / "tgquiz.json").read_text()))
        desk.telegram_quiz(self.factories)
        self.assertEqual(self.sent, [])


class ReelTrial(Env):
    def reel(self, i, layout):
        self.stored(post(id=f"r{i}", video={"shape": "reel", "layout": layout, "file": "v.mp4", "cover": "c.jpg"}))

    def test_named_layout_always_trial(self):
        with mock.patch.dict(desk.CONFIG["video"], {"trial": "SS_PERFORMANCE", "trial_layouts": ["plain"], "trial_new_layout_runs": 0}):
            self.assertEqual(desk.reel_trial("plain"), "SS_PERFORMANCE")
            self.assertEqual(desk.reel_trial("split"), "")

    def test_new_layout_is_tried_until_it_has_enough_runs(self):
        with mock.patch.dict(desk.CONFIG["video"], {"trial": "SS_PERFORMANCE", "trial_layouts": [], "trial_new_layout_runs": 2}):
            self.assertEqual(desk.reel_trial("split"), "SS_PERFORMANCE")
            self.reel(1, "split")
            self.assertEqual(desk.reel_trial("split"), "SS_PERFORMANCE")
            self.reel(2, "split")
            self.assertEqual(desk.reel_trial("split"), "")
            self.assertEqual(desk.reel_trial("photo"), "SS_PERFORMANCE")

    def test_no_strategy_or_no_layout_means_a_normal_reel(self):
        with mock.patch.dict(desk.CONFIG["video"], {"trial": "", "trial_layouts": ["plain"], "trial_new_layout_runs": 3}):
            self.assertEqual(desk.reel_trial("plain"), "")
        with mock.patch.dict(desk.CONFIG["video"], {"trial": "MANUAL", "trial_new_layout_runs": 3}):
            self.assertEqual(desk.reel_trial(None), "")


if __name__ == "__main__":
    unittest.main()
