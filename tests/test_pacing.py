"""Pacing from 2026-11-30 (competitor scan: 5+ cards a day earn 0-8 likes, the leaders post 0.5-3): Bluesky 5 and
Threads 5 a day by score, Telegram 6 at fixed UTC slots, one post per story per platform a day, one Instagram feed
post a day inside its cap, finance lanes on Bluesky and Telegram, and reach per post compared either side."""
import json
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path
import unittest
from unittest import mock

from aidaily import desk, insights
from tests.busyslots import BUSY
from tests.test_desk import Tmp


def sent(post, name, hours_ago=1, at=None):
    post.setdefault("platforms", {})[name] = {"id": f"{name}-{post['id']}", "at": (at or desk.now() - timedelta(hours=hours_ago)).isoformat()}
    return post


REAL = json.loads(Path(__file__).resolve().parent.parent.joinpath("desk.json").read_text())


def setUpModule():
    gate = mock.patch.dict(desk.CONFIG["growth"], {"qa_gate": False})   # no post here carries a verdict; the gate has tests/test_qa.py
    gate.start()
    unittest.addModuleCleanup(gate.stop)


class Shipped(Tmp):
    """24 Dec 2026, the owner: fewer posts, the weight on YouTube. Two or three posts a day on each channel, most of them from 15 to
    18 UTC."""

    def test_each_channel_has_as_many_slots_as_its_cap(self):
        # the slots pace a channel, not the cap (platform_room): a cap of 2 over eight slots would still send eight
        slots = REAL["platform_slots_utc"]
        for name, cap in {**REAL["platform_daily_max"], "instagram": REAL["instagram_feed_daily_max"]}.items():
            self.assertEqual(len(slots[name]), cap, name)
        self.assertEqual(slots["instagram"], [12, 15, 17])

    def test_the_data_carousel_keeps_one_instagram_slot_and_the_news_two(self):
        with mock.patch.dict(desk.CONFIG, {k: REAL[k] for k in ("platform_slots_utc", "instagram_feed_daily_max", "data_carousel_at")}):
            for hour, room in ((9, 0), (12, 1), (15, 1), (17, 0)):  # a Wednesday: 17:00 waits for the carousel
                with mock.patch.object(desk, "now", return_value=datetime(2026, 12, 2, hour, 5, tzinfo=timezone.utc)):
                    self.assertEqual(desk.feed_room(news=True), room, hour)


class Pacing(Tmp):
    def setUp(self):
        super().setUp()
        keys = ("platform_daily_max", "platform_slots_utc", "platform_topics", "story_repeat_hours",
                "instagram_feed_daily_max", "bluesky_link_cards_daily_max", "platform_min_score",
                "subject_repeat_hours", "instagram_min_score", "subject_daily_max")
        real = mock.patch.dict(desk.CONFIG, {**{k: REAL[k] for k in keys}, **BUSY})
        real.start()
        self.addCleanup(real.stop)

    def p(self, pid, head, **kw):
        path = self.write_post(pid, headlines=[head], urls=[f"https://x/{pid}"], **kw)
        return json.loads(path.read_text()), path

    def test_bluesky_and_threads_caps_hold_and_free_up_after_a_day(self):
        self.assertEqual(desk.CONFIG["platform_daily_max"], {"bluesky": 5, "threads": 5, "telegram": 6})
        slots = mock.patch.dict(desk.CONFIG, {"platform_slots_utc": {}})  # the rolling cap, for a platform without slots
        slots.start()
        self.addCleanup(slots.stop)
        for i in range(5):
            post, path = self.p(f"b{i}", f"Distinct headline number {i} about topic {i}")
            path.write_text(json.dumps(sent(post, "bluesky")))
        self.assertEqual(desk.platform_room("bluesky"), 0)
        self.assertEqual(desk.platform_room("threads"), 5)
        self.assertIsNone(desk.platform_room("facebook"))  # facebook_daily_max holds there
        old = json.loads((desk.QUEUE / "b0" / "post.json").read_text())
        (desk.QUEUE / "b0" / "post.json").write_text(json.dumps(sent(old, "bluesky", hours_ago=25)))
        self.assertEqual(desk.platform_room("bluesky"), 1)

    def test_one_post_per_story_per_platform_a_day(self):
        first, path = self.p("s1", "Nvidia halts chip shipments to China after new rules")
        path.write_text(json.dumps(sent(first, "threads")))
        second, _ = self.p("s2", "Nvidia halts chip shipments to China under the new rules")
        other, _ = self.p("s3", "ECB holds rates at 2%")
        self.assertEqual(desk.story_sent_to(second, "threads"), "s1")
        self.assertEqual(desk.story_sent_to(second, "bluesky"), "")
        self.assertEqual(desk.story_sent_to(other, "threads"), "")
        old = json.loads(path.read_text())
        path.write_text(json.dumps(sent(old, "threads", hours_ago=30)))
        self.assertEqual(desk.story_sent_to(second, "threads"), "")

    def test_instagram_takes_six_feed_posts_a_day_one_per_slot(self):
        self.assertEqual(desk.CONFIG["instagram_feed_daily_max"], 6)
        self.assertEqual(desk.CONFIG["platform_slots_utc"]["instagram"], [7, 10, 12, 14, 17, 20])
        base = desk.now().replace(hour=10, minute=30, second=0, microsecond=0)
        with mock.patch.object(desk, "now", return_value=base):
            self.write_post("st", kind="story", status="published", published=base.isoformat())
            self.assertEqual(desk.feed_room(), 1)  # stories do not count
            self.write_post("f0", status="published", published=base.replace(minute=5).isoformat(), tier="instagram")
            self.assertEqual(desk.feed_room(), 0)  # the 10:00 slot has its post
        with mock.patch.object(desk, "now", return_value=base.replace(hour=12, minute=1)):
            self.assertEqual(desk.feed_room(), 1)  # the 12:00 slot is open
        with mock.patch.object(desk, "now", return_value=base.replace(hour=5)):
            self.assertEqual(desk.feed_room(), 0)  # before the day's first slot

    def test_yesterdays_late_posts_do_not_close_this_mornings_slots(self):
        """2 Dec 2026: six feed posts in the rolling 24 hours (one at 23:42, off its slot) shut the 07:00 slot until 10:11."""
        today = datetime(2026, 12, 2, 7, 5, tzinfo=timezone.utc)
        for n, hm in enumerate(["10:11", "12:20", "14:01", "17:30", "21:00", "23:42"]):
            h, m = map(int, hm.split(":"))
            self.write_post(f"y{n}", status="published", tier="instagram",
                            published=(today - timedelta(days=1)).replace(hour=h, minute=m).isoformat())
        with mock.patch.object(desk, "now", return_value=today):
            self.assertEqual(desk.feed_room(news=True), 1)
            self.write_post("t7", status="published", tier="instagram", published=today.isoformat())
            self.assertEqual(desk.feed_room(news=True), 0)  # the 07:00 slot has its post
        with mock.patch.object(desk, "now", return_value=today.replace(hour=10, minute=1)):
            self.assertEqual(desk.feed_room(news=True), 1)
        # the day's ceiling still holds: six posted today, the evening slot stays shut
        for n, h in enumerate([10, 12, 14, 17, 18]):
            self.write_post(f"d{n}", status="published", tier="instagram", published=today.replace(hour=h, minute=3).isoformat())
        with mock.patch.object(desk, "now", return_value=today.replace(hour=20, minute=5)):
            self.assertEqual(desk.feed_room(), 0)

    def test_a_post_after_the_days_last_slot_is_not_let_through_when_that_slot_is_taken(self):
        """1 Dec 2026: 2026-12-01-2011-1 went out at 23:42 after 2026-12-01-1359-1 had taken the 20:00 slot at 21:00:39."""
        day = datetime(2026, 12, 1, 0, 0, tzinfo=timezone.utc)
        for n, hm in enumerate(["10:11", "12:20", "14:01", "21:00"]):
            h, m = map(int, hm.split(":"))
            self.write_post(f"l{n}", status="published", tier="instagram", published=day.replace(hour=h, minute=m).isoformat())
        with mock.patch.object(desk, "now", return_value=day.replace(hour=23, minute=42)):
            self.assertEqual(desk.feed_room(), 0)
            self.assertEqual(desk.feed_room(news=True), 0)
        with mock.patch.object(desk, "now", return_value=day.replace(hour=20, minute=30)):
            self.write_post("q", status="queued", tier="instagram", published="")
            self.assertEqual(desk.feed_room(), 0)

    def test_no_burst_of_feed_posts(self):
        # a queue run every few minutes through the day: only one post per slot, six in all, however many stories wait
        day = desk.now().replace(hour=0, minute=0, second=0, microsecond=0)
        while day.weekday() != 5:  # a Saturday: no carousel holds a slot
            day += timedelta(days=1)
        sent = []
        for n, minute in enumerate(range(0, 24 * 60, 5)):
            t = day + timedelta(minutes=minute)
            with mock.patch.object(desk, "now", return_value=t):
                if desk.feed_room(news=True):
                    sent.append(t)
                    self.write_post(f"b{n}", status="published", published=t.isoformat(), tier="instagram")
        self.assertEqual([t.hour for t in sent], [7, 10, 12, 14, 17, 20])
        with mock.patch.object(desk, "now", return_value=day.replace(hour=20, minute=30)):
            self.assertEqual(desk.feed_room(), 0)
        # a queued post holds its slot until it is published
        with mock.patch.object(desk, "now", return_value=day + timedelta(days=1, hours=7, minutes=1)):
            self.assertEqual(desk.feed_room(), 1)
            self.write_post("q", status="queued", tier="instagram")
            self.assertEqual(desk.feed_room(), 0)

    def test_data_carousel_keeps_its_slot_from_the_news(self):
        base = datetime(2026, 12, 1, 17, 5, tzinfo=timezone.utc)  # a Tuesday with a fix: the real day may be a weekend or a holiday
        with mock.patch.object(desk, "now", return_value=base):
            self.assertEqual(desk.feed_room(news=True), 0)  # the 17:00 slot waits for the 16:30 carousel
            self.assertEqual(desk.feed_room(), 1)  # the carousel itself takes it
        # held until the carousel is built or 17:59: half an hour was shorter than the 35-minute gap between daily runs,
        # so a day whose daily runs fell at 16:55 and 17:30 gave the slot to the news (about one weekday in seven)
        with mock.patch.object(desk, "now", return_value=base.replace(minute=40)):
            self.assertEqual(desk.feed_room(news=True), 0)
        with mock.patch.object(desk, "now", return_value=base.replace(minute=59)):
            self.assertEqual(desk.feed_room(news=True), 1)  # no carousel by 17:59: the news has the slot
        with mock.patch.object(desk, "now", return_value=base.replace(minute=40)):
            self.write_post(f"{base:%Y-%m-%d}-data", kind="data", status="held", tier="instagram")
            self.assertEqual(desk.feed_room(news=True), 1)  # built (here held by its gate): the slot is free again

    def test_a_data_carousel_that_is_not_built_says_why(self):
        """30 Nov 2026: no carousel and no word of why (the one-a-day feed cap had been used by 16:30)."""
        import io
        from contextlib import redirect_stdout
        base = datetime(2026, 12, 1, 16, 45, tzinfo=timezone.utc)  # a Tuesday with a fix: the real day may be a weekend or a holiday
        self.write_post("n14", status="published", tier="instagram", published=base.replace(hour=14, minute=5).isoformat())
        with mock.patch.object(desk, "now", return_value=base), redirect_stdout(io.StringIO()) as out:
            self.assertEqual(desk.data_carousel(), [])
        self.assertIn("data carousel not built: the 14:00 feed slot is taken; it waits for the 17:00 slot", out.getvalue())
        with mock.patch.object(desk, "now", return_value=base.replace(hour=15)), redirect_stdout(io.StringIO()) as out:
            self.assertEqual(desk.data_carousel(), [])
        self.assertEqual(out.getvalue(), "")  # before its hour: nothing to say

    def test_on_a_target_closing_day_the_news_keeps_the_carousel_slot(self):
        """25 Dec and 1 Jan are weekdays without an ECB fix: the 17:00 slot used to wait an hour for a carousel that could
        not be built, and every run in its window said only that the fix was not in yet."""
        import io
        from contextlib import redirect_stdout
        for day in (datetime(2026, 12, 25, 17, 5, tzinfo=timezone.utc), datetime(2027, 1, 1, 17, 5, tzinfo=timezone.utc),
                    datetime(2027, 3, 26, 17, 5, tzinfo=timezone.utc)):  # Christmas, New Year, Good Friday 2027
            with mock.patch.object(desk, "now", return_value=day):
                self.assertEqual(desk.feed_room(news=True), 1, day)
            with mock.patch.object(desk, "now", return_value=day.replace(hour=16, minute=45)), redirect_stdout(io.StringIO()) as out:
                self.assertEqual(desk.data_carousel(), [])
            self.assertIn("TARGET closing day", out.getvalue())
        with mock.patch.object(desk, "now", return_value=datetime(2026, 12, 24, 17, 5, tzinfo=timezone.utc)):
            self.assertEqual(desk.feed_room(news=True), 0)  # Christmas Eve has a fix: the slot waits as on any weekday

    def test_telegram_posts_once_per_fixed_slot(self):
        self.assertEqual(desk.CONFIG["platform_slots_utc"]["telegram"], [7, 9, 10, 12, 13, 15, 17, 19, 21, 22])
        base = desk.now().replace(hour=10, minute=30, second=0, microsecond=0)
        with mock.patch.object(desk, "now", return_value=base.replace(hour=5)):
            self.assertFalse(desk.slot_open("telegram"))  # before the 07:00 slot
        with mock.patch.object(desk, "now", return_value=base):
            self.assertTrue(desk.slot_open("telegram"))
            post, path = self.p("t1", "Fed holds rates at 4%", topic="Markets")
            path.write_text(json.dumps(sent(post, "telegram", at=base.replace(minute=5))))
            self.assertFalse(desk.slot_open("telegram"))  # the 10:00 slot is used
            self.assertEqual(desk.platform_room("telegram"), 0)
        with mock.patch.object(desk, "now", return_value=base.replace(hour=13, minute=2)):
            self.assertTrue(desk.slot_open("telegram"))

    def test_a_morning_burst_does_not_silence_a_platform_with_slots(self):
        # 30 Nov: six posts before 11:00 UTC used the rolling cap and kept Bluesky, Threads and Telegram quiet all day
        base = desk.now().replace(hour=18, minute=10, second=0, microsecond=0)
        with mock.patch.object(desk, "now", return_value=base):
            for i in range(6):
                post, path = self.p(f"m{i}", f"Morning headline {i} about company {i}", topic="Markets")
                path.write_text(json.dumps(sent(post, "bluesky", at=base.replace(hour=6, minute=5 * i))))
            self.assertEqual(desk.platform_room("bluesky"), 1)  # the 18:00 slot is free
            post, path = self.p("e1", "Evening headline about the close", topic="Markets")
            path.write_text(json.dumps(sent(post, "bluesky", at=base.replace(minute=2))))
            self.assertEqual(desk.platform_room("bluesky"), 0)  # and once it is used, nothing until 21:00

    def test_bluesky_and_telegram_keep_to_business_economy_and_markets(self):
        world, _ = self.p("w1", "Election called in Ruritania", topic="Politics")
        biz, _ = self.p("m1", "Morgan Stanley profit rises 20%", topic="Business")
        self.assertIn("lane", desk.platform_skip(world, "bluesky"))
        self.assertIn("lane", desk.platform_skip(world, "telegram"))
        self.assertNotIn("lane", desk.platform_skip(world, "threads"))
        self.assertFalse(desk.topic_allowed(world, "bluesky"))
        self.assertTrue(desk.topic_allowed(biz, "telegram"))

    def test_bluesky_takes_two_link_cards_a_day_then_images(self):
        slots = mock.patch.dict(desk.CONFIG, {"platform_slots_utc": {}})  # the link-card rule, whatever the hour
        slots.start()
        self.addCleanup(slots.stop)
        for i in range(2):
            post, path = self.p(f"l{i}", f"Link card story {i} about markets {i}", topic="Markets")
            post = sent(post, "bluesky")
            post["platforms"]["bluesky"]["format"] = "link"
            path.write_text(json.dumps(post))
        self.assertTrue(desk.bluesky_link_cards_full())
        bare, _ = self.p("b9", "Copper hits a record", topic="Markets", score=12)
        with mock.patch.object(desk, "photo_less_text", return_value=True):
            self.assertIn("link cards", desk.platform_skip(bare, "bluesky"))
        with mock.patch.object(desk, "photo_less_text", return_value=False):
            self.assertNotIn("link cards", desk.platform_skip(bare, "bluesky"))

    def test_reach_before_and_after_the_change(self):
        start = "2026-11-30"
        posts_ = [{"published": "2026-11-25T10:00:00+00:00", "metrics": {"instagram": {"reach": 400}}},
                  {"published": "2026-12-02T10:00:00+00:00", "metrics": {"instagram": {"reach": 900}}},
                  {"platforms": {"bluesky": {"at": "2026-12-03T10:00:00+00:00"}}, "metrics": {"bluesky": {"likes": 3, "reposts": 1}}}]
        got = insights.pace_compare(posts_, start)
        self.assertEqual(got["instagram"]["before"], {"n": 1, "median": 400})
        self.assertEqual(got["instagram"]["after"], {"n": 1, "median": 900})
        self.assertEqual(got["bluesky"]["after"]["median"], 4)
        # the day is kept in state/pace.json through a block and a ramp step (both rewrite the file); read here from a
        # temporary state, since the live file is the desk's to change
        desk._save(desk.STATE / "pace.json", {"cap": 10, "since": "2026-11-29T00:00:00+00:00", "last_block": "", "pacing_start": start})
        with mock.patch("sys.stdout"):
            desk.note_block('{"code": 4}')
            with mock.patch.object(insights, "learned_value", return_value=False):
                desk.ramp()
        self.assertEqual(json.loads((desk.STATE / "pace.json").read_text())["pacing_start"], start)

    def test_the_digest_skips_off_lane_stories_but_carries_what_telegram_already_sent(self):
        """The digest is a roundup of the day. E086 left out every story Telegram had carried, and with Telegram mirroring
        every Instagram post in its lane the pool was empty: no digest on 30 Nov or 1 Dec 2026 (30 Nov 19:05: 8 Instagram
        posts in 24 hours, 3 in the lane, all 3 already on Telegram). A web-tier story Telegram carried counts too."""
        at = desk.now().replace(hour=19, minute=30)
        pub = (at - timedelta(hours=2)).isoformat(timespec="seconds")
        for i in range(2):
            self.write_post(f"d{i}", status="published", score=9, topic="Markets", published=pub,
                            headlines=[f"Distinct market story {i} on topic {i}"], urls=[f"https://x/d{i}"])
        self.write_post("pol", status="published", score=20, topic="Politics", published=pub, headlines=["Vote called"], urls=["https://x/p"])
        carried, path = self.p("d9", "Copper hits a record high", topic="Markets", status="published", score=15, published=pub)
        path.write_text(json.dumps(sent(carried, "telegram", at=at - timedelta(hours=3))))
        web, path = self.p("w1", "Euro zone factory orders rise", topic="Economy", status="web", tier="web", score=8.5, published=pub)
        path.write_text(json.dumps(sent(web, "telegram", at=at - timedelta(hours=4))))
        self.p("w2", "Bond yields edge lower", topic="Markets", status="web", tier="web", score=11, published=pub)  # site only
        client = mock.Mock()
        client.digest.return_value = {"id": "1"}
        with mock.patch.object(desk, "now", return_value=at), mock.patch.dict(desk.CONFIG, {"platforms": {"telegram": True}}):
            desk.evening_digest({"telegram": mock.Mock(return_value=client)})
        self.assertEqual([p["id"] for p in client.digest.call_args[0][0]], ["d9", "d0", "d1", "w1"])

    @mock.patch.dict(desk.CONFIG, {"platform_slots_utc": {}})  # the subject and floor rules, whatever the hour
    def test_bluesky_floor_and_one_post_per_subject_in_six_hours(self):
        """E055: Bluesky took two angles on one event within the hour; a low-score story fills a slot a better one wanted."""
        first, path = self.p("n1", "Nvidia beats revenue forecasts", topic="Markets", company="Nvidia", score=12)
        path.write_text(json.dumps(sent(first, "bluesky", hours_ago=2)))
        again, _ = self.p("n2", "Nvidia shares climb after the results", topic="Markets", company="Nvidia", score=12)
        self.assertIn("same subject", desk.platform_skip(again, "bluesky"))
        self.assertEqual(desk.subject_sent_to(again, "threads"), "")  # Bluesky only
        later = json.loads(path.read_text())
        path.write_text(json.dumps(sent(later, "bluesky", hours_ago=7)))
        self.assertEqual(desk.platform_skip(again, "bluesky"), "")
        low, _ = self.p("l1", "Copper edges higher", topic="Markets", score=7.9)  # under the 8.0 floor
        self.assertIn("score floor", desk.platform_skip(low, "bluesky"))


class NothingSent(Pacing):
    """95 publish runs (30 Nov 19:50 to 1 Dec 14:10) logged no reason when a platform's slot was open and nothing went:
    the empty Instagram feed and Telegram's lost 21:00 slot could only be explained by replaying the queue by hand."""

    def test_an_open_slot_that_sends_nothing_says_why_with_counts(self):
        import io
        from contextlib import redirect_stdout
        base = desk.now().replace(hour=13, minute=20, second=0, microsecond=0)
        at = (base - timedelta(hours=1)).isoformat(timespec="seconds")
        old = (base - timedelta(hours=20)).isoformat(timespec="seconds")
        with mock.patch.object(desk, "now", return_value=base), mock.patch.dict(desk.CONFIG, {"platform_topic_fallback": {}}):
            for i, topic in enumerate(["Politics", "World"]):
                self.p(f"o{i}", f"Off lane story {i} about place {i}", topic=topic, status="web", tier="web", score=9, published=at)
            self.p("low", "Copper edges higher", topic="Markets", status="web", tier="web", score=7.5, published=at)
            self.p("stale", "Bond yields fall", topic="Markets", status="web", tier="web", score=9, published=old)
            with redirect_stdout(io.StringIO()) as out:
                got = desk.nothing_sent_report(["telegram"], before={"telegram": None})
        line = out.getvalue().strip()
        self.assertEqual(got["telegram"], {"outside its lane": 2, "below its score floor": 1, "older than 12 hours": 1})
        self.assertTrue(line.startswith("telegram: slot open, nothing sent: 4 stories looked at"), line)
        self.assertIn("2 outside its lane", line)

    def test_a_platform_that_sent_or_is_between_slots_says_nothing(self):
        import io
        from contextlib import redirect_stdout
        base = desk.now().replace(hour=11, minute=20, second=0, microsecond=0)  # Telegram's 10:00 slot
        with mock.patch.object(desk, "now", return_value=base):
            post, path = self.p("t1", "Fed holds rates at 4%", topic="Markets")
            path.write_text(json.dumps(sent(post, "telegram", at=base.replace(minute=5))))
            with redirect_stdout(io.StringIO()) as out:
                desk.nothing_sent_report(["telegram"], before={"telegram": None})  # it sent this run
                desk.nothing_sent_report(["telegram"], before={"telegram": base.replace(minute=5)})  # the slot is used
        self.assertEqual(out.getvalue(), "")


class SlotFill(Pacing):
    """1 Dec 2026: an open Instagram slot waited for a fresh batch while photo stories sat on the site."""

    def setUp(self):
        super().setUp()
        # these stories score 6.0 to 9.9 around a 7.0 bar; the floor itself is tested in test_recovery_selection
        floor = mock.patch.dict(desk.CONFIG, {"instagram_min_score": 7.0})
        floor.start()
        self.addCleanup(floor.stop)

    def web(self, pid, head, hours_ago=2, **kw):
        at = (desk.now() - timedelta(hours=hours_ago)).isoformat(timespec="seconds")
        kw = {"tier": "web", "status": "web", "layout": "photo", "score": 8.0, "published": at, "created": at,
              "gate_version": desk.gate_version(),
              "photo_file": f"{pid}.jpg", "photo_kind": "company", **kw}
        return self.p(pid, head, **kw)

    def test_an_open_slot_takes_the_best_photo_story_from_the_site(self):
        base = desk.now().replace(hour=10, minute=20, second=0, microsecond=0)
        with mock.patch.object(desk, "now", return_value=base), mock.patch.object(desk, "cooldown_until", return_value=None):
            self.web("w1", "Samsung phones face US import limits", score=8.5)
            self.web("w2", "Xpeng expects robot profit to top cars", score=8.1)
            self.web("w3", "A type card story", layout="type", score=7.0, photo_file="", photo_kind="")  # a cover is as good as any, but under the floor
            self.web("w4", "An old photo story", hours_ago=13, score=9.0)           # too old
            self.web("w5", "A low photo story", score=6.0)                           # under the floor
            self.web("w6", "A stock scene story", score=9.9, photo_kind="scene")    # not a photo of its subject
            self.assertEqual(desk.fill_feed_slot(), "w1")
            got = json.loads((desk.QUEUE / "w1" / "post.json").read_text())
            self.assertEqual((got["tier"], got["status"]), ("instagram", "queued"))
            self.assertEqual(desk.fill_feed_slot(), "")  # the slot is held by the queued post

    def test_the_publish_job_pulls_the_media_branch_when_the_slot_would_stay_empty(self):
        """A card drawn before the current render is a candidate only while restyle can draw over its card.jpg; the publish job starts with no
        media/ folder, so the slot stayed empty with a 9.05 JPMorgan story on the site (8 Dec 2026, 20:00 to 22:00 UTC)."""
        base = desk.now().replace(hour=10, minute=20, second=0, microsecond=0)
        pulled = []

        def pull():
            (desk.MEDIA / "old5").mkdir(parents=True, exist_ok=True)
            (desk.MEDIA / "old5" / "card.jpg").write_bytes(b"x")
            pulled.append(1)
            return True
        with mock.patch.object(desk, "now", return_value=base), mock.patch.object(desk, "cooldown_until", return_value=None), \
                mock.patch.dict(os.environ, {"DESK_PUBLISH": "1"}), mock.patch.object(desk, "ensure_media", side_effect=pull):
            self.web("old5", "JPMorgan says it finds no evidence of data breach", score=9.0, render_version=desk.R.T.SENDABLE_RENDER - 1,
                     photos=[{"file": "old5.jpg", "credit": "Photo: A, CC0, via Wikimedia Commons"}])
            self.assertEqual(desk.fill_feed_slot(), "old5")
        self.assertEqual(pulled, [1])

    def test_a_place_photo_fills_a_slot_only_when_the_headline_names_that_place(self):
        """At 07:05 on 29 Nov, 30 Nov and 1 Dec no site story had a photo of its own person or company, so the first slot
        stayed empty. Owner's rule (quality over volume): a place photo may fill it when the headline names the place the
        photo shows; a generic scene never does. Real cases from the queue: the Bank of Japan story with a Bank of Japan
        building passes; the Reserve Bank of Australia story with a Melbourne skyline and the FDIC story whose headline
        says only "US regulators" do not."""
        base = desk.now().replace(hour=7, minute=5, second=0, microsecond=0)
        with mock.patch.object(desk, "now", return_value=base), mock.patch.object(desk, "cooldown_until", return_value=None):
            self.web("rba", "Reserve Bank of Australia official says operational risk is rising", score=9.5, photo_kind="place",
                     venue="Reserve Bank of Australia", photo_file="AUS Melbourne, Central Business District, Skyline 001.jpg")
            self.web("fdic", "US regulators seize United Fidelity Bank in largest failure in two years", score=9.4,
                     photo_kind="place", venue="Federal Deposit Insurance Corporation",
                     photo_file="Federal Deposit Insurance Corporation Headquarters (53844538271).jpg")
            self.web("scene", "Xpeng expects robot profit to top cars", score=9.9, photo_kind="scene", photo_file="Staeubli Robots line.jpg")
            self.assertEqual(desk.fill_feed_slot(), "")
            self.web("boj", "Bank of Japan chief sees strong chance of December rate hike", score=8.2, photo_kind="place",
                     venue="Bank of Japan", photo_file="Bank of Japan Kobe Branch.jpg")
            self.assertEqual(desk.fill_feed_slot(), "boj")

    def test_a_story_written_long_before_it_reached_the_site_keeps_its_slot_and_its_site_time(self):
        """A story held and released late: written 20 h ago, on the site for 2 h. Measured from its writing, expire_stale
        dropped it the run after it was queued and stamped its site time back 18 hours."""
        base = datetime(2026, 12, 2, 10, 20, tzinfo=timezone.utc)
        with mock.patch.object(desk, "now", return_value=base), mock.patch.object(desk, "cooldown_until", return_value=None):
            _, path = self.web("late", "Samsung phones face US import limits", score=8.5,
                               created=(base - timedelta(hours=20)).isoformat(timespec="seconds"))
            self.assertEqual(desk.fill_feed_slot(), "late")
            desk.expire_stale()
            self.assertEqual(json.loads(path.read_text())["status"], "queued")
        with mock.patch.object(desk, "now", return_value=base + timedelta(hours=13)):
            desk.expire_stale()  # never sent: back on the site as it was
        got = json.loads(path.read_text())
        self.assertEqual((got["status"], got["tier"], got["published"]), ("web", "web", (base - timedelta(hours=2)).isoformat(timespec="seconds")))

    def test_a_slot_open_for_half_an_hour_takes_a_photo_whose_file_does_not_name_the_story(self):
        """10 Dec 2026: 07:00 and 10:00 passed empty beside a 10.5 story with the Labor Department's building on its card."""
        day = desk.now().replace(hour=10, minute=5, second=0, microsecond=0)
        with mock.patch.object(desk, "cooldown_until", return_value=None), mock.patch.object(desk, "audit", return_value=[]):
            with mock.patch.object(desk, "now", return_value=day):
                self.web("dol", "AI attacks hit state unemployment systems", score=10.5, photo_kind="place")
                self.assertEqual(desk.fill_open_slot(), "")          # a better-matched story has half an hour
            with mock.patch.object(desk, "now", return_value=day + timedelta(minutes=30)):
                self.assertEqual(desk.fill_open_slot(), "dol")

    def test_a_site_post_that_takes_a_slot_gets_its_moving_card(self):
        """10 Dec 2026, 20:12: Carney went out as stills, as every slot-filled post had, because only the daily run made videos."""
        base = desk.now().replace(hour=10, minute=20, second=0, microsecond=0)
        video = {"shape": "card", "file": "video.mp4", "cover": "cover.jpg"}
        with mock.patch.object(desk, "now", return_value=base), mock.patch.object(desk, "cooldown_until", return_value=None), \
                mock.patch.object(desk, "make_video", return_value=video) as made:
            _, path = self.web("w1", "Samsung phones face US import limits", score=8.5, credit="Photo: A, CC0, via Wikimedia Commons",
                               render_version=desk.R.T.RENDER_VERSION, photos=[{"file": "w1.jpg"}])
            (desk.MEDIA / "w1").mkdir(parents=True, exist_ok=True)
            (desk.MEDIA / "w1" / "photo.jpg").write_bytes(b"x")
            self.assertEqual(desk.fill_feed_slot(), "w1")
            self.assertEqual(desk.animate_fills(), 1)
            self.assertEqual(made.call_args.kwargs["shape"], "card")
            got = json.loads(path.read_text())
            self.assertEqual((got["video"], got["status"]), (video, "queued"))
            self.assertNotIn("motion", got)
            self.assertEqual(desk.animate_fills(), 0)   # one try a post: a video the gate took off is not made again

    def test_a_moving_card_that_cannot_reach_the_media_branch_leaves_the_stills(self):
        base = desk.now().replace(hour=10, minute=20, second=0, microsecond=0)
        with mock.patch.object(desk, "now", return_value=base), mock.patch.object(desk, "cooldown_until", return_value=None), \
                mock.patch.object(desk, "make_video", return_value={"shape": "card"}), mock.patch.dict(os.environ, {"DESK_PUBLISH": "1"}), \
                mock.patch.object(desk, "ensure_media", return_value=True), mock.patch.object(desk, "push_media", return_value=False):
            _, path = self.web("w1", "Samsung phones face US import limits", score=8.5, credit="Photo: A, CC0, via Wikimedia Commons",
                               render_version=desk.R.T.RENDER_VERSION, photos=[{"file": "w1.jpg"}])
            (desk.MEDIA / "w1").mkdir(parents=True, exist_ok=True)
            (desk.MEDIA / "w1" / "photo.jpg").write_bytes(b"x")
            desk.fill_feed_slot()
            self.assertEqual(desk.animate_fills(), 0)
            got = json.loads(path.read_text())
            self.assertNotIn("video", got)
            self.assertEqual(got["status"], "queued")

    def test_no_fill_before_the_first_slot(self):
        base = desk.now().replace(hour=5, minute=0, second=0, microsecond=0)
        with mock.patch.object(desk, "now", return_value=base), mock.patch.object(desk, "cooldown_until", return_value=None):
            self.web("w1", "Samsung phones face US import limits", hours_ago=1)
            self.assertEqual(desk.fill_feed_slot(), "")

    def test_a_cover_without_a_photo_waits_for_the_new_design(self):
        """2 Dec 2026, the owner on the type cover with two logo badges (2026-12-02-0900-1): "a very bad post"."""
        base = desk.now().replace(hour=10, minute=20, second=0, microsecond=0)
        with mock.patch.object(desk, "now", return_value=base), mock.patch.object(desk, "cooldown_until", return_value=None):
            self.web("logos", "Tencent, Alibaba, ByteDance shift Nvidia budgets to local chips", score=9.2, layout="type")
            self.assertEqual(desk.fill_feed_slot(), "")
            self.web("pic", "Samsung phones face US import limits", score=8.1, layout="photo")
            self.assertEqual(desk.fill_feed_slot(dry=True), "pic")
            self.web("two", "Amazon announces apps to rival Microsoft", score=8.6, layout="split")
            self.assertEqual(desk.fill_feed_slot(dry=True), "two")

    def test_a_fresh_story_goes_before_one_released_late_from_a_hold(self):
        """2 Dec 2026: "House passes bill..." was written at 23:03, held, released at 08:00 with a new site stamp, and stood
        first in line for the 12:00 slot with "1 Dec" on its card, ahead of a story written that morning."""
        base = desk.now().replace(hour=12, minute=2, second=0, microsecond=0)
        with mock.patch.object(desk, "now", return_value=base), mock.patch.object(desk, "cooldown_until", return_value=None):
            old = (base - timedelta(hours=13)).isoformat(timespec="seconds")
            self.web("late", "House passes bill to speed energy permits", score=9.2, hours_ago=4, created=old)
            self.assertEqual(desk.fill_feed_slot(dry=True), "late")  # alone, it still takes the slot
            self.web("fresh", "Nvidia chief says under oath chips were diverted", score=8.1, hours_ago=7)
            self.assertEqual(desk.fill_feed_slot(dry=True), "fresh")

    def test_a_card_drawn_under_an_older_gate_is_not_reoffered(self):
        base = desk.now().replace(hour=10, minute=20, second=0, microsecond=0)
        with mock.patch.object(desk, "now", return_value=base), mock.patch.object(desk, "cooldown_until", return_value=None):
            # not re-offered as drawn: it is queued only to be drawn again under the current gate (restyle), and goes back to
            # the site if that redraw fails (test_writer_down.FillRedraw); a pair it cannot redraw is never taken
            self.web("old", "Estonia closes its Friendship Bridge border crossing", score=9.0, gate_version=0, layout="split")
            self.assertEqual(desk.fill_feed_slot(), "")
