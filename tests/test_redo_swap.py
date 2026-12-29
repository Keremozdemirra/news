"""The first live redo (29 December) swapped nothing and said nothing: a live run's audit refuses a photo nobody checked
against Commons, and JD Vance's portrait, with no face box, put the footer wordmark on his arms."""
import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from aidaily import desk, entities as E, photometa, restyle


class Redo(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        for d in ("state", "queue/a", "media/a"):
            (self.tmp / d).mkdir(parents=True)
        (self.tmp / "queue/a/post.json").write_text(json.dumps({"id": "a", "photo_file": "Old.jpg", "headlines": ["x"], "layout": "photo"}))
        (self.tmp / "media/a/card.jpg").write_bytes(b"x")
        (self.tmp / "state/redo-pictures.json").write_text(json.dumps({"a": {"file": "New.jpg", "kind": "place"}}))
        for name in ("state", "queue", "media"):
            patch = mock.patch.object(desk, name.upper(), self.tmp / name)
            patch.start()
            self.addCleanup(patch.stop)

    def redo(self, truth, audit, redraw=(True, "")):
        said = io.StringIO()
        with mock.patch.object(photometa, "LIVE", True), mock.patch.object(photometa, "truth", side_effect=truth), \
                mock.patch.object(E, "_commons_info", return_value={}), mock.patch.object(E, "download_photo"), \
                mock.patch.object(E, "photo_ok", return_value=(True, "Photo: A, CC BY 2.0, via Wikimedia Commons")), \
                mock.patch.object(desk, "audit", side_effect=audit), mock.patch.object(restyle, "redraw", return_value=redraw), \
                mock.patch.object(desk.R, "thumb"), contextlib.redirect_stdout(said):
            done = desk.redo_pictures()
        return done, desk._load(self.tmp / "state/redo-pictures.json", {}), said.getvalue()

    @staticmethod
    def read(f):
        return {"creator": "A", "licence": "CC BY 2.0", "licence_url": "", "sha1": "1", "checked_at": "2026-12-29T00:00:00+00:00",
                "restrictions": "", "categories": "", "description": ""}

    def test_the_audit_sees_a_photo_checked_against_commons(self):
        def audit(post):
            checked = "New.jpg" in (post.get("photo_truth") or {}).get("files", {}) and (post.get("photo_meta") or {}).get("verified_at")
            return [] if checked else ["never checked against Commons"]
        done, rows, _ = self.redo(self.read, audit)
        self.assertEqual((done, rows), (["a"], {}))

    def test_a_refusal_is_said_with_the_post_and_counts(self):
        _, rows, said = self.redo(self.read, lambda p: ["not a news photo"])
        self.assertIn("a: picture not swapped: audit of the post with 'New.jpg': not a news photo", said)
        self.assertEqual(rows["a"]["tries"], 1)

    def test_a_run_that_could_not_know_uses_up_no_try(self):
        _, rows, said = self.redo(lambda f: None, lambda p: [])
        self.assertIn("Commons did not answer", said)
        self.assertNotIn("tries", rows["a"])

    def test_a_story_whose_cards_were_pruned_gets_the_page_photo_alone(self):
        from aidaily import site
        (self.tmp / "media/a/card.jpg").unlink()
        (self.tmp / "media/a/photo.jpg").write_bytes(b"x")
        with mock.patch.object(site, "shows_photo", return_value=True):
            done, rows, _ = self.redo(self.read, lambda p: self.fail("no card to audit"))
        post = desk._load(self.tmp / "queue/a/post.json", {})
        self.assertEqual((done, rows, post["photo_file"], post["credit"], post["photo_swapped"]["was"]),
                         (["a"], {}, "New.jpg", "Photo: A, CC BY 2.0, via Wikimedia Commons", "Old.jpg"))

    def away(self, record):
        (self.tmp / "queue/a/post.json").write_text(json.dumps(dict({"id": "a", "photo_file": "Old.jpg", "credit": "Photo: B", "headlines": ["x"],
                                                                      "layout": "photo", "photos": [{"file": "Old.jpg"}], "cards": ["card.jpg"]}, **record)))
        (self.tmp / "media/a/photo.jpg").write_bytes(b"x")
        (self.tmp / "state/redo-pictures.json").write_text(json.dumps({"a": {"away": True}}))
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(desk.redo_pictures(), ["a"])
        self.assertEqual(desk._load(self.tmp / "state/redo-pictures.json", {}), {})
        self.assertFalse((self.tmp / "media/a/photo.jpg").exists())
        post = desk._load(self.tmp / "queue/a/post.json", {})
        self.assertEqual((post["photo_file"], post["credit"], post["photos"], post["photo_dropped"]["file"]), ("", "", [], "Old.jpg"))
        self.assertFalse(desk.social_allowed(post))   # a card without a picture goes to no platform
        return post

    def test_a_picture_is_taken_away_and_what_was_sent_stays(self):
        sent = {"status": "published", "tier": "instagram", "media_id": "1", "platforms": {"threads": {"id": "2"}}}
        post = self.away(sent)
        self.assertEqual({k: post[k] for k in sent}, sent)

    def test_an_unsent_post_without_its_picture_is_the_sites(self):
        post = self.away({"status": "queued", "tier": "instagram", "publish_after": "2027-01-01T00:00:00+00:00"})
        self.assertEqual((post["status"], post["tier"], post.get("publish_after")), ("web", "web", None))


if __name__ == "__main__":
    unittest.main()
