"""Big public events with deaths are news; crimes against private persons, suicide, sexual violence and children as victims
of crime stay out."""
import unittest

from aidaily import copy, desk, photoeye, publicevents as P

IN = ["More than 20 killed in crush at Cameroon stadium before concert", "China earthquake kills 61 as rescuers search",
      "Russian strikes kill at least 20 across Ukraine", "Suicide bombing kills at least 21 at funeral in Pakistan",
      "Fire at Brazil retirement home kills at least 14", "Helicopter crash in eastern Nepal kills four"]
OUT = ["Ex-husband and in-laws guilty of murdering Hong Kong socialite", "Officer charged with murder in death of Alex Pretti",
       "Gunman kills five in shooting at Ohio mall", "School shooting kills three children in Texas",
       "Singer dies by suicide after protest campaign", "Man killed wife before house fire in Leeds",
       "AI-generated child sexual abuse material: regulator attacks firms", "Punch the monkey dies in Japan zoo"]


class Events(unittest.TestCase):
    def test_public_events_get_through_with_four_newsrooms(self):
        for h in IN:
            self.assertTrue(P.event(h, "", 4), h)
            self.assertFalse(P.event(h, "", 3), h)
            self.assertEqual(desk.skip_topic(h, "", 4, rooms=4), "", h)
            self.assertTrue(desk.skip_topic(h, "", 4), h)   # without a newsroom count the old rule stands

    def test_what_stays_out(self):
        for h in OUT:
            self.assertFalse(P.event(h, "", 9), h)

    def test_the_leads_summary_can_only_keep_a_story_out(self):
        self.assertFalse(P.event("Five killed in Leeds house fire", "", 6, "Police say her husband is held"))
        self.assertFalse(P.event("Five dead in Leeds", "", 6, "A fire broke out"))

    def test_the_title_screen_lets_the_event_reach_the_writer(self):
        s = {"title": IN[0], "summary": "Fans were crushed at the gates.",
             "outlets": ["BBC", "Reuters", "France 24", "Al Jazeera"]}
        self.assertEqual(desk._title_screen(s), "")
        self.assertIn("skip topic", desk._title_screen(dict(s, outlets=["BBC"])))

    def story(self, others=("20 dead in stadium crush",)):
        return {"title": "At least 21 die in Cameroon stadium crush", "summary": "Officials say 21 died.", "source": "BBC",
                "reports": [{"outlet": o, "title": others[0], "summary": "A crush at a stadium."}
                            for o in ("France 24", "Al Jazeera", "Reuters")]}

    def test_a_headline_number_needs_two_newsrooms(self):
        s = self.story()
        got = copy.verify(s, {"headline": "Crush at Cameroon stadium kills 21"})
        self.assertIn("headline: number that only one newsroom gives ['21']; leave it out", got)
        self.assertFalse([x for x in copy.verify(s, {"headline": "Crush at Cameroon stadium kills 20"}) if "only one newsroom" in x])
        self.assertIn("A number goes into the headline", copy.block([s]))

    def test_a_picture_that_may_show_victims_never_runs_under_deaths(self):
        s = {"headline": "Crush at Cameroon stadium kills 20"}
        self.assertIn("victims", photoeye.refuses("p", "Victims of the Yaounde crush.jpg", s))
        self.assertEqual(photoeye.refuses("p", "Olembe Stadium.jpg", s), "")
        self.assertEqual(photoeye.refuses("p", "Funeral home sign.jpg", {"headline": "Shares rise"}), "")

    def test_a_new_death_toll_is_not_a_second_post(self):
        first = [{"headline": "Nepal flood kills 20 as rivers burst", "dek": ""}]
        self.assertTrue(desk.grave_repeat("Death toll from Nepal floods rises to 40", "", first))
        self.assertFalse(desk.grave_repeat("Fire at Brazil retirement home kills 12", "", first))
        self.assertFalse(desk.grave_repeat("Nepal raises interest rates after floods", "", first))
        self.assertFalse(desk.grave_repeat("Death toll from Nepal floods rises to 40", "", []))


if __name__ == "__main__":
    unittest.main()
