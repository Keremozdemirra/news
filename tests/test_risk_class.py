"""E023: deaths, election results, mergers and acquisitions, central-bank decisions, legal cases and named allegations
go out only with two newsrooms (an institution's own statement counting once) and the second pass's yes."""
import json
import unittest
from unittest import mock

from aidaily import copy, desk


class RiskClass(unittest.TestCase):
    def test_the_six_classes(self):
        for h, kind in (("Floods kill at least 34 people in Ecuador", "death"),
                        ("Spain's People's Party wins the election", "election result"),
                        ("Clariant agrees to buy Ashland for $4.7 billion", "merger or acquisition"),
                        ("ECB holds rates at 2%", "central-bank decision"),
                        ("Court upholds Sarkozy conviction", "legal case"),
                        ("Prabowo accuses ex-police chief of a plot", "named allegation")):
            self.assertEqual(copy.risk_class(h), kind, h)

    def test_news_that_only_sounds_like_it_is_not(self):
        for h in ("Morgan Stanley's Wilson says investors should buy US stocks now",
                  "ECB President Lagarde appears before European Parliament committee",
                  "Nigeria's central bank plans repo market launch in 2027",
                  "Fed is poised to raise rates despite stock market turmoil",  # a forecast, not a decision
                  "Apple brings back Product(RED) with five red devices"):
            self.assertEqual(copy.risk_class(h), "", h)

    def test_two_newsrooms_and_a_yes(self):
        h = "Clariant agrees to buy Ashland for $4.7 billion"
        self.assertEqual(copy.risk_hold(h, "", ["Reuters", "WSJ"], "", "yes"), "")
        self.assertEqual(copy.risk_hold(h, "", ["WSJ"], "", "yes"), "risk class merger or acquisition needs two newsrooms")
        self.assertEqual(copy.risk_hold(h, "", ["Reuters", "WSJ"], "", "unchecked"),
                         "risk class merger or acquisition needs a second-pass yes")
        self.assertEqual(copy.risk_hold("Apple ships a red phone", "", ["WSJ"], "", ""), "")

    def test_an_institutions_own_statement_counts_once(self):
        h = "ECB holds rates at 2%"
        self.assertEqual(copy.risk_hold(h, "", ["European Central Bank"], "European Central Bank", "yes"),
                         "risk class central-bank decision needs two newsrooms")
        self.assertEqual(copy.risk_hold(h, "", ["European Central Bank", "Reuters"], "European Central Bank", "yes"), "")

    def test_the_audit_holds_a_new_post(self):
        post = {"headlines": ["Clariant agrees to buy Ashland for $4.7 billion"], "dek": "The deal is all cash.",
                "body": "Clariant agreed the deal on Monday. It expects to close next year.", "sources": ["WSJ"],
                "topic": "Business", "second_pass": "yes", "created": "2026-12-01T09:00:00+00:00"}
        self.assertIn("risk class merger or acquisition needs two newsrooms", desk.audit(post))
        self.assertNotIn("risk class merger or acquisition needs two newsrooms", desk.audit(dict(post, created="2026-11-29T09:00:00+00:00")))

    def test_the_queue_step_drops_it_and_the_record_keeps_the_verdict(self):
        s = {"dek": "", "outlets": ["WSJ"], "second_pass": "yes"}
        self.assertEqual(desk.risk_hold_of("Clariant agrees to buy Ashland", s), "risk class merger or acquisition needs two newsrooms")
        src = open(desk.__file__).read()
        self.assertIn('"second_pass": s.get("second_pass", "")', src)

    def test_with_the_second_pass_off_only_the_newsrooms_count(self):
        s = {"dek": "", "outlets": ["WSJ", "Reuters"]}
        with mock.patch.object(copy, "switch", lambda name: False):
            self.assertEqual(desk.risk_hold_of("Clariant agrees to buy Ashland", s), "")


if __name__ == "__main__":
    unittest.main()
