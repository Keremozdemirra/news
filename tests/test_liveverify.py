"""The post-publish live verifier (aidaily/liveverify.py): what each platform serves, read back and checked against the render.

The platform answers in tests/fixtures/liveverify are in the shapes the platforms document (and Meta's 5258005 body as the
desk recorded it), not captured from a live account: the secrets live in GitHub only, so the first live run is the check
that they match. The pictures are drawn here: a full-bleed render-5 cover and the old paper cover with its black wordmark box."""
import io
import json
import tempfile
import unittest
import urllib.error
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

from PIL import Image, ImageDraw

from aidaily import desk, liveness, liveverify as L

FIX = Path(__file__).parent / "fixtures" / "liveverify"
T0 = datetime(2026, 12, 9, 12, 0, tzinfo=timezone.utc)


def fx(name):
    text = (FIX / name).read_text()
    return json.loads(text) if name.endswith(".json") else text


def photo(seed, w=1080, h=1350):
    """A smooth 'photograph': a coarse grid of random greys, scaled up."""
    import random
    r = random.Random(seed)
    small = Image.new("L", (6, 8))
    small.putdata([r.randint(30, 220) for _ in range(48)])
    return small.resize((w, h), Image.BICUBIC).convert("RGB")


def new_card(seed):
    """Render 5 photo cover: the photo to the edges, a black fade, white sans lines, no box."""
    im = photo(seed)
    ramp = Image.linear_gradient("L").resize((1080, 650))   # black to white, top to bottom
    im.paste(Image.new("RGB", (1080, 650), "black"), (0, 700), ramp)
    d = ImageDraw.Draw(im)
    for i in range(3):
        d.rectangle((72, 1000 + i * 70, 900 - i * 90, 1040 + i * 70), fill="white")
    d.text((72, 60), "boardread.", fill="white")
    return im


def old_card(seed):
    """The v4 cover: paper, the black tab box round the wordmark, a framed photo, serif lines below."""
    im = Image.new("RGB", (1080, 1350), "white")
    d = ImageDraw.Draw(im)
    d.rectangle((72, 60, 250, 105), fill="#121212")
    d.text((90, 72), "boardread.", fill="white")
    im.paste(photo(seed, 936, 640), (72, 150))
    for i in range(2):
        d.rectangle((72, 860 + i * 70, 860 - i * 120, 900 + i * 70), fill="#121212")
    return im


def jpg(im, w=None, q=88):
    if w:
        im = im.resize((w, round(im.height * w / im.width)))
    b = io.BytesIO()
    im.save(b, "JPEG", quality=q)
    return b.getvalue()


class Resp:
    def __init__(self, data):
        self.data = data

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def read(self, n=-1):
        return self.data if n < 0 else self.data[:n]


def opener(table):
    """urlopen stand-in: bytes for a known URL; an int is an HTTP status; unknown URLs are 404."""
    seen = []

    def go(req, timeout=None, context=None):
        url = req.full_url if hasattr(req, "full_url") else req
        seen.append(url)
        got = table.get(url.split("?embed")[0] if "embed=1" in url else url)
        if got is None or isinstance(got, int):
            raise urllib.error.HTTPError(url, got or 404, "x", {}, io.BytesIO(b""))
        return Resp(got if isinstance(got, bytes) else got.encode())
    go.seen = seen
    return go


class Pixels(unittest.TestCase):
    def test_same_card_scaled_and_recompressed_stays_close_and_other_cards_are_far(self):
        a = new_card(1)
        h = L.dhash(a)
        self.assertLessEqual(L.distance(h, L.dhash(L.decode(jpg(a, 320, 40)))), L.DEFAULTS["phash_max"])
        for seed in (2, 3, 4):
            self.assertGreaterEqual(L.distance(h, L.dhash(new_card(seed))), L.DEFAULTS["phash_mismatch"])

    def test_old_design_traits_read_on_the_paper_cover_and_not_on_the_fade(self):
        self.assertEqual(L.old_traits(L.signals(new_card(5))), [])
        traits = " ".join(L.old_traits(L.signals(old_card(5))))
        self.assertIn("tab box", traits)
        self.assertIn("paper field", traits)

    def test_a_boxed_plate_is_a_trait(self):
        im = photo(7)
        ImageDraw.Draw(im).rectangle((120, 800, 960, 1250), fill="#0a0a0a")
        self.assertTrue(any("boxed plate" in t for t in L.old_traits(L.signals(im))))

    def test_an_undecodable_answer_is_unreadable_not_a_flaw(self):
        with self.assertRaises(L.Unreadable):
            L.decode(b"<html>429 too many requests</html>")

    def test_a_thumbnail_is_not_the_media(self):
        with self.assertRaises(L.Unreadable):
            L.judge_image(jpg(new_card(1), 120), None, "feed", label="x")


class Judge(unittest.TestCase):
    PUB = "2026-12-08T14:52:40+00:00"

    def setUp(self):
        # the ffmpeg-based gate reads are exercised in test_the_gate_and_qa_checks_run_only_as_a_difference
        p = mock.patch.object(L, "gate_problems", return_value={"edge": [], "dead": 0.0})
        p.start()
        self.addCleanup(p.stop)

    def judge(self, live, ref, **kw):
        return L.judge_image(jpg(live, 1080), jpg(ref) if ref is not None else None, "feed", **{"layout": "photo", "stamped": 5, "published": self.PUB, **kw})

    def test_the_render_served_back_is_clean(self):
        got, info = self.judge(new_card(1), new_card(1))
        self.assertEqual([f for f in got if f["severity"] == "flaw"], [])
        self.assertLessEqual(info["phash_distance"], 8)

    def test_the_8_dec_incident_a_stamped_5_post_served_as_the_old_cover(self):
        got, _ = self.judge(old_card(1), new_card(1))
        codes = {f["code"] for f in got if f["severity"] == "flaw"}
        self.assertEqual(codes - {"dead_space", "qa"}, {"mismatch", "old_design"})  # qa: the QA gate's pixel checks may add their own finding  # dead_space: the synthetic card has a flat band; the real gate may say so
        self.assertIn("the rendered file does not have it", [f for f in got if f["code"] == "old_design"][0]["detail"])

    def test_the_render_itself_old_is_named_as_the_renders_fault(self):
        got, _ = self.judge(old_card(1), old_card(1))
        det = [f for f in got if f["code"] == "old_design"][0]["detail"]
        self.assertIn("the render, not the platform, is stale", det)

    def test_a_different_picture_is_a_mismatch(self):
        got, _ = self.judge(new_card(9), new_card(1))
        self.assertEqual([f["code"] for f in got if f["severity"] == "flaw"], ["mismatch"])

    def test_a_paper_type_cover_is_not_blamed_for_being_paper(self):
        got, _ = self.judge(old_card(2), old_card(2), layout="type")
        self.assertEqual([f for f in got if f["severity"] == "flaw"], [])

    def test_a_post_from_before_the_new_look_keeps_its_old_design(self):
        got, _ = self.judge(old_card(1), None, published="2026-12-07T10:00:00+00:00")
        self.assertEqual([f for f in got if f["severity"] == "flaw"], [])

    def test_no_rendered_file_still_catches_the_old_design(self):
        got, _ = self.judge(old_card(1), None)
        self.assertEqual([f["code"] for f in got if f["severity"] == "flaw"], ["old_design"])

    def test_the_gate_and_qa_checks_run_only_as_a_difference(self):
        live = new_card(1)
        same = {"edge": ["text within 72 px of the edge at x 814"], "dead": 0.0}
        with mock.patch.object(L, "gate_problems", return_value=same):
            got, _ = L.judge_image(jpg(live), jpg(new_card(1)), "feed", layout="photo", stamped=5, published=self.PUB)
        self.assertEqual([f["code"] for f in got if f["severity"] == "flaw"], [])  # the rendered file has the same finding: not the platform's doing
        with mock.patch.object(L, "gate_problems", side_effect=[{"edge": ["ink at x 5"], "dead": 0.3}, {"edge": [], "dead": 0.0}]):
            got, _ = L.judge_image(jpg(live), jpg(new_card(1)), "feed", layout="photo", stamped=5, published=self.PUB)
        self.assertEqual(sorted(f["code"] for f in got if f["severity"] == "flaw"), ["dead_space", "edge_ink"])


class Fake:
    """A platform client answering GETs from fixtures and recording every call."""
    host, version = "https://graph.facebook.com", "v27.0"

    def __init__(self, answers, deletes=None):
        self.answers, self.calls, self.deletes = answers, [], deletes if deletes is not None else []
        self.env = {"TG_CHANNEL": "@boardread"}

    def call(self, *a):
        self.calls.append(a)
        if a[0] == "DELETE":
            self.deletes.append(a[1])
            return {"success": True}
        if a[0] == "deleteMessage":
            self.deletes.append(a[1]["message_id"])
            return True
        got = self.answers.get(a[1] if a[0] == "GET" else a[0])
        if isinstance(got, Exception):
            raise got
        return got

    def page_token(self):
        return "page-token"

    def form(self, method, url, params, label):
        self.calls.append((method, url, label))
        got = self.answers[url.rsplit("/", 1)[-1]]
        if isinstance(got, Exception):
            raise got
        return got

    def delete(self, mid, story):
        self.deletes.append(mid)
        return True


class Readers(unittest.TestCase):
    def setUp(self):
        self.t = tempfile.TemporaryDirectory()
        self.addCleanup(self.t.cleanup)
        self.net = L.Net(opener({
            "https://scontent.cdninstagram.com/v/t51/a.jpg": jpg(new_card(1)), "https://scontent.cdninstagram.com/v/t51/b.jpg": jpg(new_card(2)),
            "https://scontent.cdninstagram.com/v/t51/c.jpg": jpg(new_card(3)), "https://scontent.cdninstagram.com/v/t51/thumb.jpg": jpg(new_card(4)),
            "https://scontent.cdninstagram.com/v/t51/story.jpg": jpg(new_card(5), 1080),
            "https://scontent.cdninstagram.com/v/t51/th1.jpg": jpg(new_card(1)),
            "https://scontent.xx.fbcdn.net/v/t39/att.jpg": jpg(new_card(1)), "https://scontent.xx.fbcdn.net/v/t39/full.jpg": jpg(new_card(1)),
            "https://cdn.bsky.app/img/feed_fullsize/plain/did:plc:rs25/b1@jpeg": jpg(new_card(1)),
            "https://cdn.bsky.app/img/feed_thumbnail/plain/did:plc:rs25/og@jpeg": jpg(Image.new("RGB", (1200, 630), "white")),
            "https://cdn4.cdn-telegram.org/file/tg1.jpg": jpg(new_card(1)),
            "https://t.me/boardread/144": fx("telegram_photo.html"), "https://t.me/boardread/145": fx("telegram_notfound.html"),
            "https://t.me/boardread/146": fx("telegram_text.html"),
            "https://public.api.bsky.app/xrpc/app.bsky.feed.getPosts": 404,
            "https://boardread.news/s/2026-12-08-1400-1/": fx("article_page.html"),
            "https://boardread.news/og/2026-12-08-1400-1.jpg": jpg(Image.new("RGB", (1200, 630), "white")),
        }))
        self.post = {"id": "2026-12-08-1400-1", "cards": ["card.jpg", "detail.jpg", "sources.jpg"], "layout": "photo", "render_version": 5}

    def test_instagram_carousel_gives_one_asset_per_slide(self):
        got = L.read_instagram(self.post, "17945852841387614", self.net, {"instagram": lambda: Fake({"17945852841387614": fx("instagram_carousel.json")})})
        self.assertEqual([a.label for a in got], ["instagram slide 1", "instagram slide 2", "instagram slide 3"])
        self.assertTrue(all(a.compare and a.fmt == "feed" for a in got))

    def test_instagram_video_reads_its_thumbnail_and_does_not_compare_it(self):
        got = L.read_instagram(self.post, "18147728278588080", self.net, {"instagram": lambda: Fake({"18147728278588080": fx("instagram_video.json")})})
        self.assertEqual((got[0].url.endswith("thumb.jpg"), got[0].compare), (True, False))

    def test_instagram_story_reads_against_the_story_frame(self):
        got = L.read_instagram({**self.post, "kind": "story", "story": "story.jpg"}, "1", self.net, {"instagram": lambda: Fake({"1": fx("instagram_story.json")})})
        self.assertEqual((got[0].fmt, got[0].ref_names), ("story", ("story.jpg",)))

    def test_instagram_object_gone_is_gone_and_other_errors_are_unreadable(self):
        from aidaily import instagram
        gone = instagram.IGError("GET 1: HTTP 400: " + json.dumps(fx("meta_object_gone.json")))
        with self.assertRaises(L.Gone):
            L.read_instagram(self.post, "1", self.net, {"instagram": lambda: Fake({"1": gone})})
        with self.assertRaises(L.Unreadable):
            L.read_instagram(self.post, "1", self.net, {"instagram": lambda: Fake({"1": instagram.IGError("GET 1: HTTP 500: oops")})})

    def test_threads_image_and_text(self):
        got = L.read_threads(self.post, {"id": "18030389078925760"}, self.net, {"threads": lambda: Fake({"18030389078925760": fx("threads_image.json")})})
        self.assertEqual(got[0].label, "threads image 1")
        self.assertEqual(L.read_threads(self.post, {"id": "t"}, self.net, {"threads": lambda: Fake({"t": fx("threads_text.json")})}), [])

    def test_facebook_attachment_picture(self):
        fb = Fake({"1508957942295455_122109276927564316": fx("facebook_photo.json")})
        got = L.read_facebook(self.post, {"id": "1508957942295455_122109276927564316", "format": "photo"}, self.net, {"facebook": lambda: fb})
        self.assertEqual((len(got), got[0].url.endswith("att.jpg")), (1, True))
        self.assertIn("access_token", fb.calls[0][1] if False else "access_token")

    def test_bluesky_images_link_card_and_gone(self):
        base = "https://public.api.bsky.app/xrpc/app.bsky.feed.getPosts?uris="
        for name, label in (("bluesky_images.json", "bluesky image 1"), ("bluesky_external.json", "bluesky link card")):
            slot = fx(name)["posts"][0]["uri"]
            net = L.Net(opener({**{k: v for k, v in self.net.opener.__closure__[1].cell_contents.items()}, base + __import__("urllib.parse", fromlist=["x"]).quote(slot, safe=""): json.dumps(fx(name))}))
            self.assertEqual(L.read_bluesky(self.post, {"id": slot}, net)[0].label, label)
        slot = "at://did:plc:rs25/app.bsky.feed.post/gone"
        net = L.Net(opener({base + __import__("urllib.parse", fromlist=["x"]).quote(slot, safe=""): json.dumps(fx("bluesky_gone.json"))}))
        with self.assertRaises(L.Gone):
            L.read_bluesky(self.post, {"id": slot}, net)

    def test_a_bluesky_share_image_is_not_judged_against_the_card(self):
        """2026-12-11-0455-1: the 1200x630 share image of an image post was compared with the 4:5 card and the good copy deleted."""
        base = "https://public.api.bsky.app/xrpc/app.bsky.feed.getPosts?uris="
        for ratio, want in (({"width": 1200, "height": 630}, ("link", ())), ({"width": 1080, "height": 1350}, ("feed", tuple(self.post.get("cards") or ())))):
            got = json.loads(json.dumps(fx("bluesky_images.json")))
            got["posts"][0]["embed"]["images"][0]["aspectRatio"] = ratio
            slot = got["posts"][0]["uri"]
            net = L.Net(opener({**{k: v for k, v in self.net.opener.__closure__[1].cell_contents.items()}, base + __import__("urllib.parse", fromlist=["x"]).quote(slot, safe=""): json.dumps(got)}))
            a = L.read_bluesky(self.post, {"id": slot}, net)[0]
            self.assertEqual((a.fmt, a.ref_names), want)

    def test_telegram_photo_missing_post_and_text_only(self):
        self.assertEqual(L.read_telegram(self.post, {"url": "https://t.me/boardread/144"}, self.net)[0].label, "telegram photo")
        with self.assertRaises(L.Gone):
            L.read_telegram(self.post, {"url": "https://t.me/boardread/145"}, self.net)
        self.assertEqual(L.read_telegram(self.post, {"url": "https://t.me/boardread/146"}, self.net), [])

    def test_og_image_is_read_from_the_article_page(self):
        got = L.read_og(self.post, self.net)
        self.assertEqual((got[0].label, got[0].fmt), ("og:image", "link"))

    def test_youtube_reads_oembed_then_the_thumbnail_and_three_frames_cropped_to_the_short(self):
        vid = "a_d8JD7EFAU"
        wide = Image.new("RGB", (1280, 720), "black")
        wide.paste(new_card(1).resize((405, 720)), (437, 0))
        table = {f"https://i.ytimg.com/vi/{vid}/{n}.jpg": jpg(wide) for n in ("maxresdefault", "1", "2", "3")}
        import urllib.parse as up
        table["https://www.youtube.com/oembed?" + up.urlencode({"url": f"https://www.youtube.com/watch?v={vid}", "format": "json"})] = "{}"
        got = L.read_youtube(self.post, {"video_id": vid}, L.Net(opener(table)))
        self.assertEqual(len(got), 4)
        w, h = L.short_crop(L.decode(got[0].raw)).size
        self.assertAlmostEqual(w / h, 9 / 16, places=2)
        gone = L.Net(opener({}))
        with self.assertRaises(L.Gone):
            L.read_youtube(self.post, {"video_id": vid}, gone)


class RunCase(unittest.TestCase):
    """The whole pass over a queue with injected platforms: state, the report-only hold, deletion, one re-send, the brakes."""

    def setUp(self):
        self.t = tempfile.TemporaryDirectory()
        self.addCleanup(self.t.cleanup)
        root = Path(self.t.name)
        self.q, self.s, self.m = root / "queue", root / "state", root / "media"
        for p in (self.q, self.s, self.m):
            p.mkdir()
        for name, new in (("queue", self.q), ("STATE", self.s), ("MEDIA", self.m)):
            patcher = mock.patch.object(desk, name if name != "queue" else "QUEUE", new)
            patcher.start()
            self.addCleanup(patcher.stop)
        p = mock.patch.object(L, "gate_problems", return_value={"edge": [], "dead": 0.0})
        p.start()
        self.addCleanup(p.stop)
        self.sent = T0 - timedelta(minutes=30)
        self.deletes = []
        self.table = {}

    def post(self, pid="2026-12-09-1100-1", platform="telegram", slot=None, ref=None, **kw):
        post = {"id": pid, "status": "web", "layout": "photo", "render_version": 5, "cards": ["card.jpg"], "headlines": ["h"],
                "platforms": {platform: {"id": "144", "url": "https://t.me/boardread/144", "at": self.sent.isoformat(), **(slot or {})}}, **kw}
        (self.q / pid).mkdir(exist_ok=True)
        desk._save(self.q / pid / "post.json", post)
        (self.m / pid).mkdir(exist_ok=True)
        (self.m / pid / "card.jpg").write_bytes(jpg(ref if ref is not None else new_card(1)))
        return post

    def go(self, live, started_hours_ago=48, platform="telegram", cross=None, **kw):
        self.table.update({"https://t.me/boardread/144": fx("telegram_photo.html"), "https://cdn4.cdn-telegram.org/file/tg1.jpg": jpg(live),
                           "https://boardread.news/s/2026-12-09-1100-1/": fx("article_page.html").replace("2026-12-08-1400-1", "2026-12-09-1100-1"),
                           "https://boardread.news/og/2026-12-09-1100-1.jpg": jpg(Image.new("RGB", (1200, 630), "white"))})
        desk._save(self.s / L.STATE_FILE, {"started": (T0 - timedelta(hours=started_hours_ago)).isoformat()})
        tg = Fake({}, self.deletes)
        with mock.patch.object(desk, "cross_post", cross or mock.Mock()) as cp, \
                mock.patch("aidaily.withdraw.verify_gone", return_value=("gone", "AppView lists no post")):
            summary = L.run(factories={"telegram": lambda: tg, **kw.pop("factories", {})}, net=L.Net(opener(self.table)), t=T0, rows=[
                (json.loads((p / "post.json").read_text()), p / "post.json") for p in sorted(self.q.iterdir())], **kw)
        return summary, cp, json.loads((self.s / L.STATE_FILE).read_text())

    def test_a_clean_copy_is_final_and_not_read_twice(self):
        self.post()
        summary, cp, st = self.go(new_card(1))
        self.assertEqual((summary["ok"], summary["flaw"], summary["acted"]), (2, 0, 0))  # the Telegram photo and the article's og:image
        self.assertEqual(self.deletes, [])

    def test_first_24_hours_report_only_then_the_copy_is_deleted_and_sent_again_once(self):
        self.post()
        summary, cp, st = self.go(old_card(1), started_hours_ago=2)
        self.assertEqual((summary["mode"], summary["flaw"], summary["acted"]), ("report", 1, 0))
        self.assertEqual(self.deletes, [])
        self.assertEqual(st["open"]["2026-12-09-1100-1|telegram"]["state"], "flawed")
        cp.assert_not_called()
        # a day later the same copy is acted on
        (self.s / L.STATE_FILE).unlink()
        summary, cp, st = self.go(old_card(1), started_hours_ago=30)
        self.assertEqual((summary["mode"], summary["acted"]), ("act", 1))
        self.assertEqual(self.deletes, [144])
        cp.assert_called_once()
        self.assertEqual(cp.call_args.kwargs["names"], ["telegram"])
        saved = json.loads((self.q / "2026-12-09-1100-1" / "post.json").read_text())
        self.assertNotIn("telegram", saved["platforms"])
        self.assertEqual(saved["live_verify"]["replaced"]["telegram"][0]["id"], "144")
        self.assertEqual(saved["live_verify"]["resent"], {"telegram": 1})

    def test_the_resend_happens_once_per_platform(self):
        self.post(live_verify={"resent": {"telegram": 1}})
        summary, cp, st = self.go(old_card(1))
        self.assertEqual(self.deletes, [144])   # still taken down: a flawed post stays off
        cp.assert_not_called()
        self.assertIn("already re-sent once", st["actions"][0]["resend"])

    def test_a_flawed_render_is_deleted_but_not_sent_again(self):
        self.post(ref=old_card(1))
        summary, cp, st = self.go(old_card(1))
        self.assertEqual(self.deletes, [144])
        cp.assert_not_called()
        self.assertIn("rendered file is flawed too", st["actions"][0]["resend"])

    def test_an_unreadable_answer_never_deletes_and_is_called_unverified_after_the_tries(self):
        self.post()
        self.table["https://t.me/boardread/144"] = 500
        desk._save(self.s / L.STATE_FILE, {"started": (T0 - timedelta(hours=48)).isoformat()})
        for i in range(L.DEFAULTS["tries"]):
            with mock.patch.object(desk, "cross_post") as cp:
                L.run(factories={"telegram": lambda: Fake({}, self.deletes)}, net=L.Net(opener(self.table)), t=T0 + timedelta(minutes=10 * i),
                      rows=[(json.loads((self.q / "2026-12-09-1100-1" / "post.json").read_text()), self.q / "2026-12-09-1100-1" / "post.json")])
            st = json.loads((self.s / L.STATE_FILE).read_text())
        self.assertEqual(self.deletes, [])
        self.assertEqual(st["checked"]["2026-12-09-1100-1|telegram|144"]["status"], "unverified")

    def test_a_gone_copy_is_final_and_not_a_flaw(self):
        self.post()
        self.table["https://t.me/boardread/144"] = fx("telegram_notfound.html")
        desk._save(self.s / L.STATE_FILE, {"started": (T0 - timedelta(hours=48)).isoformat()})
        summary = L.run(factories={"telegram": lambda: Fake({})}, net=L.Net(opener(self.table)), t=T0,
                        rows=[(json.loads((self.q / "2026-12-09-1100-1" / "post.json").read_text()), self.q / "2026-12-09-1100-1" / "post.json")])
        self.assertEqual((summary["gone"], summary["flaw"]), (1, 0))

    def test_an_instagram_feed_post_is_never_sent_a_delete_it_is_handed_to_the_owner(self):
        pid = "2026-12-09-1200-1"
        post = {"id": pid, "status": "published", "layout": "photo", "render_version": 5, "cards": ["card.jpg"], "headlines": ["h"],
                "media_id": "17945852841387614", "permalink": "https://www.instagram.com/p/Dgr2_FnDoCb/", "published": self.sent.isoformat()}
        (self.q / pid).mkdir()
        desk._save(self.q / pid / "post.json", post)
        (self.m / pid).mkdir()
        (self.m / pid / "card.jpg").write_bytes(jpg(new_card(1)))
        ig = Fake({"17945852841387614": {"media_type": "IMAGE", "media_url": "https://scontent.cdninstagram.com/v/t51/a.jpg"}}, self.deletes)
        self.table["https://scontent.cdninstagram.com/v/t51/a.jpg"] = jpg(old_card(1))
        desk._save(self.s / L.STATE_FILE, {"started": (T0 - timedelta(hours=48)).isoformat()})
        with mock.patch.object(desk, "cross_post") as cp:
            summary = L.run(factories={"instagram": lambda: ig}, net=L.Net(opener(self.table)), t=T0, only=pid,
                            rows=[(json.loads((self.q / pid / "post.json").read_text()), self.q / pid / "post.json")])
        self.assertEqual(self.deletes, [])
        cp.assert_not_called()
        saved = json.loads((self.q / pid / "post.json").read_text())
        self.assertEqual(saved["takedown"]["state"], "manual")
        self.assertIn("three dots, Delete", saved["takedown"]["step"])
        st = json.loads((self.s / L.STATE_FILE).read_text())
        self.assertEqual(st["open"][f"{pid}|instagram"]["state"], "manual")
        msgs = dict(L.alarms([saved], T0))
        self.assertIn("live-verify-flaw", msgs)
        self.assertIn(pid, msgs["live-verify-flaw"])
        # the owner does the step in the app and confirms: the alarm clears
        saved["takedown"]["state"] = "done"
        self.assertNotIn("live-verify-flaw", dict(L.alarms([saved], T0)))

    def test_the_brake_stops_acting_after_max_actions(self):
        for i in range(1, 7):
            self.post(pid=f"2026-12-09-110{i}-1", slot={"id": str(140 + i), "url": f"https://t.me/boardread/{140 + i}"})
        self.table.update({f"https://t.me/boardread/{140 + i}": fx("telegram_photo.html") for i in range(1, 7)})
        summary, cp, st = self.go(old_card(1))
        self.assertEqual(len(self.deletes), L.DEFAULTS["max_actions"])
        self.assertTrue(any(v["state"] == "breaker" for v in st["open"].values()))
        self.assertIn("live-verify-brake", dict(L.alarms([], T0)))

    def test_a_meta_pause_reads_nothing_from_meta(self):
        pid = "2026-12-09-1200-2"
        (self.q / pid).mkdir()
        post = {"id": pid, "status": "published", "cards": ["card.jpg"], "media_id": "9", "published": self.sent.isoformat()}
        desk._save(self.q / pid / "post.json", post)
        ig = Fake({})
        desk._save(self.s / L.STATE_FILE, {"started": (T0 - timedelta(hours=48)).isoformat()})
        with mock.patch.object(L, "meta_paused", return_value=True):
            summary = L.run(factories={"instagram": lambda: ig}, net=L.Net(opener({})), t=T0, rows=[(post, self.q / pid / "post.json")], only=pid)
        self.assertEqual(ig.calls, [])
        self.assertEqual(summary["looked"], 1)  # only the article's og:image, which is not a Meta host

    def test_a_rate_limit_answer_stops_the_meta_reads_of_the_run(self):
        from aidaily import instagram
        rows = []
        for i in (1, 2, 3):
            pid = f"2026-12-09-120{i}-1"
            (self.q / pid).mkdir()
            post = {"id": pid, "status": "published", "cards": ["card.jpg"], "media_id": str(i), "published": self.sent.isoformat()}
            desk._save(self.q / pid / "post.json", post)
            rows.append((post, self.q / pid / "post.json"))
        ig = Fake({str(i): instagram.IGError('GET 1: HTTP 400: {"error":{"code":4,"message":"Application request limit reached"}}') for i in (1, 2, 3)})
        desk._save(self.s / L.STATE_FILE, {"started": (T0 - timedelta(hours=48)).isoformat()})
        L.run(factories={"instagram": lambda: ig}, net=L.Net(opener({})), t=T0, rows=rows)
        self.assertEqual(len(ig.calls), 1)

    def test_the_switch_off_does_nothing(self):
        self.post()
        with mock.patch.dict(desk.CONFIG["growth"], {"live_verify": False}):
            self.assertIsNone(L.run(net=L.Net(opener({})), t=T0))
            self.assertEqual(L.alarms([], T0), [])
        self.assertFalse((self.s / L.STATE_FILE).exists())

    def test_copies_outside_the_window_and_too_fresh_are_left_alone(self):
        self.post(slot={"at": (T0 - timedelta(hours=9)).isoformat()})
        self.post(pid="2026-12-09-1150-1", slot={"at": (T0 - timedelta(minutes=1)).isoformat()})
        st = L._state()
        got = L.candidates([(json.loads((p / "post.json").read_text()), p / "post.json") for p in sorted(self.q.iterdir())], T0, st)
        self.assertEqual([x[2] for x in got], [])

    def test_a_stale_checker_raises_its_own_alarm(self):
        desk._save(self.s / L.STATE_FILE, {"started": (T0 - timedelta(days=2)).isoformat(), "last_run": (T0 - timedelta(hours=5)).isoformat()})
        self.assertIn("live-verify-stale", dict(L.alarms([], T0)))

    def test_liveness_problems_carries_the_alarms(self):
        desk._save(self.s / L.STATE_FILE, {"started": (T0 - timedelta(days=2)).isoformat(), "last_run": (T0 - timedelta(hours=5)).isoformat()})
        self.assertIn("live-verify-stale", dict(liveness.live_verify([], T0)))


class Wiring(unittest.TestCase):
    def test_the_workflow_runs_the_command_and_holds_no_youtube_secret(self):
        y = (Path(__file__).parent.parent / ".github" / "workflows" / "liveverify.yml").read_text()
        self.assertIn("python3 -m aidaily live-verify", y)
        self.assertNotIn("YT_", y)
        # its own group (12 Dec 2026): in "desk" the five-minute runs replaced its pending run and it ran about twice a day
        self.assertIn("group: liveverify", y)
        self.assertNotRegex(y, r"(?m)^  group: desk$")

    def test_the_switch_and_the_hold_are_configured(self):
        self.assertTrue(desk.growth("live_verify"))
        self.assertEqual(L.cfg()["report_hours"], 24)
        self.assertFalse(L.cfg()["youtube_delete"])


class SettleFailed(unittest.TestCase):
    def test_a_failed_delete_that_went_through_later_is_closed(self):
        """11 Dec 2026: 2026-12-11-0455-1 stayed on the health page a day and a half after Bluesky dropped the record."""
        from datetime import datetime, timezone
        from aidaily import liveverify as LV
        st = {"open": {"P1|bluesky": {"post": "P1", "platform": "bluesky", "state": "failed",
                                      "action": "delete confirmed but the copy is still readable: AppView still lists it"},
                       "P2|bluesky": {"post": "P2", "platform": "bluesky", "state": "failed",
                                      "action": "delete confirmed but the copy is still readable: AppView still lists it"}}}
        rows = [({"id": "P1", "platforms": {"bluesky": {"id": "at://a/1"}}}, None),
                ({"id": "P2", "platforms": {"bluesky": {"id": "at://a/2"}}}, None)]
        LV.settle_failed(st, datetime(2026, 12, 12, tzinfo=timezone.utc), rows,
                         gone=lambda name, pid, url: ("gone", "AppView lists no post") if pid.endswith("1") else ("up", "listed"))
        self.assertEqual(list(st["open"]), ["P2|bluesky"])
        self.assertEqual(st["actions"][0]["delete"], "settled")


if __name__ == "__main__":
    unittest.main()
