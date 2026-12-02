"""2026-12-02 audit items 4 and 9. The site showed headlines the social gate refuses ($45 billion in 2026 over a report of
$40 billion in 2027; "Bankrupt Character.AI" with no bankruptcy anywhere); the gate itself over-fired on "drop John Wayne's name"
and on "AI" against "artificial intelligence". Each fix is tested with the false case and with the invented claim that must
still be held. The related list needs a headline word in common, not two words of "the Associated Press reported"."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from aidaily import copy, desk, site  # noqa: E402


def post(head, dek, body, **kw):
    p = {"id": "2026-12-01-1000-1", "created": "2026-12-01T10:00:00+00:00", "published": "2026-12-01T10:30:00+00:00",
         "status": "web", "topic": "Business", "headlines": [head], "dek": dek, "body": body, "so_what": ""}
    p.update(kw)
    return p


class DropIsAFall(unittest.TestCase):
    def test_dropping_a_name_is_not_a_fall(self):
        for h in ("Orange County board votes 3-2 to drop John Wayne's name from airport", "Firm drops lawsuit against rival",
                  "Judge drops charges", "Bank drops out of deal"):
            self.assertEqual([x for x in desk.headline_claims(h, "The board voted.", "It was a vote.") if "fall" in x], [], h)

    def test_a_price_that_drops_is_still_held_without_a_fall_in_the_text(self):
        for h in ("Oil drops 3% on supply", "Yields drop to 4%", "Shares drop as rates rise", "Stocks drop"):
            got = desk.headline_claims(h, "Traders watched the market.", "Nothing else happened.")
            self.assertTrue([x for x in got if "a fall" in x], h)
        self.assertEqual([x for x in desk.headline_claims("Oil drops 3% on supply", "Crude fell 3%.", "") if "a fall" in x], [])


class Abbreviations(unittest.TestCase):
    H = "Asian tech stocks rise as investors return to AI shares"
    D = "Most Asian markets gained Tuesday, while analysts questioned whether the rally in artificial intelligence plays would last."
    B = "US stock futures start December with modest gains. US stocks rose as the AI rebound continued."

    def test_ai_is_artificial_intelligence_and_a_return_is_a_rebound(self):
        self.assertEqual(desk.headline_claims(self.H, self.D, self.B), [])

    def test_an_invented_cause_is_still_held(self):
        for h in ("Asian tech stocks rise as regulators ban Nvidia chips", "Asian tech stocks rise after Trump fires Powell"):
            self.assertTrue([x for x in desk.headline_claims(h, self.D, self.B) if "cause" in x], h)

    def test_other_expansions(self):
        self.assertEqual(desk.headline_claims("Gold climbs as Fed holds rates", "Gold rose after the Federal Reserve held rates steady.", ""),
                         [])
        self.assertEqual([x for x in desk.headline_claims("Gold climbs after US sanctions Iran", "Gold rose after the United States sanctioned Iran.", "") if "cause" in x], [])
        self.assertTrue(desk.headline_claims("Gold climbs after ECB hikes rates", "Gold rose after the Federal Reserve held rates steady.", ""))

    def test_us_the_pronoun_is_not_the_united_states(self):
        self.assertNotIn("unit", desk._claim_stems("give us time"))


class Outcomes(unittest.TestCase):
    def test_declines_to_appear_carries_refuses_to_testify(self):
        self.assertEqual(desk.headline_claims("Senator says Lutnick refuses to testify", "Lutnick declines to appear at the hearing.", ""), [])

    def test_a_name_with_a_number_is_no_figure(self):
        self.assertEqual(desk.headline_claims("Channel 4 pulls Huw Edwards documentary", "The broadcaster paused it.", "A pause."), [])
        self.assertEqual([x for x in desk.headline_claims("Channel 4 pulls 5 documentaries", "The broadcaster paused them.", "") if "number" in x],
                         ["headline number 5 is not in the dek or report"])

    def test_dollars_and_words_are_one_figure(self):
        self.assertEqual(desk.headline_claims("Firm sells data for $10M", "It sells data for 10 million dollars.", ""), [])

    def test_bankrupt_needs_a_bankruptcy(self):
        h = "Bankrupt Character.AI plans to sell user data for $10M"
        self.assertTrue([x for x in desk.headline_claims(h, "Character.AI was once worth more than $1 billion.", "Sale for $10M.") if "bankruptcy" in x])
        self.assertEqual([x for x in desk.headline_claims(h, "Character.AI filed for bankruptcy.", "Sale for $10M.") if "bankruptcy" in x], [])


class Contradiction(unittest.TestCase):
    H = "OpenAI is on pace to burn $45 billion in cash in 2026, The Information says"
    D = "OpenAI is spending aggressively to keep pace with rivals such as Anthropic."

    def test_a_rival_figure_is_held_even_when_the_writer_verified_the_source(self):
        got = desk.headline_claims(self.H, self.D, "The people familiar say OpenAI is on track to burn $40 billion in cash in 2026.",
                                   numbers_grounded=True)
        self.assertEqual(len(got), 1)
        self.assertIn("45 billion contradicts the 40 billion", got[0])

    def test_a_figure_for_another_year_is_a_gap_not_a_contradiction(self):
        """2026-12-01-1915-1 was held for this: both newsrooms said $45 billion for 2026, the report gave $40 billion for 2027."""
        self.assertEqual(desk.headline_claims(self.H, self.D, "The people familiar say OpenAI is on track to burn $40 billion in cash in 2027.",
                                              numbers_grounded=True), [])

    def test_a_figure_the_report_left_out_is_not_a_contradiction(self):
        self.assertEqual(desk.headline_claims(self.H, self.D, "", numbers_grounded=True), [])
        self.assertEqual(desk.headline_claims("Exports hit a record $121.6 billion", "Chip shipments rose to $62.98 billion.", "A record.",
                                              numbers_grounded=True), [])

    def test_a_sum_or_difference_is_the_same_figure(self):
        self.assertEqual(desk.headline_claims("Amazon plans to raise $13 billion in notes", "Buyers may take $2 billion more, a total of $15 billion.", "",
                                              numbers_grounded=True), [])


class SiteHeadline(unittest.TestCase):
    OPENAI = ("OpenAI is on pace to burn $45 billion in cash in 2026, The Information says", "OpenAI is spending to keep pace.",
              "The people familiar say OpenAI is on track to burn $40 billion in cash in 2026.")

    def sealed(self, p):
        p["supported"] = copy.fingerprint(p["headlines"][0], p["dek"], p["body"])
        return p

    def test_a_headline_the_page_contradicts_holds_the_article(self):
        ok, held = site.quarantine([self.sealed(post(*self.OPENAI)), post("Fine story", "A dek.", "A body.")])
        self.assertEqual([p["id"] for p in ok], ["2026-12-01-1000-1"])
        self.assertEqual(len(held), 1)
        self.assertIn("contradicts", held[0]["reasons"][0])

    def test_the_cover_headline_that_the_page_carries_is_shown_instead(self):
        p = self.sealed(post(*self.OPENAI, cover="OpenAI is on track to burn $40 billion in 2026"))
        shown, why = site.supported_headline(p)
        self.assertEqual(why, [])
        self.assertEqual(shown["headlines"][0], "OpenAI is on track to burn $40 billion in 2026")
        self.assertEqual(p["headlines"][0], self.OPENAI[0])  # the queue's post is untouched

    def test_a_variant_the_page_does_not_carry_does_not_rescue_it(self):
        p = self.sealed(post(*self.OPENAI, cover="OpenAI burns $50 billion"))
        self.assertTrue(site.supported_headline(p)[1])

    def test_a_supported_headline_and_an_old_article_are_left_alone(self):
        p = post("Amazon plans to raise $13 billion in notes", "A sale.", "It is private.")
        p["supported"] = copy.fingerprint(p["headlines"][0], p["dek"], p["body"])
        self.assertEqual(site.supported_headline(p), (p, []))
        old = post(*self.OPENAI, created="2026-11-29T10:00:00+00:00")
        self.assertEqual(site.supported_headline(old), (old, []))

    def test_an_unsupported_number_is_held_on_the_site_too(self):
        self.assertTrue(site.supported_headline(post("Amazon plans to raise $13 billion in notes", "A sale.", "It is private."))[1])


class Related(unittest.TestCase):
    def story(self, i, head, dek, topic="Politics"):
        return {"id": i, "published": f"2026-12-01T1{i[-1]}:00:00+00:00", "headlines": [head], "dek": dek, "topic": topic}

    def test_two_stories_that_both_quote_the_ap_are_not_related(self):
        schumer = self.story("a1", "Senate Democrats re-elect Chuck Schumer as their leader",
                             "Schumer beat Chris Van Hollen, the Associated Press reported.")
        apple = self.story("a2", "Apple licenses news from CNN and LA Times for Siri AI",
                           "The publishers include the Associated Press, The Atlantic and Axios, Apple said Monday.", topic="Tech")
        self.assertEqual(site.related(schumer, [schumer, apple]), [])

    def test_a_story_with_the_names_of_the_headline_is_related(self):
        a = self.story("a1", "Senate Democrats re-elect Chuck Schumer as their leader", "Schumer beat Chris Van Hollen of Maryland.")
        b = self.story("a2", "Van Hollen says he has more than 15 votes against Schumer", "Van Hollen needs 28 senators against Schumer.")
        self.assertEqual(site.related(a, [a, b]), [b])

    def test_words_only_in_the_summaries_are_not_enough(self):
        a = self.story("a1", "Regulators fine bank over lending", "The lender faces mortgage penalties and compliance reviews.")
        b = self.story("a2", "Council backs new housing plan", "Mortgage penalties and compliance reviews loom for builders.")
        self.assertEqual(site.related(a, [a, b]), [])


class RolesAndRatings(unittest.TestCase):
    """Held on 2026-12-01 although the page carried them: a role is not a cause, a rating is not a purchase, a stake is a deal."""

    def test_returns_as_prime_minister_is_a_role(self):
        got = desk.headline_claims("Kristersson returns as Sweden's prime minister to lead minority government", "He was re-elected Monday.", "")
        self.assertEqual([x for x in got if "cause" in x], [])

    def test_a_real_cause_after_the_verb_is_still_held(self):
        got = desk.headline_claims("Kristersson returns after a coup attempt", "He was re-elected Monday.", "")
        self.assertTrue([x for x in got if "cause" in x])

    def test_upgrade_to_buy_is_a_rating_not_a_deal(self):
        self.assertEqual(desk.headline_claims("UBS upgrades Affirm to buy with a $90 price target", "UBS raised its rating from neutral.", "It sees $90."), [])
        self.assertTrue([x for x in desk.headline_claims("Clariant to buy Ashland for a fee", "Ashland is listed.", "It trades.") if "deal" in x])

    def test_a_stake_and_a_commitment_are_deals(self):
        self.assertEqual(desk.headline_claims("Ujala Cygnus buys majority stake in Deep Hospital", "The stake is a partnership.", ""), [])
        self.assertEqual(desk.headline_claims("Meta agrees to ease illegal content reporting in EU", "The Commission secured the commitments.", ""), [])
        self.assertTrue([x for x in desk.headline_claims("Meta buys TikTok", "The Commission secured a ruling.", "") if "deal" in x])

    def test_outperformed_is_beat(self):
        self.assertEqual(desk.headline_claims("Summit shares jump after drug beats Keytruda in trial", "The drug outperformed Keytruda and shares rose 70%.", ""), [])


if __name__ == "__main__":
    unittest.main()
