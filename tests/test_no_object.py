""""Caixin says an AI-powered hack hit" was live on 27 and 28 Dec 2026: the headline stopped before the object."""
import unittest

from aidaily import desk

CUT = ["Caixin says an AI-powered hack hit", "Russian strikes hit", "Lenovo confirms it acquires", "Court in Manila rejects"]
# stored headlines that end on a word that only looks like a verb wanting more
WHOLE = ["SAP explores at least 10,000 job cuts", "Vietnam expects to sign US trade deal to limit tariff hit",
         "Tiger that escaped Indian zoo dodges capture after dart hit", "Nikkei says JERA enters talks, Nikkei says",
         "Scotland's government plans to oppose UK cut to electric vehicle targets", "The film is a smash hit"]


class NoObject(unittest.TestCase):
    def test_a_verb_left_without_its_object_holds_the_post(self):
        for h in CUT:
            self.assertIn("headline ends on a verb without its object",
                          desk.audit({"headlines": [h], "created": "2026-12-29T10:00:00+00:00"}), h)

    def test_nouns_and_attributions_pass(self):
        for h in WHOLE:
            self.assertIsNone(desk.NO_OBJECT.search(h), h)


if __name__ == "__main__":
    unittest.main()
