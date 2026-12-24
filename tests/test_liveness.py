"""Silence alarms (liveness.py): a platform, the stories or the Shorts quiet for too long inside the day, one headline
sent twice, a token date close, and that status.problems() carries them to the health issue."""
import json
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

from aidaily import desk, liveness, status
from tests.busyslots import BUSY

T = datetime(2026, 11, 27, 15, 0, tzinfo=timezone.utc)


def ago(**kw):
    return (T - timedelta(**kw)).isoformat(timespec="seconds")


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.n = 0
        cfg = {**desk.CONFIG, **BUSY, "platforms": {"threads": True, "bluesky": True, "telegram": True, "facebook": True},
               "growth": {**desk.CONFIG.get("growth", {}), "shorts": True}, "token_expiry": {}}
        for p in (mock.patch.object(desk, "QUEUE", root / "queue"), mock.patch.object(desk, "STATE", root / "state"),
                  mock.patch.object(desk, "PAUSED", root / "PAUSED"), mock.patch.object(desk, "HERE", root),
                  mock.patch.object(desk, "now", lambda: T), mock.patch.object(desk, "CONFIG", cfg)):
            p.start()
            self.addCleanup(p.stop)
        self.addCleanup(self.tmp.cleanup)

    def post(self, headline=None, **kw):
        self.n += 1
        p = {"id": f"p{self.n}", "created": ago(hours=30), "status": "web", "headlines": [headline or f"Story number {self.n}"]}
        if "published" in kw:
            p.update(status="published", media_id="1")
        p.update(kw)
        path = desk.QUEUE / p["id"] / "post.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(p))
        return p

    def sent(self, name, **ago_kw):
        return self.post(platforms={name: {"id": "x", "at": ago(**ago_kw)}})

    def keys(self, fn, *a):
        return [k for k, _ in fn([p for p, _ in desk.posts()], *a)]


class Platforms(Base):
    def test_a_platform_quiet_past_its_limit_is_named(self):
        self.sent("threads", hours=5)
        self.sent("bluesky", hours=1)
        self.assertEqual(self.keys(liveness.silent_platforms, T), ["silent-threads"])

    def test_facebook_follows_its_plan_not_a_gap(self):
        """Since 1 Dec 2026 the Page sends its facebook_daily_min posts by early afternoon (11:13 and 12:53) and then only
        news scoring 12 or more: an 8-hour gap limit would have alarmed every evening at about 21:00."""
        cfg = {"facebook_daily_min": 2, "facebook_floor_hours": [10, 10]}
        with mock.patch.dict(desk.CONFIG, cfg):
            self.sent("facebook", hours=4)   # 11:00 today
            self.sent("facebook", hours=2)   # 13:00 today
            self.assertEqual(self.keys(liveness.silent_platforms, T.replace(hour=21, minute=30)), [])
            for p in desk.QUEUE.glob("*/post.json"):
                p.unlink()
            self.sent("facebook", hours=4)   # one of its two
            self.assertEqual(self.keys(liveness.silent_platforms, T.replace(hour=13)), [])  # not due yet
            got = dict(liveness.silent_platforms([p for p, _ in desk.posts()], T))  # 15:00
            self.assertIn("1 of its 2", got["silent-facebook"])

    def test_a_stall_stays_named_through_the_night(self):
        """30 Nov 2026 22:42: "all clear, issue closed" while Instagram had sent nothing since 10:32; it was named again
        the next morning as if it were new."""
        self.post(published=T.replace(hour=10, minute=32).isoformat(timespec="seconds"))
        night = T + timedelta(hours=9)  # 00:00 the next day
        self.assertEqual(self.keys(liveness.silent_platforms, night), ["silent-instagram"])
        self.assertEqual(self.keys(liveness.silent_platforms, night.replace(hour=4)), ["silent-instagram"])

    def test_instagram_feed_posts_count_as_instagram_sends(self):
        self.post(published=ago(hours=5))
        self.assertEqual(self.keys(liveness.silent_platforms, T), ["silent-instagram"])
        self.post(published=ago(minutes=30))
        self.assertEqual(self.keys(liveness.silent_platforms, T), [])

    def test_the_night_never_alarms(self):
        self.sent("threads", hours=20)
        night = T.replace(hour=3)
        self.assertEqual(self.keys(liveness.silent_platforms, night), [])

    def test_the_morning_counts_from_the_window_start_not_from_last_night(self):
        self.sent("threads", hours=15)  # 00:00
        self.assertEqual(self.keys(liveness.silent_platforms, T.replace(hour=9)), [])
        self.assertEqual(self.keys(liveness.silent_platforms, T.replace(hour=12, minute=45)), ["silent-threads"])

    def test_few_slots_are_not_silence(self):
        with mock.patch.dict(desk.CONFIG, {"platform_slots_utc": {"instagram": [12, 15, 17], "threads": [15, 18]}}):
            self.assertEqual(liveness.slot_silence("instagram"), 10.5)  # 17:00-22:00, 08:00-12:00, and the hour and a half
            self.post(published=(T - timedelta(days=1)).replace(hour=17, minute=10).isoformat(timespec="seconds"))
            self.post(platforms={"threads": {"id": "x", "at": (T - timedelta(days=1)).replace(hour=18, minute=5).isoformat()}})
            self.assertEqual(self.keys(liveness.silent_platforms, T.replace(hour=12, minute=30)), [])
            self.assertEqual(self.keys(liveness.silent_platforms, T.replace(hour=17)), ["silent-instagram", "silent-threads"])

    def test_a_stall_that_spans_the_night_alarms_at_the_window_start(self):
        # 1 Dec: Instagram's last feed post was 30 Nov 10:32; the old count restarted at 08:00 and saw one hour at 09:00
        self.post(published=(T - timedelta(days=1)).replace(hour=10, minute=32).isoformat(timespec="seconds"))
        morning = T.replace(hour=8, minute=5)
        self.assertEqual(self.keys(liveness.silent_platforms, morning), ["silent-instagram"])
        msg = dict(liveness.silent_platforms([p for p, _ in desk.posts()], morning))["silent-instagram"]
        self.assertIn("for 12 hours", msg)  # 10:32-22:00 yesterday plus 08:00-08:05 today; the night is not counted

    def test_an_evening_send_carries_its_quiet_hours_into_the_morning(self):
        self.sent("threads", hours=15, minutes=30)  # 23:30 the night before: no day hours yet
        self.assertEqual(self.keys(liveness.silent_platforms, T.replace(hour=10)), [])
        self.sent("bluesky", hours=19)  # 20:00 yesterday: 2 h before 22:00, so 08:00 + 2.5 h is past the 4.5-hour limit
        self.assertEqual(self.keys(liveness.silent_platforms, T.replace(hour=10, minute=31)), ["silent-bluesky"])

    def test_a_platform_dead_for_a_week_is_not_this_alarm(self):
        self.sent("threads", days=8)
        self.assertEqual(self.keys(liveness.silent_platforms, T), [])

    def test_a_cooldown_explains_the_silence_until_twice_the_limit(self):
        self.sent("telegram", hours=6, minutes=30)  # 08:30
        desk._save(desk.STATE / "cooldown-telegram.json", {"until": (T + timedelta(hours=1)).isoformat(), "error": "rate"})
        self.assertEqual(self.keys(liveness.silent_platforms, T), [])  # 6.5 h, limit 4.5
        self.assertEqual(self.keys(liveness.silent_platforms, T.replace(hour=18)), ["silent-telegram"])

    def test_a_platform_switched_off_is_not_watched(self):
        self.sent("threads", hours=6)
        with mock.patch.dict(desk.CONFIG["platforms"], {"threads": False}):
            self.assertEqual(self.keys(liveness.silent_platforms, T), [])


class Stories(Base):
    def story(self, **kw):
        return self.post(kind="story", **kw)

    def test_no_story_for_over_three_hours_is_named(self):
        self.story(published=ago(hours=4))
        self.assertEqual(self.keys(liveness.silent_stories, T), ["silent-ig-stories"])

    def test_a_story_after_the_latest_planned_slot_is_fine(self):
        self.story(published=ago(minutes=20))
        self.assertEqual(self.keys(liveness.silent_stories, T), [])

    def test_a_planned_long_gap_is_not_an_alarm(self):
        # Monday: no follow slot, so 16:00 (today) to 19:30 (top5) is a planned gap of 3.5 h or more
        monday = datetime(2026, 11, 30, 19, 35, tzinfo=timezone.utc)
        self.story(published=monday.replace(hour=16, minute=11).isoformat())
        self.assertEqual(self.keys(liveness.silent_stories, monday), [])

    def test_a_missed_slot_is_named_after_its_grace(self):
        monday = datetime(2026, 11, 30, 20, 45, tzinfo=timezone.utc)  # top5 19:30 +-15, grace 45 min: due by 20:30
        self.story(published=monday.replace(hour=16, minute=11).isoformat())
        self.assertEqual(self.keys(liveness.silent_stories, monday), ["silent-ig-stories"])
        self.story(published=monday.replace(hour=20, minute=10).isoformat())
        self.assertEqual(self.keys(liveness.silent_stories, monday), [])

    def test_instagram_and_page_stories_are_watched_apart(self):
        """One "stories" key hid a stall on one app while the other kept posting."""
        self.story(published=ago(hours=9), fb_story={"id": "f", "at": ago(hours=1)})
        self.assertEqual(self.keys(liveness.silent_stories, T), ["silent-ig-stories"])
        self.story(published=ago(minutes=30))
        self.assertEqual(self.keys(liveness.silent_stories, T), [])
        for f in desk.QUEUE.glob("*/post.json"):
            f.unlink()
        self.story(published=ago(minutes=10), fb_story={"id": "g", "at": ago(hours=6)})
        with mock.patch.object(desk, "fb_stories_on", return_value=True):
            self.assertEqual(self.keys(liveness.silent_stories, T), ["silent-fb-stories"])

    def test_a_missed_story_slot_stays_named_through_the_night(self):
        monday = datetime(2026, 11, 30, 23, 30, tzinfo=timezone.utc)
        self.story(published=monday.replace(hour=16, minute=11).isoformat())  # top5 (19:30) and markets (22:00) missed
        self.assertEqual(self.keys(liveness.silent_stories, monday), ["silent-ig-stories"])
        self.assertEqual(self.keys(liveness.silent_stories, monday + timedelta(hours=5)), ["silent-ig-stories"])

    def test_no_alarm_before_the_first_slots_or_when_stories_were_never_made(self):
        self.story(published=ago(hours=12))
        self.assertEqual(self.keys(liveness.silent_stories, T.replace(hour=7)), [])

    def test_no_stories_this_week_is_not_this_alarm(self):
        self.story(published=ago(days=9))
        self.assertEqual(self.keys(liveness.silent_stories, T), [])


class Newsletter(Base):
    """newsletter.yml ran on a cron GitHub almost never fires for this repo; a weekday without the email was silent."""
    def test_a_weekday_without_the_email_is_named_from_1830_until_morning(self):
        tue = datetime(2026, 12, 1, 18, 29, tzinfo=timezone.utc)
        with mock.patch.dict(desk.CONFIG["growth"], {"newsletter": True}):
            self.assertEqual(liveness.newsletter_missed(tue), [])
            got = liveness.newsletter_missed(tue.replace(minute=31))
            self.assertEqual([k for k, _ in got], ["newsletter-missed"])
            self.assertEqual([k for k, _ in liveness.newsletter_missed(tue + timedelta(hours=10))], ["newsletter-missed"])
            desk._save(desk.STATE / "newsletter.json", {"date": "2026-12-01", "id": "em_1", "status": "sent", "at": "2026-12-01T17:31:00+00:00"})
            self.assertEqual(liveness.newsletter_missed(tue.replace(minute=31)), [])
            sat = datetime(2026, 12, 5, 20, 0, tzinfo=timezone.utc)
            self.assertEqual(liveness.newsletter_missed(sat), [])
        with mock.patch.dict(desk.CONFIG["growth"], {"newsletter": False}):
            self.assertEqual(liveness.newsletter_missed(datetime(2026, 12, 2, 20, 0, tzinfo=timezone.utc)), [])

    def test_an_email_created_but_not_read_back_as_sent_is_named_after_an_hour(self):
        """state/newsletter.json sat at about_to_send for a day (2026-12-01): created is not delivered."""
        tue = datetime(2026, 12, 1, 18, 40, tzinfo=timezone.utc)
        with mock.patch.dict(desk.CONFIG["growth"], {"newsletter": True}):
            desk._save(desk.STATE / "newsletter.json", {"date": "2026-12-01", "id": "em_1", "status": "about_to_send", "at": "2026-12-01T18:10:00+00:00"})
            self.assertEqual(liveness.newsletter_missed(tue), [])  # 30 minutes: Buttondown's "within a few minutes"
            (k, msg), = liveness.newsletter_missed(tue + timedelta(hours=1))
            self.assertEqual(k, "newsletter-unconfirmed")
            self.assertIn("about_to_send", msg)
            desk._save(desk.STATE / "newsletter.json", {"date": "2026-12-01", "id": "em_1", "status": "errored", "at": "2026-12-01T18:10:00+00:00"})
            self.assertEqual([k for k, _ in liveness.newsletter_missed(tue + timedelta(hours=1))], ["newsletter-unconfirmed"])
            desk._save(desk.STATE / "newsletter.json", {"date": "2026-12-01", "id": "em_1", "status": "in_flight", "error": "buttondown status errored after the send"})
            self.assertEqual([k for k, _ in liveness.newsletter_missed(tue)], ["newsletter-missed"])

    def test_a_quiet_day_is_not_a_missed_email_and_an_unanswered_send_says_so(self):
        fri = datetime(2026, 12, 25, 18, 40, tzinfo=timezone.utc)  # Christmas: a weekday with too few stories
        with mock.patch.dict(desk.CONFIG["growth"], {"newsletter": True}):
            desk._save(desk.STATE / "newsletter.json", {"date": "2026-12-25", "quiet": "2 stories, fewer than 5"})
            self.assertEqual(liveness.newsletter_missed(fri), [])
            # marked before the call, killed mid-call: it may have gone out, so the alarm says to look before a resend
            desk._save(desk.STATE / "newsletter.json", {"date": "2026-12-25", "attempted": "2026-12-25T17:31:04+00:00"})
            (_, msg), = liveness.newsletter_missed(fri)
            self.assertIn("attempted at 17:31 UTC", msg)


class Shorts(Base):
    def shorts(self, **at):
        desk._save(desk.STATE / "shorts.json", {"attempted": {k: {"at": v} for k, v in at.items()}})

    def test_no_short_by_two_pm_is_named(self):
        self.shorts(a=ago(hours=24))
        self.assertEqual([k for k, _ in liveness.silent_shorts(T)], ["silent-shorts"])

    def test_a_short_today_is_fine(self):
        self.shorts(a=ago(hours=24), b=ago(hours=2))
        self.assertEqual(liveness.silent_shorts(T), [])

    def test_before_two_pm_is_fine(self):
        self.shorts(a=ago(hours=24))
        self.assertEqual(liveness.silent_shorts(T.replace(hour=13)), [])

    def test_switched_off_or_never_uploaded_this_week_is_fine(self):
        self.shorts(a=ago(days=9))
        self.assertEqual(liveness.silent_shorts(T), [])
        self.shorts(a=ago(hours=24))
        with mock.patch.dict(desk.CONFIG["growth"], {"shorts": False}):
            self.assertEqual(liveness.silent_shorts(T), [])

    def test_the_last_build_error_is_in_the_message_without_control_characters(self):
        desk._save(desk.STATE / "shorts.json", {"attempted": {"a": {"at": ago(hours=24)}}, "build_date": "2026-11-27",
                                                "build_error": "k: no footage\x00"})
        self.assertIn("no footage", liveness.silent_shorts(T)[0][1])


class Duplicates(Base):
    def test_one_headline_twice_on_one_platform_is_named(self):
        self.post("Lab ships a model", platforms={"threads": {"id": "1", "at": ago(hours=5)}}, published=ago(hours=60))
        self.post("Lab ships a model!", platforms={"threads": {"id": "2", "at": ago(hours=2)}}, published=ago(hours=60))
        self.assertEqual(self.keys(liveness.duplicates, T), ["dup-threads"])

    def test_one_headline_on_two_platforms_is_a_crosspost(self):
        self.post("Lab ships a model", platforms={"threads": {"id": "1", "at": ago(hours=5)}, "bluesky": {"id": "2", "at": ago(hours=5)}})
        self.assertEqual(self.keys(liveness.duplicates, T), [])

    def test_two_instagram_posts_with_one_headline_are_named(self):
        self.post("Lab ships a model", published=ago(hours=5))
        self.post("Lab ships a model", published=ago(hours=3))
        self.assertEqual(self.keys(liveness.duplicates, T), ["dup-instagram"])

    def test_stories_and_data_posts_repeat_by_design(self):
        self.post("Last 12 hours", kind="story", published=ago(hours=5))
        self.post("Last 12 hours", kind="story", published=ago(hours=3))
        self.post("Markets close", kind="data", published=ago(hours=5))
        self.post("Markets close", kind="data", published=ago(hours=3))
        self.assertEqual(self.keys(liveness.duplicates, T), [])

    def test_a_repeat_older_than_two_days_is_history(self):
        self.post("Lab ships a model", published=ago(days=3))
        self.post("Lab ships a model", published=ago(hours=3))
        self.assertEqual(self.keys(liveness.duplicates, T), [])


class Tokens(Base):
    def test_a_date_inside_two_weeks_or_past_is_named(self):
        with mock.patch.dict(desk.CONFIG, {"token_expiry": {"threads": "2026-12-05", "facebook": "2027-01-25", "x": "2026-11-01"}}):
            got = dict(liveness.token_dates(T.date()))
        self.assertEqual(sorted(got), ["token-threads", "token-x"])
        self.assertIn("8 days", got["token-threads"])
        self.assertIn("expired", got["token-x"])

    def test_instagram_warns_fourteen_days_ahead_and_never_is_silent(self):
        day = lambda n: f"{T.date() + desk.timedelta(days=n):%Y-%m-%d}"  # noqa: E731
        with mock.patch.dict(desk.CONFIG, {"token_expiry": {"instagram": day(15)}}):
            self.assertEqual(liveness.token_dates(T.date()), [])
        with mock.patch.dict(desk.CONFIG, {"token_expiry": {"instagram": day(14)}}):
            self.assertEqual([k for k, _ in liveness.token_dates(T.date())], ["token-instagram"])
        with mock.patch.dict(desk.CONFIG, {"token_expiry": {"instagram": "never"}}):
            self.assertEqual(liveness.token_dates(T.date()), [])

    def test_a_date_that_is_not_a_date_is_named_not_raised(self):
        with mock.patch.dict(desk.CONFIG, {"token_expiry": {"threads": "soon"}}):
            self.assertEqual([k for k, _ in liveness.token_dates(T.date())], ["token-threads"])


class Withdrawn(Base):
    def corrections(self, *ids):
        (desk.HERE / "corrections.json").write_text(json.dumps(
            [{"id": i, "time": "2026-11-27T10:00:00+00:00", "right": "Wrong.", "withdrawn": True} for i in ids]
            + [{"id": "p-fixed", "time": "2026-11-27T10:00:00+00:00", "wrong": "a", "right": "b"}]))

    def test_a_withdrawn_article_leaves_every_selector_through_posts(self):
        a = self.post(published=ago(hours=2), platforms={"threads": {"id": "1", "at": ago(hours=2)}})
        b = self.post(published=ago(hours=1))
        self.corrections(a["id"])
        rows = {p["id"]: p for p, _ in desk.posts()}
        self.assertEqual(rows[a["id"]]["status"], "deleted")
        self.assertEqual(rows[a["id"]]["status_was"], "published")
        self.assertEqual(rows[b["id"]]["status"], "published")
        from aidaily import site
        self.assertEqual([p["id"] for p in site.published()], [b["id"]])
        # the file itself is untouched: withdrawing is a record, not a rewrite
        self.assertEqual(json.loads((desk.QUEUE / a["id"] / "post.json").read_text())["status"], "published")

    def test_a_correction_that_is_not_a_withdrawal_leaves_the_post_alone(self):
        a = self.post(published=ago(hours=2))
        (desk.HERE / "corrections.json").write_text(json.dumps([{"id": a["id"], "time": "2026-11-27T10:00:00+00:00", "wrong": "x", "right": "y"}]))
        self.assertEqual({p["id"]: p["status"] for p, _ in desk.posts()}[a["id"]], "published")

    def test_a_social_takedown_leaves_the_site_article_alone(self):
        a = self.post(published=ago(hours=2), withdrawn={"at": ago(hours=1), "why": "wrong logo"})
        self.assertEqual({p["id"]: p["status"] for p, _ in desk.posts()}[a["id"]], "published")

    def test_a_social_takedown_is_named_until_every_copy_is_removed(self):
        a = self.post(published=ago(hours=2), withdrawn={"why": "x"}, permalink="u",
                      platforms={"telegram": {"id": "38", "removed": ago(hours=1)}, "threads": {"id": "1"}})
        got = liveness.withdrawn_live([p for p, _ in desk.posts()])
        self.assertIn("still up on threads:", got[0][1])  # Instagram is the owner's, in the app
        a["platforms"]["threads"]["removed"] = ago(hours=1)
        (desk.QUEUE / a["id"] / "post.json").write_text(json.dumps(a))
        self.assertEqual(liveness.withdrawn_live([p for p, _ in desk.posts()]), [])

    def test_a_broken_corrections_file_withdraws_nothing(self):
        a = self.post(published=ago(hours=2))
        (desk.HERE / "corrections.json").write_text("{not json")
        self.assertEqual({p["id"]: p["status"] for p, _ in desk.posts()}[a["id"]], "published")

    def test_a_withdrawn_article_still_up_elsewhere_is_named_until_it_is_removed(self):
        a = self.post(published=ago(hours=2), platforms={"threads": {"id": "1", "at": ago(hours=2)},
                                                          "bluesky": {"id": "2", "at": ago(hours=2), "removed": True}})
        self.corrections(a["id"])
        got = liveness.withdrawn_live([p for p, _ in desk.posts()], {"attempted": {a["id"]: {"video_id": "v"}}})
        self.assertEqual([k for k, _ in got], [f"withdrawn-{a['id']}"])
        self.assertIn("threads, instagram, youtube", got[0][1])
        self.assertNotIn("bluesky", got[0][1])

    def test_a_deleted_instagram_post_is_not_named_but_the_other_platforms_are(self):
        a = self.post(published=ago(hours=2), deleted=ago(hours=1), platforms={"threads": {"id": "1", "at": ago(hours=2)}})
        self.corrections(a["id"])
        a["status"] = "deleted"  # what `aidaily delete` writes
        (desk.QUEUE / a["id"] / "post.json").write_text(json.dumps(a))
        got = liveness.withdrawn_live([p for p, _ in desk.posts()])
        self.assertIn("still up on threads:", got[0][1])


class InHealth(Base):
    def snap(self, **w):
        return {"paused": False, "platforms": {}, "errors": [], "queue": {"oldest_due": None}, "instagram": {"cooldown_until": None},
                "workflows": w}

    def wf(self, streak, **kw):
        return {"failure_streak": streak, "failures_6h": streak, "last_url": "u", "active": True, **kw}

    def test_silence_reaches_status_problems(self):
        self.sent("threads", hours=5)
        with mock.patch.object(status, "now", lambda: T):
            self.assertEqual([k for k, _ in status.problems(self.snap())], ["silent-threads"])

    def test_two_red_runs_in_a_row_are_enough_for_a_desk_workflow(self):
        with mock.patch.object(status, "now", lambda: T):
            got = status.problems(self.snap(publish=self.wf(2), tick={**self.wf(0)}))
        self.assertEqual([k for k, _ in got], ["wf-publish"])
        with mock.patch.object(status, "now", lambda: T):
            self.assertEqual(status.problems(self.snap(publish=self.wf(1), tick=self.wf(0))), [])

    def test_the_four_jobs_that_had_only_a_cron_are_watched_too(self):
        """30 Nov 15:02 to 1 Dec 09:07: invalid YAML failed feeds (69 runs) and benchmark (69) at 0 s and nothing named it."""
        for name in ("feeds", "benchmark", "corrections", "sourcewatch"):
            with mock.patch.object(status, "now", lambda: T):
                got = status.problems(self.snap(**{name: self.wf(2), "tick": self.wf(0)}))
                self.assertEqual([k for k, _ in got], [f"wf-{name}"], name)
                self.assertEqual(status.problems(self.snap(**{name: self.wf(1), "tick": self.wf(0)})), [], name)
        self.assertEqual({"feeds", "benchmark", "corrections", "sourcewatch"} - set(status.WORKFLOWS), set())

    def test_old_red_runs_of_the_tick_started_jobs_are_history(self):
        """2 Dec 2026: the invalid-YAML push runs of 1 Dec (feeds, benchmark: 2 red in a row) must not raise an alarm a day later
        that nothing could clear before benchmark's next Monday run."""
        for name in ("feeds", "benchmark", "corrections", "sourcewatch"):
            with mock.patch.object(status, "now", lambda: T):
                old = self.wf(2, last_run=ago(hours=49), failures_6h=0)
                self.assertEqual(status.problems(self.snap(**{name: old, "tick": self.wf(0)})), [], name)
                new = self.wf(2, last_run=ago(hours=47))
                self.assertEqual([k for k, _ in status.problems(self.snap(**{name: new, "tick": self.wf(0)}))], [f"wf-{name}"], name)

    def test_push_event_runs_of_the_tick_started_jobs_do_not_count(self):
        run = lambda ev, hours, concl="failure": {"status": "completed", "conclusion": concl, "created": ago(hours=hours),
                                                 "event": ev, "url": "u"}
        # the real shape of 1 Dec: two red push runs (GitHub refusing the file) above an old green scheduled one
        runs = {"benchmark": [run("push", 1), run("push", 2), run("workflow_dispatch", 150, "success")],
                "daily": [run("push", 1), run("push", 2)],
                "feeds": [run(None, 1), run(None, 2)]}
        with mock.patch.object(status, "now", lambda: T):
            got = status.workflows(runs)
        self.assertEqual(got["benchmark"]["failure_streak"], 0)
        self.assertEqual(got["benchmark"]["last_success"], ago(hours=150))
        self.assertEqual(got["daily"]["failure_streak"], 2)  # the desk's own jobs keep every run
        self.assertEqual(got["feeds"]["failure_streak"], 2)  # a record without an event field is kept
        self.assertEqual(status.workflows({"corrections": [run("push", 1)]})["corrections"]["last_run"], None)

    def test_a_red_browser_check_is_a_finding_until_a_later_run_is_green(self):
        red = self.wf(1, last_status="failure", last_run=ago(hours=3))
        with mock.patch.object(status, "now", lambda: T):
            self.assertEqual([k for k, _ in status.problems(self.snap(webcheck=red, tick=self.wf(0)))], ["wf-webcheck"])
            self.assertEqual(status.problems(self.snap(webcheck={**red, "failure_streak": 0, "last_status": "success"}, tick=self.wf(0))), [])
            old = {**red, "last_run": ago(hours=60)}
            self.assertEqual(status.problems(self.snap(webcheck=old, tick=self.wf(0))), [])

    def test_a_red_ci_run_on_main_is_a_finding_until_main_is_green(self):
        with mock.patch.object(status, "now", lambda: T):
            red = self.wf(1, last_status="failure", last_run=ago(hours=30))
            got = status.problems(self.snap(ci=red, tick=self.wf(0)))
            self.assertEqual([k for k, _ in got], ["wf-ci"])
            self.assertIn("fail on main", got[0][1])
            self.assertEqual(status.problems(self.snap(ci={**red, "failure_streak": 0, "last_status": "success"}, tick=self.wf(0))), [])
            # a push being tested does not hide the red run before it: the last completed run decides
            got = status.problems(self.snap(ci={**red, "last_status": "in_progress"}, tick=self.wf(0)))
            self.assertEqual([k for k, _ in got], ["wf-ci"])

    def test_a_red_dependency_audit_is_a_finding_until_a_green_one(self):
        with mock.patch.object(status, "now", lambda: T):
            red = self.wf(1, last_status="failure", last_run=ago(hours=100))
            self.assertEqual([k for k, _ in status.problems(self.snap(audit=red, tick=self.wf(0)))], ["wf-audit"])
            self.assertEqual(status.problems(self.snap(audit={**red, "failure_streak": 0}, tick=self.wf(0))), [])

    def test_only_mains_ci_runs_are_read(self):
        seen = []
        def call(method, path, *a, **k):
            seen.append(path)
            return {"workflow_runs": []}
        with mock.patch.object(status.github, "enabled", lambda: True), mock.patch.object(status.github, "_call", call):
            status.fetch_runs(per=5)
        self.assertIn("actions/workflows/ci.yml/runs?per_page=5&branch=main", seen)
        self.assertIn("actions/workflows/publish.yml/runs?per_page=5", seen)

    def test_a_paused_desk_is_silent_on_purpose(self):
        self.sent("threads", hours=5)
        with mock.patch.object(status, "now", lambda: T):
            self.assertEqual(status.problems({**self.snap(), "paused": True}), [])

    def test_health_json_carries_the_active_problems_in_words(self):
        self.sent("threads", hours=5)
        with mock.patch.object(status, "now", lambda: T), mock.patch.object(status.github, "enabled", lambda: False):
            status.health(self.snap())
        state = json.loads((desk.STATE / "health.json").read_text())
        self.assertIn("Threads has sent nothing", state["active"]["silent-threads"])


class FeedSlots(Base):
    """2 Dec 2026: the 07:00 Instagram slot stayed empty and no alarm could fire before 11:00."""
    def setUp(self):
        super().setUp()
        self.post(published=datetime(2026, 12, 1, 20, 5, tzinfo=timezone.utc).isoformat(), tier="instagram")
        # a story at the floor waited unsent through the night: only then is an empty slot a miss
        self.waiting = self.post("Kristersson returns as Sweden's prime minister", created="2026-12-01T23:00:00+00:00", score=9.5, tier="web")

    def test_a_slot_with_no_story_at_the_floor_is_empty_by_design(self):
        """instagram_min_score is hard: with nothing at or above it in the 12 hours before the slot, the slot stays empty and no alarm names it."""
        t = datetime(2026, 12, 2, 8, 20, tzinfo=timezone.utc)
        self.assertEqual(self.keys(liveness.missed_feed_slots, t), ["missed-instagram-slot"])
        low = dict(self.waiting, score=8.3)
        (desk.QUEUE / low["id"] / "post.json").write_text(json.dumps(low))
        self.assertEqual(self.keys(liveness.missed_feed_slots, t), [])

    def test_an_empty_feed_slot_is_named_after_its_grace(self):
        t = datetime(2026, 12, 2, 8, 20, tzinfo=timezone.utc)
        self.assertEqual(self.keys(liveness.missed_feed_slots, t), ["missed-instagram-slot"])
        self.assertEqual(self.keys(liveness.missed_feed_slots, t.replace(hour=8, minute=10)), [])  # still in its grace
        self.post(published=t.replace(hour=7, minute=40).isoformat(), tier="instagram")
        self.assertEqual(self.keys(liveness.missed_feed_slots, t), [])

    def test_stories_and_yesterday_do_not_fill_a_slot(self):
        t = datetime(2026, 12, 2, 11, 20, tzinfo=timezone.utc)
        self.post(published=t.replace(hour=7, minute=5).isoformat(), kind="story")
        self.post(published=(t - timedelta(days=1)).replace(hour=23, minute=42).isoformat(), tier="instagram")
        msgs = liveness.missed_feed_slots([p for p, _ in desk.posts()], t)
        self.assertEqual(msgs[0][1], "Instagram feed slots 07:00, 10:00 UTC passed with no feed post.")

    def test_quiet_when_paused_cooling_or_the_day_is_full(self):
        t = datetime(2026, 12, 2, 8, 20, tzinfo=timezone.utc)
        with mock.patch.object(desk, "cooldown_until", return_value=t + timedelta(hours=1)):
            self.assertEqual(self.keys(liveness.missed_feed_slots, t), [])
        with mock.patch.dict(desk.CONFIG, {"instagram_feed_daily_max": 0}):
            self.assertEqual(self.keys(liveness.missed_feed_slots, t), [])
        with mock.patch.dict(desk.CONFIG, {"platform_slots_utc": {}}):
            self.assertEqual(self.keys(liveness.missed_feed_slots, t), [])
        self.assertEqual(self.keys(liveness.missed_feed_slots, t + timedelta(days=8)), [])  # a week without: off, not missed


if __name__ == "__main__":
    unittest.main()
