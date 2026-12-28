import unittest

from aidaily import incidents


class Incident(unittest.TestCase):
    def test_the_finland_headlines_are_incidents(self):
        for h in ("Finland says downed flying object was likely a Russian missile",
                  "Putin admits a Russian cruise missile strayed into Finland",
                  "Finland reports suspected new Russian plane violation near Porvoo",
                  "China coast guard seizes Philippine boat near a disputed shoal",
                  "Thai and Cambodian troops exchange fire at the border"):
            self.assertTrue(incidents.incident(h), h)

    def test_daily_war_news_sightings_and_courts_are_not(self):
        for h in ("Russia fires ballistic missiles at Kyiv",
                  "Zelensky says a Ukrainian-made ballistic missile hit a Russian target",
                  "US Navy warship is spotted off Cuba as fears of a US strike rise",
                  "US regulators seize United Fidelity Bank in largest failure in two years",
                  "North Korea fires multiple ballistic missiles off east coast",
                  "Drone sightings close an airport in Germany near the Polish border",
                  "Russian hackers seize Polish ship tracking data",
                  "US aircraft fire on ship Pacific Archer over Iran blockade"):
            self.assertFalse(incidents.incident(h), h)

    def test_only_a_two_newsroom_incident_is_lifted_and_only_to_the_bar(self):
        head = "Putin admits a Russian cruise missile strayed into Finland"
        for rooms, score, want in ((2, 8.0, 8.8), (1, 8.0, 8.0), (2, 9.4, 9.4), (2, 0, 0)):
            made = {"headline": head, "score": score}
            incidents.lift(made, rooms, 8.8)
            self.assertEqual(made["score"], want, (rooms, score))


if __name__ == "__main__":
    unittest.main()
