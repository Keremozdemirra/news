import copy as _c
import unittest
from unittest import mock

from aidaily import copy, desk

SOURCE = ("The port of Antwerp closed its main lock on Sunday after a tanker struck the gate. Ships are waiting "
          "outside, the port authority said, and it has not said when the lock will reopen.")
KEPT = "A tanker struck the gate of the main lock early on Sunday, halting all traffic there."
NEW = "A tanker struck the lock gate on Sunday. Ships now wait outside, and the port authority has given no date to reopen the lock."


def story(report, copied=("Ships are waiting outside, the port authority said, and it has not said when.",)):
    return {"url": "u", "title": "Antwerp lock shut", "summary": SOURCE, "source": "BBC", "copy_status": "ok", "score": 9.5,
            "headline": "Antwerp closes its main lock after a tanker strike", "dek": "Ships are waiting outside the Belgian port of Antwerp.",
            "linkedin_post": f"{report}\n\nSource: BBC", "copied": list(copied), "copied_cut": len(copied), "reports": []}


class CutRewrite(unittest.TestCase):
    def test_writer_is_told_what_was_cut_and_what_stayed(self):
        block = copy.brief_block([story(KEPT)])
        self.assertIn("cut for copying: Ships are waiting outside", block)
        self.assertIn(f"kept: {KEPT}", block)
        self.assertIn("dek (fixed): Ships are waiting", block)

    def test_longer_report_replaces_the_cut_one_and_keeps_the_dek(self):
        s = story(KEPT)
        dek = s["dek"]
        calls = []
        fixed = copy.rewrite_thin([s], ask=lambda p: calls.append(p) or [{"id": 0, "dek": "Another dek entirely.", "report": NEW}])
        self.assertEqual((fixed, len(calls), s["dek"], s["copied_cut"]), (["u"], 1, dek, 1))
        self.assertIn("date to reopen", s["linkedin_post"])

    def test_a_shorter_or_copying_answer_changes_nothing_and_is_not_asked_again(self):
        long = "A tanker struck the gate of the main lock on Sunday, and the lock in Antwerp has been closed since then."
        for answer in ([{"id": 0, "report": "Ships are waiting."}], [], [{"id": 0, "report": SOURCE}]):
            s = story(long)
            before, calls = _c.deepcopy(s), []
            self.assertEqual(copy.rewrite_thin([s], ask=lambda p: calls.append(p) or answer), [], answer)
            self.assertEqual((s["linkedin_post"], s["dek"], len(calls)), (before["linkedin_post"], before["dek"], 1), answer)

    def test_desk_sends_every_cut_story_in_the_one_call(self):
        weak = dict(story(KEPT), score=5.0, url="w")
        clean = dict(story(KEPT, copied=()), score=5.0, url="c")
        with mock.patch.object(copy, "rewrite_thin", return_value=[]) as call:
            desk.rewrite_thin([clean, weak])
        self.assertEqual([s["url"] for s in call.call_args[0][0]], ["w"])

    def test_the_writer_is_asked_for_why_it_matters_and_what_is_unknown(self):
        text = copy.prompt("x")
        self.assertIn("what is still unknown", text)
        self.assertIn("only what a source says", text)


if __name__ == "__main__":
    unittest.main()
