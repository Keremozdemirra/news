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
                mock.patch.object(E, "_strongest", side_effect=lambda passed: (passed[0][2], passed[0][1], passed[0][2])):
            return E.fresh_photo([("Mikel Arteta", True, role)], set())[2]

    def test_a_present_role_never_takes_a_picture_from_ten_years_ago(self):
        self.assertEqual(self.pick({"Mikel Arteta a.jpg": NOW - 15}), "")

    def test_a_picture_of_the_last_years_goes_before_an_earlier_one(self):
        self.assertEqual(self.pick({"Mikel Arteta a.jpg": NOW - 6, "Mikel Arteta b.jpg": NOW - 1}), "Mikel Arteta b.jpg")

    def test_an_earlier_one_stands_when_nothing_newer_passes(self):
        self.assertEqual(self.pick({"Mikel Arteta a.jpg": NOW - 6}), "Mikel Arteta a.jpg")

    def test_a_later_year_in_the_title_beats_a_wrong_camera_clock(self):
        name = f"Mikel Arteta {NOW}.jpg"
        self.assertEqual(self.pick({name: NOW - 15}), name)

    def test_with_no_capture_date_the_titles_year_beats_the_upload(self):
        self.assertEqual(self.pick({f"Mikel Arteta premiere, {NOW - 16}.jpg": None}), "")

    def test_a_former_holder_is_shown_as_then(self):
        self.assertEqual(self.pick({"Mikel Arteta a.jpg": NOW - 15}, "former Arsenal captain"), "Mikel Arteta a.jpg")


if __name__ == "__main__":
    unittest.main()
