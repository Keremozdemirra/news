"""Kerem, 2026-11-29: posts without a visual as few as possible. A card with no photo goes to the text platforms
as text with its link; only the day's one exempt top story keeps its type card as an image."""
import json
import urllib.parse
from pathlib import Path
from unittest import mock

from aidaily import desk, insights, platforms
from test_platforms import Env, Fake, post


def bare(**kw):
    return post(layout="type", **kw)


class TextPlatforms(Env):
    def test_telegram_sends_text_without_a_preview(self):
        f = Fake({"sendMessage": {"ok": True, "result": {"message_id": 8, "chat": {"username": "chan"}}}})
        got = platforms.Telegram(opener=f).post_stills(bare())
        sent = json.loads(f.seen[0].data)
        self.assertIn("sendMessage", f.seen[0].full_url)
        self.assertTrue(sent["link_preview_options"]["is_disabled"])
        self.assertEqual(got["id"], "8")

    def test_telegram_keeps_the_photo_for_a_photo_card_and_the_exempt_story(self):
        for p in (post(layout="photo"), bare(visual="exempt")):
            f = Fake({"sendPhoto": {"ok": True, "result": {"message_id": 9, "chat": {"username": "chan"}}}})
            platforms.Telegram(opener=f).post_stills(p)
            self.assertIn("sendPhoto", f.seen[0].full_url)

    def test_threads_sends_text(self):
        seen = []

        def out(req):
            seen.append(req)
            if "threads_publish" in req.full_url:
                return {"id": "m9"}
            return {"status": "FINISHED"} if req.get_method() == "GET" else {"id": "c1"}
        with mock.patch.object(desk, "platform_formats", return_value=["text"]):
            platforms.Threads(opener=Fake({"/v1.0/": out}), sleep=lambda s: None).post_stills(bare())
        first = urllib.parse.parse_qs(seen[0].data.decode())
        self.assertEqual(first["media_type"], ["TEXT"])
        self.assertNotIn("image_url", first)

    def test_bluesky_link_card_has_no_thumbnail(self):
        f = Fake({"createSession": {"accessJwt": "jwt", "did": "did:plc:me"},
                  "createRecord": {"uri": "at://did:plc:me/app.bsky.feed.post/r1"}})
        platforms.Bluesky(opener=f, sleep=lambda s: None).post_stills(bare())
        rec = json.loads(f.seen[-1].data)["record"]
        self.assertNotIn("thumb", rec["embed"]["external"])
        self.assertFalse([r for r in f.seen if "uploadBlob" in r.full_url or "/og/" in r.full_url])


class Cap(Env):
    def test_one_photo_less_top_story_a_day(self):
        m = {"headline": "Acme cuts jobs", "photo_kind": "", "photo_file": "", "score": 13, "url": "u"}
        with mock.patch.object(desk, "video_cfg", return_value=False), mock.patch("aidaily.covers.cover_photo", return_value=None), \
                mock.patch.object(desk, "posts", return_value=[]):
            desk._EXEMPT_BATCH.clear()
            self.assertEqual(desk.ensure_visual(dict(m), {"dek": "D."}), "exempt")
            self.assertEqual(desk.ensure_visual(dict(m), {"dek": "D."}), "none")
        desk._EXEMPT_BATCH.clear()

    def test_a_relevant_vetted_scene_comes_before_type(self):
        m = {"headline": "Acme cuts jobs", "photo_kind": "scene", "photo_file": "Plant.jpg", "score": 9, "url": "u"}
        with mock.patch.object(desk, "video_cfg", return_value=False), mock.patch("aidaily.covers.cover_photo", return_value=None), \
                mock.patch("aidaily.feedlayouts.photo_fit", return_value="high"):
            self.assertEqual(desk.ensure_visual(dict(m), {"dek": "D."}), "scene")
        with mock.patch.object(desk, "video_cfg", return_value=False), mock.patch("aidaily.covers.cover_photo", return_value=None), \
                mock.patch("aidaily.feedlayouts.photo_fit", return_value="low"):
            self.assertEqual(desk.ensure_visual(dict(m), {"dek": "D."}), "none")


class Metrics(Env):
    def test_the_daily_table_counts_photo_less_image_posts(self):
        day = "2026-11-29"
        at = f"{day}T10:00:00+00:00"
        rows = [post(id="a", layout="type", media_id="1", published=at, platforms={"telegram": {"id": "1", "at": at}}),
                post(id="b", layout="photo", media_id="2", published=at, platforms={"telegram": {"id": "2", "at": at}})]
        t = insights.day_table(rows, {}, day, shorts_state={})
        self.assertEqual((t["instagram"]["photo_less"], t["instagram"]["photo_less_share"]), (1, 0.5))
        self.assertEqual(t["telegram"]["photo_less"], 0)  # sent as text
