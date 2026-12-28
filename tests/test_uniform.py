"""Eisenkot, prime minister, drawn in the uniform he wore as chief of staff ten years ago (29 December). The texts are
Commons' own for the three files."""
import unittest

from aidaily import entities as E

DUNFORD = ("160804-D-PB383-018 (28695500081) (cropped).jpg Marine Gen. Joseph F. Dunford Jr., chairman of the Joint Chiefs "
           "of Staff, hosted his counterpart Israel Defense Forces Chief of the General Staff Lt. Gen. Gadi Eizenkot, in "
           "Washington D.C. | Gadi Eizenkot in 2016 | Portrait photographs of Gadi Eizenkot")
EMBASSY = ("Gadi Eizenkot (2016).jpg Israeli Defense Forces Chief of Staff Gadi Eizenkot at the IDF headquarters in Tel Aviv. "
           "| IDF soldiers with flags of Israel | Portrait photographs of Gadi Eizenkot")
OFFICE = ("Gadi Eisenkot, December 2026.jpg Israeli Prime Minister Gadi Eisenkot's official portrait, December 2026 "
          "| Portrait photographs of Gadi Eizenkot | Israeli insignia")


class Uniform(unittest.TestCase):
    def test_a_civilian_now_is_not_shown_in_uniform(self):
        for text in (DUNFORD, EMBASSY):
            self.assertTrue(E.uniformed("Gadi Eizenkot", "Prime Minister of Israel, former IDF chief of staff", text))
        self.assertFalse(E.uniformed("Gadi Eizenkot", "Prime Minister of Israel", OFFICE))

    def test_a_soldier_now_keeps_the_uniform(self):
        for text in (DUNFORD, EMBASSY):
            self.assertFalse(E.uniformed("Gadi Eizenkot", "IDF Chief of the General Staff", text))

    def test_another_persons_rank_or_a_civil_office_is_not_a_uniform(self):
        self.assertFalse(E.uniformed("Gadi Eizenkot", "Prime Minister of Israel",
                                     "Prime Minister Gadi Eizenkot meets Gen. Charles Brown"))
        self.assertFalse(E.uniformed("Pam Bondi", "US Attorney General", "Attorney General Pam Bondi.jpg"))
        self.assertFalse(E.uniformed("Susie Wiles", "White House chief of staff", "Chief of Staff Susie Wiles.jpg"))


if __name__ == "__main__":
    unittest.main()
