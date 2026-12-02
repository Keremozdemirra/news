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


class FillRedraw(unittest.TestCase):
    """2 Dec 2026: after the cover change the slot fill had no candidate and the 20:00 Instagram slot passed empty."""
    def test_a_single_photo_card_can_be_redrawn_and_a_pair_cannot(self):
        with tempfile.TemporaryDirectory() as d, mock.patch.object(desk, "MEDIA", Path(d)):
            (Path(d) / "p").mkdir()
            (Path(d) / "p" / "card.jpg").write_bytes(b"x")
            self.assertTrue(desk._redrawable({"id": "p", "photo_file": "a.jpg", "layout": "photo"}))
            self.assertTrue(desk._redrawable({"id": "p", "photo_file": "a.jpg"}))
            self.assertFalse(desk._redrawable({"id": "p", "photo_file": "a.jpg", "layout": "split"}))
            self.assertFalse(desk._redrawable({"id": "p", "layout": "photo"}))
            self.assertFalse(desk._redrawable({"id": "p", "photo_file": "a.jpg", "restyle_tries": 2}))
            self.assertFalse(desk._redrawable({"id": "q", "photo_file": "a.jpg"}))  # no card.jpg to draw over

    def test_a_failed_redraw_puts_a_filled_post_back_on_the_site(self):
        import json
        from aidaily import restyle
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "post.json"
            post = {"id": "p", "status": "queued", "tier": "instagram", "slot_fill": True, "publish_after": "x", "render_version": 2}
            path.write_text(json.dumps(post))

            class D:
                @staticmethod
                def posts():
                    return [(json.loads(path.read_text()), path)]

                @staticmethod
                def _save(p, data):
                    Path(p).write_text(json.dumps(data))

                @staticmethod
                def gate_version():
                    return 4
            with mock.patch.object(restyle, "redraw", return_value=(False, "visual gate on card: face")):
                restyle.run(desk=D)
            got = json.loads(path.read_text())
            self.assertEqual((got["status"], got["tier"]), ("web", "web"))
            self.assertNotIn("slot_fill", got)


class FilledNotStale(unittest.TestCase):
    def test_a_filled_post_with_a_site_time_is_still_redrawn(self):
        from aidaily import restyle
        p = {"status": "queued", "slot_fill": True, "published": "2026-12-02T13:13:16+00:00", "render_version": 2}
        self.assertEqual(restyle.stale(p), "")
        self.assertEqual(restyle.stale({**p, "slot_fill": None}), "already sent or being sent")
