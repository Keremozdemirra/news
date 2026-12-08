"""The three About stories (aidaily/aboutstories.py): drawn in the story look, committed, queued once, sent in order, Instagram only."""
import json
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

from PIL import Image

from aidaily import desk
from aidaily import aboutstories as A


def clock():
    return datetime(2026, 12, 9, 10, 0, tzinfo=timezone.utc)


class Seed(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.queue, self.media = self.tmp / "queue", self.tmp / "media"
        self.about = self.tmp / "about"
        self.about.mkdir()
        for n in (1, 2, 3):
            Image.new("RGB", (1080, 1920), "black").save(self.about / f"about-{n}.jpg")
        self.patch = mock.patch.object(A, "ABOUT", self.about)
        self.patch.start()
        self.addCleanup(self.patch.stop)

    def run_seed(self):
        return A.seed(self.queue, self.media, clock, desk._save)

    def load(self, pid):
        return json.loads((self.queue / pid / "post.json").read_text())

    def test_queues_three_chained_instagram_stories_with_their_frames(self):
        self.assertEqual(self.run_seed(), A.IDS)
        for n, pid in enumerate(A.IDS, 1):
            post = self.load(pid)
            self.assertEqual((post["kind"], post["status"], post["only"]), ("story", "queued", "instagram"))
            self.assertEqual(post.get("after"), A.IDS[n - 2] if n > 1 else None)
            self.assertTrue((self.media / pid / "story.jpg").exists())
            self.assertNotIn("attempted", post)

    def test_a_second_run_leaves_the_queue_as_it_is(self):
        self.run_seed()
        first = self.load(A.IDS[0])
        first.update(status="published", media_id="123")
        desk._save(self.queue / A.IDS[0] / "post.json", first)
        self.assertEqual(self.run_seed(), [])
        self.assertEqual(self.load(A.IDS[0])["status"], "published")

    def test_a_missing_frame_queues_nothing_after_it(self):
        (self.about / "about-2.jpg").unlink()
        self.assertEqual(self.run_seed(), [A.IDS[0]])

    def test_ids_are_dated_like_the_other_media_folders(self):
        for pid in A.IDS:
            datetime.strptime(pid[:15], "%Y-%m-%d-%H%M")

    def test_the_second_waits_for_the_first_and_skips_the_spacing(self):
        self.run_seed()
        second = self.load(A.IDS[1])
        with mock.patch.object(desk, "QUEUE", self.queue):
            self.assertIsNone(desk.story_spacing_wait(second))
            self.assertEqual(desk._answer_state(second), "wait")
            first = self.load(A.IDS[0])
            first.update(status="published", published=desk.now().isoformat(timespec="seconds"))
            desk._save(self.queue / A.IDS[0] / "post.json", first)
            self.assertIsNone(desk._answer_state(second))

    def test_no_facebook_page_story(self):
        self.run_seed()
        with mock.patch.object(desk, "QUEUE", self.queue):
            self.assertTrue(all(self.load(p)["only"] == "instagram" for p in A.IDS))


class Frames(unittest.TestCase):
    def test_the_committed_frames_are_story_sized(self):
        for n in (1, 2, 3):
            self.assertEqual(Image.open(A.HERE / "brand" / "about" / f"about-{n}.jpg").size, (1080, 1920))

    def test_every_photo_has_a_licence_that_allows_it(self):
        credits = json.loads((A.SRC / "credits.json").read_text())
        for key, row in credits.items():
            self.assertRegex(row["credit"], r"CC0|CC BY|Public domain", key)
            self.assertNotIn("BY-SA", row["credit"], key)

    def test_copy_has_no_old_address_or_slogan(self):
        text = "".join(f() for f in A.SLIDES)
        self.assertNotIn("keremozdemir.de", text)
        self.assertNotIn("moves business", text)
        self.assertIn("boardread.news/corrections", text)


if __name__ == "__main__":
    unittest.main()
