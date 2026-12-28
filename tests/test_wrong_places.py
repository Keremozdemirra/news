"""Six pictures of the wrong place the late picker would have taken (29 December)."""
import unittest

from aidaily import entities as E, homeland

CASES = [("Nigeria's national grid collapses", "Cooling Tower of Rooppur Nuclear Power Plant (3).jpg", "Nuclear power plants in India"),
         ("US approves Telecom Italia's sale of Sparkle in Italy", "The Kohinoor by Auro Realty, Sparkle Tower south face.jpg", "Buildings in India"),
         ("Tesco plans drone delivery in northwest England", "TESCO building near main station in Brno, Brno-City District.jpg", ""),
         ("Swiss Parliament votes to rejoin Erasmus+", "The European Commission in Bulgaria (37850509161).jpg", "2017 in Sofia"),
         ("US and Vietnam sign trade document at G20 summit in Florida", "G20 South Africa leaders photo 000186343.jpg", "")]


class Places(unittest.TestCase):
    def test_a_picture_of_another_country_is_known_as_one(self):
        for headline, file_, cats in CASES:
            want = homeland.story_home({"headline": headline})
            self.assertTrue(homeland.wrong_country(file_, cats, {}, want), headline)

    def test_a_stop_named_after_a_place_is_not_the_place(self):
        self.assertTrue(E.street_of("Federal Courthouse", "Federal Courthouse streetcar stop Oklahoma City OK.jpg"))


if __name__ == "__main__":
    unittest.main()
