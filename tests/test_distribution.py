"""The Telegram pinned post, invite links and share link, Google's preferred-source link, and the Bluesky custom feed."""
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from aidaily import desk, distribution, platforms, site, views
from test_desk import Tmp


def bs(uri, at):
    return {"platforms": {"bluesky": {"id": uri, "at": at}}}


class Feed(unittest.TestCase):
    def test_skeleton_is_our_bluesky_posts_newest_first(self):
        rows = [bs("at://did:plc:x/app.bsky.feed.post/1", "2026-11-26T10:00:00+00:00"),
                bs("at://did:plc:x/app.bsky.feed.post/2", "2026-11-26T12:00:00+00:00"),
                bs("", "2026-11-26T13:00:00+00:00"), {"platforms": {}},
                bs("at://did:plc:x/app.bsky.feed.like/3", "2026-11-26T14:00:00+00:00")]
        got = distribution.skeleton(rows)["feed"]
        self.assertEqual([x["post"][-1] for x in got], ["2", "1"])

    def test_skeleton_caps_the_list(self):
        rows = [bs(f"at://did:plc:x/app.bsky.feed.post/{i:03d}", f"2026-11-26T10:{i % 60:02d}:00+00:00") for i in range(150)]
        self.assertEqual(len(distribution.skeleton(rows)["feed"]), distribution.MAX_FEED)

    def test_write_skeleton(self):
        with tempfile.TemporaryDirectory() as d, mock.patch.object(desk, "posts", return_value=[]):
            distribution.write_skeleton(d)
            self.assertEqual(json.loads((Path(d) / "bsky-feed.json").read_text())["feed"], [])

    def test_generator_record_fits_the_lexicon(self):
        r = distribution.generator_record("did:web:feed.boardread.news")
        self.assertEqual(r["$type"], "app.bsky.feed.generator")
        self.assertLessEqual(len(r["displayName"]), 24)
        self.assertLessEqual(len(r["description"]), 300)
        self.assertTrue(r["createdAt"].endswith("Z"))

    def test_publish_is_a_dry_run_unless_sent(self):
        with mock.patch.object(platforms, "Bluesky") as cls:
            distribution.publish_generator("feed.boardread.news")
            cls.assert_not_called()

    def test_send_uses_put_record_with_a_fixed_rkey(self):
        client = mock.Mock()
        client.env = {"BSKY_HANDLE": "boardread.bsky.social", "BSKY_APP_PASSWORD": "p"}
        client.xrpc.side_effect = [{"did": "did:plc:me", "accessJwt": "j"}, {"uri": "at://did:plc:me/app.bsky.feed.generator/boardread"}]
        distribution.publish_generator("feed.boardread.news", send=True, client=client)
        name, body, jwt = client.xrpc.call_args_list[1][0]
        self.assertEqual(name, "com.atproto.repo.putRecord")
        self.assertEqual(body["rkey"], "boardread")
        self.assertEqual(body["record"]["did"], "did:web:feed.boardread.news")

    def test_worker_serves_json_on_the_three_paths(self):
        js = (desk.HERE / "scripts" / "bsky-feed-worker.js").read_text()
        for path in ("/.well-known/did.json", "/xrpc/app.bsky.feed.describeFeedGenerator", "/xrpc/app.bsky.feed.getFeedSkeleton"):
            self.assertIn(path, js)
        self.assertIn('"content-type": "application/json', js)


class Pin(unittest.TestCase):
    def test_pin_text_says_what_it_is_and_links_the_rest(self):
        t = distribution.pin_text()
        self.assertNotRegex(t, r"(?i)written by|ai[- ]generated|automated desk")
        self.assertIn("/standards/", t)
        self.assertIn("#markets", t)
        self.assertIn("Bluesky https://", t)
        self.assertNotIn("Telegram https://", t)
        self.assertIn("/follow/", t)
        self.assertLessEqual(len(t), 4096)  # sendMessage text limit

    def test_pin_is_a_dry_run_unless_sent(self):
        with mock.patch.object(platforms, "Telegram") as cls:
            self.assertIsNone(distribution.pin())
            cls.assert_not_called()

    def test_client_pin_sends_silently_then_pins_silently(self):
        calls = []

        def call(method, params):
            calls.append((method, params))
            return {"message_id": 42} if method == "sendMessage" else {} if method == "getChat" else True

        with mock.patch.dict("os.environ", {"TG_BOT_TOKEN": "t", "TG_CHANNEL": "@boardread"}):
            tg = platforms.Telegram()
        tg.call = call
        self.assertEqual(tg.pin("hello"), {"id": "42"})
        self.assertEqual([m for m, _ in calls], ["getChat", "sendMessage", "pinChatMessage"])
        self.assertTrue(calls[1][1]["disable_notification"])
        self.assertEqual(calls[2][1], {"chat_id": "@boardread", "message_id": 42, "disable_notification": True})

    def test_an_existing_pin_is_edited_not_replaced(self):
        calls = []

        def call(method, params):
            calls.append((method, params))
            return {"pinned_message": {"message_id": 7, "text": "Boardread: old"}} if method == "getChat" else True

        with mock.patch.dict("os.environ", {"TG_BOT_TOKEN": "t", "TG_CHANNEL": "@boardread"}):
            tg = platforms.Telegram()
        tg.call = call
        self.assertEqual(tg.pin("BoardRead: new"), {"id": "7", "edited": True})
        self.assertEqual([m for m, _ in calls], ["getChat", "editMessageText"])
        self.assertEqual(calls[1][1]["message_id"], 7)



class Invites(Tmp):
    """One named Telegram invite link per place on the site, made once, so the app counts where joins came from."""

    def setUp(self):
        super().setUp()
        self.made = []
        test = self

        class FakeTG:
            def invite_link(self, name):
                test.made.append(name)
                if name == test.fail_on:
                    raise platforms.PlatformError("telegram createChatInviteLink: not enough rights")
                return f"https://t.me/+{name}"
        self.fake = {"telegram": FakeTG}
        self.fail_on = None
        p = mock.patch.dict(desk.CONFIG, {"platforms": {"telegram": True}})
        p.start()
        self.addCleanup(p.stop)

    def run_(self):
        with mock.patch.dict(os.environ, {"DESK_PUBLISH": "1"}):
            return desk.telegram_invites(self.fake)

    def test_never_outside_the_publish_workflow(self):
        self.assertIsNone(desk.telegram_invites(self.fake))
        self.assertEqual(self.made, [])

    def test_each_link_is_made_once_and_kept(self):
        got = self.run_()
        self.assertEqual(sorted(got), sorted(desk.INVITE_PLACES))
        self.made.clear()
        self.assertIsNone(self.run_())
        self.assertEqual(self.made, [])

    def test_a_refusal_keeps_what_was_made_and_waits_a_day(self):
        self.fail_on = "site-front"
        self.run_()
        st = json.loads((desk.STATE / "telegram-invites.json").read_text())
        self.assertEqual(list(st["links"]), ["site-article"])
        self.assertIn("not enough rights", st["error"])
        self.made.clear()
        self.assertIsNone(self.run_())  # tried today already
        self.assertEqual(self.made, [])
        st["tried"] = "2000-01-01"
        (desk.STATE / "telegram-invites.json").write_text(json.dumps(st))
        self.fail_on = None
        self.run_()
        self.assertEqual(self.made, ["site-front", "site-about", "site-follow"])  # the article link is never made twice

    def test_client_calls_create_chat_invite_link_with_a_name(self):
        with mock.patch.dict("os.environ", {"TG_BOT_TOKEN": "t", "TG_CHANNEL": "@boardread"}):
            tg = platforms.Telegram()
        calls = []
        tg.call = lambda m, p: calls.append((m, p)) or {"invite_link": "https://t.me/+abc"}
        self.assertEqual(tg.invite_link("site-article"), "https://t.me/+abc")
        self.assertEqual(calls, [("createChatInviteLink", {"chat_id": "@boardread", "name": "site-article"})])

    def test_site_uses_the_place_link_and_falls_back_to_the_channel(self):
        acct = [{"name": "Telegram", "url": "https://t.me/boardread"}]
        with mock.patch.object(site, "accounts", return_value=acct):
            self.assertEqual(site.tg_invite("site-front"), "https://t.me/boardread")
            self.assertIn('href="https://t.me/boardread"', site.page("T", "<p>x</p>", front=True))
            desk._save(desk.STATE / "telegram-invites.json", {"links": {"site-front": "https://t.me/+F", "site-about": "https://t.me/+A",
                                                                       "site-article": "javascript:x"}})
            # the footer's Follow column carries the page's own invite link: the join box under the story no longer lists channels
            self.assertIn('href="https://t.me/+F"', site.page("T", "<p>x</p>", front=True))
            self.assertIn('href="https://t.me/boardread"', site.page("T", "<p>x</p>", path="/rankings/"))
            self.assertEqual(site.tg_invite("site-article"), "https://t.me/boardread")  # only a real invite link is used
            self.assertIn('href="https://t.me/+A"', site.about_page())
        with mock.patch.object(site, "accounts", return_value=[]):
            h = site.join_prompt("site-front")  # no channel: the email form stays, no Telegram link, whatever the state holds
            self.assertIn("Daily email", h)
            self.assertNotIn("t.me", h)

    def test_front_page_asks_with_its_own_link(self):
        import inspect
        self.assertIn('join_prompt("site-front")', inspect.getsource(views))


class ShareAndPreferred(unittest.TestCase):
    P = {"id": "a", "headlines": ["Fed holds rates & more"]}

    def test_telegram_share_link_is_plain_and_encoded(self):
        h = site.share_links(self.P)
        self.assertIn('href="https://t.me/share/url?url=https%3A%2F%2F', h)
        self.assertIn("&amp;text=Fed%20holds%20rates%20%26%20more", h)
        self.assertIn('aria-label="Share on Telegram"', h)

    def test_preferred_source_link_names_the_domain(self):
        with mock.patch.object(site, "BASE", ""):
            self.assertIn(f'href="https://www.google.com/preferences/source?q={site.urllib.parse.urlsplit(site.SITE).netloc}"',
                          site.preferred_line())
        with mock.patch.object(site, "BASE", "/news"):
            self.assertEqual(site.preferred_line(), "")  # a path-served site is not eligible


if __name__ == "__main__":
    unittest.main()


class PreviewTest(unittest.TestCase):
    """E096: with growth.tg_preview_test on, half the text-only Telegram posts show the article's own og:image as the link preview."""

    def send(self, pid, on):
        calls = []
        with mock.patch.dict("os.environ", {"TG_BOT_TOKEN": "t", "TG_CHANNEL": "@boardread"}):
            tg = platforms.Telegram()
        tg.call = lambda m, p: calls.append((m, p)) or {"message_id": 7, "chat": {"username": "boardread"}}
        post = {"id": pid, "headlines": ["H"], "topic": "Markets", "cards": []}
        with mock.patch.object(desk, "photo_less_text", return_value=True), \
                mock.patch.object(platforms, "telegram_caption", return_value="c"), \
                mock.patch.dict(desk.CONFIG, {"growth": {"tg_preview_test": on}}):
            got = tg.post_stills(post)
        return got, calls[0][1]

    def test_off_keeps_previews_off_and_records_nothing(self):
        got, params = self.send("2026-11-30-1", False)
        self.assertEqual(params["link_preview_options"], {"is_disabled": True})
        self.assertNotIn("preview", got)

    def test_on_splits_by_post_and_records_the_arm(self):
        arms = {}
        for i in range(12):
            pid = f"2026-11-30-{i}"
            got, params = self.send(pid, True)
            arms[pid] = got["preview"]
            self.assertEqual(got["preview"], platforms.preview_arm({"id": pid}))
            self.assertEqual(params["link_preview_options"]["is_disabled"], not got["preview"])
            if got["preview"]:
                self.assertIn("/s/2026-11-30-", params["link_preview_options"]["url"])
        self.assertEqual(set(arms.values()), {True, False})
        self.assertFalse(desk.CONFIG.get("growth", {}).get("tg_preview_test"))  # ships off: Kerem's 2026-11-29 rule stands until he turns it on


class Pins(unittest.TestCase):
    """E079: one pinned post on Telegram, Bluesky and Threads: what BoardRead is, sources, corrections, games."""

    def test_texts_name_sources_corrections_and_games_and_fit(self):
        for t, cap in ((distribution.pin_text(), 4096), (distribution.short_pin_text(), 300)):
            self.assertIn("/corrections/", t)
            self.assertIn("/play/", t)
            self.assertIn("sources", t)
            self.assertLessEqual(len(t), cap)

    def test_bsky_pin_is_a_dry_run_unless_sent(self):
        with mock.patch.object(platforms, "Bluesky") as cls:
            self.assertIsNone(distribution.bsky_pin())
            cls.assert_not_called()

    def test_bsky_pin_posts_with_link_facets_then_pins_on_the_profile(self):
        calls = []
        with mock.patch.dict("os.environ", {"BSKY_HANDLE": "boardread.news", "BSKY_APP_PASSWORD": "p"}):
            bs = platforms.Bluesky()

        def xrpc(name, body, jwt=None, **k):
            calls.append((name, body))
            if name.endswith("createSession"):
                return {"accessJwt": "j", "did": "did:plc:me"}
            if name.endswith("createRecord"):
                return {"uri": "at://did:plc:me/app.bsky.feed.post/1", "cid": "c1"}
            return {}
        bs.xrpc = xrpc
        bs._open = lambda req, label: json.dumps({"value": {"$type": "app.bsky.actor.profile", "description": "Bio."}, "cid": "p0"}).encode()
        got = bs.pin(distribution.short_pin_text())
        post = calls[1][1]["record"]
        links = [f["features"][0]["uri"] for f in post["facets"]]
        self.assertIn("https://boardread.news/corrections/", links)
        for f in post["facets"]:
            raw = post["text"].encode()[f["index"]["byteStart"]:f["index"]["byteEnd"]].decode()
            self.assertTrue(f["features"][0]["uri"].endswith(raw))
        put = calls[2][1]
        self.assertEqual(put["record"]["pinnedPost"], {"uri": "at://did:plc:me/app.bsky.feed.post/1", "cid": "c1"})
        self.assertEqual((put["record"]["description"], put["swapRecord"]), ("Bio.", "p0"))
        self.assertEqual(got["cid"], "c1")
