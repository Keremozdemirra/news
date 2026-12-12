"""Measurement (2 Dec 2026 audit, WP10): the desk's own replies are not engagement, thin groups say so, a refused token is one
alarm line, Facebook's 0 is a failed read, the weights need 30 posts, and the scorecard's measuring functions."""
import importlib.util
import io
import json
import os
import unittest
from contextlib import redirect_stdout
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from aidaily import desk, insights, liveness
from test_desk import Tmp
from test_insights import FakeIG, post

ROOT = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("j_measurement", ROOT / "scripts" / "scorecard_checks" / "j_measurement.py")
J = importlib.util.module_from_spec(spec)
spec.loader.exec_module(J)

# the real record: every Threads post carries the desk's source reply, and Threads counted it (audit GR-08)
REAL = {"id": "2026-12-01-1216-1", "platforms": {"threads": {"id": "18000", "reply": {"id": "18652633717026660"}}}}
NOW = datetime(2026, 12, 2, 12, 0, tzinfo=timezone.utc)


def threads_opener(**numbers):
    rows = [{"name": k, "values": [{"value": v}]} for k, v in numbers.items()]

    def opener(req, timeout=None, context=None):
        return io.BytesIO(json.dumps({"data": rows}).encode())
    return opener


class OwnReplies(unittest.TestCase):
    def reader(self, **numbers):
        with mock.patch.dict(os.environ, {"THREADS_TOKEN": "t", "THREADS_USER_ID": "1"}):
            return insights.Threads(opener=threads_opener(**numbers))

    def test_a_post_with_only_our_source_reply_has_no_replies(self):
        got = self.reader(views=2, likes=0, replies=1, reposts=0, quotes=0, shares=0).fetch(REAL)
        self.assertEqual((got["replies"], got["own_replies"]), (0, 1))

    def test_other_peoples_replies_stay(self):
        self.assertEqual(self.reader(views=90, replies=4).fetch(REAL)["replies"], 3)

    def test_a_post_whose_reply_failed_has_nothing_to_remove(self):
        failed = {"id": "x", "platforms": {"threads": {"id": "18000", "reply_error": "refused"}}}
        got = self.reader(views=90, replies=1).fetch(failed)
        self.assertEqual((got["replies"], got["own_replies"]), (1, 0))

    def test_a_read_that_says_zero_never_goes_negative(self):
        self.assertEqual(self.reader(views=90, replies=0).fetch(REAL)["replies"], 0)

    def test_numbers_without_a_replies_metric_are_left_alone(self):
        self.assertEqual(self.reader(views=90).fetch(REAL), {"views": 90})

    def test_old_stored_reads_are_corrected_once_and_new_ones_not_twice(self):
        legacy = {"views": 80, "replies": 1, "likes": 0}
        self.assertEqual(insights.clean(REAL, "threads", legacy)["replies"], 0)
        stored_clean = {"views": 80, "replies": 2, "own_replies": 1}
        self.assertIs(insights.clean(REAL, "threads", stored_clean), stored_clean)
        self.assertEqual(insights.clean(REAL, "bluesky", {"replies": 1})["replies"], 1)  # only Threads gets our reply
        self.assertIsNone(insights.clean(REAL, "threads", None))
        self.assertEqual(insights.clean({"id": "n"}, "threads", legacy), legacy)  # a post with no platforms at all

    def test_the_engagement_value_does_not_count_our_reply(self):
        p = post("a", hours_ago=60, platforms=REAL["platforms"], metrics={"threads": {"views": 100, "replies": 1, "reposts": 0, "quotes": 0, "shares": 0}})
        self.assertEqual(insights.usable(p, "threads", p["metrics"]["threads"]), 0.0)
        q = post("b", hours_ago=60, metrics={"threads": {"views": 100, "replies": 1}})  # a reply from somebody else
        self.assertEqual(insights.usable(q, "threads", q["metrics"]["threads"]), 0.01)

    def test_the_daily_table_counts_replies_per_post(self):
        day = "2026-12-01"
        a = post("a", platforms={"threads": {"id": "1", "at": day + "T10:00:00+00:00", "reply": {"id": "r"}}}, metrics={"threads": {"views": 5, "replies": 1}})
        b = post("b", platforms={"threads": {"id": "2", "at": day + "T11:00:00+00:00", "reply": {"id": "r"}}}, metrics={"threads": {"views": 5, "replies": 3}})
        c = post("c", platforms={"threads": {"id": "3", "at": day + "T12:00:00+00:00"}}, metrics={"threads": {"views": 5, "replies": 1}})
        with mock.patch.object(desk, "card_photo_less", lambda p: False):
            row = insights.day_table([a, b, c], {}, day, shorts_state={})["threads"]
        self.assertEqual(row["comments"], 0 + 2 + 1)


class FacebookFollowers(unittest.TestCase):
    def reader(self, answer):
        f = insights.Facebook.__new__(insights.Facebook)
        f.opener, f.token, f.page, f._resolved, f.base, f.notes = (lambda req, timeout=None, context=None: io.BytesIO(json.dumps(answer).encode()),
                                                                  "t", "1", True, "https://graph.example/v27.0", [])
        return f

    def test_followers_count_is_used(self):
        self.assertEqual(self.reader({"followers_count": 7, "fan_count": 9}).followers(), 7)

    def test_page_likes_stand_in_when_followers_read_zero(self):
        self.assertEqual(self.reader({"followers_count": 0, "fan_count": 12}).followers(), 12)

    def test_zero_everywhere_is_an_error_not_an_audience_of_none(self):
        for answer in ({"followers_count": 0, "fan_count": 0}, {}, {"followers_count": None}):
            with self.assertRaises(RuntimeError) as e:
                self.reader(answer).followers()
            self.assertIn("pages_read_engagement", str(e.exception))


class Refusal(Tmp):
    HINT = 'GET 1/insights: HTTP 400: {"error":{"message":"(#10) Application does not have permission for this action","code":10}}'

    def posts(self, n=11):
        for i in range(n):
            self.write_post(f"p{i}", status="published", media_id=str(i), published=(desk.now() - timedelta(hours=3)).isoformat(timespec="seconds"))

    def test_eleven_posts_are_one_error_with_the_refusal_flag(self):
        self.posts()
        c = FakeIG(fail=self.HINT)
        with redirect_stdout(io.StringIO()):
            report = insights.run({"instagram": lambda: insights.Instagram(client=c)})
        self.assertEqual(report["errors"]["instagram"]["count"], 1)
        self.assertTrue(report["errors"]["instagram"]["refused"])
        self.assertEqual(len(c.calls), 1)

    def test_the_weekly_summary_says_instagram_has_no_data(self):
        self.posts(3)
        with redirect_stdout(io.StringIO()):
            report = insights.run({"instagram": lambda: insights.Instagram(client=FakeIG(fail=self.HINT))})
        self.assertIn("**Instagram: no data.**", insights.summary_md(report))

    def test_the_daily_row_has_one_error_and_the_scope_note(self):
        self.posts()
        c = FakeIG(fail=self.HINT)
        with mock.patch.dict(os.environ, {"YT_API_KEY": "", "BUTTONDOWN_API_KEY": ""}), redirect_stdout(io.StringIO()):
            insights.daily({"instagram": lambda: insights.Instagram(client=c)}, f"{desk.now():%Y-%m-%d}")
        day = next(iter(json.loads((desk.STATE / "metrics.json").read_text())["days"].values()))
        self.assertEqual(day["errors"]["instagram"]["count"], 1)
        self.assertIn("instagram_manage_insights", day["notes"]["instagram"])
        self.assertNotIn("newsletter", day)  # no key: not measured, and not an error either
        self.assertNotIn("newsletter", day["errors"])

    def test_the_alarm_is_off_by_default_the_owner_does_not_need_insights(self):
        path = desk.STATE / "insights" / "checkpoints.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"posts": {}, "refused": {"at": "2026-12-02T06:46:54+00:00", "why": "x"}}))
        self.assertEqual(liveness.instagram_insights_refused(NOW), [])
        self.assertNotIn("token-instagram-insights", [k for k, _ in liveness.problems(NOW, [])])

    @mock.patch.dict(desk.CONFIG, {"instagram_insights_alarm": True})
    def test_the_alarm_is_one_line_naming_the_scope_until_a_read_succeeds(self):
        path = desk.STATE / "insights" / "checkpoints.json"
        self.assertEqual(liveness.instagram_insights_refused(NOW), [])
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"posts": {}, "refused": {"at": "2026-12-02T06:46:54+00:00", "why": "x"}}))
        got = liveness.instagram_insights_refused(NOW + timedelta(days=9))  # a stale stamp still stands: nothing cleared it
        self.assertEqual([k for k, _ in got], ["token-instagram-insights"])
        self.assertIn("instagram_manage_insights", got[0][1])
        self.assertIn("2 Dec 06:46 UTC", got[0][1])
        self.assertNotIn("\n", got[0][1])
        from aidaily import fixer
        self.assertEqual(fixer.code_problems(got), [])  # a permission to grant is for the owner: the model never gets it
        self.assertIn("token-instagram-insights", [k for k, _ in liveness.problems(NOW, [])])
        path.write_text(json.dumps({"posts": {}}))
        self.assertEqual(liveness.instagram_insights_refused(NOW), [])


class YouTubeReads(Tmp):
    """2026-12-01: YT_API_KEY answered "API key not valid" and the subscriber count was never tried."""
    class Src:
        def __init__(self, videos=None, followers=None):
            self._v, self._f = videos, followers

        def videos(self, ids):
            if isinstance(self._v, Exception):
                raise self._v
            return self._v or {}

        def followers(self):
            if isinstance(self._f, Exception):
                raise self._f
            return self._f

    def run_(self, **kw):
        (desk.STATE).mkdir(parents=True, exist_ok=True)
        (desk.STATE / "shorts.json").write_text(json.dumps({"attempted": {"a": {"video_id": "v1", "at": "2026-12-01T10:00:00+00:00"}}}))
        # the feed fallback has its own tests (test_insights.YouTubeFeedViews): here it finds nothing
        feed = SimpleNamespace(videos=lambda: {})
        return insights.youtube_stats({"youtube": lambda: self.Src(**kw), "youtube_feed": lambda: feed})

    def test_both_reads_fine(self):
        self.assertEqual(self.run_(videos={"v1": {"views": 3}}, followers=9),
                         ({"v1": {"views": 3, "source": "api"}}, {"followers": 9, "source": "api"}))

    def test_a_failing_video_read_does_not_hide_the_subscriber_count(self):
        out, extra = self.run_(videos=RuntimeError("quota"), followers=9)
        self.assertEqual((out, extra["followers"], extra["youtube"]["first"]), ({}, 9, "quota"))

    def test_a_failing_subscriber_read_keeps_the_videos(self):
        out, extra = self.run_(videos={"v1": {"views": 3}}, followers=RuntimeError("API key not valid"))
        self.assertEqual(out, {"v1": {"views": 3, "source": "api"}})
        self.assertNotIn("followers", extra)
        self.assertIn("API key not valid", extra["youtube"]["first"])

    def test_the_daily_row_has_the_count_and_the_error_when_only_one_read_fails(self):
        self.run_()  # writes shorts.json
        with mock.patch.object(insights, "youtube_stats", lambda: ({}, {"followers": 9, "youtube": {"count": 1, "first": "quota"}})), \
                mock.patch.dict(os.environ, {"BUTTONDOWN_API_KEY": ""}), redirect_stdout(io.StringIO()):
            insights.daily({}, "2026-12-02")
        row = json.loads((desk.STATE / "metrics.json").read_text())["days"]["2026-12-02"]
        self.assertEqual(row["platforms"]["youtube"]["followers"], 9)
        self.assertEqual(row["errors"]["youtube"]["first"], "quota")


class NewsletterDaily(Tmp):
    def test_the_daily_row_records_the_list_size_when_the_key_is_there(self):
        with mock.patch.dict(os.environ, {"YT_API_KEY": "", "BUTTONDOWN_API_KEY": "k"}), \
                mock.patch("aidaily.newsletter.subscriber_counts", return_value={"subscribers": 12, "pending": 3}), redirect_stdout(io.StringIO()):
            insights.daily({}, "2026-12-02")
        row = json.loads((desk.STATE / "metrics.json").read_text())["days"]["2026-12-02"]
        self.assertEqual(row["newsletter"], {"subscribers": 12, "pending": 3})

    def test_a_failed_read_is_an_error_row_not_a_zero(self):
        with mock.patch.dict(os.environ, {"YT_API_KEY": "", "BUTTONDOWN_API_KEY": "k"}), \
                mock.patch("aidaily.newsletter.subscriber_counts", side_effect=RuntimeError("buttondown: HTTP 401 k")), redirect_stdout(io.StringIO()):
            insights.daily({}, "2026-12-02")
        row = json.loads((desk.STATE / "metrics.json").read_text())["days"]["2026-12-02"]
        self.assertNotIn("newsletter", row)
        self.assertIn("HTTP 401", row["errors"]["newsletter"]["first"])
        self.assertNotIn(" k", row["errors"]["newsletter"]["first"].replace("HTTP 401 <secret>", ""))


class ThinData(Tmp):
    """state/weights.json held statement 0.938 and news 0.967 from five and six posts (written 2026-11-30 under MIN_N=5)."""
    def setUp(self):
        super().setUp()
        desk.STATE.mkdir(parents=True, exist_ok=True)

    def report(self, **category):
        d = desk.STATE / "insights"
        d.mkdir(parents=True, exist_ok=True)
        (d / "2026-W49.json").write_text(json.dumps({"all": {"category": {c: {"n": n, "lift": 0.9} for c, n in category.items()}}}))
        (desk.STATE / "weights.json").write_text(json.dumps({"statement": 0.938, "news": 0.967}))

    def test_weights_built_on_thin_groups_do_not_steer_the_ranking(self):
        self.report(statement=6, news=5)
        self.assertEqual(insights.trusted_weights(), {})

    def test_a_group_with_30_posts_keeps_its_weight(self):
        self.report(statement=30, news=29)
        self.assertEqual(insights.trusted_weights(), {"statement": 0.938})

    def test_no_report_and_no_file_mean_no_weights(self):
        self.assertEqual(insights.trusted_weights(), {})
        (desk.STATE / "weights.json").write_text(json.dumps({"statement": 0.938}))
        self.assertEqual(insights.trusted_weights(), {})  # a weight with no report behind it is not trusted

    def test_queue_hands_pick_only_the_trusted_weights(self):
        self.report(statement=6, news=5)
        day = desk.QUEUE.parent / "day"
        (day / "pack").mkdir(parents=True)
        (day / "pack" / "manifest.json").write_text("[]")
        seen = []
        with mock.patch.object(desk, "pick", lambda manifest, stories, w: seen.append(dict(w)) or []), redirect_stdout(io.StringIO()):
            desk.queue(day, render=False)
        self.assertEqual(seen, [{}])  # the file holds two weights, both from fewer than 30 posts

    def test_a_weekly_run_rewrites_the_file_without_the_thin_weights(self):
        self.report(statement=6, news=5)
        with redirect_stdout(io.StringIO()):
            insights.run({})
        self.assertEqual(json.loads((desk.STATE / "weights.json").read_text()), {})

    def test_tables_say_insufficient_data_under_30_posts(self):
        self.assertEqual(insights.lift_text({"n": 30, "lift": 1.234}), "1.23")
        self.assertIn("insufficient data", insights.lift_text({"n": 29, "lift": 1.9}))
        report = {"week": "2026-W49", "window_days": 30, "posts": 5, "measured": 5, "followers": {}, "signals": [], "missing": {},
                  "all": {"category": {"news": {"n": 5, "lift": 0.967}, "data": {"n": 31, "lift": 1.1}}},
                  "weights": {"before": {}, "after": {}}, "learned": {"after": {}},
                  "pace": {"start": "2026-11-30", "by_platform": {"threads": {"before": {"n": 4, "median": 3.0}, "after": {"n": 40, "median": 2.0}}}}}
        text = insights.summary_md(report)
        self.assertIn("| category | news | 5 | insufficient data (under 30 posts) |", text)
        self.assertIn("| category | data | 31 | 1.10 |", text)
        self.assertIn("none yet (fewer than 30 posts per group)", text)
        self.assertIn("| threads | 4, insufficient data | 40, 2 |", text)


# ------------------------------------------------------------------ the scorecard's measuring functions

def ctx(root, posts=(), now=NOW, live=False):
    return SimpleNamespace(posts=list(posts), root=Path(root), now=now, live=live)


class Scorecard(unittest.TestCase):
    def setUp(self):
        import tempfile
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        (self.root / "state" / "insights").mkdir(parents=True)

    def write(self, rel, data):
        (self.root / rel).write_text(json.dumps(data))

    def test_10b_needs_six_counts_no_facebook_zero_and_no_error(self):
        full = {n: {"followers": 5} for n in J.PLATFORMS}
        self.write("state/metrics.json", {"days": {"2026-12-01": {"platforms": full}}})
        self.assertTrue(J.check_10b(ctx(self.root))[0])
        bad = {**full, "facebook": {"followers": 0}, "youtube": {"followers": None}}
        self.write("state/metrics.json", {"days": {"2026-12-01": {"platforms": bad, "errors": {"instagram": {"first": "refused"}}}}})
        met, ev = J.check_10b(ctx(self.root))
        self.assertFalse(met)
        for word in ("facebook followers 0", "youtube followers null", "instagram error"):
            self.assertIn(word, ev)
        self.assertFalse(J.check_10b(ctx(self.root / "state"))[0])  # no metrics file at all

    def test_10a_counts_posts_older_than_48_hours_with_a_reach_number(self):
        mk = lambda i, h, reach: {"id": str(i), "status": "published", "media_id": "m", "published": (NOW - timedelta(hours=h)).isoformat(),  # noqa: E731
                                  "metrics": {"instagram": {"reach": reach}} if reach is not None else {}}
        eight = [mk(i, 60, 100) for i in range(8)] + [mk(8, 60, None), mk(9, 60, None), mk(10, 5, None)]  # the fresh one is not counted
        met, ev = J.check_10a(ctx(self.root, eight))
        self.assertFalse(met)
        self.assertIn("8 of 10", ev)
        nine = eight[:8] + [mk(8, 60, 100), mk(9, 60, None), mk(10, 5, None)]
        self.assertTrue(J.check_10a(ctx(self.root, nine))[0])  # 9 of 10 is 90%: the line
        self.write("state/insights/checkpoints.json", {"refused": {"at": "2026-12-02T06:46:54+00:00"}})
        self.assertFalse(J.check_10a(ctx(self.root, nine))[0])
        self.assertFalse(J.check_10a(ctx(self.root, []))[0])  # nothing to measure is not met

    def test_10c_counts_unattended_weekday_sends_and_daily_subscriber_rows(self):
        bot = {"event": "workflow_dispatch", "actor": "github-actions[bot]"}
        days = ["2026-11-26", "2026-11-27", "2026-11-30", "2026-12-01", "2026-12-02"]  # Thu, Fri, Mon, Tue, Wed
        hist = [{"date": d, "status": "sent", "at": f"{d}T17:3{i}:00+00:00", "trigger": bot} for i, d in enumerate(days[:-1])]
        state = {"date": days[-1], "status": "sent", "at": f"{days[-1]}T17:34:00+00:00", "trigger": bot, "history": hist,
                 "subscribers": {(datetime(2026, 12, 3).date() - timedelta(days=i)).isoformat(): {"subscribers": 1} for i in range(1, 8)}}
        self.write("state/newsletter.json", state)
        met, ev = J.check_10c(ctx(self.root, now=datetime(2026, 12, 3, 9, tzinfo=timezone.utc)))
        self.assertTrue(met, ev)
        # a person's dispatch, a send before 17:25 and a missing weekday each break the run
        for mutate in (lambda e: e.update(trigger={"event": "workflow_dispatch", "actor": "Keremozdemirra"}),
                       lambda e: e.update(at=f"{e['date']}T13:40:56+00:00"),
                       lambda e: e.update(trigger={})):
            broken = json.loads(json.dumps(state))
            mutate(broken["history"][1])  # Friday
            self.write("state/newsletter.json", broken)
            self.assertFalse(J.check_10c(ctx(self.root, now=datetime(2026, 12, 3, 9, tzinfo=timezone.utc)))[0])
        self.write("state/newsletter.json", {**state, "subscribers": {}})
        met, ev = J.check_10c(ctx(self.root, now=datetime(2026, 12, 3, 9, tzinfo=timezone.utc)))
        self.assertFalse(met)
        self.assertIn("subscriber count missing", ev)

    def test_streak_treats_friday_and_monday_as_consecutive_and_skips_nothing_else(self):
        self.assertEqual(J.streak({"2026-11-26", "2026-11-27", "2026-11-30", "2026-12-01"}), 4)
        self.assertEqual(J.streak({"2026-11-26", "2026-11-30"}), 1)  # Friday's missing
        self.assertEqual(J.streak(set()), 0)

    def test_the_cron_counts_as_unattended_and_a_saturday_never_does(self):
        e = {"date": "2026-12-01", "at": "2026-12-01T17:31:00+00:00", "trigger": {"event": "schedule", "actor": "x"}}
        self.assertTrue(J.unattended(e))
        sat = {"date": "2026-11-28", "at": "2026-11-28T17:31:00+00:00", "trigger": {"event": "schedule"}}
        self.assertFalse(J.unattended(sat))

    def test_10e_is_met_by_the_guards_and_names_the_stale_weights(self):
        self.write("state/weights.json", {"statement": 0.938})
        self.write("state/insights/2026-W49.json", {"all": {"category": {"statement": {"n": 6, "lift": 0.9}}}})
        met, ev = J.check_10e(ctx(self.root, [REAL]))
        self.assertTrue(met, ev)
        self.assertIn("statement", ev)

    def test_4d_flags_a_cap_overrun_and_an_empty_slot_and_passes_a_full_week(self):
        cfg = {"platform_slots_utc": {"bluesky": [8, 12]}, "platform_daily_max": {"bluesky": 2}}
        self.write("desk.json", cfg)
        now = datetime(2026, 12, 8, 6, tzinfo=timezone.utc)  # the 7 complete days are 1-7 Dec
        sends = lambda times: [{"id": f"b{i}", "platforms": {"bluesky": {"id": "x", "at": t}}} for i, t in enumerate(times)]  # noqa: E731
        full = [f"2026-12-0{d}T{h}:05:00+00:00" for d in range(1, 8) for h in ("08", "12")]
        met, ev = J.check_4d(ctx(self.root, sends(full), now))
        self.assertTrue(met, ev)
        late = [t if "T12" not in t or "12-03" not in t else "2026-12-03T13:45:00+00:00" for t in full]  # 105 minutes after the slot
        met, ev = J.check_4d(ctx(self.root, sends(late), now))
        self.assertFalse(met)
        self.assertIn("bluesky 03 Dec 12:00 empty", ev)
        met, ev = J.check_4d(ctx(self.root, sends(full + ["2026-12-04T09:00:00+00:00"]), now))
        self.assertFalse(met)
        self.assertIn("bluesky 04 Dec sent 3 over its 2", ev)
        self.assertFalse(J.check_4d(ctx(self.root, [], now))[0])  # nothing sent at all

    def test_4d_reads_instagram_from_published_feed_posts_only(self):
        self.write("desk.json", {"platform_slots_utc": {"instagram": [7]}, "instagram_feed_daily_max": 1})
        now = datetime(2026, 12, 8, 6, tzinfo=timezone.utc)
        feed = [{"id": f"i{d}", "status": "published", "media_id": "m", "published": f"2026-12-0{d}T07:12:00+00:00"} for d in range(1, 8)]
        story = {"id": "s", "status": "published", "media_id": "m", "kind": "story", "published": "2026-12-04T07:20:00+00:00"}
        self.assertTrue(J.check_4d(ctx(self.root, feed + [story], now))[0])  # a story is not a feed post and takes no cap

    def markets(self, **over):
        r = {"USD": 1.0907, "JPY": 174.37, "GBP": 0.83543, "CNY": 7.2692}
        series = {"eurusd": [["2026-11-30", 1.0894], ["2026-12-01", r["USD"]]], "usdjpy": [["2026-11-30", 159.64], ["2026-12-01", r["JPY"] / r["USD"]]],
                  "gbpusd": [["2026-11-30", 1.3049], ["2026-12-01", r["USD"] / r["GBP"]]], "usdcny": [["2026-11-30", 6.66], ["2026-12-01", r["CNY"] / r["USD"]]],
                  "ust10": [["2026-11-27", 4.94], ["2026-11-30", 4.93]], "ust2": [["2026-11-27", 4.69], ["2026-11-30", 4.74]]}
        m = {"series": series, "fx": {"date": "2026-12-01", "rates": r}, "curve": [{"date": "2026-11-30", "10YEAR": 4.93, "2YEAR": 4.74}], "ust": []}
        m.update(over)
        return m

    def close(self, text):
        return {"id": "2026-12-01-data", "kind": "data", "caption": "Markets close, 1 Dec 2026\n\nCurrencies\n" + text}

    def test_1g_agrees_when_stored_sources_series_and_posts_match(self):
        self.write("state/markets.json", self.markets())
        post_ = self.close("EUR/USD: 1.0907 (1 Dec), ▲ 0.0013 (0.1%)\nUSD/JPY: 159.87 (1 Dec), ▲ 0.23 (0.1%)\nUS 10-year: 4.93% (30 Nov), ▼ 0.01")
        met, ev = J.check_1g(ctx(self.root, [post_]))
        self.assertTrue(met, ev)

    def test_1g_names_a_printed_value_a_move_a_raw_rate_and_a_yield_that_disagree(self):
        bad = self.markets(fx={"date": "2026-12-01", "rates": {"USD": 1.0907, "JPY": 170.0, "GBP": 0.83543, "CNY": 7.2692}},
                           curve=[{"date": "2026-11-30", "10YEAR": 4.80, "2YEAR": 4.74}])
        self.write("state/markets.json", bad)
        post_ = self.close("EUR/USD: 1.0957 (1 Dec), ▲ 0.0099 (0.1%)")
        met, ev = J.check_1g(ctx(self.root, [post_]))
        self.assertFalse(met)
        for word in ("usdjpy 2026-12-01", "ust10 2026-11-30", "printed 1.0957", "printed move 0.0099"):
            self.assertIn(word, ev)

    def test_1g_with_no_series_proves_nothing(self):
        self.write("state/markets.json", {})
        self.assertFalse(J.check_1g(ctx(self.root))[0])

    def test_the_real_records_run_in_seconds_and_keep_their_evidence_short(self):
        # the checks are read-only over the repo's own files; this also guards against a check that touches the network offline
        import time
        t = time.time()
        for fn in J.CHECKS.values():
            met, ev = fn(ctx(ROOT, [], NOW))
            self.assertIsInstance(met, bool)
            self.assertLess(len(ev), 900)
        self.assertLess(time.time() - t, 20)


if __name__ == "__main__":
    unittest.main()
