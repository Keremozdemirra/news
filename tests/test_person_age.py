"""A story about Arteta the manager carried a corner kick from his playing days (28 December)."""
import unittest
from datetime import datetime, timezone
from unittest import mock

from aidaily import desk, entities as E

NOW = datetime.now(timezone.utc).year
ROLE = "Spanish football manager, Arsenal head coach"


class Age(unittest.TestCase):
    def pick(self, files, role=ROLE):
        def info(f, **_):
            when = f"{files[f]}-05-01" if files[f] else ""
            return {"extmetadata": {"DateTimeOriginal": {"value": when}}, "timestamp": f"{NOW}-05-01T00:00:00Z", "width": 3000, "height": 4000}
        with mock.patch.object(E, "candidates", return_value=list(files)), mock.patch.object(E, "_commons_info", side_effect=info), \
                mock.patch.object(E, "photo_ok", return_value=(True, "c")), mock.patch.object(E, "derivative_blocked", return_value=False), \
                mock.patch.object(E, "look_ahead"), mock.patch.object(E, "download_photo"), mock.patch.object(E, "_fetched", create=False,
                                                                                                             side_effect=lambda i, c, f: (f, c, f)), \
                mock.patch.object(E.border, "framed", side_effect=lambda p: "poster" in str(p)), \
                mock.patch.object(E, "_strongest", side_effect=lambda passed, *_: (passed[-1][2], passed[-1][1], passed[-1][2]) if passed else (None, "", "")):
            return E.fresh_photo([("Mikel Arteta", True, role)], set())[2]

    def test_a_footballer_is_never_shown_ten_years_younger(self):
        self.assertEqual(self.pick({"Mikel Arteta a.jpg": NOW - 11}), "")

    def test_outside_sport_an_old_face_is_the_last_choice_to_fifteen_years(self):
        role = "chief executive of Microsoft"
        self.assertEqual(self.pick({"Mikel Arteta a.jpg": NOW - 13}, role), "Mikel Arteta a.jpg")
        self.assertEqual(self.pick({"Mikel Arteta a.jpg": NOW - 16}, role), "")
        self.assertEqual(self.pick({"Mikel Arteta a.jpg": NOW - 13, "Mikel Arteta b.jpg": NOW - 9}, role), "Mikel Arteta b.jpg")

    def test_up_to_seven_years_is_one_group(self):
        # the stand-in for _strongest takes the last of the group it is given
        self.assertEqual(self.pick({"Mikel Arteta a.jpg": NOW - 1, "Mikel Arteta b.jpg": NOW - 6,
                                    "Mikel Arteta c.jpg": NOW - 9}), "Mikel Arteta b.jpg")

    def test_a_later_year_in_the_title_beats_a_wrong_camera_clock(self):
        name = f"Mikel Arteta {NOW}.jpg"
        self.assertEqual(self.pick({name: NOW - 15}), name)

    def test_with_no_capture_date_the_titles_year_beats_the_upload(self):
        self.assertEqual(self.pick({f"Mikel Arteta premiere, {NOW - 16}.jpg": None}), "")

    def test_a_former_holder_is_shown_as_then(self):
        self.assertEqual(self.pick({"Mikel Arteta a.jpg": NOW - 15}, "former Arsenal captain"), "Mikel Arteta a.jpg")


class Official(unittest.TestCase):
    def test_an_official_portrait_stands_before_a_candid_that_scores_a_little_higher(self):
        scores = {"Ursel gut frisiert.jpg": 0.96, "Official Portrait of Ursula von der Leyen.jpg": 0.88}
        with mock.patch.object(E, "_fetched", side_effect=lambda i, c, f: (f, c, f)), mock.patch.object(E.border, "framed", return_value=False), \
                mock.patch("aidaily.focus.visual_score", side_effect=lambda p: scores[p]):
            got = E._strongest([(None, "c", f) for f in scores])
        self.assertEqual(got[2], "Official Portrait of Ursula von der Leyen.jpg")


if __name__ == "__main__":
    unittest.main()
