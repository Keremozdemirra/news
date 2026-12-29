"""A building stands for its company only when a reader can tell whose it is (29 December)."""
import unittest
from unittest import mock

from aidaily import entities as E, templates as T


class Buildings(unittest.TestCase):
    def ask(self, file_, about="", name="Tencent", mode="", told="", sport=False, own=()):
        with mock.patch.object(E, "main_pictures", return_value=set(own)):
            return E.recognisable(file_, about, name, mode, told, sport)

    def test_an_unmarked_tower_is_refused(self):
        self.assertFalse(self.ask("Binhai Towers.jpg", "Tencent headquarters buildings in Shenzhen"))
        self.assertFalse(self.ask("Old Senate Chamber.jpg", "United States Capitol", name="United States Capitol", mode="venue",
                                  told="Supreme Court refuses to halt an execution"))

    def test_a_sign_a_main_picture_or_a_named_landmark_passes(self):
        self.assertTrue(self.ask("Tencent sign on the headquarters.jpg"))
        self.assertTrue(self.ask("Binhai Towers.jpg", "headquarters", own=["Binhai Towers.jpg"]))
        self.assertTrue(self.ask("Capitol east front.jpg", "building", name="United States Capitol", mode="venue",
                                 told="Protesters reach the United States Capitol"))
        # the headline naming the company does not make its tower recognisable
        self.assertFalse(self.ask("Binhai Towers.jpg", "headquarters", told="Tencent cuts jobs"))

    def test_products_and_sports_grounds_are_no_such_buildings(self):
        self.assertTrue(self.ask("Ryanair Boeing 737.jpg", "an aircraft at Dublin", name="Ryanair"))
        self.assertTrue(self.ask("Anfield main stand.jpg", "building", name="Anfield", mode="venue", sport=True))
        self.assertTrue(self.ask("Heathrow Terminal 5 building.jpg", name="Heathrow Airport", mode="venue"))

    def test_a_menlo_park_campus_and_a_branch_office_are_judged_like_any_building(self):
        self.assertFalse(self.ask("Facebook Campus, Menlo Park, CA.jpg", name="Meta", mode="hq"))
        self.assertFalse(self.ask("Bank of Japan Kobe Branch.jpg", "building", name="Bank of Japan", mode="venue",
                                  told="Bank of Japan chief sees a rate rise"))

    def test_one_word_and_no_role_is_no_person(self):
        story = {"headlines": ["Royal commission: how Bondi gunmen got firearms"]}
        self.assertFalse(T.about(("Bondi", True, None), story))
        self.assertTrue(T.about(("Neymar", True, "footballer"), story))
        self.assertTrue(T.about(("Pam Bondi", True, None), story))


if __name__ == "__main__":
    unittest.main()
