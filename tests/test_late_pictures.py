"""Stories without a picture: the pause is sat out, answers are kept, later runs try again, and what is not a picture of the
subject stays off."""
import io
import json
import tempfile
import time
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

from aidaily import covers, desk, entities as E, photometa, restyle, site

GOOD = {"query": {"search": [{"title": "File:A.jpg"}]}}


def answer(*bodies):
    rows = iter(bodies)
    return lambda *a, **k: io.BytesIO(json.dumps(next(rows)).encode())


class Pause(unittest.TestCase):
    def setUp(self):
        for d in (E.THROTTLED, E.INFO_AHEAD):
            self.enterContext(mock.patch.dict(d, clear=True))
        self.enterContext(mock.patch.dict(E.SLEPT, {"s": 0.0}))
        self.enterContext(mock.patch.dict(E.FB_CACHE, {"on": False}))
        self.nap = self.enterContext(mock.patch.object(E.time, "sleep"))
        self.where = "commons.wikimedia.org search"
        self.enterContext(E.patient())

    def test_the_pause_is_sat_out_and_the_next_name_gets_an_answer(self):
        E.THROTTLED[self.where] = time.monotonic() + 40
        with mock.patch.object(E.urllib.request, "urlopen", side_effect=answer(GOOD)):
            self.assertEqual(E._search("x"), [{"title": "File:A.jpg"}])
        self.assertAlmostEqual(self.nap.call_args[0][0], 40, delta=1)

    def test_a_pause_that_does_not_fit_the_budget_asks_nothing(self):
        E.THROTTLED[self.where] = time.monotonic() + E.SLEEP_BUDGET + 60
        with mock.patch.object(E.urllib.request, "urlopen") as net:
            self.assertEqual(E._search("x"), [])
        net.assert_not_called()
        self.nap.assert_not_called()

    def test_outside_the_daily_run_a_pause_is_not_waited_out(self):
        E.THROTTLED[self.where] = time.monotonic() + 40
        with mock.patch.dict(E.SIT_OUT, {"on": False}), mock.patch.object(E.urllib.request, "urlopen") as net:
            self.assertEqual(E._search("x"), [])
        net.assert_not_called()
        self.nap.assert_not_called()

    def test_the_wait_the_host_names_is_kept(self):
        refused = E.urllib.error.HTTPError("u", 429, "Too Many Requests", {"Retry-After": "45"}, None)
        with mock.patch.object(E.urllib.request, "urlopen", side_effect=[refused, io.BytesIO(b"{}")]):
            E._get("https://example.org/a")
        self.assertEqual(self.nap.call_args[0][0], 45)


class Kept(unittest.TestCase):
    def setUp(self):
        self.path = Path(self.enterContext(tempfile.TemporaryDirectory())) / "pictures.json"

    def test_an_answer_is_asked_once_and_read_back_by_the_next_run(self):
        with mock.patch.object(E, "_get", return_value=GOOD) as get:
            with E.keep_answers(self.path):
                E._search("x")
            with E.keep_answers(self.path):
                self.assertEqual(E._search("x"), [{"title": "File:A.jpg"}])
        self.assertEqual(get.call_count, 1)

    def test_a_failure_is_never_kept_and_an_empty_answer_only_a_day(self):
        with mock.patch.object(E, "_get", side_effect=E.SearchBusy("busy")), E.keep_answers(self.path):
            E._search("x")
        with mock.patch.object(E, "_get", return_value={"query": {"search": []}}) as get, E.keep_answers(self.path) as kept:
            E._search("x")
            E._search("x")
            self.assertEqual(get.call_count, 1)
            kept["search"]["50 x"][0] = (datetime.now(timezone.utc).date() - timedelta(days=1)).isoformat()
            E._search("x")
            self.assertEqual(get.call_count, 2)

    def test_nothing_is_written_outside_a_run(self):
        with mock.patch.object(E, "_get", return_value=GOOD):
            E._search("x")
        self.assertFalse(self.path.exists())

    def test_a_file_that_passed_stands_by_when_the_search_is_busy(self):
        info = {"width": 3000, "height": 2000, "extmetadata": {"LicenseShortName": {"value": "CC0"}, "Artist": {"value": "A"}}}
        with mock.patch.object(E, "_commons_info", return_value=info), mock.patch.object(E, "download_photo"), \
                mock.patch.object(E, "_strongest", side_effect=lambda rows, *_: (Path("p"), rows[0][1], rows[0][2])):
            with E.keep_answers(self.path), mock.patch.object(E, "candidates", return_value=["Port of Antwerp.jpg"]):
                self.assertEqual(E.fresh_photo([("Port of Antwerp", False)], set())[2], "Port of Antwerp.jpg")
            with E.keep_answers(self.path), mock.patch.object(E, "candidates", side_effect=E.SearchBusy("busy")):
                self.assertEqual(E.fresh_photo([("Port of Antwerp", False)], set())[2], "Port of Antwerp.jpg")


class NotTheSubject(unittest.TestCase):
    def pick(self, name, subject, cats="", desc=""):
        info = {"width": 3000, "height": 2000, "extmetadata": {"LicenseShortName": {"value": "CC0"}, "Artist": {"value": "A"},
                "Categories": {"value": cats}, "ImageDescription": {"value": desc}}}
        with mock.patch.object(E, "candidates", return_value=[name]), mock.patch.object(E, "_commons_info", return_value=info), \
                mock.patch.object(E, "download_photo"), mock.patch.object(E, "_strongest", side_effect=lambda r, *_: (Path("p"), r[0][1], r[0][2])):
            return E.fresh_photo([(subject, False, None, "venue")], set())[2]

    def test_a_seating_plan_is_not_the_ground(self):
        self.assertEqual(self.pick("Selhurst Park.JPG", "Selhurst Park",
                                   "Selhurst Park|Plans of sports venues in England|Association football venue seating diagrams"), "")
        self.assertEqual(self.pick("Selhurst Park.JPG", "Selhurst Park", desc="The seating plan on a sign at the doors."), "")
        self.assertEqual(self.pick("Selhurst Park.JPG", "Selhurst Park", "Selhurst Park"), "Selhurst Park.JPG")

    def test_a_postcard_and_a_namesake_are_not_the_ground(self):
        self.assertEqual(self.pick("Soldier Field Famous Chicago Attractions Postcard.jpg", "Soldier Field", "Postcards of Chicago"), "")
        info = {"width": 3000, "height": 2000, "extmetadata": {"LicenseShortName": {"value": "CC0"}, "Artist": {"value": "A"},
                "Categories": {"value": "High crosses in Ireland"}}}
        with mock.patch.object(E, "candidates", return_value=["Celtic Cross at the Artillery Park 1.jpg"]), \
                mock.patch.object(E, "_commons_info", return_value=info), mock.patch.object(E, "download_photo"):
            self.assertEqual(E.fresh_photo([("Celtic", False)], set(), teams=True)[2], "")

    def test_a_road_named_after_the_ground_is_not_the_ground(self):
        self.assertEqual(self.pick("Anfield Road, Liverpool (12969738395).jpg", "Anfield"), "")
        self.assertFalse(E.street_of("Wall Street", "Wall Street, New York.jpg"))
        self.assertFalse(E.street_of("Anfield", "Anfield stadium from the north.jpg"))


class Later(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.queue, self.media, self.state = root / "queue", root / "media", root / "state"
        for k, v in (("QUEUE", self.queue), ("MEDIA", self.media), ("STATE", self.state)):
            self.enterContext(mock.patch.object(desk, k, v))
        self.t = datetime(2026, 12, 28, 12, tzinfo=timezone.utc)
        self.post = {"id": "2026-12-28-0743-1", "status": "web", "published": (self.t - timedelta(hours=4)).isoformat(),
                     "created": self.t.isoformat(), "headlines": ["Trump launches a strike on Cuba"], "score": 10.9,
                     "layout": "type", "visual": "none", "photos": [], "sources": ["BBC"]}
        self.path = self.queue / self.post["id"] / "post.json"
        desk._save(self.path, self.post)

    def test_the_story_gets_its_picture_on_the_page_only(self):
        src = self.media / "x.jpg"
        found = (src, "Photo: A, CC0, via Wikimedia Commons", "Donald Trump portrait.jpg", "person")
        with mock.patch.object(covers, "cover_photo", return_value=found), mock.patch.object(desk, "audit", return_value=[]), \
                mock.patch.object(photometa, "build", return_value={"creator": "A"}), mock.patch.object(site, "shows_photo", return_value=True), \
                mock.patch.object(desk.R, "thumb", side_effect=lambda a, b, *x, **k: b.write_bytes(b"jpg")):
            self.assertEqual(desk.late_pictures(self.t), [self.post["id"]])
        got = json.loads(self.path.read_text())
        self.assertEqual((got["photo_file"], got["visual"], got["layout"], got["photos"], got["status"]),
                         ("Donald Trump portrait.jpg", "photo", "type", [], "web"))
        self.assertTrue(desk.card_photo_less(got))   # no feed takes it that did not before
        self.assertTrue((self.media / self.post["id"] / "photo.jpg").exists())

    def big(self, **more):
        born = datetime(2026, 12, 29, 7, tzinfo=timezone.utc)
        coverage = [[n, (born + timedelta(minutes=i)).isoformat()] for i, n in enumerate(("BBC", "CNBC", "Nikkei", "Le Monde"))]
        post = dict(self.post, tier="web", cards=["card.jpg", "detail.jpg"], created=born.isoformat(), coverage=coverage,
                    photo_file="Donald Trump portrait.jpg", credit="Photo: A, CC0", visual="photo", **more)
        with mock.patch.object(desk, "audit", return_value=[]), mock.patch.object(restyle, "redraw", return_value=(True, "")) as draw:
            drew = desk._card_from_late_picture(post, self.path, born + timedelta(hours=2))
            again = desk._card_from_late_picture(post, self.path, born + timedelta(hours=3))
        return post, drew, again, draw.call_count

    def test_a_big_story_is_drawn_again_once_and_may_go_out(self):
        post, drew, again, calls = self.big()
        self.assertEqual((drew, again, calls), (True, False, 1))
        self.assertFalse(desk.card_photo_less(post))
        self.assertEqual((post["layout"], post["photos"][0]["file"], post["status"]), ("photo", "Donald Trump portrait.jpg", "web"))

    def test_only_a_fresh_unsent_big_story_is_drawn_again(self):
        self.assertEqual(self.big(platforms={"bluesky": {"id": "x"}})[1:], (False, False, 0))
        self.assertEqual(self.big(score=8.0)[1:], (False, False, 0))
        with mock.patch.object(restyle, "redraw") as draw:
            post = self.big()[0]
            post.update(layout="type", photos=[], late_card=None)
            self.assertFalse(desk._card_from_late_picture(post, self.path, datetime(2026, 12, 29, 20, tzinfo=timezone.utc)))
        draw.assert_not_called()

    def test_a_big_story_never_has_less_time_than_a_strong_one(self):
        born = datetime(2026, 12, 29, 7, tzinfo=timezone.utc)
        for age, hours, drawn in ((12, 11, True), (12, 13, False), (3, 5, True)):
            with mock.patch.object(restyle, "redraw") as draw:
                post = self.big()[0]
                post.update(layout="type", photos=[], late_card=None)
                draw.return_value = (True, "")
                with mock.patch.object(desk, "audit", return_value=[]), mock.patch.object(desk, "publish_age_hours", return_value=age):
                    self.assertEqual(desk._card_from_late_picture(post, self.path, born + timedelta(hours=hours)), drawn, (age, hours))

    def strong(self, hours, **more):
        born = datetime(2026, 12, 29, 7, tzinfo=timezone.utc)
        post = {**self.post, "tier": "web", "cards": ["card.jpg"], "created": born.isoformat(), "score": 9.6, "topic": "Business",
                "photo_file": "Sumitomo Mitsui building.jpg", "credit": "Photo: A, CC0", "visual": "photo", **more}
        with mock.patch.object(desk, "audit", return_value=[]), mock.patch.object(restyle, "redraw", return_value=(True, "")), \
                mock.patch.object(desk, "publish_age_hours", return_value=12):
            return desk._card_from_late_picture(post, self.path, born + timedelta(hours=hours))

    def test_a_strong_story_is_drawn_while_it_is_fresh_enough_to_be_sent(self):
        self.assertTrue(self.strong(11))
        self.assertFalse(self.strong(13))
        self.assertFalse(self.strong(2, topic="Sport"))
        self.assertFalse(self.strong(2, score=8.5))

    def test_tries_are_spaced_and_end(self):
        with mock.patch.object(covers, "cover_photo", return_value=None) as pick:
            desk.late_pictures(self.t)
            desk.late_pictures(self.t + timedelta(minutes=30))
            self.assertEqual(pick.call_count, 1)
            for hours in (1, 5, 15, 40, 60):
                desk.late_pictures(self.t + timedelta(hours=hours))
        self.assertEqual(pick.call_count, len(desk.LATE_AFTER_HOURS))
        self.assertEqual(json.loads((self.state / "pictures.json").read_text())["tries"][self.post["id"]][0], len(desk.LATE_AFTER_HOURS))

    def test_old_withdrawn_and_pictured_stories_are_left(self):
        desk._save(self.path, dict(self.post, published=(self.t - timedelta(days=desk.LATE_DAYS + 1)).isoformat()))
        with mock.patch.object(covers, "cover_photo") as pick:
            desk.late_pictures(self.t)
            desk._save(self.path, dict(self.post, status="withdrawn"))
            desk.late_pictures(self.t)
        pick.assert_not_called()


if __name__ == "__main__":
    unittest.main()
