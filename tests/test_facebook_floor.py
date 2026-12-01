import unittest
from datetime import datetime, timezone
from unittest import mock

from aidaily import desk, platforms


class FacebookFloor(unittest.TestCase):
    def setUp(self):
        self.cfg = mock.patch.dict(desk.CONFIG, {"facebook_min_score": 12, "social_min_score": 8.8,
                                                 "facebook_daily_min": 2, "facebook_floor_hours": [10, 15],
                                                 "facebook_daily_max": 4, "facebook_floor_score": 7.0})
        self.cfg.start()
        self.addCleanup(self.cfg.stop)

    def at(self, hour, sent):
        return (mock.patch.object(desk, "now", return_value=datetime(2026, 11, 27, hour, tzinfo=timezone.utc)),
                mock.patch.object(desk, "platform_sent_last_24h", side_effect=lambda name, since=None: sent))

    def test_quiet_page_takes_social_grade_posts_after_floor_hour(self):
        a, b = self.at(11, 0)
        with a, b:
            self.assertEqual(desk.facebook_min_score_now(), 7.0)
            self.assertEqual(platforms.facebook_skip({"score": 8.3}), "")  # 1 Dec: an Instagram-grade story

    def test_morning_and_busy_days_keep_the_high_bar(self):
        for hour, sent in ((8, 0), (11, 2)):
            a, b = self.at(hour, sent)
            with a, b:
                self.assertEqual(desk.facebook_min_score_now(), 12)
                self.assertEqual(platforms.facebook_skip({"score": 9.5}), "below facebook_min_score")

    def test_web_floor_for_the_page_follows_its_own_bar(self):
        a, b = self.at(11, 0)
        with a, b:
            self.assertEqual(desk.social_floor("facebook"), 7.0)

    def test_below_the_floor_never_goes(self):
        a, b = self.at(15, 0)
        with a, b:
            self.assertEqual(platforms.facebook_skip({"score": 6.5}), "below facebook_min_score")


    def test_posts_sent_late_yesterday_do_not_keep_the_bar_up_today(self):
        late = datetime(2026, 11, 27, 22, 32, tzinfo=timezone.utc)
        rows = [({"platforms": {"facebook": {"id": "1", "at": late.isoformat()}}}, None),
                ({"platforms": {"facebook": {"id": "2", "at": late.isoformat()}}}, None)]
        with mock.patch.object(desk, "now", return_value=datetime(2026, 11, 28, 16, 0, tzinfo=timezone.utc)), \
                mock.patch.object(desk, "posts", return_value=rows):
            self.assertEqual(desk.platform_sent_last_24h("facebook"), 2)  # the daily cap still counts them
            self.assertEqual(desk.facebook_min_score_now(), 7.0)


if __name__ == "__main__":
    unittest.main()
