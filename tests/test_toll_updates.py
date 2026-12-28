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
        self.assertEqual(got["headlines"][0], "Nepal flood kills at least 40 as rivers burst")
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


if __name__ == "__main__":
    unittest.main()
