"""The same-event check: the embedding only picks candidates, the writer model decides, and without either nothing changes."""
import hashlib
import io
import json
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))

from aidaily import desk, sameevent  # noqa: E402
from test_desk import Tmp, story  # noqa: E402

NOW = datetime(2026, 12, 28, 12, tzinfo=timezone.utc)


def vectors(texts):
    """A stand-in model: texts that name the same key word point the same way."""
    keys = ("fed", "cuba", "spain")
    return [[1.0 if k in t.lower() else 0.0 for k in keys] + [0.01] for t in texts]


def item(n, headline, **more):
    return {"url": f"https://x.example/{n}", "headline": headline, "dek": "", "body": "", **more}


def reply(*same):
    return lambda prompt: "Here: " + json.dumps([{"n": i, "same": v, "new": "" if v else "a vote"} for i, v in enumerate(same, 1)])


class Check(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.state = Path(tmp.name) / "same-event.json"
        quiet = mock.patch("sys.stdout", new_callable=io.StringIO)
        self.log = quiet.start()
        self.addCleanup(quiet.stop)

    def check(self, new, earlier, ask, vec=vectors, now=NOW):
        return sameevent.check(new, earlier, now, self.state, vectors=vec, ask=ask)

    def test_a_yes_holds_the_later_story_and_a_no_lets_the_follow_up_pass(self):
        earlier = [item(0, "Fed raises rates", id="2026-12-28-0900-1")]
        self.assertEqual(self.check([item(1, "Fed lifts its rate")], earlier, reply(True)), {"https://x.example/1": earlier})
        self.assertEqual(self.check([item(2, "Fed signals another rise")], earlier, reply(False)), {})

    def test_only_close_pairs_are_asked_about(self):
        asked = []
        self.check([item(1, "Spain votes")], [item(0, "Cuba cuts ties", id="a")], lambda p: asked.append(p) or "[]")
        self.assertEqual(asked, [])

    def test_the_first_of_two_in_one_run_keeps_its_place(self):
        new = [item(1, "Fed raises rates"), item(2, "Fed lifts its rate")]
        self.assertEqual(self.check(new, [], reply(True)), {"https://x.example/2": [new[0]]})

    def test_an_answer_is_not_asked_for_twice(self):
        earlier, asked = [item(0, "Fed raises rates", id="a")], []
        for _ in range(2):
            got = self.check([item(1, "Fed lifts its rate")], earlier, lambda p: asked.append(p) or reply(True)(p))
            self.assertIn("https://x.example/1", got)
        self.assertEqual(len(asked), 1)

    def test_no_model_no_embedding_or_a_bad_reply_holds_nothing_and_says_so(self):
        earlier, new = [item(0, "Fed raises rates", id="a")], [item(1, "Fed lifts its rate")]

        def gone(_):
            raise RuntimeError("claude exited 1")

        for ask, vec, said in ((gone, vectors, "model not available"), (lambda p: "no", vectors, "model not available"),
                               (reply(True), gone, "off, no embedding")):
            self.assertEqual(self.check(new, earlier, ask, vec), {})
            self.assertIn(said, self.log.getvalue())
        self.assertFalse(self.state.exists())

    def test_only_an_explicit_true_is_a_yes(self):
        pairs = [(item(0, "a"), item(1, "b"))] * 3
        got = sameevent.judge(pairs, ask=lambda p: '[{"n": 1, "same": "true"}, {"n": 2, "same": true}]')
        self.assertEqual([same for same, _ in got], [False, True, False])

    def test_the_model_is_off_unless_the_workflow_names_its_folder(self):
        with mock.patch.dict("os.environ", {"SAME_EVENT_MODEL": ""}):
            with self.assertRaisesRegex(RuntimeError, "no pinned model"):
                sameevent.embed(["x"])

    def test_a_file_that_is_not_the_pinned_one_is_refused(self):
        folder = self.state.parent / "model"
        with mock.patch.object(sameevent, "FILES", {"m.onnx": hashlib.sha256(b"pinned").hexdigest()}):
            with self.assertRaisesRegex(RuntimeError, "not the pinned file"):
                sameevent.fetch(folder, opener=lambda url, timeout: io.BytesIO(b"other"))
            sameevent.fetch(folder, opener=lambda url, timeout: io.BytesIO(b"pinned"))
            self.assertTrue(sameevent.ready(folder))


class InPick(Tmp):
    def run_pick(self, verdict):
        rows = []
        for i, head in enumerate(("Fed raises its benchmark rate", "US central bank lifts borrowing costs"), 1):
            m, s = story(i, headline=head)
            s.update(dek="The Federal Reserve moved on Wednesday.", second_pass="yes")
            rows.append((m, s))

        def fake(new, earlier, now, state):
            return {new[1]["url"]: [new[0]]} if verdict else {}

        with mock.patch.object(desk.sameevent, "check", fake):
            return [m["headline"] for m, _ in desk.pick([m for m, _ in rows], [s for _, s in rows], {})]

    def test_the_later_report_is_held_with_a_reason_and_no_alarm(self):
        with mock.patch("sys.stdout", new_callable=io.StringIO) as log:
            self.assertEqual(self.run_pick(True), ["Fed raises its benchmark rate"])
        self.assertIn("dropped (same event (ranked above: Fed raises its benchmark rate))", log.getvalue())
        self.assertNotIn("same event", (desk.STATE / "big-drops.json").read_text() if (desk.STATE / "big-drops.json").exists() else "")

    def test_without_a_verdict_both_go_as_before(self):
        self.assertEqual(len(self.run_pick(False)), 2)


if __name__ == "__main__":
    unittest.main()
