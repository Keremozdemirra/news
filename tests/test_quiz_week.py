"""E115, 30 Nov: the quiz is linked from the menu and /play/, says the score in a line that can be shared, and every
Friday at noon UTC a week quiz of up to ten questions comes out, each question through a fact-check gate."""
import datetime as dt
import sys
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from aidaily import desk, play, site as S, sitepages as P  # noqa: E402

UTC = dt.timezone.utc


def post(n, day=25, **extra):
    return {"id": f"2026-11-{day}-{n:04d}", "published": f"2026-11-{day}T10:{n % 60:02d}:00Z", "headlines": [f"Acme {n} raises $5 billion in new round"],
            "source_urls": [f"https://www.reuters.com/a/{n}"], "company": f"Acme {n}", "figure": "$5 billion", **extra}


def fill(p, right="$5 billion", options=None):
    options = options or ["$3 billion", right, "$7 billion", "$9 billion"]
    return {"type": "fill", "title": "Fill the number", "question": p["headlines"][0].replace(right, "___"), "options": options,
            "answer": options.index(right), "posts": [p]}


def company(p, options=None):
    options = options or ["Globex", p["company"], "Initech", "Umbrella"]
    return {"type": "company", "title": "Guess the company", "question": p["headlines"][0].replace(p["company"], "___"), "options": options,
            "answer": options.index(p["company"]), "posts": [p]}


class Friday(unittest.TestCase):
    def test_the_quiz_belongs_to_the_latest_friday_noon_that_has_passed(self):
        at = lambda s: dt.datetime.fromisoformat(s + ":00+00:00")
        self.assertEqual(P.week_end(at("2026-11-30T10:00")), at("2026-11-27T12:00"))
        self.assertEqual(P.week_end(at("2026-12-04T11:59")), at("2026-11-27T12:00"), "Friday morning still shows last week's")
        self.assertEqual(P.week_end(at("2026-12-04T12:00")), at("2026-12-04T12:00"))
        self.assertEqual(P.week_end(at("2026-12-10T23:00")), at("2026-12-04T12:00"))


class Gate(unittest.TestCase):
    def test_a_sound_question_passes(self):
        self.assertIsNone(P.gate(fill(post(1))))
        self.assertIsNone(P.gate(company(post(2))))

    def test_a_corrected_or_withdrawn_article_is_not_asked_about(self):
        p = post(3)
        with mock.patch.dict(S.CORRECTIONS, {p["id"]: [{"id": p["id"], "time": "2026-11-26T09:00:00Z", "wrong": "x", "right": "y"}]}):
            self.assertIn("corrected", P.gate(fill(p)))

    def test_an_article_with_no_source_is_not_asked_about(self):
        self.assertIn("source", P.gate(fill(post(4, source_urls=[]))))

    def test_the_figure_must_be_the_headlines_own_and_hidden_by_the_blank(self):
        p = post(5)
        self.assertIsNotNone(P.gate(fill(p, right="$6 billion", options=["$3 billion", "$6 billion", "$7 billion", "$9 billion"])), "a figure the headline does not hold")
        q = fill(p)
        q["question"] = p["headlines"][0] + " ___"
        self.assertIsNotNone(P.gate(q), "the blanked headline still shows the figure")

    def test_two_options_that_fit_fail_the_question(self):
        p = post(6, body="Globex was also in the round.")
        self.assertIn("second option", P.gate(company(p)))
        q = company(post(7), options=["Globex", "Acme 7", "globex", "Umbrella"])
        self.assertIn("distinct", P.gate(q))

    def test_two_figures_must_compare_and_the_answer_must_be_the_larger(self):
        a, b = post(8), post(9)
        q = {"type": "bigger", "title": "Which is bigger", "kind": "raise", "first": (a, ("Acme 8", "raise", "$", 5)), "second": (b, ("Acme 9", "raise", "$", 7)),
             "options": ["Acme 8 raise", "Acme 9 raise"], "answer": 1, "posts": [a, b]}
        self.assertIsNone(P.gate(q))
        self.assertIsNotNone(P.gate({**q, "answer": 0}))
        self.assertIsNotNone(P.gate({**q, "second": (b, ("Acme 9", "raise", "€", 7))}))


class WeekQuiz(unittest.TestCase):
    NOW = dt.datetime(2026, 11, 28, 9, 0, tzinfo=UTC)          # the Saturday after Friday 27 November

    def build(self, shown, **patch):
        picks = {"pick_bigger": lambda day, week: None, "pick_whois": lambda day, week, recent, has_photo=None: None,
                 "pick_company": lambda day, recent, week: company(recent[0]) if recent[0]["n"] % 2 else None,
                 "pick_fill": lambda day, recent: fill(recent[0]), **patch}
        with mock.patch.multiple(desk, **picks), mock.patch.object(desk, "_score", lambda p: p["n"]):
            return P.week_quiz_questions(shown, self.NOW)

    def posts(self, n, day=25):
        return [{**post(i, day), "n": i} for i in range(1, n + 1)]

    def test_ten_questions_no_article_twice_and_a_mix_of_kinds(self):
        qs, end = self.build(self.posts(30))
        self.assertEqual(end, dt.datetime(2026, 11, 27, 12, tzinfo=UTC))
        self.assertEqual(len(qs), P.WEEK_QUIZ_N)
        ids = [p["id"] for q in qs for p in q["posts"]]
        self.assertEqual(len(ids), len(set(ids)))
        kinds = [q["type"] for q in qs]
        self.assertGreaterEqual(kinds.count("company"), 3)
        self.assertGreaterEqual(kinds.count("fill"), 3)

    def test_only_the_weeks_articles_are_asked_about(self):
        old = [{**post(i, 18), "n": i} for i in range(1, 20)]
        late = [{**post(i + 40, 28), "n": i + 40} for i in range(1, 20)]
        self.assertEqual(self.build(old + late)[0], [], "the week before and the day after are not this quiz's")

    def test_a_question_that_fails_the_gate_is_left_out(self):
        bad = lambda day, recent: fill(recent[0], right="$6 billion", options=["$3 billion", "$6 billion", "$7 billion", "$9 billion"])
        qs, _ = self.build(self.posts(30), pick_fill=bad)
        self.assertTrue(qs and all(q["type"] == "company" for q in qs))

    def test_too_few_sound_questions_means_no_week_quiz(self):
        self.assertEqual(self.build(self.posts(P.WEEK_QUIZ_MIN - 1), pick_company=lambda *a: None)[0], [])
        with mock.patch.multiple(desk, pick_bigger=lambda *a: None, pick_whois=lambda *a, **k: None, pick_company=lambda *a: None, pick_fill=lambda *a: None):
            html = P.week_quiz_page(self.posts(3), self.NOW)
        self.assertIn("No week quiz for this week", html)

    def test_the_page_links_every_answer_to_its_sources_and_carries_the_share_line(self):
        picks = {"pick_bigger": lambda *a: None, "pick_whois": lambda *a, **k: None, "pick_company": lambda *a: None, "pick_fill": lambda day, recent: fill(recent[0])}
        with mock.patch.multiple(desk, **picks), mock.patch.object(desk, "_score", lambda p: p["n"]):
            html = P.week_quiz_page(self.posts(12), self.NOW)
        self.assertEqual(html.count('class="q"'), 10)
        self.assertEqual(html.count("https://www.reuters.com/a/"), 10, "each answer names who reported it")
        self.assertIn('data-label="BoardRead week quiz 27 Nov"', html)
        self.assertIn(f'data-url="{S.SITE}/quiz/week/?utm_source=share"', html)
        self.assertIn("20 Nov to 27 Nov 2026", html)


class Linked(unittest.TestCase):
    def test_the_menu_and_the_play_page_link_the_quiz(self):
        self.assertIn(("/quiz/", "Quiz", "quiz"), S.nav_items())
        hub = play.hub_body()
        self.assertIn('href="/quiz/"', hub.replace(S.BASE, ""))
        self.assertIn('href="/quiz/week/"', hub.replace(S.BASE, ""))

    def test_the_score_line_is_shared_from_the_device(self):
        js = (ROOT / "assets-site" / "site.js").read_text()
        self.assertIn("[data-quiz-share]", js)
        self.assertIn('getAttribute("data-label") + ": " + right + "/" + total', js)
        self.assertNotIn("fetch(", js[js.index("[data-quiz-share]"):js.index("[data-quiz-share]") + 900], "nothing is sent anywhere")


class PuzzleInTheBrief(unittest.TestCase):
    """E119, 30 Nov: "Today's puzzle" opens the day's brief, with the game's blank state as the teaser."""
    def test_the_module_names_one_game_links_it_and_shows_its_teaser(self):
        day = dt.date(2026, 12, 1)
        html = P.puzzle_module(day)
        slug, title, _, _ = play.live()[day.toordinal() % len(play.live())]
        self.assertIn("Today's puzzle", html.replace("\\'", "'"))
        self.assertIn(f'href="{S.BASE}/play/{slug}/"', html)
        self.assertIn(f'/play/{slug}/assets/teaser.jpg?d=2026-12-01', html)
        self.assertIn(S.E(title), html)
        self.assertNotIn("<script", html)
        self.assertEqual(len({P.puzzle_module(day + dt.timedelta(days=k)).split("/play/")[1].split("/")[0] for k in range(3)}), 3, "another game each day")

    def test_only_the_days_brief_carries_it_and_only_once_play_is_shipped(self):
        import inspect
        src = inspect.getsource(P.build)
        self.assertEqual(src.count("puzzle=True"), 1, "the dated briefs of earlier days are an archive: no puzzle of today on them")
        with mock.patch.object(S, "SHIPPED", {"numbers"}):
            self.assertEqual(P.puzzle_module(), "")


if __name__ == "__main__":
    unittest.main()
