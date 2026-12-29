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
                      "threads": {"id": "t1"}, "facebook": {"id": "page_77"}, "telegram": {"id": "42"}}}
FIX = {"id": POST["id"], "time": "2026-12-01T08:30:00+00:00", "wrong": "It said 4.2.", "right": "The rate was 4.4 percent, not 4.2."}


class NoPage(unittest.TestCase):
    def test_a_data_card_has_no_article_so_its_line_leads_to_the_corrections_page(self):
        post = {**POST, "kind": "data"}
        line = f"This has been corrected: {desk.CONFIG['site_url']}/corrections/"
        self.assertEqual(cp.reply_text(post), line)
        self.assertTrue(cp.is_template(post, cp.drafts_text(post, FIX)))
        b = Bsky()
        cp._bluesky(b, post, line)
        self.assertEqual(b.created[0]["facets"][0]["features"][0]["uri"], f"{desk.CONFIG['site_url']}/corrections/")
        self.assertIn(f"/s/{POST['id']}/", cp.reply_text(POST))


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


class Facebook:
    def __init__(self, message="Old words.\n\nSources: https://old.example/\nPhoto: someone, CC BY 4.0.", refuse=None):
        self.sent, self.text, self.refuse = [], message, refuse

    def message(self, post_id):
        return self.text

    def edit(self, post_id, message):
        if self.refuse:
            raise P.PlatformError(self.refuse)
        self.sent.append((post_id, message))
        self.text = message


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
        self.fakes = {"bluesky": Bsky(), "threads": Threads(), "facebook": Facebook(), "telegram": Telegram(), "instagram": IG()}
        self.patches = [mock.patch.object(desk, "QUEUE", d / "queue"), mock.patch.dict(desk.CONFIG, {"propagate_corrections": True})]
        for p in self.patches:
            p.start()
            self.addCleanup(p.stop)

    def go(self, fakes=None):
        f = fakes or self.fakes
        return cp.run(NOW, {k: (lambda v=v: v) for k, v in f.items()}, self.state, self.cfile)

    def test_every_channel_gets_the_fixed_template_and_nothing_else(self):
        out = self.go()
        self.assertEqual(sorted((c, o) for _, c, o in out), [(c, "sent") for c in sorted(cp.CHANNELS)])
        want = "This has been corrected: " + P.story_page(POST)
        self.assertEqual(cp.reply_text(POST), want)
        rec = self.fakes["bluesky"].created[0]
        self.assertEqual(rec["text"], want)
        self.assertEqual(rec["reply"]["parent"], {"uri": POST["platforms"]["bluesky"]["id"], "cid": "bafy"})
        self.assertEqual(rec["facets"][0]["features"][0]["uri"], P.story_page(POST))
        self.assertEqual(self.fakes["threads"].sent[0], ("t1", want))
        method, params = self.fakes["telegram"].calls[0]
        self.assertEqual((method, params["text"], params["reply_parameters"]), ("sendMessage", want, {"message_id": 42}))
        self.assertEqual(self.fakes["instagram"].calls[0], ("POST", "179/comments", {"message": want}))
        pid, edited = self.fakes["facebook"].sent[0]
        self.assertEqual(pid, "page_77")
        self.assertEqual(edited, "Old words.\n\nSources: https://old.example/\nPhoto: someone, CC BY 4.0.\n" + want)
        # the correction's own wording (free text) reaches no channel
        sent = json.dumps([rec, self.fakes["threads"].sent, self.fakes["facebook"].sent, self.fakes["telegram"].calls, self.fakes["instagram"].calls])
        self.assertNotIn("4.4 percent", sent)

    def test_second_run_touches_nothing(self):
        self.go()
        self.assertEqual(self.go(), [])
        self.assertEqual((len(self.fakes["bluesky"].created), len(self.fakes["threads"].sent), len(self.fakes["telegram"].calls),
                          len(self.fakes["instagram"].calls), len(self.fakes["facebook"].sent)), (1, 1, 1, 1, 1))
        done = json.loads(self.post_path.read_text())["corrections"][cp.key(FIX)]
        self.assertTrue(all(done[c].get("at") for c in cp.CHANNELS))

    def test_a_failed_channel_is_retried_alone_and_stops_after_five(self):
        self.fakes["telegram"] = Telegram(fail="telegram sendMessage: HTTP 400: Bad Request: chat not found")
        out = dict((c, o) for _, c, o in self.go())
        self.assertTrue(out["telegram"].startswith("failed") and out["bluesky"] == "sent")
        for _ in range(6):
            self.go()
        self.assertEqual(len(self.fakes["bluesky"].created), 1)
        self.assertEqual(len(self.fakes["telegram"].calls), 5)

    def test_bluesky_reply_already_in_the_thread_is_not_sent_twice(self):
        text = cp.reply_text(POST)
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

    def test_a_correction_to_a_story_that_never_went_out_leaves_no_draft(self):
        # only refused or skipped slots, no Instagram post: nothing to correct anywhere, and no draft waiting for ever
        self.post_path.write_text(json.dumps(dict(POST, status="web", media_id="", platforms={
            "telegram": {"error": "HTTP 400", "refused": "2026-12-01T07:00:00+00:00", "refusals": 1},
            "threads": {"skipped": "outside its lane"}})))
        self.assertEqual(self.go(), [])
        self.assertEqual(cp.list_drafts(self.state), [])

    def test_off_by_the_flag(self):
        with mock.patch.dict(desk.CONFIG, {"propagate_corrections": False}):
            self.assertEqual(self.go(), [])



class Gate(unittest.TestCase):
    """D1 drafts stay; a draft that is the fixed template exactly is approved on the spot, any other text never posts."""
    go = Push.go

    def setUp(self):
        Push.setUp(self)
        self.k = cp.key(FIX)

    def sent(self):
        f = self.fakes
        return len(f["bluesky"].created) + len(f["threads"].sent) + len(f["telegram"].calls) + len(f["instagram"].calls)

    def test_a_template_draft_is_kept_and_auto_approved(self):
        with mock.patch("builtins.print"):
            self.go()
        st = json.loads(self.state.read_text())
        d = st["drafts"][self.k]
        self.assertEqual(sorted(d["channels"]), sorted(cp.CHANNELS))
        self.assertTrue(all(t == cp.reply_text(POST) for t in d["channels"].values()))
        self.assertEqual((st["approved"][self.k]["by"], st["approved"][self.k]["text"]), ("template", d["text"]))
        self.assertEqual(self.sent(), 4)
        self.assertEqual(cp.list_drafts(self.state), [])

    def test_any_other_text_stays_a_draft_and_never_posts(self):
        off = lambda post, c: {ch: cp.reply_text(post) + " Sorry!" for ch in cp.CHANNELS}  # noqa: E731
        with mock.patch.object(cp, "drafts_text", off), mock.patch("builtins.print"):
            out = self.go()
            self.go()
            # a manual approval does not release it either
            cp.decide(self.k, "approve", by="manager", now=NOW, state_path=self.state)
            self.go()
        self.assertEqual(self.sent(), 0)
        self.assertIn("never sent", out[0][2])
        self.assertNotIn("corrections", json.loads(self.post_path.read_text()))
        [(k, d)] = cp.list_drafts(self.state)
        self.assertEqual(k, self.k)

    def test_one_odd_channel_holds_the_whole_correction(self):
        def off(post, c):
            got = {ch: cp.reply_text(post) for ch in cp.CHANNELS}
            got["telegram"] = "Thanks. This has been corrected: " + P.story_page(post)  # another wording than the template
            return got
        with mock.patch.object(cp, "drafts_text", off), mock.patch("builtins.print"):
            self.go()
        self.assertEqual(self.sent(), 0)

    def test_the_sender_refuses_a_non_template_text(self):
        post = dict(POST, corrections={self.k: {"bluesky": {"id": "at://x", "at": "2026-11-30T16:00:00+00:00"}}})
        self.post_path.write_text(json.dumps(post))
        self.state.write_text(json.dumps({"since": "2026-12-01T00:00:00+00:00",
                                          "drafts": {self.k: {"post": POST["id"], "text": cp._fingerprint(FIX),
                                                              "channels": {"threads": "Correction: free text"}}}}))
        with mock.patch.object(cp, "_draft", return_value=False), mock.patch("builtins.print"):
            out = dict((c, o) for _, c, o in self.go())
        self.assertTrue(out["threads"].startswith("failed: refused"))
        self.assertEqual(self.fakes["threads"].sent, [])

    def test_rejected_is_never_sent_and_an_unknown_id_is_refused(self):
        self.state.write_text(json.dumps({"since": "2026-12-01T00:00:00+00:00", "rejected": {self.k: {"by": "manager"}}}))
        with mock.patch("builtins.print"):
            self.go()
        self.assertEqual(self.sent(), 0)
        with self.assertRaises(KeyError):
            cp.decide("nope", "approve", state_path=self.state)

    def test_a_correction_already_out_before_the_gate_keeps_retrying_with_the_template(self):
        post = dict(POST, corrections={self.k: {"bluesky": {"id": "at://x", "at": "2026-11-30T16:00:00+00:00"},
                                                "telegram": {"error": "chat not found", "tries": 1}}})
        self.post_path.write_text(json.dumps(post))
        with mock.patch("builtins.print"):
            out = dict((c, o) for _, c, o in self.go())
        self.assertEqual(out.get("telegram"), "sent")
        self.assertEqual(self.fakes["telegram"].calls[0][1]["text"], cp.reply_text(POST))
        self.assertEqual(self.fakes["bluesky"].created, [])

    def test_the_cli_lists_and_records(self):
        from aidaily import __main__ as M
        off = lambda post, c: {"threads": "Correction: free text"}  # noqa: E731
        with mock.patch.object(cp, "drafts_text", off), mock.patch("builtins.print"):
            self.go()
        with mock.patch.object(desk, "STATE", self.state.parent), mock.patch.object(cp, "STATE", self.state.name), \
                mock.patch("builtins.print") as pr:
            self.assertEqual(M.main(["corrections", "list"]), 0)
            self.assertIn("1 draft(s)", pr.call_args_list[-1][0][0])
            self.assertEqual(M.main(["corrections", "approve", self.k, "--by", "manager"]), 0)
            self.assertIn("only a draft whose text is the fixed template", pr.call_args_list[-1][0][0])
            self.assertEqual(M.main(["corrections", "approve", "nope"]), 1)


class FacebookEdit(unittest.TestCase):
    setUp = Push.setUp
    go = Push.go

    def facebook(self, fake, **slot):
        post = json.loads(self.post_path.read_text())
        post["platforms"]["facebook"].update(slot.pop("platform", {}))
        if slot:
            post["corrections"] = {cp.key(FIX): {"facebook": slot}}
        self.post_path.write_text(json.dumps(post))
        with mock.patch("builtins.print"):
            out = self.go(dict(self.fakes, facebook=fake))
        return [o for _, c, o in out if c == "facebook"], json.loads(self.post_path.read_text())["corrections"][cp.key(FIX)]["facebook"]

    def test_a_refused_edit_or_a_video_is_listed_for_the_owner_once_and_fails_nothing(self):
        for kw in ({"fake": Facebook(refuse="facebook POST page_77: HTTP 403: (#200) insufficient")},
                   {"fake": Facebook(), "platform": {"url": "https://www.facebook.com/1/videos/2"}}):
            self.setUp()
            fake = kw.pop("fake")
            out, slot = self.facebook(fake, **kw)
            self.assertEqual(out, ["needs the owner"])
            self.assertIn("owner", slot)
            self.assertEqual(len(json.loads(self.state.read_text())["needs_owner"]), 1)
            out, _ = self.facebook(fake)
            self.assertEqual(out, [])

    def test_tries_spent_on_the_refused_comment_do_not_stop_the_edit(self):
        out, slot = self.facebook(Facebook(), error="facebook POST comments: HTTP 403: x", tries=cp.MAX_TRIES)
        self.assertEqual((out, slot["mode"]), (["sent"], "edit"))

    def test_a_line_already_there_is_not_added_twice(self):
        fake = Facebook(message="Words.\n" + cp.reply_text(POST))
        out, slot = self.facebook(fake)
        self.assertEqual((out, fake.sent, slot["found"]), (["sent"], [], True))

    def test_nothing_but_the_template_is_ever_written_into_a_post(self):
        fake = Facebook()
        with self.assertRaisesRegex(ValueError, "not the fixed correction template"):
            cp._facebook(fake, POST, "Corrected: the number was wrong")
        # a draft in the state file with other words for Facebook is never released
        state = json.loads(self.state.read_text())
        state["drafts"] = {cp.key(FIX): {"channels": {"facebook": "Other words"}, "text": cp._fingerprint(FIX), "post": POST["id"]}}
        self.state.write_text(json.dumps(state))
        with mock.patch.object(cp, "drafts_text", return_value={"facebook": "Other words"}), mock.patch("builtins.print"):
            self.go(dict(self.fakes, facebook=fake))
        self.assertEqual(fake.sent, [])
        # one that reached another channel before skips the gate: the sender itself still refuses other words
        post = json.loads(self.post_path.read_text())
        post["corrections"] = {cp.key(FIX): {"bluesky": {"id": "x", "at": "2026-12-01T00:00:00+00:00"}}}
        self.post_path.write_text(json.dumps(post))
        with mock.patch("builtins.print"):
            out = self.go(dict(self.fakes, facebook=fake))
        self.assertIn("refused", [o for _, c, o in out if c == "facebook"][0])
        self.assertEqual(fake.sent, [])

    def test_an_unreadable_or_empty_text_is_not_edited(self):
        for fake in (Facebook(message=""), Facebook(message="  \n")):
            self.setUp()
            out, slot = self.facebook(fake)
            self.assertEqual(fake.sent, [])
            self.assertTrue(out[0].startswith("failed"), out)


if __name__ == "__main__":
    unittest.main()
