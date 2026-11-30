import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock
from datetime import datetime, timezone

from aidaily import corrections_push as cp
from aidaily import desk
from aidaily import platforms as P

NOW = datetime(2026, 12, 1, 9, tzinfo=timezone.utc)
POST = {"id": "2026-12-01-0700-1", "status": "published", "headlines": ["Prices rise 4.2 percent in October"],
        "dek": "Consumer prices rose faster than economists expected, the statistics office said on Tuesday.",
        "media_id": "179", "permalink": "https://instagram.com/p/x",
        "platforms": {"bluesky": {"id": "at://did:plc:abc/app.bsky.feed.post/3k1", "url": "u"},
                      "threads": {"id": "t1"}, "telegram": {"id": "42"}}}
FIX = {"id": POST["id"], "time": "2026-12-01T08:30:00+00:00", "wrong": "It said 4.2.", "right": "The rate was 4.4 percent, not 4.2."}


class Bsky:
    APPVIEW, host, env = "https://appview", "https://pds", {"BSKY_HANDLE": "h", "BSKY_APP_PASSWORD": "p"}

    def __init__(self, thread=None):
        self.created, self.thread = [], thread or []

    def form(self, method, url, params, label):
        if "getPostThread" in url:
            return {"thread": {"replies": self.thread}}
        return {"cid": "bafy", "value": {}}

    def xrpc(self, name, body, jwt=None, raw=None, mime=None):
        if name.endswith("createSession"):
            return {"did": "did:plc:abc", "accessJwt": "j"}
        self.created.append(body["record"])
        return {"uri": "at://did:plc:abc/app.bsky.feed.post/3k2"}


class Threads:
    def __init__(self):
        self.sent = []

    def reply(self, to, text):
        self.sent.append((to, text))
        return {"id": "r1"}


class Telegram:
    env = {"TG_CHANNEL": "@c"}

    def __init__(self, fail=None):
        self.calls, self.fail = [], fail

    def call(self, method, params):
        self.calls.append((method, params))
        if self.fail:
            raise P.PlatformError(self.fail)
        return {"message_id": 43}


class IG:
    def __init__(self):
        self.calls = []

    def call(self, method, path, params=None):
        self.calls.append((method, path, params))
        return {"id": "c1"}


class Push(unittest.TestCase):
    def setUp(self):
        d = Path(tempfile.mkdtemp())
        (d / "queue" / POST["id"]).mkdir(parents=True)
        self.post_path = d / "queue" / POST["id"] / "post.json"
        self.post_path.write_text(json.dumps(POST))
        self.cfile = d / "corrections.json"
        self.cfile.write_text(json.dumps([FIX]))
        self.state = d / "state.json"
        self.state.write_text(json.dumps({"since": "2026-12-01T00:00:00+00:00"}))
        self.fakes = {"bluesky": Bsky(), "threads": Threads(), "telegram": Telegram(), "instagram": IG()}
        self.patches = [mock.patch.object(desk, "QUEUE", d / "queue"), mock.patch.dict(desk.CONFIG, {"propagate_corrections": True})]
        for p in self.patches:
            p.start()
            self.addCleanup(p.stop)

    def go(self, fakes=None):
        f = fakes or self.fakes
        return cp.run(NOW, {k: (lambda v=v: v) for k, v in f.items()}, self.state, self.cfile)

    def test_every_channel_gets_the_correction_with_the_corrections_page(self):
        out = self.go()
        self.assertEqual(sorted((c, o) for _, c, o in out), [(c, "sent") for c in sorted(cp.CHANNELS)])
        text = self.fakes["bluesky"].created[0]["text"]
        self.assertTrue(text.startswith("Correction: The rate was 4.4 percent") and text.endswith("/corrections/"))
        self.assertEqual(self.fakes["bluesky"].created[0]["reply"]["parent"], {"uri": POST["platforms"]["bluesky"]["id"], "cid": "bafy"})
        self.assertEqual(self.fakes["threads"].sent[0][0], "t1")
        method, params = self.fakes["telegram"].calls[0]
        self.assertEqual((method, params["message_id"]), ("editMessageCaption", 42))
        self.assertIn("<b>Correction</b>: The rate was 4.4 percent", params["caption"])
        self.assertEqual(self.fakes["instagram"].calls[0][:2], ("POST", "179/comments"))

    def test_second_run_touches_nothing(self):
        self.go()
        self.assertEqual(self.go(), [])
        self.assertEqual((len(self.fakes["bluesky"].created), len(self.fakes["threads"].sent), len(self.fakes["telegram"].calls),
                          len(self.fakes["instagram"].calls)), (1, 1, 1, 1))
        done = json.loads(self.post_path.read_text())["corrections"][cp.key(FIX)]
        self.assertTrue(all(done[c].get("at") for c in cp.CHANNELS))

    def test_a_failed_channel_is_retried_alone_and_stops_after_five(self):
        self.fakes["telegram"] = Telegram(fail="telegram editMessageCaption: HTTP 400: Bad Request: chat not found")
        out = dict((c, o) for _, c, o in self.go())
        self.assertTrue(out["telegram"].startswith("failed") and out["bluesky"] == "sent")
        for _ in range(6):
            self.go()
        self.assertEqual(len(self.fakes["bluesky"].created), 1)
        self.assertEqual(len(self.fakes["telegram"].calls), 5)

    def test_not_modified_counts_as_done(self):
        self.fakes["telegram"] = Telegram(fail="telegram editMessageCaption: Bad Request: message is not modified")
        self.assertEqual(dict((c, o) for _, c, o in self.go())["telegram"], "sent")

    def test_bluesky_reply_already_in_the_thread_is_not_sent_twice(self):
        text = cp.note(FIX, 290)
        self.fakes["bluesky"] = Bsky(thread=[{"post": {"uri": "at://x/y/z", "record": {"text": text}}}])
        self.go()
        self.assertEqual(self.fakes["bluesky"].created, [])
        self.assertEqual(json.loads(self.post_path.read_text())["corrections"][cp.key(FIX)]["bluesky"]["id"], "at://x/y/z")

    def test_corrections_before_the_first_run_and_withdrawals_are_left_alone(self):
        self.state.write_text(json.dumps({"since": "2026-12-01T09:00:00+00:00"}))
        self.assertEqual(self.go(), [])
        self.state.write_text(json.dumps({"since": "2026-12-01T00:00:00+00:00"}))
        self.cfile.write_text(json.dumps([dict(FIX, withdrawn=True)]))
        self.assertEqual(self.go(), [])

    def test_off_by_the_flag(self):
        with mock.patch.dict(desk.CONFIG, {"propagate_corrections": False}):
            self.assertEqual(self.go(), [])

    def test_long_caption_gets_a_reply_instead_of_an_edit(self):
        with mock.patch.object(cp, "_telegram_text", return_value=None):
            self.go()
        method, params = self.fakes["telegram"].calls[0]
        self.assertEqual((method, params["reply_parameters"]), ("sendMessage", {"message_id": 42}))


if __name__ == "__main__":
    unittest.main()
