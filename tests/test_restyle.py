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


class MediaCase(unittest.TestCase):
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



class Run(MediaCase):
    def test_a_missing_photo_keeps_the_old_card_and_counts_the_try(self):
        p = self.put(layout="photo", photo_file="X.jpg", credit="Someone, CC BY 4.0")
        with mock.patch.object(restyle, "_fetch_photo", return_value=False):   # no photo from Commons or the picker either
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


class SitePosts(MediaCase):
    """10 Dec 2026: the owner had asked for no credit on an image, and a site post drawn that morning went to Telegram and Threads with one."""

    def site(self, **kw):
        base = dict(status="web", tier="web", score=9.1, topic="Business", layout="photo", photo_file="X.jpg", credit="Photo: A, CC0",
                    photos=[{"file": "X.jpg"}], published=desk.now().isoformat(timespec="seconds"), render_version=T.RENDER_VERSION - 1,
                    headlines=["Central bank raises its main rate"], body="The bank raised its main rate on Wednesday.",
                    dek="The move takes effect on Monday and lenders expect one more this year.")
        return self.put(**{**base, **kw})

    def test_a_fresh_site_post_is_drawn_again_before_a_platform_takes_it(self):
        p = self.site()
        self.assertTrue(desk.platform_skip(p, "telegram").startswith("its card is from an older look"))
        with mock.patch.object(restyle, "redraw", return_value=(True, "")):
            self.assertEqual(restyle.run(), 1)
        r = self.record(p)
        self.assertEqual((r["render_version"], r["status"], r["tier"]), (T.RENDER_VERSION, "web", "web"))
        self.assertNotIn("older look", desk.platform_skip(r, "telegram"))

    def test_a_post_no_platform_would_take_is_left(self):
        old = (desk.now() - desk.timedelta(hours=desk.publish_age_hours() + 1)).isoformat(timespec="seconds")
        sent = {n: {"id": "1"} for n in ("telegram", "threads", "facebook")}
        for kw in ({"score": 3.0}, {"published": old}, {"platforms": sent}, {"layout": "split"}, {"restyle_tries": restyle.MAX_TRIES},
                   {"render_version": T.RENDER_VERSION}, {"kind": "data"}):
            self.assertFalse(restyle.site_post_due({**post(status="web", score=9.1, layout="photo", photo_file="X.jpg", photos=[{"file": "X.jpg"}],
                                                            published=desk.now().isoformat(), render_version=T.RENDER_VERSION - 1), **kw}), kw)


class PhotoSize(unittest.TestCase):
    def test_the_photo_is_kept_as_large_as_the_first_draw_keeps_it(self):
        R = mock.Mock()
        with mock.patch("aidaily.entities.stored_photo", return_value=(Path("a.jpg"), "Photo: A, CC0")):
            self.assertTrue(restyle._fetch_photo(post(photo_file="X.jpg"), Path("b.jpg"), R))
        self.assertEqual(R.thumb.call_args[0][2], desk.PHOTO_MAX)


class FromScratch(MediaCase):
    """The publish job has no media checkout: there is no card.jpg to replace. The card is drawn from the record."""

    def setUp(self):
        super().setUp()
        g = mock.patch.object(desk, "_gate", return_value=[])   # the layout is the test's subject, not the empty-band rule on a tiny headline
        g.start()
        self.addCleanup(g.stop)

    def test_a_post_with_no_card_on_disk_is_drawn_from_its_record(self):
        p = self.put(layout="type")
        (self.media / p["id"] / "card.jpg").unlink()
        self.assertEqual(restyle.run(), 1)
        self.assertTrue((self.media / p["id"] / "card.jpg").exists())
        self.assertEqual(self.record(p)["render_version"], T.RENDER_VERSION)

    def test_a_post_with_no_media_folder_at_all_is_drawn_too(self):
        p = self.put(layout="type")
        import shutil
        shutil.rmtree(self.media / p["id"])
        self.assertEqual(restyle.run(), 1)
        self.assertTrue((self.media / p["id"] / "card.jpg").exists())

    def test_the_posts_own_photo_is_fetched_again_and_when_it_cannot_be_the_picker_gives_another(self):
        p = self.put(layout="photo", photo_file="X.jpg", credit="Someone, CC BY 4.0")
        (self.media / p["id"] / "card.jpg").unlink()
        calls = []

        def fetch(post, dest, R):
            calls.append(post["photo_file"])
            return False
        with mock.patch.object(restyle, "_fetch_photo", fetch):
            self.assertEqual(restyle.run(), 0)
        self.assertEqual(calls, ["X.jpg"])   # no card to replace: straight to the draw from the record
        self.assertIn("from scratch", self.record(p)["restyle_note"])
        self.assertEqual(self.record(p).get("render_version"), None)   # never stamped: the old card is not current

    def test_a_replacement_photo_is_taken_into_the_record(self):
        from aidaily import entities as E
        p = self.put(layout="photo", photo_file="X.jpg", credit="Someone, CC BY 4.0")
        dest = self.media / p["id"] / "photo.jpg"
        got = dict(path=Path(self.tmp / "other.jpg"))
        got["path"].write_bytes(b"jpg")
        with mock.patch.object(E, "stored_photo", return_value=(None, "")), \
                mock.patch("aidaily.covers.cover_photo", return_value=(got["path"], "Other, CC BY 4.0", "Y.jpg", "place")), \
                mock.patch("aidaily.photometa.build", return_value={"file": "Y.jpg"}), mock.patch("aidaily.render.thumb"):
            record = dict(p)
            self.assertTrue(restyle._fetch_photo(record, dest, None))
        self.assertEqual((record["photo_file"], record["credit"], record["photo_kind"]), ("Y.jpg", "Other, CC BY 4.0", "place"))
        self.assertEqual(record["photo_meta"], {"file": "Y.jpg"})


class SwapPhoto(MediaCase):
    """A refused photo is replaced by the picker's next candidate before the cover goes without one."""

    def setUp(self):
        super().setUp()
        self.p = self.put(layout="photo", photo_file="Old.jpg", credit="A, CC BY 4.0", photo_kind="place")
        self.path = self.queue / self.p["id"] / "post.json"
        (self.media / self.p["id"] / "photo.jpg").write_bytes(b"old photo")
        self.new = self.tmp / "new.jpg"
        self.new.write_bytes(b"new")

    def swap(self, audit=(), redraw=(True, "")):
        post_ = json.loads(self.path.read_text())
        with mock.patch("aidaily.covers.cover_photo", return_value=(self.new, "B, CC BY 4.0", "New.jpg", "place")) as cp, \
                mock.patch("aidaily.photometa.build", return_value={"file": "New.jpg"}), mock.patch.object(desk, "audit", return_value=list(audit)), \
                mock.patch("aidaily.render.thumb", lambda src, dest, w, **k: Path(dest).write_bytes(Path(src).read_bytes())), \
                mock.patch.object(restyle, "redraw", return_value=redraw):
            return post_, desk.swap_photo(post_, self.path), cp

    def test_the_next_candidate_replaces_the_photo_and_never_the_refused_file(self):
        post_, ok, cp = self.swap()
        self.assertTrue(ok)
        self.assertEqual(cp.call_args.kwargs["avoid"], {"Old.jpg"})
        self.assertEqual((post_["photo_file"], post_["credit"], post_["photo_kind"]), ("New.jpg", "B, CC BY 4.0", "place"))
        self.assertEqual(post_["photo_swapped"]["was"], "Old.jpg")
        self.assertEqual((self.media / self.p["id"] / "photo.jpg").read_bytes(), b"new")

    def test_a_candidate_the_audit_still_refuses_changes_nothing(self):
        post_, ok, _ = self.swap(audit=["photo 'New.jpg' shows nothing the headline or dek names"])
        self.assertFalse(ok)
        self.assertEqual(post_["photo_file"], "Old.jpg")
        self.assertEqual((self.media / self.p["id"] / "photo.jpg").read_bytes(), b"old photo")

    def test_a_card_that_cannot_be_drawn_puts_the_old_photo_back(self):
        post_, ok, _ = self.swap(redraw=(False, "visual gate on detail: empty band"))
        self.assertFalse(ok)
        self.assertEqual(post_["photo_file"], "Old.jpg")
        self.assertEqual((self.media / self.p["id"] / "photo.jpg").read_bytes(), b"old photo")

    def test_split_and_place_layouts_are_left_to_the_typographic_cover(self):
        post_ = json.loads(self.path.read_text())
        post_["layout"] = "split"
        with mock.patch("aidaily.covers.cover_photo") as cp:
            self.assertFalse(desk.swap_photo(post_, self.path))
        cp.assert_not_called()


class OldCardNeverSent(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())

    def test_a_queued_post_from_an_older_render_goes_to_the_site_not_to_the_platforms(self):
        path = self.tmp / "post.json"
        p = post(render_version=T.SENDABLE_RENDER - 1, publish_after="2026-12-08T10:00:00+00:00", story="story.jpg")
        self.assertTrue(desk.old_card_kept_home(p, path))
        self.assertEqual((p["status"], p["tier"], p["story"]), ("web", "web", ""))
        self.assertNotIn("publish_after", p)
        self.assertEqual(json.loads(path.read_text())["status"], "web")

    def test_a_current_post_and_a_special_post_are_sent_as_they_are(self):
        path = self.tmp / "post.json"
        self.assertFalse(desk.old_card_kept_home(post(render_version=T.RENDER_VERSION), path))
        self.assertFalse(desk.old_card_kept_home(post(render_version=T.SENDABLE_RENDER), path))
        self.assertFalse(desk.old_card_kept_home(post(render_version=1, kind="data"), path))
        self.assertFalse(path.exists())

    def test_publish_never_sends_the_old_card(self):
        import inspect
        src = inspect.getsource(desk._publish)
        self.assertIn("old_card_kept_home(post, path)", src)   # the guard stands before the send, after the restyle step


class NewPosts(unittest.TestCase):
    def test_the_version_is_an_int_the_posts_are_stamped_with(self):
        self.assertIsInstance(T.RENDER_VERSION, int)
        self.assertGreaterEqual(T.RENDER_VERSION, 2)


if __name__ == "__main__":
    unittest.main()
