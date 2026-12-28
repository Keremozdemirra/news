import json
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

from aidaily import desk, tolls

T = datetime(2026, 12, 29, 9, tzinfo=timezone.utc)
POST = {"id": "2026-12-29-0700-1", "status": "web", "created": "2026-12-29T07:00:00+00:00", "published": "2026-12-29T07:00:00+00:00",
        "headlines": ["Nepal flood kills at least 20 as rivers burst"], "dek": "Rivers burst their banks overnight.",
        "body": "Rescuers are searching the valley.", "platforms": {"bluesky": {"id": "x"}}}


def story(*toll_by_room, title="Nepal flood death toll rises"):
    rooms = ("BBC", "Reuters", "Le Monde")
    rows = [{"outlet": rooms[i], "title": "Nepal floods", "summary": f"The death toll has risen to {n}." if n else "Rain goes on."}
            for i, n in enumerate(toll_by_room)]
    return {"title": title, "source": rows[0]["outlet"], "summary": rows[0]["summary"], "reports": rows[1:]}


class Tolls(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(mock.patch.object(desk, "QUEUE", root / "queue"))
        self.enterContext(mock.patch.object(desk, "audit", return_value=[]))
        self.path = desk.QUEUE / POST["id"] / "post.json"
        desk._save(self.path, POST)

    def read(self):
        return json.loads(self.path.read_text())

    def test_two_newsrooms_move_the_number_and_the_old_text_is_kept(self):
        self.assertEqual(tolls.update_articles([story(40, 40)], T), [POST["id"]])
        got = self.read()
        self.assertEqual(got["headlines"][0], "Nepal flood kills 40 as rivers burst")  # no newsroom says "at least" any more
        self.assertEqual(got["body"], "The death toll has risen to 40, according to BBC and Reuters.\nRescuers are searching the valley.")
        self.assertEqual(got["updates"][0]["was"]["headlines"], POST["headlines"])
        self.assertEqual((got["status"], got["platforms"]), ("web", POST["platforms"]))  # nothing is sent again
        self.assertEqual(tolls.update_articles([story(40, 40)], T), [])

    def test_one_newsroom_or_a_lower_number_changes_nothing(self):
        for s in (story(40, None), story(40, 35), story(20, 20), story(5, 5)):
            self.assertEqual(tolls.update_articles([s], T), [])
        self.assertEqual(self.read(), POST)

    def test_another_event_is_not_an_update(self):
        other = story(40, 40, title="Death toll from Brazil fire rises")
        self.assertEqual(tolls.update_articles([other], T), [])

    def test_a_second_attack_without_toll_words_is_not_an_update(self):
        s = {"title": "Nepal flood kills 40", "source": "BBC", "summary": "Flood kills 40.",
             "reports": [{"outlet": "Reuters", "title": "Nepal flood", "summary": "Flood kills 40."}]}
        self.assertEqual(tolls.update_articles([s], T), [])

    def test_an_unsent_card_with_the_old_number_does_not_go_out(self):
        desk._save(self.path, dict(POST, platforms={}))
        tolls.update_articles([story(40, 40)], T)
        self.assertIn("updated: the card shows the earlier death toll", desk.social_blocks(self.read()))

    def refused(self, headline, title, sentence, dek="", body=""):
        post = dict(POST, headlines=[headline], dek=dek, body=body)
        s = {"title": title, "source": "BBC", "summary": sentence, "reports": [{"outlet": "Reuters", "title": title, "summary": sentence}]}
        return tolls.updated(post, s, T) is None

    def test_a_total_of_a_war_year_season_or_epidemic_is_not_the_events_toll(self):
        for headline, title, sentence in (
                ("Israeli strike kills 12 in Gaza", "Gaza death toll rises to 71,000, ministry says",
                 "The death toll in Gaza has risen to 71,000, the health ministry says."),
                ("Israeli strike kills 12 in Gaza", "Gaza strike death toll rises to 40", "The toll since October rose to 40."),
                ("Russian strike kills 8 in Ukraine", "Ukraine strike toll rises to 1,200", "The death toll from strikes rose to 1,200."),
                ("Sudan market strike kills 30", "Sudan strike death toll rises to 150", "The war's death toll has risen to 150."),
                ("Nepal flood kills 20 as rivers burst", "Nepal flood death toll rises past 5,000",
                 "Nepal's death toll from summer floods rises past 5,000."),
                ("DR Congo Ebola kills 20", "DR Congo Ebola death toll rises to 40", "Ebola deaths rise to 40."),
                ("Gaza strike kills 12", "Gaza strike death toll rises to 45", "The death toll rises to 45 so far this year."),
                ("Russian attack on Kyiv kills 8", "Russian attack on Kyiv: death toll rises to 25", "The death toll across Ukraine rose to 25.")):
            self.assertTrue(self.refused(headline, title, sentence), title)

    def test_a_tenfold_jump_is_taken_only_for_the_same_disaster(self):
        sentence = "The death toll has risen to 400."
        self.assertTrue(self.refused("Explosion at Serbia factory kills 11", "Serbia factory explosion death toll rises to 400", sentence))
        self.assertFalse(self.refused("China earthquake kills 11", "China earthquake death toll rises to 400", sentence))

    def test_nearly_is_not_exact_and_at_least_only_when_the_newsrooms_say_it(self):
        head_ = "China earthquake kills at least 12"
        title = "China earthquake death toll rises"
        self.assertTrue(self.refused(head_, title, "The death toll has risen to nearly 100."))
        for sentence, want in (("The death toll has risen to 40.", "China earthquake kills 40"),
                               ("The death toll has risen to at least 40.", "China earthquake kills at least 40"),
                               ("The death toll tops 40.", "China earthquake kills more than 40")):
            s = {"title": title, "source": "BBC", "summary": sentence, "reports": [{"outlet": "Reuters", "title": title, "summary": sentence}]}
            self.assertEqual(tolls.updated(dict(POST, headlines=[head_], dek="", body=""), s, T)["headlines"][0], want)

    def test_dek_and_body_keep_where_and_how_and_no_old_number(self):
        post = dict(POST, dek="The flood killed 20 people in the Kathmandu valley after two days of rain.",
                    body="Police said 20 people were killed. Rescuers are searching the valley.")
        got = tolls.updated(post, story(40, 40), T)
        self.assertEqual(got["dek"], "The flood killed 40 people in the Kathmandu valley after two days of rain.")
        self.assertEqual(got["body"], "The death toll has risen to 40, according to BBC and Reuters.\nRescuers are searching the valley.")
        self.assertIsNone(tolls.updated(dict(post, body="Rescuers pulled 20 bodies from the mud."), story(40, 40), T))
        self.assertIsNone(tolls.updated(dict(post, headlines=["Nepal flood kills 20, police say"]), story(40, 40), T))
        self.assertIsNone(tolls.updated(dict(post, dek="Police say the flood killed 20."), story(40, 40), T))


if __name__ == "__main__":
    unittest.main()
