"""Pacing from 2026-11-30: Bluesky 8 and Threads 10 a day by score, one post per story per platform a day, Instagram
at most 4 feed posts a day inside its cap, and reach per post compared two weeks either side of the change."""
import json
from datetime import timedelta
from pathlib import Path
from unittest import mock

from aidaily import desk, insights
from tests.test_desk import Tmp


def sent(post, name, hours_ago=1, at=None):
    post.setdefault("platforms", {})[name] = {"id": f"{name}-{post['id']}", "at": (at or desk.now() - timedelta(hours=hours_ago)).isoformat()}
    return post


class Pacing(Tmp):
    def p(self, pid, head, **kw):
        path = self.write_post(pid, headlines=[head], urls=[f"https://x/{pid}"], **kw)
        return json.loads(path.read_text()), path

    def test_bluesky_and_threads_caps_hold_and_free_up_after_a_day(self):
        self.assertEqual(desk.CONFIG["platform_daily_max"], {"bluesky": 8, "threads": 10})
        for i in range(8):
            post, path = self.p(f"b{i}", f"Distinct headline number {i} about topic {i}")
            path.write_text(json.dumps(sent(post, "bluesky")))
        self.assertEqual(desk.platform_room("bluesky"), 0)
        self.assertEqual(desk.platform_room("threads"), 10)
        self.assertIsNone(desk.platform_room("telegram"))  # unchanged: no cap here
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

    def test_instagram_takes_at_most_four_feed_posts_a_day(self):
        self.assertEqual(desk.CONFIG["instagram_feed_daily_max"], 4)
        for i in range(3):
            self.write_post(f"f{i}", status="published", published=(desk.now() - timedelta(hours=2)).isoformat(), tier="instagram")
        self.write_post("st", kind="story", status="published", published=desk.now().isoformat())
        self.write_post("q1", status="queued", tier="instagram")
        self.assertEqual(desk.feed_room(), 0)  # three published and one queued: stories do not count

    def test_reach_before_and_after_the_change(self):
        start = "2026-11-30"
        posts_ = [{"published": "2026-11-25T10:00:00+00:00", "metrics": {"instagram": {"reach": 400}}},
                  {"published": "2026-12-02T10:00:00+00:00", "metrics": {"instagram": {"reach": 900}}},
                  {"platforms": {"bluesky": {"at": "2026-12-03T10:00:00+00:00"}}, "metrics": {"bluesky": {"likes": 3, "reposts": 1}}}]
        got = insights.pace_compare(posts_, start)
        self.assertEqual(got["instagram"]["before"], {"n": 1, "median": 400})
        self.assertEqual(got["instagram"]["after"], {"n": 1, "median": 900})
        self.assertEqual(got["bluesky"]["after"]["median"], 4)
        self.assertEqual(json.loads(Path("state/pace.json").read_text())["pacing_start"], start)
