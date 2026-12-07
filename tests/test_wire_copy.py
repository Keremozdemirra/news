import unittest

from aidaily import entities as E


def info(description="", credit="", terms="", artist="Executive Office"):
    meta = {"LicenseShortName": {"value": "Public domain"}, "Artist": {"value": artist}, "ImageDescription": {"value": description},
            "Credit": {"value": credit}, "UsageTerms": {"value": terms}}
    return {"extmetadata": meta, "metadata": []}


class WireCopy(unittest.TestCase):
    def test_a_handout_via_a_wire_is_refused_even_when_public_domain(self):
        ok, _, why, _, _ = E.photo_verdict(info("The White House/Daniel Torok/Handout via REUTERS"))
        self.assertFalse(ok)
        self.assertIn("wire copy", why)

    def test_the_agency_in_the_credit_line_is_refused(self):
        self.assertFalse(E.photo_verdict(info(credit="AP Photo/Evan Vucci"))[0])

    def test_a_non_commercial_note_is_refused(self):
        self.assertFalse(E.photo_verdict(info(terms="free for non-commercial use"))[0])

    def test_an_ordinary_government_photo_passes(self):
        self.assertTrue(E.photo_verdict(info("Official portrait of the director"))[0])


if __name__ == "__main__":
    unittest.main()
