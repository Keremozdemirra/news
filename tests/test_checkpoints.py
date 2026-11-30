"""Instagram posts read at 24 h and 72 h (insights.checkpoints), and how they wait for the insights permission."""
import json
import os
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

from aidaily import desk, insights
from aidaily.instagram import IGError

T = datetime(2026, 12, 1, 12, 0, tzinfo=timezone.utc)


class FakeIG:
    def __init__(self, fail=None):
        self.calls, self.fail = [], fail

    def call(self, method, path, params):
        self.calls.append((path, params["metric"]))
        if self.fail:
            raise IGError(self.fail)
        if "ig_reels" in params["metric"]:
            return {"data": [{"name": "ig_reels_avg_watch_time", "values": [{"value": 6100}]}]}
        return {"data": [{"name": "reach", "values": [{"value": 300}]}, {"name": "follows", "total_value": {"value": 4}},
                         {"name": "profile_activity", "total_value": {"value": 9}}]}

    def media_insights(self, media_id, metrics):
        return {"reach": 1}


class Checkpoints(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        for p in (mock.patch.object(desk, "QUEUE", root / "queue"), mock.patch.object(desk, "STATE", root / "state"),
                  mock.patch.object(desk, "now", lambda: T),
                  mock.patch.dict(os.environ, {"IG_TOKEN": "t" * 20, "IG_USER_ID": "1", "DESK_PUBLISH": "1"})):
            p.start()
            self.addCleanup(p.stop)

    def post(self, pid, hours, **kw):
        d = desk.QUEUE / pid
        d.mkdir(parents=True)
        (d / "post.json").write_text(json.dumps({"id": pid, "status": "published", "media_id": f"m{pid}",
                                                 "published": (T - timedelta(hours=hours)).isoformat(), **kw}))

    def state(self):
        return json.loads((desk.STATE / "insights" / "checkpoints.json").read_text())

    def test_each_post_is_read_once_at_24h_and_at_72h(self):
        self.post("a", 25)
        self.post("b", 73, video={"url": "x"})
        self.post("c", 10)   # not yet
        self.post("d", 50)   # between the checkpoints
        ig = FakeIG()
        self.assertEqual(insights.checkpoints(ig), 2)
        got = self.state()["posts"]
        self.assertEqual(sorted(got), ["a", "b"])
        self.assertEqual((got["a"]["24h"]["reach"], got["a"]["24h"]["follows"], got["a"]["24h"]["profile_activity"]), (300, 4, 9))
        self.assertEqual(got["a"]["24h"]["age_h"], 25.0)
        self.assertEqual(got["b"]["72h"]["ig_reels_avg_watch_time"], 6100)  # the Reel's watch time
        self.assertNotIn("ig_reels_avg_watch_time", got["a"]["24h"])          # a still post is not asked for it
        self.assertEqual(insights.checkpoints(ig), 0)                          # read once
        self.assertEqual(len(ig.calls), 3)

    def test_a_refused_permission_pauses_the_reads_and_they_start_alone_once_granted(self):
        self.post("a", 25)
        no = FakeIG('instagram GET: HTTP 400 {"error":{"message":"(#10) Application does not have permission for this action","code":10}}')
        self.assertEqual(insights.checkpoints(no), 0)
        self.assertIn("(#10)", self.state()["refused"]["why"])
        self.assertEqual(insights.checkpoints(FakeIG()), 0)                     # paused: no call spent
        with mock.patch.object(desk, "now", lambda: T + timedelta(hours=7)):
            ok = FakeIG()
            self.assertEqual(insights.checkpoints(ok), 1)                       # the permission is there now
            self.assertNotIn("refused", self.state())
            self.assertIn("24h", self.state()["posts"]["a"])

    def test_outside_the_publish_workflow_nothing_is_read(self):
        self.post("a", 25)
        with mock.patch.dict(os.environ, {"DESK_PUBLISH": ""}):
            self.assertEqual(insights.checkpoints(FakeIG()), 0)

    def test_at_most_a_few_posts_a_run_the_nearest_to_its_deadline_first(self):
        for i, h in enumerate((24.5, 47, 30, 26)):
            self.post(f"p{i}", h)
        ig = FakeIG()
        insights.checkpoints(ig, limit=2)
        self.assertEqual(sorted(self.state()["posts"]), ["p1", "p2"])


if __name__ == "__main__":
    unittest.main()
