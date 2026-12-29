"""The pictures a reader could not explain on the sheet of 40 (29 December)."""
import unittest
from pathlib import Path
from unittest import mock

from aidaily import entities as E, focus, templates as T


def story(headline, **kw):
    return dict(headline=headline, **kw)


class About(unittest.TestCase):
    def test_a_searched_phrase_the_words_do_not_name_is_not_searched(self):
        for name, headline in [("data center", "Japan residents sue GLP to halt data center project"),
                               ("Gulf of Mexico", "Finland reports a suspected airspace violation"),
                               ("Forbidden City", "China's top legislature reviews an AI law")]:
            self.assertFalse(T.about((name, False, None, "query"), story(headline)), name)

    def test_a_named_place_and_the_storys_venue_are_searched(self):
        for name, headline in [("Xbox console", "Xbox outage stops players"), ("Port of Beirut", "Beirut port judge issues warrants")]:
            self.assertTrue(T.about((name, False, None, "query"), story(headline)), name)
        self.assertTrue(T.about(("Old Trafford", False, None, "venue"), story("Forest bring Murillo back")))

    def test_a_name_wikidata_knows_no_company_of_is_no_company(self):
        with mock.patch.object(E, "company_for_story_id", side_effect=LookupError("no company named 'Friend'")):
            self.assertFalse(T.about(("Friend", False), story("Friend sets AI pendant price at $999 a month")))


class Shows(unittest.TestCase):
    def test_what_the_words_never_name(self):
        for f in ("Kevin Beattie statue, Portman Road.jpg", "Headquarters of JTI @ Passerelle de la Paix.jpg",
                  "Villa Park from Witton Station - sign.jpg", "Ballroom rendering.jpg"):
            self.assertTrue(E.not_the_subject(f, "", "Ipswich in talks with Anthony Barry", False), f)
        self.assertFalse(E.not_the_subject("Kevin Beattie statue.jpg", "", "Ipswich unveils Kevin Beattie statue", False))

    def test_two_people_in_a_persons_picture(self):
        self.assertTrue(E.not_the_subject("Marina Mogilko with John Martinis at Davos.jpg", "", "", True))
        self.assertFalse(E.not_the_subject("Marina Mogilko at Davos.jpg", "", "", True))

    def test_a_face_too_small_to_recognise(self):
        with mock.patch.object(E.border, "framed", return_value=False), mock.patch.object(focus, "jpeg_size", return_value=(3000, 2000)):
            with mock.patch.object(focus, "detect_face", return_value=(0.5, 0.5, 0.02)):
                self.assertTrue(E.poor(Path("x"), "Kimi Antonelli at Imola.jpg", True))
                self.assertFalse(E.poor(Path("x"), "Official portrait of Kimi Antonelli.jpg", True))
                self.assertFalse(E.poor(Path("x"), "Circuit at Imola.jpg", False))
            with mock.patch.object(focus, "detect_face", return_value=None):
                self.assertTrue(E.poor(Path("x"), "Kimi Antonelli at Imola.jpg", True))
                with mock.patch.object(focus, "jpeg_size", return_value=(1500, 2000)):
                    self.assertFalse(E.poor(Path("x"), "Kimi Antonelli at Imola.jpg", True))
            with mock.patch.object(focus, "detect_face", return_value=(0.5, 0.3, 0.2)):
                self.assertFalse(E.poor(Path("x"), "Kimi Antonelli.jpg", True))


if __name__ == "__main__":
    unittest.main()
