"""WP5 of the audit 2026-12-02: takedown, corrections reach, alt text, Threads Sources replies. Fixtures are the real posts
of the findings (ids and headlines as recorded)."""
import json
import tempfile
import unittest
import urllib.error
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

from aidaily import corrections_push as cp
from aidaily import desk, instagram, photometa, platforms as P, withdraw

NOW = datetime(2026, 12, 2, 12, 0, tzinfo=timezone.utc)


def post(**kw):
    base = {"id": "2026-12-01-0000-1", "headlines": ["Headline"], "dek": "", "topic": "Business", "company": "", "person": "",
            "orgs": [], "cards": ["card.jpg"], "score": 9.5, "layout": "photo"}
    base.update(kw)
    return base


SAMSUNG = post(id="2026-12-01-0738-3", headlines=["US trade panel orders import limits on some Samsung phones over Maxell patent"],
               company="Samsung", photo_file="Конвертерный цех Qarmet.jpg", photo_kind="place",
               photo_alt="A bulk carrier at a grain terminal seen from above")
SPAIN = post(id="2026-11-29-1741-1", headlines=["Spain's election turnout reaches a record 67.7% at 6 p.m. local time"], layout="type",
             person="Pedro Sánchez", photo_kind="person", photo_file="Obisk španskega predsednika vlade v Sloveniji (53658605930) (cropped).jpg")
RED = post(id="2026-11-30-1419-4", headlines=["Apple brings back Product(RED) with five red devices for the holidays"], company="Apple",
           photo_file="Two iPhones (1091302).jpg", photo_kind="scene", photo_alt="Two smartphones on a dark surface")
HUANG = post(id="2026-12-02-0159-1", headlines=["Jensen Huang says Nvidia demand is strong"], person="Jensen Huang", photo_kind="person",
             photo_file="Jensen huang stanford 2026-04-30 008 (cropped).jpg")


class AltMatchesTheUploadedImage(unittest.TestCase):
    def test_type_only_image_gets_the_headline_alone(self):
        # 3n3mtsbpa622q: the og card of this story has no photo (a steel mill does not depict a phone dispute)
        self.assertFalse(P.image_shows_photo(SAMSUNG))
        self.assertEqual(P._image_alt(SAMSUNG), SAMSUNG["headlines"][0])
        # 3n3kcrdb64x2e: a type card over a "scene" photo
        self.assertEqual(P._image_alt(dict(RED, layout="type", visual="none")), RED["headlines"][0])

    def test_never_a_file_name_or_a_foreign_title(self):
        alt = P._image_alt(SPAIN)  # photo shown, but only a Slovene Commons title is known for it
        self.assertEqual(alt, SPAIN["headlines"][0])
        for p in (SAMSUNG, SPAIN, dict(SAMSUNG, layout="photo", photo_kind="person")):
            a = P._image_alt(p)
            self.assertNotIn("Archive photo", a)
            self.assertNotIn(".jpg", a)

    def test_a_description_written_for_the_shown_photo_is_kept(self):
        shown = dict(RED, photo_kind="person")  # a photo that the card shows
        shown["photo_alt_file"] = shown["photo_file"]
        self.assertTrue(P.image_shows_photo(shown))
        self.assertEqual(P._image_alt(shown), f"{RED['headlines'][0]}. Two smartphones on a dark surface")

    def test_a_named_persons_portrait_line_and_a_non_latin_description(self):
        self.assertEqual(P._image_alt(HUANG), f"{HUANG['headlines'][0]}. Archive portrait of Jensen Huang")
        cyr = dict(HUANG, photo_alt="Конвертерный цех", photo_alt_file=HUANG["photo_file"], person="")
        self.assertEqual(photometa.platform_description(cyr), "")
        self.assertEqual(photometa.platform_description(post()), "")  # no photo at all

    def test_site_alt_keeps_its_own_fallback(self):
        # the site page's alt (photometa.photo_description) is untouched by the platform rule
        self.assertTrue(photometa.photo_description(SAMSUNG).startswith("Archive photo"))


class FacebookCorrections(unittest.TestCase):
    def test_every_platform_a_post_can_carry_has_a_correction_channel(self):
        self.assertFalse(set(P.NAMES) - set(cp.CHANNELS))
        self.assertEqual(set(cp.SEND), set(cp.CHANNELS) | set())
        self.assertIn("instagram", cp.CHANNELS)

    def test_spain_post_gets_a_facebook_draft_and_comment(self):
        spain = dict(SPAIN, status="published", platforms={"facebook": {"id": "123_456"}, "telegram": {"id": "58"}})
        self.assertIn("facebook", cp.drafts_text(spain, {}))
        sent = []
        fb = mock.Mock(message=lambda pid: "Words.", edit=lambda pid, text: sent.append((pid, text)))
        self.assertEqual(cp._facebook(fb, spain, cp.reply_text(spain)), {"id": "123_456", "mode": "edit"})
        self.assertEqual(sent, [("123_456", "Words.\n" + cp.reply_text(spain))])

    def test_removed_or_absent_facebook_copy_is_skipped(self):
        fb = mock.Mock()
        self.assertIsNone(cp._facebook(fb, post(platforms={"facebook": {"id": "1", "removed": "x"}}), "T"))
        self.assertIsNone(cp._facebook(fb, post(platforms={}), "T"))
        fb.edit.assert_not_called()

    def test_edit_writes_to_the_post_itself_and_checks_the_answer(self):
        c = P.Facebook.__new__(P.Facebook)
        calls = []
        c.call = lambda path, params: calls.append((path, params)) or {"success": True}
        c.edit("1_2", "hello")
        self.assertEqual(calls, [("1_2", {"message": "hello"})])
        c.call = lambda path, params: {}
        with self.assertRaises(P.PlatformError):
            c.edit("1_2", "hello")


def threads_post(pid="2026-11-30-0843-2", **slot):
    s = {"id": "18072743132787148", "at": "2026-11-30T09:21:27+00:00", "format": "photo",
         "reply_error": 'threads POST threads_publish: HTTP 400: {"error":{"message":"Fatal"'}
    s.update(slot)
    return {"id": pid, "status": "published", "headlines": ["Headline"], "platforms": {"threads": s}}


class FakeThreads:
    def __init__(self, existing=None, fail=None, check_fail=False):
        self.existing, self.fail, self.check_fail, self.sent = existing, fail, check_fail, []

    def own_sources_reply(self, media):
        if self.check_fail:
            raise P.PlatformError("threads GET replies: HTTP 403")
        return self.existing

    def reply(self, to, text):
        if self.fail:
            raise P.PlatformError(self.fail)
        self.sent.append((to, text))
        return {"id": "r1"}

    def _scrub(self, t):
        return t


class BlueskyAltFallback(unittest.TestCase):
    def test_first_card_fallback_gets_the_headline_alone(self):
        # the og card fails to load: the uploaded 1080x1350 card is another image than the alt rule judged
        b = P.Bluesky.__new__(P.Bluesky)
        b.env = {"BSKY_HANDLE": "h"}
        urls = []

        def fetch(url):
            urls.append(url)
            if "/og/" in url:
                raise P.PlatformError("HTTP 404")
            return b"x"
        b.fetch = fetch
        recs = []
        b.xrpc = lambda name, body, jwt=None, raw=None, mime=None: (
            {"blob": {}} if name.endswith("uploadBlob") else recs.append(body) or {"uri": "at://d/c/rk"})
        shown = dict(RED, photo_kind="person", photo_alt_file=RED["photo_file"], cards=["c.jpg"])
        self.assertTrue(P.image_shows_photo(shown))
        got = b.post_image(shown, "jwt", "did")
        self.assertEqual(got["alt"], RED["headlines"][0])
        self.assertEqual(recs[0]["record"]["embed"]["images"][0]["alt"], RED["headlines"][0])


class ThreadsSourcesReply(unittest.TestCase):
    def setUp(self):
        d = Path(tempfile.mkdtemp())
        self.q = d / "queue"
        for pid in ("2026-11-30-0843-2", "2026-11-27-2331-1", "2026-11-28-2021-1"):
            (self.q / pid).mkdir(parents=True)
        self.patch = mock.patch.object(desk, "QUEUE", self.q)
        self.patch.start()
        self.addCleanup(self.patch.stop)

    def put(self, p):
        (self.q / p["id"] / "post.json").write_text(json.dumps(p))

    def slot(self, pid="2026-11-30-0843-2"):
        return json.loads((self.q / pid / "post.json").read_text())["platforms"]["threads"]

    def run_(self, client, **kw):
        kw.setdefault("page_live", lambda url: True)
        return P.complete_threads_replies(client=client, now=NOW, **kw)

    def test_the_three_real_posts_all_get_their_reply(self):
        for pid in ("2026-11-30-0843-2", "2026-11-27-2331-1", "2026-11-28-2021-1"):
            self.put(threads_post(pid))
        c = FakeThreads()
        out = self.run_(c)
        self.assertEqual(sorted(o for _, o in out), ["sent"] * 3)
        self.assertEqual({t for _, t in c.sent}, {f"Sources: {P.story_page({'id': i}, 'threads')}" for i in
                                                  ("2026-11-30-0843-2", "2026-11-27-2331-1", "2026-11-28-2021-1")})
        self.assertTrue(all(self.slot(p)["reply"]["id"] == "r1" for p in ("2026-11-30-0843-2", "2026-11-27-2331-1", "2026-11-28-2021-1")))
        self.assertEqual(self.run_(FakeThreads()), [])  # rerun: nothing owed

    def test_a_reply_already_under_the_post_is_recorded_not_sent_again(self):
        self.put(threads_post())
        c = FakeThreads(existing={"id": "r0"})
        self.run_(c)
        self.assertEqual(c.sent, [])
        self.assertEqual(self.slot()["reply"], {"id": "r0", "found": True})

    def test_unreadable_replies_mean_no_blind_send_and_a_recorded_try(self):
        self.put(threads_post())
        c = FakeThreads(check_fail=True)
        out = self.run_(c)
        self.assertTrue(out[0][1].startswith("failed"))
        self.assertEqual((c.sent, self.slot()["reply_tries"]), ([], 1))

    def test_dead_story_page_gets_the_plain_line_never_the_link(self):
        p = threads_post()
        self.put(p)
        c = FakeThreads()
        with mock.patch("aidaily.outlets.newsrooms", return_value=["Reuters"]):
            self.run_(c, page_live=lambda url: False)
        self.assertNotIn("http", c.sent[0][1])
        self.assertTrue(self.slot()["reply_plain"])

    def test_failure_is_recorded_and_waits_the_gap_then_stops_after_five(self):
        self.put(threads_post())
        c = FakeThreads(fail="threads POST threads: HTTP 400: nope")
        self.run_(c)
        s = self.slot()
        self.assertEqual((s["reply_tries"], "nope" in s["reply_error"]), (1, True))
        self.assertEqual(self.run_(c), [])  # 30 minutes have not passed
        for i in range(6):
            P.complete_threads_replies(client=c, now=NOW + timedelta(hours=i + 1), page_live=lambda u: True)
        self.assertEqual(self.slot()["reply_tries"], P.REPLY_MAX_TRIES)

    def test_withdrawn_or_removed_posts_are_never_replied_to(self):
        self.put(threads_post("2026-11-30-0843-2", removed="2026-12-01T00:00:00+00:00"))
        self.put(dict(threads_post("2026-11-27-2331-1"), withdrawn={"at": "x"}))
        self.put(dict(threads_post("2026-11-28-2021-1"), status="deleted"))
        c = FakeThreads()
        self.assertEqual(self.run_(c), [])
        self.assertEqual(c.sent, [])

    def test_a_post_deleted_on_threads_is_given_up_not_retried(self):
        self.put(threads_post())
        self.run_(FakeThreads(fail="threads POST threads: HTTP 400: The requested resource does not exist"))
        self.assertIn("no longer exists", self.slot()["reply_gave_up"])
        self.assertEqual(self.run_(FakeThreads()), [])

    def test_rate_limit_is_not_a_try_and_stops_the_run(self):
        for pid in ("2026-11-30-0843-2", "2026-11-27-2331-1"):
            self.put(threads_post(pid))
        out = self.run_(FakeThreads(fail="threads: HTTP 429 rate limit"))
        self.assertEqual(len(out), 1)
        tries = [self.slot(i).get("reply_tries", 0) for i in ("2026-11-30-0843-2", "2026-11-27-2331-1")]
        self.assertEqual(sorted(tries), [0, 0])

    def test_a_post_just_sent_is_left_to_its_own_send_and_a_found_live_post_is_owed(self):
        fresh = threads_post(at=(NOW - timedelta(minutes=2)).isoformat(), reply_error="")
        self.assertIsNone(P.threads_reply_due(fresh, NOW))
        found = threads_post(found_live="True", reply_error="")
        self.assertIsNotNone(P.threads_reply_due(found, NOW))
        self.assertTrue(P.threads_reply_open(found))
        self.assertFalse(P.threads_reply_open(threads_post(reply={"id": "r"})))

    def test_a_held_post_gets_no_new_line(self):
        # 2026-11-26-1613-1 is held ("dek is about another company (Anthropic)") and on Threads
        held = dict(threads_post("2026-11-26-1613-1"), status="held")
        self.assertIsNone(P.threads_reply_due(held, NOW))
        self.assertFalse(P.threads_reply_open(held))
        for st in ("published", "queued", "web"):
            self.assertIsNotNone(P.threads_reply_due(dict(threads_post(), status=st), NOW))

    def test_the_plain_line_without_names_counts_as_an_existing_reply(self):
        c = P.Threads.__new__(P.Threads)
        c.env = {"THREADS_USER_ID": "u"}
        plain = "Sources are named and linked on boardread.news"
        c.call = lambda m, path, params=None: ({"username": "me"} if path == "u" else
                                               {"data": [{"id": "r9", "text": plain, "username": "me"}]})
        self.assertEqual(c.own_sources_reply("m1"), {"id": "r9"})

    def test_an_unrelated_404_does_not_give_the_post_up(self):
        self.put(threads_post())
        self.run_(FakeThreads(fail="threads GET replies: HTTP 404: not found (route)"))
        self.assertNotIn("reply_gave_up", self.slot())

    def test_per_run_limit(self):
        for pid in ("2026-11-30-0843-2", "2026-11-27-2331-1", "2026-11-28-2021-1"):
            self.put(threads_post(pid))
        self.assertEqual(len(self.run_(FakeThreads(), limit=2)), 2)


class IGClient:
    def __init__(self, ok=True, fail=None):
        self.deleted, self.ok, self.fail = [], ok, fail

    def delete(self, media_id, story):
        if self.fail:
            raise instagram.IGError(self.fail)
        self.deleted.append((media_id, story))
        return self.ok


JENSEN = {"id": "2026-12-02-0318-1", "status": "published", "media_id": "18146294338720135",
          "permalink": "https://www.instagram.com/p/DgcDz8gkTTK/", "headlines": ["Filings show nearly 400 Nvidia AI servers at firms tied to Alice Huang"]}


class InstagramTakedown(unittest.TestCase):
    def test_client_never_sends_delete_for_feed_media(self):
        c = instagram.Client.__new__(instagram.Client)
        c.call = mock.Mock()
        with self.assertRaises(instagram.IGError):
            c.delete("1", story=False)
        c.call.assert_not_called()
        c.call.return_value = {"success": True}
        self.assertTrue(c.delete("2", story=True))
        c.call.assert_called_once_with("DELETE", "2")

    def test_feed_post_is_marked_and_alarmed_without_a_delete_call(self):
        p, c = dict(JENSEN), IGClient()
        state, lines = withdraw.instagram_takedown(p, c, now=NOW)
        self.assertEqual((state, c.deleted, p["status"]), ("manual", [], "published"))
        self.assertIn(JENSEN["permalink"], lines[-1])
        self.assertIn("Delete", lines[-1])
        self.assertEqual(p["takedown"]["state"], "manual")
        self.assertEqual(p["takedown"]["permalink"], JENSEN["permalink"])
        # a rerun keeps the first request time
        first = p["takedown"]["requested"]
        withdraw.instagram_takedown(p, c, now=NOW + timedelta(hours=1))
        self.assertEqual(p["takedown"]["requested"], first)

    def test_confirmed_marks_deleted_with_the_logged_out_status(self):
        p = dict(JENSEN)
        state, lines = withdraw.instagram_takedown(p, IGClient(), confirmed=True, now=NOW, status=lambda u: 404)
        self.assertEqual((state, p["status"], p["takedown"]["verdict"], p["takedown"]["permalink_status"]), ("done", "deleted", "gone", 404))
        q = dict(JENSEN)
        withdraw.instagram_takedown(q, IGClient(), confirmed=True, now=NOW, status=lambda u: 200)
        self.assertEqual((q["status"], q["takedown"]["verdict"]), ("deleted", "unconfirmed"))
        r = dict(JENSEN, permalink="")  # no permalink recorded: still marked, status 0
        withdraw.instagram_takedown(r, IGClient(), confirmed=True, now=NOW, status=lambda u: 200)
        self.assertEqual(r["takedown"]["permalink_status"], 0)

    def test_story_uses_the_api_and_falls_back_to_manual(self):
        story = {"id": "2026-11-26-1446-1s", "kind": "story", "status": "published", "media_id": "179"}
        c = IGClient()
        state, _ = withdraw.instagram_takedown(story, c, now=NOW)
        self.assertEqual((state, c.deleted, story["status"]), ("done", [("179", True)], "deleted"))
        fresh = {"id": story["id"], "kind": "story", "status": "published", "media_id": "179"}  # the first call marked `story` done
        story2 = dict(fresh)
        state, lines = withdraw.instagram_takedown(story2, IGClient(fail="HTTP 400"), now=NOW)
        self.assertEqual((state, story2["status"], story2["takedown"]["state"]), ("manual", "published", "manual"))
        state, _ = withdraw.instagram_takedown(dict(fresh), IGClient(ok=False), now=NOW)
        self.assertEqual(state, "manual")

    def test_rerun_after_done_stays_done_and_raises_no_alarm(self):
        # a confirmed feed post, a post taken down through the API, a story already deleted: none goes back to "manual"
        p = dict(JENSEN)
        withdraw.instagram_takedown(p, IGClient(), confirmed=True, now=NOW, status=lambda u: 404)
        before = json.dumps(p, sort_keys=True)
        c = IGClient(fail="HTTP 400")
        state, lines = withdraw.instagram_takedown(p, c, now=NOW + timedelta(hours=1))
        self.assertEqual((state, c.deleted, json.dumps(p, sort_keys=True)), ("done", [], before))
        story = {"id": "2026-11-26-1446-1s", "kind": "story", "status": "published", "media_id": "179"}
        withdraw.instagram_takedown(story, IGClient(), now=NOW)
        state, _ = withdraw.instagram_takedown(story, IGClient(fail="HTTP 400"), now=NOW)
        self.assertEqual((state, story["takedown"]["state"]), ("done", "done"))
        # --confirmed on a done post still refreshes the verdict
        withdraw.instagram_takedown(p, IGClient(), confirmed=True, now=NOW, status=lambda u: 200)
        self.assertEqual(p["takedown"]["verdict"], "unconfirmed")

    def test_story_riding_a_feed_post_is_deleted_through_the_api_once(self):
        p, c = dict(JENSEN, story_id="1811"), IGClient()
        withdraw.instagram_takedown(p, c, now=NOW)
        withdraw.instagram_takedown(p, c, now=NOW)
        self.assertEqual(c.deleted, [("1811", True)])

    def test_no_media_id_fails_loudly(self):
        state, _ = withdraw.instagram_takedown({"id": "x", "status": "published"}, IGClient(), now=NOW)
        self.assertEqual(state, "failed")


class WithdrawVerifiesRemoval(unittest.TestCase):
    def setUp(self):
        d = Path(tempfile.mkdtemp())
        self.q = d / "queue"
        (self.q / JENSEN["id"]).mkdir(parents=True)
        self.patches = [mock.patch.object(desk, "QUEUE", self.q), mock.patch.object(desk, "STATE", d / "state")]
        for p in self.patches:
            p.start()
            self.addCleanup(p.stop)
        self.path = self.q / JENSEN["id"] / "post.json"
        self.path.write_text(json.dumps(dict(JENSEN, platforms={"threads": {"id": "t1", "url": "https://threads/x"},
                                                                 "telegram": {"id": "5", "url": "https://t.me/c/5"},
                                                                 "facebook": {"id": "f1", "url": "https://fb/f1"}})))

    def fakes(self, threads_ok=True, fb_ok=True):
        th = mock.Mock(call=mock.Mock(return_value={"success": threads_ok}))
        tg = mock.Mock(env={"TG_CHANNEL": "@c"}, call=mock.Mock(return_value=True))
        fb = mock.Mock(host="https://h", version="v", page_token=mock.Mock(return_value="tok"),
                       _open=mock.Mock(return_value=json.dumps({"success": fb_ok}).encode()))
        return {"threads": lambda: th, "telegram": lambda: tg, "facebook": lambda: fb}

    def test_confirmed_deletes_are_recorded_with_their_check(self):
        rows = withdraw.run(JENSEN["id"], delete=True, factories=self.fakes(), status=lambda u: 404)
        slots = json.loads(self.path.read_text())["platforms"]
        self.assertTrue(all(s["removed"] and s["removal_check"]["verdict"] == "gone" for s in slots.values()))
        ig = [r for r in rows if r[0] == "instagram"][0]
        self.assertTrue(ig[3].startswith("NOT deleted:") and JENSEN["permalink"] in ig[3])
        self.assertEqual(json.loads(self.path.read_text())["takedown"]["state"], "manual")

    def test_an_unconfirmed_delete_is_not_recorded_as_removed(self):
        rows = withdraw.run(JENSEN["id"], delete=True, factories=self.fakes(threads_ok=False), status=lambda u: 200)
        slots = json.loads(self.path.read_text())["platforms"]
        self.assertNotIn("removed", slots["threads"])
        self.assertIn("did not confirm", slots["threads"]["remove_error"])
        self.assertEqual(slots["telegram"]["removal_check"]["verdict"], "unconfirmed")  # login wall: 200 cannot tell
        self.assertTrue(any(r[0] == "threads" and r[3].startswith("NOT deleted") for r in rows))

    def test_dry_run_changes_nothing_and_does_not_fail_on_instagram(self):
        before = self.path.read_text()
        rows = withdraw.run(JENSEN["id"], delete=False, factories=self.fakes())
        self.assertEqual(self.path.read_text(), before)
        self.assertFalse(any(r[3].startswith("NOT deleted") and r[0] != "youtube" for r in rows))

    def test_bluesky_still_listed_after_delete_is_not_removed(self):
        with mock.patch("urllib.request.urlopen") as op:
            op.return_value.__enter__.return_value.read.return_value = json.dumps({"posts": [{"uri": "x"}]}).encode()
            self.assertEqual(withdraw.verify_gone("bluesky", "at://d/app.bsky.feed.post/1", "")[0], "up")
            op.return_value.__enter__.return_value.read.return_value = json.dumps({"posts": []}).encode()
            self.assertEqual(withdraw.verify_gone("bluesky", "at://d/app.bsky.feed.post/1", "")[0], "gone")

    def test_permalink_status_reads_http_errors_and_network_failures(self):
        def boom(code):
            def op(req, timeout, context):
                raise urllib.error.HTTPError("u", code, "m", {}, None)
            return op
        self.assertEqual(withdraw.permalink_status("https://x", opener=boom(404)), 404)
        def down(req, timeout, context):
            raise urllib.error.URLError("down")
        self.assertEqual(withdraw.permalink_status("https://x", opener=down), 0)



class ScorecardChecks(unittest.TestCase):
    def test_checks_return_a_verdict_and_evidence_offline(self):
        import importlib.util
        import types
        spec = importlib.util.spec_from_file_location("d_platforms", Path(__file__).resolve().parents[1] / "scripts/scorecard_checks/d_platforms.py")
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        self.assertEqual(sorted(mod.CHECKS), ["3c", "4b", "4c", "4e"])
        ctx = types.SimpleNamespace(posts=[threads_post()], root=Path(__file__).resolve().parents[1], live=False, now=NOW)
        met, why = mod.CHECKS["4e"](ctx)
        self.assertFalse(met)
        self.assertIn("2026-11-30-0843-2", why)
        for k in ("3c", "4b", "4c"):
            met, why = mod.CHECKS[k](ctx)
            self.assertIsInstance((met, why), tuple)


if __name__ == "__main__":
    unittest.main()
