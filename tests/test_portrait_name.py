import unittest

from aidaily import desk


class PortraitOf(unittest.TestCase):
    """The person of the day and Who is this? need a picture of that person, not one whose file name only carries the surname."""

    def test_the_person_named_as_the_subject_passes(self):
        for name, file in [("Donald Trump", "Official Presidential Portrait of President Donald J. Trump (2025) (3x4).jpg"),
                           ("Donald Trump", "President Trump at rally.jpg"),
                           ("Christine Lagarde", "Lagarde, Christine (official portrait 2011).jpg"),
                           ("Kim Jong Un", "Kim Jong-un April 2019 (cropped).jpg"),
                           ("Chiang Wan-an", "Chiang Wan-an Mayoral Election Advert Flyer (cropped).jpg"),
                           ("Maroš Šefčovič", "Šefčovič EC Portrait 2024 (cropped).jpg"),
                           ("Frank Miller", "FrankMillerSanDiego crop.jpg"),
                           ("Ryan Gosling", "GoslingBFI081223 (22 of 30) (53388157347) (cropped).jpg"),
                           ("Sébastien Martin", "Visit of Sébastien Martin, French Minister Delegate for Industry (cropped).jpg"),
                           ("Joe Biden", "Joe Biden with Barack Obama.jpg")]:
            with self.subTest(file=file):
                self.assertTrue(desk._portrait_of(name, file))

    def test_someone_else_in_front_or_with_the_surname_fails(self):
        for name, file in [("Loren Legarda", "Leandro Legarda Leviste staring at Loren Legarda's portrait.jpg"),  # 9 Dec 2026
                           ("Donald Trump", "Judd Trump 2026 (1).jpg"),
                           ("Joe Biden", "Barack Obama with Joe Biden.jpg"),
                           ("Kim Jong Un", "Palais des Nations unies, à Genève.jpg"),
                           ("John Ratcliffe", "Владимир Путин (08-03-2024) (cropped).jpg")]:
            with self.subTest(file=file):
                self.assertFalse(desk._portrait_of(name, file))

    def test_people_keeps_only_portraits_of_the_person(self):
        pool = [{"person": "Loren Legarda", "photo_file": "Leandro Legarda Leviste staring at Loren Legarda's portrait.jpg"},
                {"person": "Marco Rubio", "photo_file": "Marco Rubio portrait.jpg"}]
        self.assertEqual([p["person"] for p in desk._people(pool, lambda p: True)], ["Marco Rubio"])


if __name__ == "__main__":
    unittest.main()
