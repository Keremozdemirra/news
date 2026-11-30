"""verify() reads a number together with its unit, currency and period: the same digits with another unit or period fail.
Real failures behind it: a Microsoft quarter of 2010 shown as current, Ashland's fiscal 2019 net income in a 2026 story
(both in test_enrich_period.py, at the SEC adapter), and a billion read as a million."""
import unittest

from aidaily import copy


def problems(story, **fields):
    return copy.verify(dict(story, source="Wire"), dict({"headline": "x", "dek": "", "x_post": "", "linkedin_post": ""}, **fields))


def numbers_flagged(ps):
    return [p for p in ps if "numbers with another" in p]


class UnitAndCurrency(unittest.TestCase):
    def test_billion_against_million_fails_and_the_same_unit_passes(self):
        s = {"title": "Acme raises $40bn", "summary": ""}
        self.assertTrue(numbers_flagged(problems(s, dek="Acme raised $40 million.")))
        self.assertFalse(numbers_flagged(problems(s, dek="Acme raised $40 billion.")))

    def test_percent_against_percentage_points_fails(self):
        s = {"title": "Unemployment rises 0.3 percentage points to 4.4%", "summary": ""}
        self.assertTrue(numbers_flagged(problems(s, dek="Unemployment rose 0.3%.")))
        self.assertFalse(numbers_flagged(problems(s, dek="Unemployment rose 0.3 points to 4.4%.")))
        self.assertFalse(numbers_flagged(problems(s, dek="Unemployment rose 0.3 pp to 4.4%.")))

    def test_basis_points_against_percent_fails(self):
        s = {"title": "Bank trims its rate by 25 basis points", "summary": ""}
        self.assertTrue(numbers_flagged(problems(s, dek="The rate fell 25%.")))
        self.assertFalse(numbers_flagged(problems(s, dek="The rate fell 25 bp.")))

    def test_a_currency_swap_fails(self):
        s = {"title": "Bank sets aside €5 billion for losses", "summary": ""}
        self.assertTrue(numbers_flagged(problems(s, dek="The bank set aside $5 billion.")))
        self.assertTrue(numbers_flagged(problems(s, dek="The bank set aside £5 billion.")))
        self.assertFalse(numbers_flagged(problems(s, dek="The bank set aside EUR 5 billion.")))

    def test_a_dollar_sign_and_a_code_are_the_same_currency(self):
        s = {"title": "Firm raises $3.36B", "summary": ""}
        self.assertFalse(numbers_flagged(problems(s, dek="Firm raised US$3.36 billion.")))
        self.assertFalse(numbers_flagged(problems(s, dek="Firm raised 3.36 billion USD.")))

    def test_a_bare_number_is_not_judged_and_a_quarter_label_is_not_a_unit(self):
        s = {"title": "Index rises to 94.93 in Q3", "summary": ""}
        self.assertEqual(numbers_flagged(problems(s, dek="The index stood at 94.93 in Q3.")), [])


class Period(unittest.TestCase):
    S = {"title": "Acme revenue hits $4.2 billion in the third quarter of 2026", "summary": ""}

    def test_the_same_figure_for_another_year_fails(self):
        ps = problems(self.S, dek="Acme revenue hit $4.2 billion in the third quarter of 2025.")
        self.assertTrue(any(p.startswith("period:") and "year" in p for p in ps))

    def test_the_same_figure_for_another_quarter_fails(self):
        ps = problems(self.S, dek="Acme revenue hit $4.2 billion in Q2.")
        self.assertTrue(any(p.startswith("period:") and "quarter" in p for p in ps))

    def test_the_microsoft_2010_figure_shown_as_current_fails(self):
        s = {"title": "Microsoft revenue reaches $19.95 billion in the December quarter of 2010", "summary": ""}
        ps = problems(s, dek="Microsoft reported $19.95 billion in revenue for the December quarter of 2026.")
        self.assertTrue(any(p.startswith("period:") and "year" in p for p in ps))

    def test_the_matching_period_and_an_unlabelled_sentence_pass(self):
        self.assertEqual([p for p in problems(self.S, dek="Acme revenue hit $4.2 billion in Q3 2026.") if p.startswith("period:")], [])
        self.assertEqual([p for p in problems(self.S, dek="Acme revenue hit $4.2 billion.") if p.startswith("period:")], [])

    def test_a_year_comparison_that_shares_the_year_passes(self):
        s = {"title": "Acme revenue hits $4.2 billion in 2026, up from 2025", "summary": ""}
        self.assertEqual([p for p in problems(s, dek="Acme revenue hit $4.2 billion in 2026.") if p.startswith("period:")], [])


if __name__ == "__main__":
    unittest.main()
