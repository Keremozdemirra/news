"""A public figure's natural death is news the desk covers (owner, 2 Dec 2026): Warren Buffett's death was dropped as a
"skip topic" by 13 daily runs. Violence, accidents and disasters stay skipped, and a death is never quiz material."""
import unittest
from unittest import mock

from aidaily import desk, platforms, site

from test_desk import Tmp

OBITS = ["Berkshire Hathaway says Warren Buffett has died at 96",
         "Investor Warren Buffett dies at age 96",
         "Warren Buffett dies at 96, Berkshire Hathaway says",
         "Warren Buffett, dead at 96, pledged to give away his fortune",
         "Business leaders pay tribute to Warren Buffett, who died at 96",
         "Business leaders pay tribute to Warren Buffett after his death at 96",
         "Pope Francis dies at 88",
         "Former CEO Jack Welch dies at 84"]
STILL_SKIPPED = ["Man dies at 34 after police chase",
                 "Worker dies at 45 in factory accident",
                 "Singer John Smith found dead at 52",
                 "Russian attack kills two in Kyiv",
                 "Death toll rises to 40 in Turkey quake",
                 "Hollywood producer Jane Doe dies at 70 after a shooting",
                 "Teen dies at 16",                       # no named person
                 "Deaths of 12 migrants spark outcry",
                 "Floods kill at least 34 people in Ecuador since August",   # "kill" with a count slipped through before
                 "Greece rescues about 1,000 migrants off Crete as two die in shipwreck",
                 "12 miners die in collapse"]
NOT_DEATHS = ["Tariffs could kill a deal", "Five things that could kill the bull market", "Die Hard actor wins award",
              "Shares die down after rally"]


class SkipTopic(unittest.TestCase):
    def test_a_named_persons_natural_death_is_not_skipped(self):
        for h in OBITS:
            self.assertTrue(desk.obituary(h), h)
            self.assertEqual(desk.skip_topic(h), "", h)

    def test_a_tribute_headline_with_the_death_in_the_dek_is_not_skipped(self):
        h = "Jamie Dimon and Bill Gates lead business tributes to Warren Buffett"
        self.assertEqual(desk.skip_topic(h, "Buffett died on Tuesday at 96."), "")

    def test_violence_accidents_and_unnamed_deaths_stay_skipped(self):
        for h in STILL_SKIPPED:
            self.assertFalse(desk.obituary(h), h)
            self.assertTrue(desk.skip_topic(h), h)

    def test_a_figure_of_speech_is_not_a_death(self):
        for h in NOT_DEATHS:
            self.assertEqual(desk.skip_topic(h), "", h)

    def test_a_violent_word_in_the_dek_keeps_the_story_out(self):
        self.assertTrue(desk.skip_topic("Jane Doe dies at 70", "She was shot outside her home."))


class Tone(unittest.TestCase):
    def test_no_closing_ask_under_a_death_or_its_tributes(self):
        s = {"topic": "Business", "share_for": "if you hold Berkshire Hathaway or follow investing", "dek": "Buffett died on Tuesday at 96.",
             "title": "Tributes to Warren Buffett", "summary": "Berkshire Hathaway. investing."}
        self.assertEqual(desk.send_line({"headline": "Business leaders pay tribute to Warren Buffett"}, s), "")
        self.assertEqual(desk.send_line({"headline": "Warren Buffett dies at 96, Berkshire Hathaway says"}, dict(s, dek="")), "")

    def test_no_reply_line_under_a_death(self):
        post = {"id": "o1", "headlines": ["Warren Buffett dies at 96, Berkshire Hathaway says"], "dek": "", "company": "Berkshire Hathaway"}
        with mock.patch.object(desk, "growth", lambda k, d=False: True):
            self.assertEqual(platforms.threads_reply_line(post), "")

    def test_the_site_states_the_rule_as_the_owner_approved_it(self):
        import inspect
        src = inspect.getsource(site)
        self.assertIn("The desk skips violence, abuse and death. The death of a public figure is reported as news. "
                      "A war, disaster, accident or political event is reported when four or more newsrooms carry it.", src)
        self.assertIn("Violence, abuse and death are skipped, with the two exceptions on the standards page.", src)
        self.assertNotIn("does not cover deaths, violence or abuse", src)


class NotQuizMaterial(unittest.TestCase):
    OBIT = {"id": "o1", "headlines": ["Warren Buffett dies at 96, leaving a $158 billion fortune"], "dek": "", "status": "published",
            "figure": "$158 billion", "person": "Warren Buffett", "company": "Berkshire Hathaway", "topic": "Business", "score": 12,
            "photo_file": "Warren Buffett 2015.jpg", "photo_kind": "person", "published": "2026-12-02T09:00:00+00:00"}

    def test_a_death_is_solemn_and_other_news_is_not(self):
        self.assertTrue(desk.solemn(self.OBIT))
        self.assertTrue(desk.solemn({"headlines": ["Business leaders pay tribute to Warren Buffett"], "dek": "Buffett died on Tuesday at 96."}))
        self.assertFalse(desk.solemn({"headlines": ["Nvidia raises its revenue forecast to $65 billion"], "dek": ""}))

    def test_no_quiz_question_is_built_on_a_death(self):
        with mock.patch.object(desk, "social_allowed", lambda p: True):
            self.assertIsNone(desk.pick_fill("2026-12-02", [self.OBIT]))
            self.assertIsNone(desk.pick_company("2026-12-02", [self.OBIT], [self.OBIT]))
            self.assertIsNone(desk.pick_bigger("2026-12-02", [self.OBIT, dict(self.OBIT, id="o2", company="Apple")]))
            self.assertIsNone(desk.pick_whois("2026-12-02", [self.OBIT], [self.OBIT], has_photo=lambda p: True))

    def test_the_same_fixture_without_the_death_does_give_a_question(self):
        """The guard above must be what stops the question, not a fixture that could never make one."""
        live = dict(self.OBIT, headlines=["Warren Buffett leaves a $158 billion fortune to his foundations"])
        with mock.patch.object(desk, "social_allowed", lambda p: True):
            self.assertIsNotNone(desk.pick_fill("2026-12-02", [live]))


class EventStep(Tmp):
    def post(self, pid, headline, **kw):
        return self.write_post(pid, headlines=[headline], topic="Business", status="published", tier="instagram", urls=[pid],
                               person="Warren Buffett", company="Berkshire Hathaway", **kw)

    def test_the_death_announcement_runs_once_after_the_tributes(self):
        self.post("t", "Business leaders pay tribute to Warren Buffett")
        s = {"topic": "Business", "person": "Warren Buffett", "company": "Berkshire Hathaway"}
        crowded = lambda h: desk.event_crowded({"headline": h}, dict(s, headline=h))  # noqa: E731
        self.assertTrue(crowded("Bill Gates calls Warren Buffett a cherished friend"))        # more of the same: capped
        self.assertFalse(crowded("Warren Buffett dies at 96, Berkshire Hathaway says"))      # the announcement itself
        self.post("d", "Warren Buffett dies at 96, Berkshire Hathaway says")
        self.assertTrue(crowded("Investor Warren Buffett dies at age 96"))                   # it is out already


class NotARepeat(Tmp):
    """The tributes ran first with the death reports among their links, so every later "dies at 96" story was a repeat."""
    TRIBUTES = dict(headlines=["Business leaders pay tribute to Warren Buffett"], topic="Business", status="published",
                    urls=["https://mint.example/tributes"], links=["https://mint.example/tributes", "https://bbc.example/dead-at-96"])

    def picked(self, headline, dek="", links=("https://bbc.example/dead-at-96",)):
        s = {"url": links[0], "links": list(links), "copy_status": "ok", "dek": dek or "Berkshire Hathaway confirmed it on Tuesday.",
             "linkedin_post": "Berkshire Hathaway confirmed it on Tuesday. He led the company for six decades and was 96.",
             "score": 11, "outlets": ["A", "B", "C"], "title": headline}
        m = {"url": links[0], "headline": headline, "category": "news"}
        with mock.patch.object(desk, "risk_hold_of", lambda h, s: ""), mock.patch.object(desk.copy, "thin", lambda s: ""):
            return [m["headline"] for m, _ in desk.pick([m], [s], {})]

    def test_the_death_announcement_is_not_a_repeat_of_the_tributes(self):
        self.write_post("t", **self.TRIBUTES)
        self.assertEqual(self.picked("Warren Buffett dies at 96, Berkshire Hathaway says"), ["Warren Buffett dies at 96, Berkshire Hathaway says"])

    def test_more_tributes_and_a_second_announcement_are_repeats(self):
        self.write_post("t", **self.TRIBUTES)
        self.assertEqual(self.picked("Bill Gates calls Warren Buffett a cherished friend"), [])
        self.write_post("d", headlines=["Warren Buffett dies at 96, Berkshire Hathaway says"], topic="Business", status="published",
                        urls=["https://x.example/death"], links=["https://x.example/death"])
        self.assertEqual(self.picked("Investor Warren Buffett dies at age 96"), [])


if __name__ == "__main__":
    unittest.main()
