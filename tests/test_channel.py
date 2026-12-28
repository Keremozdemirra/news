"""The Cuba drone story of 28 December, from the channel's feed as it stood that night, and the limits on uploading."""
import io
import unittest
from contextlib import redirect_stdout
from datetime import datetime, timedelta
from pathlib import Path
from unittest import mock

from aidaily import channel, shorts

FEED = (Path(__file__).parent / "fixtures" / "youtube_uploads_2026-12-28.xml").read_bytes()
DESK = "Trump says Cuba is building more drones and missiles"


def at(stamp):
    return mock.patch.object(channel.desk, "now", return_value=datetime.fromisoformat(stamp))


class Channel(unittest.TestCase):
    def rows(self):
        return channel.feed(lambda *a: (200, {}, FEED))

    def test_the_drone_story_is_already_covered_by_the_hand_made_short(self):
        hand = [r for r in self.rows() if r["title"].startswith("Trump's Cuba Drone Claim")]
        with at("2026-12-28T23:00:00+00:00"):
            self.assertEqual(channel.covered(DESK, hand), hand[0])
            self.assertIsNotNone(channel.covered(DESK, self.rows()))
        with at("2026-12-31T00:00:00+00:00"):
            self.assertIsNone(channel.covered(DESK, hand))  # past 48 hours

    def test_a_new_development_and_another_story_go(self):
        with at("2026-12-28T23:00:00+00:00"):
            for head in ("Cuba denies Trump's drone claim", "Russia strikes Kyiv before the ceasefire",
                         "Court finds FBI broke Section 702 surveillance rules"):
                self.assertIsNone(channel.covered(head, self.rows()), head)

    def test_spacing_and_the_hour(self):
        rows = self.rows()  # hand uploads at 22:38, 22:39 and 22:40
        with at("2026-12-28T22:50:00+00:00"):
            self.assertIn("minutes ago", channel.too_soon(rows))
        with at("2026-12-28T23:00:00+00:00"):
            self.assertIn("in the last hour", channel.too_soon(rows))
        with at("2026-12-29T01:00:00+00:00"):
            self.assertIsNone(channel.too_soon(rows))

    def test_three_notifications_a_day_hand_uploads_counted(self):
        def row(hours, notify):
            return {"title": str(hours), "notify": notify, "at": datetime.fromisoformat("2026-12-28T12:00:00+00:00") - timedelta(hours=hours)}
        with at("2026-12-28T12:00:00+00:00"):
            self.assertTrue(channel.may_notify([row(1, True), row(2, True), row(3, False), row(25, True)]))
            self.assertFalse(channel.may_notify([row(1, True), row(2, True), row(3, True)]))

    def test_an_unreadable_feed_is_said_aloud_and_stops_nothing(self):
        out = io.StringIO()
        with redirect_stdout(out):
            self.assertIsNone(channel.feed(lambda *a: (503, {}, b"")))
        self.assertIn("::warning::", out.getvalue())

    def test_the_upload_carries_the_notify_choice(self):
        seen = []

        def http(method, url, headers=None, body=None, timeout=0):
            seen.append(url)
            return (200, {"Location": "https://s"}, b"") if method == "POST" else (200, {}, b'{"id": "v"}')
        with mock.patch.object(Path, "read_bytes", return_value=b"x"):
            for notify in (True, False):
                shorts.upload("f.mp4", {}, "t", http, notify=notify)
        self.assertIn("notifySubscribers=true", seen[0])
        self.assertIn("notifySubscribers=false", seen[2])


if __name__ == "__main__":
    unittest.main()
