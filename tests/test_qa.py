"""The pre-publish QA gate (aidaily/qa.py): the plumbing with a fake model, the pixel and word checks on the real fixtures.

The live model's numbers on the same fixtures come from scripts/qa_eval.py (not run here: it needs the CLI and its token).
"""
import json
import tempfile
import unittest
from datetime import timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from aidaily import desk, qa

FIX = Path(__file__).parent / "fixtures" / "qa"
CASES = json.loads((FIX / "cases.json").read_text())


def reply(ok=True, reasons=()):
    """What the CLI prints with --output-format stream-json: one result event."""
    body = json.dumps({"pass": ok, "reasons": list(reasons)})
    ev = {"type": "result", "is_error": False, "result": body, "total_cost_usd": 0.02, "modelUsage": {"claude-sonnet-5-5": {}}}
    return SimpleNamespace(returncode=0, stdout=json.dumps({"type": "system"}) + "\n" + json.dumps(ev) + "\n", stderr="")


class Runner:
    def __init__(self, *answers):
        self.answers, self.calls, self.inputs = list(answers), 0, []

    def __call__(self, cmd, **kw):
        self.calls += 1
        self.inputs.append((cmd, kw.get("input", "")))
        a = self.answers[min(self.calls - 1, len(self.answers) - 1)]
        if isinstance(a, Exception):
            raise a
        return a


def post(**kw):
    p = {"id": "2026-12-09-0900-1", "status": "queued", "tier": "instagram", "layout": "photo", "cards": ["good-cover-huang.jpg"],
         "headlines": ["Bank raises rates to 4%"], "dek": "Policymakers voted for the first increase since March as inflation stayed above target, putting the rate at 4%.", "body": "The bank raised its rate to 4%, its first move since March.", "sources": ["Reuters"],
         "caption": "Bank raises rates to 4%\n\n#bank #rates #economy\n\nWritten by AI from named newsrooms.", "score": 9.5, "topic": "Markets",
         "created": "2026-12-09T09:00:00+00:00", "publish_after": desk.now().isoformat(), "photo_file": "Bank.jpg", "photo_meta": {"title": "Bank", "file": "Bank.jpg"}}
    p.update(kw)
    return p


def frames(*names):
    return [(Path(n).stem, FIX / n) for n in names]


class Pixels(unittest.TestCase):
    def test_every_good_fixture_frame_passes_and_the_old_looks_fail(self):
        for c in CASES:
            hard = []
            for f in c["frames"]:
                hard += qa.pixel_problems(qa.pixel_signals(FIX / f))
            if c["id"] in ("bad-v4-card-0845-5", "bad-v4-woolworths-za-0748-4", "bad-short-old-look-1208"):
                self.assertTrue(hard, c["id"])
            if c["expect"] == "pass":
                self.assertEqual(hard, [], c["id"])

    def test_the_boxed_plate_is_read_on_feed_frames_only(self):
        s = qa.pixel_signals(FIX / "bad-v4-card-0845-5.jpg")
        self.assertGreaterEqual(s["plate"], qa.PLATE_FAIL)
        self.assertTrue(any("boxed plate" in r["detail"] for r in qa.pixel_problems(s)))
        self.assertFalse(any("boxed plate" in r["detail"] for r in qa.pixel_problems(dict(s, aspect=0.56))))


class Words(unittest.TestCase):
    def test_shorts_is_youtube_s_word(self):
        for text in ("Watch the full Short on YouTube Shorts", "New Shorts today", "#shorts"):
            self.assertTrue(qa.text_problems(post(caption=text), ["instagram"]), text)
        self.assertEqual(qa.text_problems(post(caption="Watch the Short"), ["youtube"], short=True), [])
        for text in ("Shorts maker Gap rises", "Hedge funds short Tesla", "A short delay at the port"):
            self.assertEqual([r for r in qa.text_problems(post(caption=text, headlines=["x"]), ["instagram"]) if r["code"] == "platform_term"], [], text)

    def test_a_reel_or_story_in_a_youtube_description_fails(self):
        self.assertTrue(qa.text_problems(post(caption="See our Instagram Reels"), ["youtube"], short=True))

    def test_slop_in_the_caption_fails(self):
        why = qa.text_problems(post(caption="In today's fast-paced world, this game-changer matters. Stay tuned!"), ["instagram"])
        self.assertTrue(any(r["code"] == "slop" for r in why))


class Reply(unittest.TestCase):
    def test_pass_and_fail(self):
        self.assertEqual(qa.parse_reply('{"pass": true, "reasons": []}'), (True, []))
        ok, why = qa.parse_reply('noise {"pass": false, "reasons": [{"code": "old_design", "frame": "card", "detail": "serif"}]} tail')
        self.assertFalse(ok)
        self.assertEqual(why[0]["code"], "old_design")

    def test_a_fail_always_carries_a_reason_and_an_odd_code_is_other(self):
        ok, why = qa.parse_reply('{"pass": false}')
        self.assertEqual((ok, why[0]["code"]), (False, "other"))
        self.assertEqual(qa.parse_reply('{"pass": false, "reasons": [{"code": "vibes", "detail": "x"}]}')[1][0]["code"], "other")

    def test_a_pass_with_reasons_is_a_fail(self):
        self.assertFalse(qa.parse_reply('{"pass": true, "reasons": [{"code": "slop", "detail": "x"}]}')[0])

    def test_an_unreadable_reply_is_never_a_pass(self):
        for text in ("OK", '{"verdict": "pass"}', "{broken"):
            with self.assertRaises((ValueError, json.JSONDecodeError)):
                qa.parse_reply(text)


class Judge(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        for x in (mock.patch.object(desk, "STATE", self.tmp), mock.patch.object(desk, "QUEUE", self.tmp / "queue"),
                  mock.patch.dict(desk.CONFIG["growth"], {"qa_gate": True, "qa_gate_dry": False}),
                  mock.patch.dict(desk.CONFIG, {"qa_daily_calls": 5, "qa_from": "2026-12-09"})):
            x.start()
            self.addCleanup(x.stop)

    def test_one_call_per_post_and_the_second_look_is_cached(self):
        r = Runner(reply())
        st = {"days": {}, "cache": {}}
        v = qa.judge(post(), runner=r, st=st, categories=[], frames=frames("good-cover-huang.jpg"))
        self.assertEqual((v["verdict"], r.calls), ("pass", 1))
        v2 = qa.judge(post(), runner=r, st=st, categories=[], frames=frames("good-cover-huang.jpg"))
        self.assertEqual((v2["verdict"], v2["cached"], r.calls), ("pass", True, 1))
        day = next(iter(st["days"].values()))
        self.assertEqual((day["calls"], day["cached"]), (1, 1))

    def test_the_prompt_carries_the_frames_the_caption_the_photo_title_and_the_style_guide(self):
        r = Runner(reply())
        qa.judge(post(), runner=r, st={"days": {}, "cache": {}}, categories=["Woolworths (South Africa)"], frames=frames("good-cover-huang.jpg", "good-cover-schumer.jpg"))
        cmd, sent = r.inputs[0]
        self.assertIn("stream-json", cmd)
        self.assertIn("--tools", cmd)
        msg = json.loads(sent)["message"]["content"]
        self.assertEqual([b["type"] for b in msg], ["image", "image", "text"])
        text = msg[-1]["text"]
        for want in ("Bank raises rates to 4%", "Woolworths (South Africa)", "Libre Franklin", "Shorts", "Photo file title on Wikimedia Commons: Bank"):
            self.assertIn(want, text)

    def test_a_deterministic_hit_fails_without_a_model_call(self):
        r = Runner(reply())
        v = qa.judge(post(cards=["bad-v4-card-0845-5.jpg"]), runner=r, st={"days": {}, "cache": {}}, categories=[], frames=frames("bad-v4-card-0845-5.jpg"))
        self.assertEqual((v["verdict"], v["source"], r.calls), ("fail", "deterministic", 0))

    def test_a_judge_that_cannot_run_is_an_error_and_is_not_cached(self):
        st = {"days": {}, "cache": {}}
        v = qa.judge(post(), runner=Runner(RuntimeError("down")), st=st, categories=[], frames=frames("good-cover-huang.jpg"))
        self.assertEqual(v["verdict"], "error")
        self.assertEqual(st["cache"], {})
        self.assertEqual(qa.judge(post(), runner=Runner(reply()), st=st, categories=[], frames=frames("good-cover-huang.jpg"))["verdict"], "pass")

    def test_an_unreadable_answer_is_an_error_never_a_pass(self):
        bad = SimpleNamespace(returncode=0, stdout=json.dumps({"type": "result", "result": "Looks fine to me", "is_error": False}), stderr="")
        self.assertEqual(qa.judge(post(), runner=Runner(bad), st={"days": {}, "cache": {}}, categories=[], frames=frames("good-cover-huang.jpg"))["verdict"], "error")

    def test_the_daily_budget_stops_the_calls(self):
        r = Runner(reply())
        st = {"days": {}, "cache": {}}
        for i in range(7):
            qa.judge(post(caption=f"Bank raises rates to 4% ({i})"), runner=r, st=st, categories=[], frames=frames("good-cover-huang.jpg"))
        self.assertEqual(r.calls, 5)

    def test_a_changed_caption_or_render_is_judged_again(self):
        self.assertNotEqual(qa.content_key(post()), qa.content_key(post(caption="other")))
        self.assertNotEqual(qa.content_key(post()), qa.content_key(post(render_version=6)))
        self.assertEqual(qa.content_key(post()), qa.content_key(post()))

    def test_a_null_field_hashes_and_does_not_break_the_send_paths(self):
        """12 Dec 2026: a post read with layout None made the join fail; the Telegram quiz and scheduled stories stopped for 23 runs."""
        self.assertEqual(qa.content_key(post(layout=None)), qa.content_key(post(layout="")))
        qa.content_key(post(dek=None, caption=None, photo_file=None, story=None))


class Review(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.path = self.tmp / "queue" / "2026-12-09-0900-1" / "post.json"
        self.path.parent.mkdir(parents=True)
        self.failing = reply(False, [{"code": "old_design", "frame": "card", "detail": "serif headline"}])
        for x in (mock.patch.object(desk, "STATE", self.tmp), mock.patch.object(desk, "QUEUE", self.tmp / "queue"),
                  mock.patch.dict(desk.CONFIG["growth"], {"qa_gate": True, "qa_gate_dry": False}),
                  mock.patch.dict(desk.CONFIG, {"qa_daily_calls": 50, "qa_from": "2026-12-09"}),
                  mock.patch.object(qa, "frames_of", lambda p, w: frames("good-cover-huang.jpg")),
                  mock.patch.object(qa, "commons_categories", lambda f: [])):
            x.start()
            self.addCleanup(x.stop)

    def test_a_pass_clears_the_post_and_the_stored_verdict_matches_its_content(self):
        p = post()
        qa.review(p, self.path, runner=Runner(reply()))
        self.assertEqual(p["qa"]["verdict"], "pass")
        self.assertEqual(qa.block(p), "")
        self.assertTrue(qa.settled(p))
        self.assertEqual(p["status"], "queued")

    def test_an_unjudged_post_is_held_back_and_a_changed_one_is_judged_again(self):
        p = post()
        self.assertEqual(qa.block(p), "qa gate: not judged yet")
        qa.review(p, self.path, runner=Runner(reply()))
        p["caption"] += " changed"
        self.assertEqual(qa.block(p), "qa gate: not judged yet")

    def test_a_bad_video_costs_the_video_and_not_the_post(self):
        """2026-12-10-1443-1: two headlines lay over each other in the Reel; its still cards were clean."""
        p = post(video={"file": "video.mp4", "shape": "reel"})
        bad = {"code": "other", "frame": "video frame3", "detail": "overlapping text"}
        self.assertIn("video dropped", qa.remedy(p, self.path, [bad]))
        self.assertNotIn("video", p)
        q = post(video={"file": "video.mp4", "shape": "reel"})
        with mock.patch("aidaily.restyle.redraw", return_value=(False, "x")):
            qa.remedy(q, self.path, [bad, {"code": "other", "frame": "card", "detail": "x"}])   # the card is wrong too
        self.assertIn("video", q)

    def test_a_post_no_run_has_looked_at_goes_out_after_an_hour(self):
        due = desk.now()
        p = post(publish_after=due.isoformat())
        self.assertNotEqual(qa.block(p), "")
        with mock.patch.object(desk, "now", return_value=due + timedelta(minutes=61)):
            self.assertEqual(qa.block(p), "")

    def test_a_judge_that_is_down_holds_a_post_once_and_never_twice(self):
        p = post()
        down = {"key": qa.content_key(p), "verdict": "error", "reasons": [], "at": "2026-12-10T10:00:00+00:00", "error": "no Pillow"}
        with mock.patch.object(qa, "judge", lambda *a, **k: dict(down)):
            qa.review(p, self.path)
            self.assertNotEqual(qa.block(p), "")
            qa.review(p, self.path)
        self.assertEqual(p["qa"]["errors"], 2)
        self.assertEqual(qa.block(p), "")
        p["caption"] += " changed"                       # another post in effect: it is looked at afresh
        self.assertNotEqual(qa.block(p), "")

    def test_a_fail_is_redrawn_once_and_a_second_fail_keeps_the_post_off_social(self):
        p = post()
        r = Runner(self.failing)
        with mock.patch.object(qa, "remedy", lambda post, path, reasons: post.update(restyled="2026-12-09T10:00:00+00:00") or "drawn again in the current look"):
            q = qa.review(p, self.path, runner=r)
        self.assertEqual(r.calls, 2)   # the first look and the one after the redraw
        self.assertTrue(q["final"])
        self.assertEqual((p["status"], p["tier"]), ("web", "web"))
        self.assertIn("serif headline", qa.block(p))
        self.assertIn("qa gate", desk.social_block(p))
        self.assertFalse(desk.social_allowed(p))
        self.assertEqual(json.loads(self.path.read_text())["qa"]["verdict"], "fail")

    def test_a_redraw_that_fixes_it_ships_the_post(self):
        p = post()
        with mock.patch.object(qa, "remedy", lambda post, path, reasons: post.update(caption=post["caption"] + " ") or "drawn again"):
            qa.review(p, self.path, runner=Runner(self.failing, reply()))
        self.assertEqual((p["qa"]["verdict"], p["status"], p["qa"]["attempts"]), ("pass", "queued", 2))
        self.assertEqual(qa.block(p), "")

    def test_a_photo_reason_takes_the_photo_out_and_the_cover_is_the_sites(self):
        p = post()
        wrong = reply(False, [{"code": "wrong_subject", "frame": "card", "detail": "South African shop"}])
        r = Runner(wrong)
        with mock.patch.object(qa, "remedy", lambda post, path, reasons: post.update(status="web", tier="web") or "photo dropped"):
            q = qa.review(p, self.path, runner=r)
        self.assertEqual(r.calls, 1)   # no second look at a cover that is no longer a social post
        self.assertTrue(q["final"])

    def test_dry_run_logs_and_blocks_nothing(self):
        p = post()
        with mock.patch.dict(desk.CONFIG["growth"], {"qa_gate_dry": True}):
            q = qa.review(p, self.path, runner=Runner(self.failing))
            self.assertEqual((q["verdict"], q["dry"], q.get("final")), ("fail", True, None))
            self.assertEqual((p["status"], p["tier"]), ("queued", "instagram"))
            self.assertEqual(qa.block(p), "")
            self.assertTrue(qa.settled(p))
        # the day the gate starts to enforce, the dry-run fail is looked at again (and costs no call: it is cached)
        self.assertFalse(qa.settled(p))

    def test_a_story_that_fails_twice_is_held_not_sent(self):
        p = post(kind="story", story="story.jpg", cards=[])
        with mock.patch.object(qa, "remedy", lambda post, path, reasons: post.update(restyled="x") or "drawn again"):
            qa.review(p, self.path, runner=Runner(self.failing))
        self.assertEqual(p["status"], "held")
        self.assertIn("serif headline", p["held"][0])
        self.assertTrue(qa.block(p).startswith("qa gate:"))

    def test_the_dry_run_look_does_not_use_up_the_redraw(self):
        p = post()
        with mock.patch.dict(desk.CONFIG["growth"], {"qa_gate_dry": True}):
            qa.review(p, self.path, runner=Runner(self.failing))
        r = Runner(self.failing)
        with mock.patch.object(qa, "remedy", lambda post, path, reasons: post.update(restyled="y") or "drawn again") as rem:
            qa.review(p, self.path, runner=r)
        self.assertEqual(r.calls, 1)   # the redraw happened (cache holds the first look); the look after it is the only new call
        self.assertEqual(p["qa"]["redrawn"], "drawn again")

    def test_two_videos_of_one_story_are_two_verdicts(self):
        r = Runner(reply(), self.failing)
        st = {"days": {}, "cache": {}}
        a = qa.judge(post(), platforms=["youtube"], runner=r, st=st, categories=[], frames=frames("good-cover-huang.jpg"))
        b = qa.judge(post(), platforms=["youtube"], runner=r, st=st, categories=[], frames=frames("good-cover-schumer.jpg"))
        self.assertEqual((a["verdict"], b["verdict"], r.calls), ("pass", "fail", 2))

    def test_the_switch_off_blocks_nothing(self):
        with mock.patch.dict(desk.CONFIG["growth"], {"qa_gate": False}):
            self.assertEqual(qa.block(post()), "")
            self.assertEqual(qa.run(), 0)

    def test_run_judges_each_waiting_post_once(self):
        a, b = post(), post(id="2026-12-09-0900-2", caption="Another\n\n#a #b #c")
        for x in (a, b):
            (self.tmp / "queue" / x["id"]).mkdir(parents=True, exist_ok=True)
            desk._save(self.tmp / "queue" / x["id"] / "post.json", x)
        r = Runner(reply())
        self.assertEqual(qa.run(runner=r), 2)
        self.assertEqual(qa.run(runner=r), 0)
        self.assertEqual(r.calls, 2)
        st = json.loads((self.tmp / "qa.json").read_text())
        self.assertEqual(next(iter(st["days"].values()))["calls"], 2)


class Scope(unittest.TestCase):
    def setUp(self):
        for x in (mock.patch.dict(desk.CONFIG["growth"], {"qa_gate": True, "qa_gate_dry": False}), mock.patch.dict(desk.CONFIG, {"qa_from": "2026-12-09"})):
            x.start()
            self.addCleanup(x.stop)

    def test_what_is_never_judged_or_held(self):
        self.assertEqual(qa.block(post(platforms={"bluesky": {"id": "1"}})), "")          # already sent
        # on Bluesky from the site, now queued for Instagram with a moving card nobody has looked at (10 Dec 2026)
        moving = post(platforms={"bluesky": {"id": "1"}}, status="queued", video={"shape": "card", "file": "video.mp4"})
        self.assertEqual(qa.block(moving), "qa gate: not judged yet")
        self.assertEqual(qa.block(post(status="published")), "")
        self.assertEqual(qa.block(post(created="2026-12-08T09:00:00+00:00")), "")        # before the gate began
        self.assertEqual(qa.block(post(kind="data")), "")
        self.assertEqual(qa.block(post(status="web", score=5)), "")                        # under the crosspost bar: nothing waits
        self.assertEqual(qa.block(post(cards=[])), "")

    def test_what_would_go_out_is_held_until_judged(self):
        self.assertTrue(qa.block(post()))
        self.assertTrue(qa.block(post(status="web", score=9.5)))
        self.assertTrue(qa.block(post(kind="story", story="story.jpg", cards=[])))

    def test_the_queue_audit_does_not_ask_for_a_verdict_that_does_not_exist_yet(self):
        self.assertEqual(desk.social_block(post(), qa=False), "")


class ShortGate(unittest.TestCase):
    def setUp(self):
        from aidaily import shorts
        self.shorts = shorts
        shorts.QA_FAILS.update(n=0, errors=0)
        for x in (mock.patch.dict(desk.CONFIG["growth"], {"qa_gate": True, "qa_gate_dry": False}), mock.patch.object(qa, "video_frames", lambda m, w, s=(): [FIX / "good-cover-huang.jpg"]),
                  mock.patch.object(shorts, "metadata_job", lambda job: {"snippet": {"title": "T", "description": "D"}}),
                  mock.patch.object(qa, "commons_categories", lambda f: [])):
            x.start()
            self.addCleanup(x.stop)
        self.job = {"key": "k", "structure": "story"}

    def verdict(self, v, reasons=()):
        return mock.patch.object(qa, "gate_files", lambda *a, **k: {"verdict": v, "reasons": list(reasons), "error": "down" if v == "error" else ""})

    def test_pass_fail_and_no_verdict(self):
        with self.verdict("pass"):
            self.assertEqual(self.shorts.qa_gate(self.job, post(), "x.mp4"), "")
        with self.verdict("fail", [{"code": "old_design", "detail": "paper field"}]):
            self.assertIn("paper field", self.shorts.qa_gate(self.job, post(), "x.mp4"))
        with self.verdict("error"):
            self.assertIn("could not look", self.shorts.qa_gate(self.job, post(), "x.mp4"))   # the next structure gets a look
            self.assertEqual(self.shorts.qa_gate(self.job, post(), "x.mp4"), "")                # the judge is down: the Short goes up

    def test_dry_run_lets_every_short_through(self):
        with mock.patch.dict(desk.CONFIG["growth"], {"qa_gate_dry": True}), self.verdict("fail", [{"code": "old_design", "detail": "x"}]):
            self.assertEqual(self.shorts.qa_gate(self.job, post(), "x.mp4"), "")

    def test_two_fails_stop_the_run(self):
        with self.verdict("fail", [{"code": "old_design", "detail": "x"}]):
            self.shorts.qa_gate(self.job, post(), "x.mp4")
            self.shorts.qa_gate(self.job, post(), "x.mp4")
        with mock.patch.object(qa, "gate_files", side_effect=AssertionError("no third look")):
            self.assertIn("already failed two", self.shorts.qa_gate(self.job, post(), "x.mp4"))


class Alarms(unittest.TestCase):
    def test_a_post_kept_off_social_is_named_for_the_health_issue(self):
        from datetime import datetime, timezone
        t = datetime(2026, 12, 9, 12, tzinfo=timezone.utc)
        p = post(qa={"verdict": "fail", "final": True, "at": "2026-12-09T10:00:00+00:00", "reasons": [{"code": "old_design", "detail": "serif"}]})
        with mock.patch.dict(desk.CONFIG["growth"], {"qa_gate": True}):
            out = qa.alarms([p], t)
        self.assertEqual(out[0][0], "qa-gate-kept")
        self.assertIn("serif", out[0][1])


if __name__ == "__main__":
    unittest.main()
