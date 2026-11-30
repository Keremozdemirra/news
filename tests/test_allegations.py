"""E024: a crime or misconduct put to a named party is attributed, carries the accused's response when a source has one,
and is held when no source does; a court's own finding is stated as the court's."""
import unittest

from aidaily import copy, desk

SRC = {"title": "Taiwan blocks Xiaohongshu", "summary": "Taiwan's interior ministry said the app was linked to 1,700 fraud cases. "
       "Xiaohongshu did not respond to a request for comment."}


class Allegations(unittest.TestCase):
    def test_stated_as_fact_is_rejected(self):
        got = copy.allegation_problems(SRC, {"headline": "Taiwan blocks Chinese app Xiaohongshu over fraud",
                                             "dek": "Xiaohongshu did not respond to a request for comment."})
        self.assertEqual(got, ["headline: states an allegation as fact; say who alleges it: 'Taiwan blocks Chinese app Xiaohongshu over fraud'"])

    def test_attributed_with_the_response_passes(self):
        self.assertEqual(copy.allegation_problems(SRC, {"headline": "Taiwan blocks Xiaohongshu, citing fraud the ministry alleges",
                                                        "dek": "Xiaohongshu did not respond to a request for comment."}), [])
        self.assertEqual(copy.allegation_problems(SRC, {"headline": "OpenAI countersues Apple for stealing trade secrets",
                                                        "dek": "Apple did not respond."}), [])

    def test_a_response_the_sources_give_must_be_in_the_copy(self):
        got = copy.allegation_problems(SRC, {"headline": "Taiwan's ministry says Xiaohongshu is linked to fraud cases"})
        self.assertEqual(got, ["the sources give the response ('did not respond'); the copy leaves it out"])

    def test_no_response_anywhere_holds_the_story(self):
        st = {"title": "t", "summary": "Prosecutors accuse the CEO of fraud."}
        self.assertEqual(copy.allegation_problems(st, {"headline": "Prosecutors accuse CEO of fraud"}),
                         ["an allegation with no response from the accused in any source: held"])

    def test_a_court_finding_and_a_basketball_steal_are_not_allegations(self):
        self.assertEqual(copy.allegation_problems({"title": "t", "summary": "x"}, {
            "headline": "Wembanyama adds four steals", "linkedin_post": "The court found that Sarkozy sought illegal financing."}), [])

    def test_the_writer_is_told_and_verify_and_the_audit_check_it(self):
        self.assertIn('never state it as fact, and give the accused\'s response', copy.PROMPT)
        self.assertIn("an allegation with no response from the accused in any source: held",
                      copy.verify({"title": "t", "summary": "Prosecutors accuse the CEO of fraud."},
                                  {"headline": "Prosecutors accuse CEO of fraud"}))
        post = {"headlines": ["Taiwan blocks Chinese app Xiaohongshu over fraud"], "dek": "The ministry says so.",
                "body": "The block lasts a year. Xiaohongshu did not respond.", "sources": ["Reuters", "BBC"], "topic": "Tech",
                "created": "2026-12-01T09:00:00+00:00"}
        self.assertTrue(any("states an allegation as fact" in x for x in desk.audit(post)))


if __name__ == "__main__":
    unittest.main()


class NamedOnly(unittest.TestCase):
    def test_a_sentence_that_names_no_one_is_no_allegation(self):
        self.assertEqual(copy.allegation_problems({"title": "t", "summary": "Police broke up a ring."},
                                                  {"headline": "Police target a ring of smugglers"}), [])


class Labels(unittest.TestCase):
    """A party or group carries the house label (desk.json "labels"), or one the sources use, or none."""
    SRC = {"title": "Spain votes", "summary": "The far-right Vox party could enter government. Houthi rebels fired at ships."}

    def test_a_label_the_sources_use_or_none_passes(self):
        for h in ("Spain's far-right Vox could enter government", "Spain's Vox party could enter government",
                  "Houthi rebels fire at ships"):
            self.assertEqual(copy.label_problems(self.SRC, {"headline": h}), [], h)

    def test_a_label_of_the_writers_own_is_rejected(self):
        self.assertEqual(copy.label_problems(self.SRC, {"headline": "Spain's extremist Vox could enter government"}),
                         ["headline: labels Vox 'extremist', which no source does"])
        self.assertEqual(copy.label_problems(self.SRC, {"dek": "Vox, a populist party, could join."}),
                         ["dek: labels Vox 'populist', which no source does"])

    def test_the_house_table_overrides(self):
        from unittest import mock
        with mock.patch.object(copy, "label_table", lambda: {"vox": "hard-right"}):
            self.assertEqual(copy.label_problems(self.SRC, {"headline": "Spain's far-right Vox could enter government"}),
                             ["headline: labels Vox 'far-right'; the house label is 'hard-right'"])
            self.assertEqual(copy.label_problems(self.SRC, {"headline": "Spain's hard-right Vox could enter government"}), [])

    def test_the_table_starts_empty_for_the_owner(self):
        import json
        self.assertEqual(json.loads((desk.HERE / "desk.json").read_text())["labels"], {})
        self.assertIn("A party or group gets no label of your own", copy.PROMPT)
