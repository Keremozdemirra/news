"""A queued, unsent post drawn before the current cover system gets its images drawn again; nothing else does."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from aidaily import desk, restyle, templates as T


def post(**kw):
    p = {"id": "2026-12-02-0900-1", "status": "queued", "tier": "instagram", "layout": "type", "cards": ["card.jpg", "detail.jpg"],
         "headlines": ["Bank raises rates to 4%"], "dek": "A dek.", "body": "A body.", "sources": ["Reuters"], "created": "2026-12-02T09:00:00+00:00"}
    p.update(kw)
    return p


class Stale(unittest.TestCase):
    def test_only_a_queued_unsent_older_render_is_due(self):
        self.assertEqual(restyle.stale(post()), "")  # no stamp: render 1
        self.assertEqual(restyle.stale(post(render_version=T.RENDER_VERSION - 1)), "")
        self.assertEqual(restyle.stale(post(render_version=T.RENDER_VERSION)), "current")
        for state in ({"status": "published"}, {"status": "web"}, {"status": "held"}, {"media_id": "1"}, {"permalink": "x"},
                      {"published": "2026-12-02T10:00:00+00:00"}, {"attempted": "2026-12-02T10:00:00+00:00"},  # mid-publish
                      {"kind": "story"}, {"kind": "data"}):
            self.assertNotEqual(restyle.stale(post(**state)), "", state)

    def test_two_failures_end_the_retries(self):
        self.assertNotEqual(restyle.stale(post(restyle_tries=restyle.MAX_TRIES)), "")


class Run(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.queue, self.media = self.tmp / "queue", self.tmp / "media"
        self.p = [mock.patch.object(desk, "QUEUE", self.queue), mock.patch.object(desk, "MEDIA", self.media)]
        for x in self.p:
            x.start()
            self.addCleanup(x.stop)

    def put(self, **kw):
        p = post(**kw)
        (self.queue / p["id"]).mkdir(parents=True)
        (self.queue / p["id"] / "post.json").write_text(json.dumps(p))
        (self.media / p["id"]).mkdir(parents=True)
        (self.media / p["id"] / "card.jpg").write_bytes(b"old")
        return p

    def record(self, p):
        return json.loads((self.queue / p["id"] / "post.json").read_text())

    def test_a_missing_photo_keeps_the_old_card_and_counts_the_try(self):
        p = self.put(layout="photo", photo_file="X.jpg", credit="Someone, CC BY 4.0")
        self.assertEqual(restyle.run(), 0)
        self.assertEqual((self.media / p["id"] / "card.jpg").read_bytes(), b"old")
        r = self.record(p)
        self.assertEqual(r["restyle_tries"], 1)
        self.assertIn("photo", r["restyle_note"])
        self.assertNotIn("render_version", r)

    def test_a_render_failure_keeps_the_old_card_and_never_raises(self):
        p = self.put()
        with mock.patch("aidaily.feedlayouts.html", side_effect=RuntimeError("chrome died")):
            self.assertEqual(restyle.run(), 0)
        self.assertEqual((self.media / p["id"] / "card.jpg").read_bytes(), b"old")
        self.assertIn("chrome died", self.record(p)["restyle_note"])
        self.assertFalse((self.media / p["id"] / ".restyle").exists())  # no half-drawn leftovers

    def test_a_post_that_went_out_while_it_was_drawn_is_left_alone(self):
        p = self.put()

        def sent(post_, path, *a, **k):  # the publish step wrote its mark while the images were drawn
            Path(path).write_text(json.dumps({**post_, "attempted": "2026-12-02T09:05:00+00:00"}))
            return True, ""
        with mock.patch.object(restyle, "redraw", side_effect=sent):
            self.assertEqual(restyle.run(), 0)
        self.assertNotIn("render_version", self.record(p))

    def test_a_redrawn_post_is_stamped_and_not_drawn_twice(self):
        p = self.put()
        with mock.patch.object(restyle, "redraw", return_value=(True, "")) as r:
            self.assertEqual(restyle.run(), 1)
            self.assertEqual(restyle.run(), 0)
        self.assertEqual(r.call_count, 1)
        self.assertEqual(self.record(p)["render_version"], T.RENDER_VERSION)

    def test_a_sent_post_is_never_drawn(self):
        self.put(status="published", published="2026-12-02T10:00:00+00:00", media_id="9")
        with mock.patch.object(restyle, "redraw") as r:
            restyle.run()
        r.assert_not_called()


class NewPosts(unittest.TestCase):
    def test_the_version_is_an_int_the_posts_are_stamped_with(self):
        self.assertIsInstance(T.RENDER_VERSION, int)
        self.assertGreaterEqual(T.RENDER_VERSION, 2)


if __name__ == "__main__":
    unittest.main()
