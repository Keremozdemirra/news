"""2 Dec 2026, owner: when the model limit runs out, every page must keep posting from what is already written."""
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

from aidaily import desk

T = datetime(2026, 12, 3, 12, 0, tzinfo=timezone.utc)


class WriterDown(unittest.TestCase):
    def age(self, newest):
        with tempfile.TemporaryDirectory() as d:
            q = Path(d)
            for name in newest:
                (q / name).mkdir()
            (q / "2026-12-03-games").mkdir()  # a daily format folder carries no time and is not a written story
            with mock.patch.object(desk, "QUEUE", q), mock.patch.object(desk, "now", return_value=T), \
                    mock.patch.dict(desk.CONFIG, {"max_publish_age_hours": 12}):
                return desk.publish_age_hours()

    def test_a_working_writer_keeps_the_normal_gate(self):
        self.assertEqual(self.age(["2026-12-03-1100-1", "2026-12-02-0900-1"]), 12)

    def test_six_hours_without_a_new_post_opens_the_written_stock(self):
        self.assertEqual(self.age(["2026-12-03-0600-1"]), desk.BACKLOG_HOURS)

    def test_an_empty_queue_changes_nothing(self):
        self.assertEqual(self.age([]), 12)
