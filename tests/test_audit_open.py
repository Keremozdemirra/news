"""The points of the 28 December 2026 live audit that were still open: key-point cards that are fragments, a question written as a
statement in a headline, and a corrected article missing from the corrections log."""
import json
import unittest
from pathlib import Path

from aidaily import accuracy, autoshort

ROOT = Path(__file__).resolve().parent.parent


class KeyPointCards(unittest.TestCase):
    def cards(self, line):
        return [c[2] for c in autoshort.card_candidates(["The hook line.", line], {"dek": ""}) if c[1] == "keypoint"]

    def test_a_comma_inside_a_number_a_name_or_a_lead_in_never_cuts_the_card(self):
        for line in ("The long-haul charge per sector drops to HK$975 from HK$1,100",
                     "Jimmy Lai, the founder of Apple Daily, was jailed last year",
                     "In a Sunday X post, the chief executive compared the boom to the Renaissance",
                     "Speaking in the square during a fragile truce, the pope asked for peace"):
            self.assertEqual(self.cards(line), [line], line)

    def test_a_first_clause_that_says_something_alone_is_still_the_card(self):
        self.assertEqual(self.cards("Global stocks rose and oil slipped, as traders waited for data"), ["Global stocks rose and oil slipped"])

    def test_a_line_that_opens_on_a_verb_or_points_back_gets_no_card(self):
        for line in ("Is also expected to help drive those gains", "That's the call for 2027 from Bloomberg"):
            self.assertEqual(self.cards(line), [], line)

    def test_a_line_too_long_for_a_card_gets_none_rather_than_half(self):
        self.assertEqual(self.cards("The regulator " + "and the ministry " * 12 + "agreed on a plan"), [])


class QuestionHeadline(unittest.TestCase):
    dek = "In a Sunday X post, Nadella questioned whether AI will leave people better off and compared the boom to the Renaissance."

    def problems(self, headline):
        return accuracy.question_problems({}, {"headline": headline, "dek": self.dek})

    def test_a_question_is_not_written_as_a_statement(self):
        self.assertTrue(self.problems("Microsoft's Nadella says AI may not leave humanity better off"))
        self.assertTrue(accuracy.writer_problems({}, {"headline": "Nadella says AI will not leave people better off", "dek": self.dek}))

    def test_a_headline_that_asks_or_is_about_something_else_passes(self):
        for headline in ("Microsoft's Nadella wonders whether AI will leave people better off",
                         "Nadella asks if AI will leave people better off",
                         "Nadella says Microsoft will double its data centres"):
            self.assertEqual(self.problems(headline), [], headline)


class CorrectionsLog(unittest.TestCase):
    def test_the_article_made_exact_on_28_december_is_in_the_log(self):
        self.assertIn("2026-12-09-1501-2", [c["id"] for c in json.loads((ROOT / "corrections.json").read_text())])


if __name__ == "__main__":
    unittest.main()
