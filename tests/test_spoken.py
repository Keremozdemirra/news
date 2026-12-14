"""The narration script gate: spoken rhythm, no stock AI phrasing, numbers as words, nothing beyond the copy."""
import unittest
from unittest import mock

from aidaily import spoken

PUB = ("France enters recession after GDP falls 0.2% in third quarter. The country has now posted two consecutive "
       "quarters of negative growth. INSEE had earlier reported stagnation. Le Monde in English")
GOOD = ("France has slipped into recession, its stats office says. The economy shrank by zero point two percent "
        "in the third quarter. That's the second quarter in a row it got smaller. The office had first called the "
        "quarter flat. For people in France, two shrinking quarters usually mean slower hiring next year, Le Monde in "
        "English reports.")
FACTS = ["The country has now posted two consecutive quarters of negative growth."]


class Gate(unittest.TestCase):
    def test_a_plain_spoken_script_passes(self):
        self.assertEqual(spoken.gate(GOOD, FACTS, PUB), [])

    def test_a_fact_quoted_with_its_published_label_still_counts(self):
        labelled = ["Summary: The country has now posted two consecutive quarters of negative growth."]
        self.assertEqual(spoken.gate(GOOD, labelled, PUB), [])
        self.assertTrue(any("not quoted" in p for p in spoken.gate(GOOD, ["Summary: France grew fast."], PUB)))

    def test_stock_phrasing_questions_and_dashes_fail(self):
        for bad, why in (("In a significant development, " + GOOD, "banned"), (GOOD + " What does this mean?", "question"),
                         (GOOD.replace("recession,", "recession — again,"), "dash"),
                         (GOOD + " This shows the stakes are high.", "banned"),
                         (GOOD.replace("The economy", "It is not just the economy but the economy"), "not X but Y")):
            self.assertTrue(any(why in p for p in spoken.gate(bad, FACTS, PUB)), why)

    def test_numbers_must_be_said_as_words(self):
        for n in ("0.2%", "$5 billion", "21.5 trillion", "500bn", "11,000"):
            probs = spoken.gate(GOOD.replace("zero point two percent", n), FACTS, PUB)
            self.assertTrue(any("number" in p for p in probs), n)
        self.assertEqual(spoken.gate(GOOD.replace("third quarter", "third quarter of 2026"), FACTS, PUB), [])

    def test_length_and_sentence_size(self):
        self.assertTrue(any("words" in p for p in spoken.gate("France is in recession.", FACTS, PUB)))
        long_ = GOOD.replace("For people", " ".join(["word"] * 22) + ". For people")
        self.assertTrue(any("long sentence" in p for p in spoken.gate(long_, FACTS, PUB)))

    def test_nothing_beyond_the_published_copy(self):
        probs = spoken.gate(GOOD.replace("Le Monde in English", "Bloomberg"), FACTS, PUB)
        self.assertTrue(any("Bloomberg" in p for p in probs))
        self.assertTrue(any("not quoted" in p for p in spoken.gate(GOOD, ["France left the euro."], PUB)))
        self.assertTrue(any("no facts" in p for p in spoken.gate(GOOD, [], PUB)))

    def test_four_retries_with_the_findings_then_give_up(self):
        prompts = []

        def ask(p):
            prompts.append(p)
            return '{"script": "Too short.", "facts": []}'
        post = {"headlines": ["France enters recession"], "dek": "", "body": "", "sources": ["Le Monde"]}
        script, probs = spoken.write(post, ask=ask)
        self.assertTrue(probs)
        self.assertEqual(len(prompts), 5)
        self.assertIn("failed these checks", prompts[4])


class Stiff(unittest.TestCase):
    def test_a_sentence_that_restates_an_earlier_one_fails(self):
        bad = GOOD.replace("The office had first called the quarter flat.", "The economy shrank in the third quarter, the office says.")
        self.assertTrue(any("restates" in p for p in spoken.gate(bad, FACTS, PUB)))

    def test_stiff_links_and_a_bare_point_fail(self):
        for bad, why in ((GOOD.replace("The office had first", "Earlier on, the office had first"), "banned"),
                         (GOOD.replace("zero point two", "point two"), "zero point"),
                         (GOOD.replace("The office had first called the quarter flat.", "Le Monde in English reported."), "own")):
            self.assertTrue(any(why in p for p in spoken.gate(bad, FACTS, PUB)), why)

    def test_dollar_amounts_come_from_the_ecb_rates(self):
        m = {"fx": {"rates": {"USD": 1.1, "JPY": 170.0}}}
        self.assertEqual(spoken.conversions("profit of 1.7 trillion yen", m), "1.7 trillion yen = about 11.0 billion dollars")
        self.assertEqual(spoken.conversions("21.5 trillion won", m), "")


class Narration(unittest.TestCase):
    def test_a_long_narration_stretches_the_beats_never_cuts(self):
        from aidaily import shortforms as SF
        plan = SF.timeline("b", [(["h"], 6.0), (["f"], 6.0), (["s"], 6.0)], "e")
        longer = SF.stretch(plan, plan[1] + 6)
        self.assertAlmostEqual(longer[1], plan[1] + 6)
        self.assertEqual(longer[0][-1][3], "end")
        self.assertGreater(longer[0][-1][1], plan[0][-1][1])
        self.assertIs(SF.stretch(plan, plan[1] - 1), plan)



class NearMiss(unittest.TestCase):
    def test_a_near_miss_on_length_still_voices_but_accuracy_never_does(self):
        post = {"headlines": ["France enters recession"], "dek": "", "body": "", "sources": ["Le Monde"]}
        with mock.patch.object(spoken, "gate", return_value=["63 words, not 45-62", "long sentence (27 words): But"]):
            self.assertEqual(spoken.write(post, ask=lambda p: '{"script": "A script.", "facts": []}')[1], [])
        with mock.patch.object(spoken, "gate", return_value=["63 words, not 45-62", "fact not quoted from the published copy: x"]):
            self.assertTrue(spoken.write(post, ask=lambda p: '{"script": "A script.", "facts": []}')[1])
        with mock.patch.object(spoken, "gate", return_value=["90 words, not 45-62"]):
            self.assertTrue(spoken.write(post, ask=lambda p: '{"script": "A script.", "facts": []}')[1])



class SpokenNews(unittest.TestCase):
    """11 Dec 2026 audit of the last ten Shorts: reporters' notes read aloud, newsrooms hung on sentence ends, a broken
    sentence and a percentage of the wrong group, all passed by the gate."""
    PUB = ("AI attacks hit at least 17 states' unemployment systems, US official says. An official in an affected state said "
           "the US Department of Labor was told of the attacks at a meeting with states Wednesday. The official was not "
           "authorized to speak publicly. Associated Press CNA")

    def test_a_reporters_note_fails(self):
        for note in ("That official wasn't authorized to speak publicly.", "A US official gave that count.",
                     "The bank declined to comment.", "He spoke on condition of anonymity."):
            self.assertTrue(spoken.REPORTING.search(note), note)
        self.assertFalse(spoken.REPORTING.search("The official said the attacks began on December fourth."))

    def test_a_newsroom_on_the_end_of_a_sentence_fails_a_person_does_not(self):
        script = ("AI-enabled attacks have hit unemployment systems in at least seventeen states. The Labor Department heard "
                  "about them at a meeting with states on Wednesday, CNA reports. An official in one affected state described "
                  "that meeting, and the attacks are still being looked at by the states.")
        probs = spoken.gate(script, ["at a meeting with states Wednesday"], self.PUB, outlets=["CNA", "Associated Press"])
        self.assertTrue(any("newsroom hung" in p for p in probs), probs)
        probs = spoken.gate(script.replace(", CNA reports.", ", the official said."), ["at a meeting with states Wednesday"],
                            self.PUB, outlets=["CNA", "Associated Press"])
        self.assertFalse(any("newsroom hung" in p for p in probs), probs)

    def test_the_read_back_turns_listed_sentences_into_findings(self):
        found = spoken.read_back("x", "y", lambda p: '{"bad": [{"sentence": "Thirty-three percent of them oppose it.", '
                                                     '"why": "a share of the supporters, not of those polled"}]}')
        self.assertEqual(len(found), 1)
        self.assertIn("share of the supporters", found[0])
        self.assertEqual(spoken.read_back("x", "y", lambda p: '{"bad": []}'), [])
        self.assertEqual(spoken.read_back("x", "y", lambda p: "no json"), [])  # off format: a second pair of eyes, not a stop

    def test_a_read_back_finding_sends_the_draft_back(self):
        replies = iter(['{"script": "%s", "facts": ["%s"]}' % (GOOD.replace(", Le Monde in English reports.", "."), FACTS[0]),
                        '{"bad": [{"sentence": "x", "why": "broken"}]}',
                        '{"script": "%s", "facts": ["%s"]}' % (GOOD.replace(", Le Monde in English reports.", "."), FACTS[0]),
                        '{"bad": []}'])
        prompts = []

        def ask(p):
            prompts.append(p)
            return next(replies)
        script, probs = spoken.write({"headlines": ["France enters recession after GDP falls 0.2% in third quarter"],
                                      "dek": PUB, "body": "", "sources": ["Le Monde in English"]}, ask=ask)
        self.assertEqual(probs, [])
        self.assertEqual(len(prompts), 4)
        self.assertIn("read back: broken", prompts[2])


class FirstLine(unittest.TestCase):
    def test_the_first_sentence_may_not_restate_the_headline_on_screen(self):
        """12 Dec 2026, JQrErfKcp5I: the first spoken line repeated the headline the viewer was reading."""
        from aidaily import spoken
        h = "Modi arrives in Toronto to seek trade deal with Canada"
        said = lambda first: [p for p in spoken.gate(first + " The rest follows here.", ["x"], first, headline=h) if "restates the headline" in p]
        self.assertTrue(said("Modi arrived in Toronto seeking a trade deal with Canada."))
        self.assertFalse(said("Indian Prime Minister Narendra Modi landed in Toronto on Friday."))
        self.assertFalse([p for p in spoken.gate("Modi arrived in Toronto seeking a trade deal with Canada.", ["x"], "x") if "restates the headline" in p])


if __name__ == "__main__":
    unittest.main()
