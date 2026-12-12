"""Copy and caption edge cases found by replaying the queue of 28 Nov - 1 Dec 2026 through every platform's text."""
import unittest
from unittest import mock

from aidaily import contribution, copy, desk, platforms, shorts

_growth = mock.patch.dict(desk.CONFIG["growth"], {k: False for k in desk.CONFIG["growth"] if isinstance(desk.CONFIG["growth"][k], bool)})


def setUpModule():
    _growth.start()


def tearDownModule():
    _growth.stop()


def post(**k):
    return {"id": "2026-12-01-0000-1", "topic": "World", "headlines": ["Headline"], "dek": "", "body": "", "cards": ["card.jpg"], **k}


class SubjectTags(unittest.TestCase):
    def test_no_tag_from_a_word_that_only_starts_like_the_subject(self):
        for head in ("Israeli settlers attack churches in two West Bank villages near Ramallah",
                     "OpenAI countersues Apple for stealing trade secrets",
                     "Rockstar Games workers vote against union recognition",
                     "Elon Musk says Google wants to rent more computing capacity from SpaceX",
                     "Norse Atlantic files for bankruptcy in Europe", "US jobless rate rises to 4.6%",
                     "Former chief executive acquitted of fraud", "Edmonton Oilers beat Flames 4-2",
                     "Blue-chip stocks rally", "Ceasefire breach reported in Gaza",
                     "Investors pile back into equities as the AI trade rebounds", "Banksy mural sold at auction",
                     "Food bank demand hits record", "Malaysia palm oil prices fall", "S-Oil raises output"):
            self.assertEqual(desk.subject_tag(head), "", head)

    def test_the_subject_tags_still_found(self):
        for head, tag in (("EU trade deal wins Senate support", "#trade"),
                          ("Nvidia to deploy more than 200,000 advanced chips in Israel by 2030", "#semiconductors"),
                          ("College Board says an attacker may have used AI to breach SAT data", "#cybersecurity"),
                          ("Fed is poised to raise rates despite stock market turmoil", "#interestrates"),
                          ("Bank of Japan chief sees strong chance of December rate hike", "#interestrates"),
                          ("Reserve Bank of Australia official says operational risk is rising", "#centralbanks"),
                          ("US regulators seize United Fidelity Bank", "#banking"),
                          ("Altria explores takeover bid for Imperial Brands", "#mergers"),
                          ("EU approves Deutsche Boerse's Allfunds deal", "#dealmaking"),
                          ("Oil prices mixed in early Asian trade", "#oil"),
                          ("Tory voters would back Labour to block Reform", "#elections")):
            self.assertEqual(desk.subject_tag(head), tag, head)

    def test_no_duplicate_tags(self):
        tags = desk.hashtags({"headline": "Tariffs and more tariffs hit trade"}, {"topic": "Economy"})
        self.assertEqual(len(tags), len(set(tags)))


class GraveStories(unittest.TestCase):
    def test_no_brand_tag_the_headline_does_not_name_on_a_death_story(self):
        tags = desk.hashtags({"headline": "Iranian drone attack in Kuwait kills two Italians"},
                             {"topic": "World", "company": "Rheinmetall Italia"})
        self.assertEqual(tags[0], "#worldnews")  # the section's forms fill to three; the company is not among them
        self.assertNotIn("#rheinmetallitalia", tags)
        # named in the headline, it is the story's subject and stays
        self.assertIn("#boeing", desk.hashtags({"headline": "Boeing jet crash kills 12"}, {"topic": "Business", "company": "Boeing"}))

    def test_no_send_ask_under_a_death_story(self):
        with mock.patch.dict(desk.CONFIG["growth"], {"send_prompt": True}):
            self.assertEqual(desk.send_line({"headline": "Floods kill at least 34 people in Ecuador"}, {"topic": "World"}), "")
            self.assertTrue(desk.send_line({"headline": "Ecuador raises fuel prices"}, {"topic": "World", "title": "Ecuador raises fuel prices for drivers",
                                           "summary": "Ecuador raises fuel prices for drivers.", "share_for": "if you drive in Ecuador"}))


class Sources(unittest.TestCase):
    def test_a_social_handle_is_not_listed_as_a_newsroom(self):
        # "Reported by TechCrunch; @edwinarbus." went to Instagram, where @ mentions an account (2026-11-28-2056-1)
        self.assertEqual(desk.outlets({"source": "TechCrunch"}, {"newsrooms": ["@edwinarbus"]}), ["TechCrunch"])
        self.assertEqual(desk.outlets({"source": "@edwinarbus"}, {}), ["edwinarbus"])

    def test_caption_has_no_empty_reported_by(self):
        with mock.patch.object(desk, "outlets", return_value=[]):
            cap = desk.caption({"headline": "Headline here", "source": "Google News"}, {"topic": "Tech", "dek": "A dek."})
        self.assertNotIn("Reported by", cap)

    def test_telegram_and_threads_name_newsrooms_once(self):
        p = post(sources=["New York Times", "The New York Times", "Techmeme", "@someone"])
        self.assertIn("Per The New York Times ·", platforms.telegram_caption(p))
        self.assertEqual(platforms.threads_plain_reply_text(p).split(".")[0], "Sources: The New York Times")
        self.assertNotIn("@", platforms.telegram_caption(post(sources=["TechCrunch", "@edwinarbus"])))


class Sentences(unittest.TestCase):
    def test_middle_initial_is_not_a_sentence_end(self):
        self.assertEqual(copy.sentences("John F. Kennedy was shot. The nation mourned."),
                         ["John F. Kennedy was shot.", "The nation mourned."])
        # 12 Dec 2026, 2026-12-12-1242-1: split at "a.m.", the dek became "CET on Saturday, local media reported."
        self.assertEqual(copy.sentences("He resigns at 11 a.m. CET on Saturday, media reported. The king agreed."),
                         ["He resigns at 11 a.m. CET on Saturday, media reported.", "The king agreed."])
        self.assertEqual(copy.sentences("The vote is at 9 a.m. The PM left."), ["The vote is at 9 a.m.", "The PM left."])

    def test_sentence_ending_inside_a_quote(self):
        text = 'He said "we will win." The team then left the stadium early.'
        self.assertEqual(copy.sentences(text), ['He said "we will win."', "The team then left the stadium early."])
        self.assertEqual(platforms._sentences(text), ['He said "we will win."', "The team then left the stadium early."])

    def test_abbreviations_still_hold(self):
        self.assertEqual(len(platforms._sentences("About 21 million U.S. users were hit. Shares fell.")), 2)
        self.assertEqual(len(copy.sentences("It meets in Washington, D.C. on Monday. Shares fell.")), 2)


class Truncation(unittest.TestCase):
    def test_fit_drops_whole_sentences_before_cutting_one(self):
        text = platforms._fit("Head", "Revenue rose to $3.5 billion in the quarter. Margins fell.", "Sources: x", 70)
        self.assertIn("$3.5 billion in the quarter.", text)
        self.assertNotIn("…", text)

    def test_a_detail_that_does_not_fit_whole_is_left_out_not_cut(self):
        # a cut detail read "...and says…" on Bluesky (10 Dec 2026): the headline stands alone instead
        text = platforms._fit("Head", "Revenue at the unit, which makes chips, rose to $3.5 billion in the quarter", "Sources: x", 62)
        self.assertEqual(text, "Head\n\nSources: x")

    def test_a_headline_cut_never_ends_on_a_figure_a_small_word_or_a_comma(self):
        text = platforms._fit("Revenue at the unit, which makes chips, rose to $3.5 billion in the quarter", "", "Sources: x", 62)
        last = text.split("\n\n")[0]
        self.assertTrue(last.endswith("…"), text)
        self.assertNotRegex(last, r"(\d|,|\bto|\bthe)…$")

    def test_quiz_fields_cut_at_a_word(self):
        q = {"type": "fill", "title": "Fill the gap", "question": "x " * 200, "options": ["Nvidia Corporation " * 8, "B"],
             "answer": 0, "posts": [{"headlines": ["Nvidia Inc. reports " + "record revenue " * 20]}]}
        question, options, _, expl = desk.telegram_quiz_text(q)
        self.assertLessEqual(len(question), 300)
        self.assertLessEqual(len(options[0]), 100)
        self.assertTrue(options[0].endswith("Corporation…") or options[0].endswith("Nvidia…"), options[0])
        self.assertLessEqual(len(expl), 200)
        self.assertNotIn("..", expl)

    def test_instagram_caption_over_the_limit_keeps_attribution_and_tags(self):
        long = " ".join(f"Sentence number {i} adds a fact to the report." for i in range(80))
        with mock.patch.object(desk, "outlets", return_value=["Reuters"]):
            cap = desk.caption({"headline": "Oil prices fall", "source": "Reuters"}, {"topic": "Markets", "linkedin_post": long})
        self.assertLessEqual(len(cap), 2200)
        self.assertIn("Reported by Reuters.", cap)
        self.assertIn("#oil", cap)


class Punctuation(unittest.TestCase):
    def test_facebook_lede_after_a_quoted_question_or_ellipsis(self):
        self.assertEqual(platforms.facebook_lede(post(headlines=['Trump asks "Is this the end?"'])), 'Trump asks "Is this the end?"')
        self.assertEqual(platforms.facebook_lede(post(headlines=["Shares fall after results…"])), "Shares fall after results…")
        self.assertEqual(platforms.facebook_lede(post(headlines=["Shares fall"])), "Shares fall.")

    def test_contribution_line_ends_once(self):
        c = {"type": "data", "label": "BoardRead check", "text": "The yield was 4.1% on 1 Dec 2026", "source": "US Treasury Dept.",
             "url": "https://example.org"}
        self.assertEqual(contribution.line({"contribution": c}),
                         "BoardRead check: The yield was 4.1% on 1 Dec 2026. Source: US Treasury Dept.")

    def test_archive_line_keeps_a_question_mark(self):
        self.assertEqual(contribution._sentence("Is the Fed done?"), "Is the Fed done?")
        self.assertEqual(contribution._sentence("Ford leaves the U.S."), "Ford leaves the U.S.")


class Series(unittest.TestCase):
    def test_lebanese_lira_and_palm_oil_get_no_official_series(self):
        mk = {"series": {"eurtry": [["2026-11-30", 49.1]], "brent": [["2026-11-30", 63.2]]}}
        for head in ("Lebanese lira slides again", "Malaysia palm oil prices fall"):
            self.assertIsNone(contribution.data(post(topic="Economy", headlines=[head], created="2026-12-01T10:00:00+00:00"), mk), head)
        self.assertIsNotNone(contribution.data(post(topic="Economy", headlines=["Turkish lira slides again"],
                                                    created="2026-12-01T10:00:00+00:00"), mk))


class ShortsTag(unittest.TestCase):
    def test_accented_name_folds(self):
        self.assertIn("#PedroSanchez", shorts.hashtags({"topic": "Politics", "person": "Pedro Sánchez"}))


if __name__ == "__main__":
    unittest.main()
