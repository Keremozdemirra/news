"""28 Dec 2026, 17:50 and 18:11 UTC: the Short step ran into the job's 15-minute limit and took Trial Reel, Games, Health and Commit
with it, and no log survived. The video steps now end on their own, and no build starts that cannot finish."""
import os
import re
import time
import unittest
from unittest import mock

from aidaily import desk, shorts


def steps():
    text = (desk.HERE / ".github" / "workflows" / "publish.yml").read_text()
    return {part.split("\n", 1)[0].strip(): part for part in re.split(r"\n      - name: ", text)[1:]}


class Workflow(unittest.TestCase):
    def test_the_video_steps_have_their_own_limits_and_never_stop_the_run(self):
        got = steps()
        for name in ("YouTube Short", "Trial Reel"):
            self.assertIn("timeout-minutes:", got[name])
            self.assertIn("continue-on-error: true", got[name])
        self.assertIn("timeout-minutes: 8 ", got["YouTube Short"])
        self.assertIn("&& 3 || 9", got["Trial Reel"])                 # 8+3 after a Short, 9 alone
        self.assertIn("DESK_JOB_END", got["Clock"])
        self.assertIn("if: always()", got["Commit"])                   # what a stopped step saved to state/ is committed


class Clock(unittest.TestCase):
    def test_time_left(self):
        with mock.patch.dict(os.environ, {"DESK_JOB_END": str(time.time() + 100)}):
            self.assertTrue(90 < shorts.time_left() <= 100)
        with mock.patch.dict(os.environ, clear=True):
            self.assertEqual(shorts.time_left(), float("inf"))


if __name__ == "__main__":
    unittest.main()
