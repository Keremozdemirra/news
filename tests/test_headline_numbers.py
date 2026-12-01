"""2026-12-01: 17 of 21 evening cards were held, most for "headline number N is not in the dek or report". The writer
checks every headline number against the source (copy.verify), then cuts the report's sentence that restates the headline,
which carried the number. The desk check now trusts a number the writer verified, reads a plain year, a name with a number
("Channel 4") and spelled numbers as what they are, and still holds a number nobody stated."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from aidaily import copy, desk  # noqa: E402

H = "OpenAI is on pace to burn $45 billion in cash in 2026, The Information says"
D = "OpenAI is spending aggressively to keep pace with rivals such as Anthropic."


def nums(got):
    return [x for x in got if x.startswith("headline number")]


class Numbers(unittest.TestCase):
    def test_a_plain_year_is_not_a_figure(self):
        self.assertEqual(nums(desk.headline_claims(H, "OpenAI burns $45 billion.", "")), [])
        self.assertEqual(nums(desk.headline_claims("Budget deficit seen at 2027 levels", "It rises.", "")), [])

    def test_a_year_shaped_figure_is_still_checked(self):
        self.assertEqual(nums(desk.headline_claims("Data of 5,102 people leaked", "The leak covers 5,042 staff.", "")),
                         ["headline number 5102 is not in the dek or report"])
        self.assertEqual(nums(desk.headline_claims("Profit hits $2026 million", "Profit rose.", "")),
                         ["headline number 2026 is not in the dek or report"])

    def test_the_unit_forms_of_one_figure_match(self):
        for text in ("It will burn $45bn.", "It will burn 45 billion dollars.", "It will burn $45B.", "Burn of $45 billion."):
            self.assertEqual(nums(desk.headline_claims(H, text, "")), [], text)

    def test_a_percent_matches_its_own_number(self):
        self.assertEqual(nums(desk.headline_claims("Sales rise 10% in November", "Sales were up 10 percent.", "")), [])
        self.assertEqual(nums(desk.headline_claims("Sales rise 10% in November", "Sales were up 12 percent.", "")),
                         ["headline number 10 is not in the dek or report"])

    def test_a_number_the_text_never_states_is_held(self):
        self.assertEqual(nums(desk.headline_claims(H, D, "The people familiar say it will burn $40 billion in 2027.")),
                         ["headline number 45 is not in the dek or report"])

    def test_a_spelled_number_matches(self):
        self.assertEqual(nums(desk.headline_claims("FAA names 13 sites in review", "Thirteen sites were reviewed.", "")), [])

    def test_a_name_with_its_number_is_not_a_figure(self):
        self.assertEqual(nums(desk.headline_claims("Channel 4 pulls Huw Edwards documentary hours before broadcast",
                                                   "The chief executive paused the broadcast.", "")), [])
        # a date is a figure
        self.assertEqual(nums(desk.headline_claims("FAA chief blames router for Nov. 13 ground stop", "A router failed.", "")),
                         ["headline number 13 is not in the dek or report"])

    def test_a_number_the_writer_verified_is_not_held_for_missing_from_the_report(self):
        head = "Amazon plans to raise $13 billion in convertible notes sale"
        dek = "Initial buyers have an option to take up to $2 billion more."
        self.assertEqual(nums(desk.headline_claims(head, dek, "")), ["headline number 13 is not in the dek or report"])
        self.assertEqual(desk.headline_claims(head, dek, "", numbers_grounded=True), [])

    def test_audit_uses_the_fingerprint(self):
        post = {"headlines": [H], "dek": D, "body": "It is on track to burn $40 billion in 2027."}
        post["supported"] = copy.fingerprint(H, D, post["body"])
        grounded = [x for x in desk.audit(dict(post, created="2026-12-01T20:00:00+00:00")) if "headline number" in x]
        self.assertEqual(grounded, [])
        edited = dict(post, body="Edited by hand later.", created="2026-12-01T20:00:00+00:00")
        self.assertTrue([x for x in desk.audit(edited) if "headline number 45" in x])


class Outcomes(unittest.TestCase):
    def test_passes_in_a_poll_is_not_an_approval(self):
        self.assertEqual(desk.headline_claims("Cannes mayor Lisnard passes Mélenchon in new French presidential poll",
                                              "The mayor ranks ahead in the latest poll.", ""), [])
        self.assertTrue(desk.headline_claims("Senate passes budget bill", "Senators met.", ""))

    def test_declines_to_appear_is_a_refusal(self):
        self.assertEqual(desk.headline_claims("Senator says Lutnick refuses to testify", "Lutnick declines to appear.", ""), [])

    def test_a_historic_low_is_a_record(self):
        self.assertEqual(desk.headline_claims("Iran's rial hits a record low", "It fell to historic levels.", ""), [])

    def test_a_party_name_and_an_ordinal_are_not_firsts(self):
        for h in ("Labour urged to form coalition with New Zealand First", "Bangladesh bat first against South Africa in first ODI"):
            self.assertEqual(desk.headline_claims(h, "The teams met.", ""), [], h)
        self.assertTrue(desk.headline_claims("Firm makes first profit", "It earned money.", ""))

    def test_takes_over_as_is_a_succession_not_a_deal(self):
        self.assertEqual(desk.headline_claims("Sara Brenner takes over as acting FDA commissioner", "She returns.", ""), [])
        self.assertTrue(desk.headline_claims("Firm takes over rival", "It met rivals.", ""))


class CauseTrim(unittest.TestCase):
    def test_an_unsupported_cause_is_cut_from_the_headline(self):
        self.assertEqual(copy.trim_unsupported_cause("Nasdaq edges higher at the open as chip and crypto stocks lead",
                                                     "U.S. stocks were ticking higher in early trading.", ""),
                         "Nasdaq edges higher at the open")

    def test_a_supported_cause_stays(self):
        h = "Nasdaq edges higher as chip stocks lead"
        self.assertEqual(copy.trim_unsupported_cause(h, "Chip stocks lead the market higher.", ""), h)

    def test_a_short_headline_is_not_cut_to_nothing(self):
        h = "Stocks fall after election loss"
        self.assertEqual(copy.trim_unsupported_cause(h, "Shares moved.", ""), h)


if __name__ == "__main__":
    unittest.main()
