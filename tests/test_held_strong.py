"""Publish run 52386234210 (28 Dec 2026): strong stories held with nothing out on them. The batch's probe did not list the newsrooms,
so a story three of them carried was not "strong" there; and the repeat cuts removed the one sentence that stated a headline's death."""
import json
import unittest

from aidaily import copy, desk, site
from test_desk import Tmp, story

HEAD = "Helicopter crash in eastern Nepal kills all four on board"   # 2026-12-28-0023-3 as stored
DEK = "Simrik Air, a private operator, was flying from Kathmandu toward a hydropower plant in Dolakha district when it went down."
REPORT = "The victims were the pilot, a technician and two passengers. The helicopter carried workers and construction supplies for a hydroelectric project."
DIED = "All four people on board were killed."


class Probe(Tmp):
    def queued(self, outlets):
        """2026-12-28-0025-1: 8.9, three newsrooms, a full dek, every report sentence cut."""
        d = self.root / "out"
        (d / "pack").mkdir(parents=True)
        m, s = story(1)
        m["score"] = s["score"] = 8.9
        s.update(dek="Greaves finished the match on double four at Alexandra Palace, her third win of the event, which is a first for a woman.",
                 linkedin_post="", outlets=outlets, links=["https://y/2"])
        (d / "pack" / "manifest.json").write_text(json.dumps([m]))
        (d / "digest.json").write_text(json.dumps({"final": {"top": [s]}}))
        (path,) = desk.queue(d, batch="b", render=False)
        return json.loads(path.read_text())

    def test_three_newsrooms_make_the_probe_as_strong_as_the_post(self):
        post = self.queued(["Sky Sports", "BBC Sport", "The Guardian"])
        self.assertTrue(desk.strong_post(post))
        self.assertEqual(site.content_problems(post), [])
        self.assertNotIn("site page held back: empty body", post.get("held") or [])
        self.assertFalse(post.get("unrendered"))


class HeadlineDeath(unittest.TestCase):
    def test_the_gate_still_wants_the_death_stated(self):
        self.assertIn("headline claims a death the dek and report do not state", desk.headline_claims(HEAD, DEK, REPORT, True, True))
        self.assertEqual(desk.headline_claims(HEAD, DEK, f"{DIED} {REPORT}", True, True), [])

    def test_the_sentence_that_states_it_is_kept(self):
        written = f"{DIED} {REPORT}\n\nSource: Al Jazeera"
        cut = f"{REPORT}\n\nSource: Al Jazeera"
        self.assertEqual(copy.keep_claim(cut, written, DEK, HEAD), written)

    def test_nothing_is_added_where_it_is_stated_already_or_never_was(self):
        cut = f"{REPORT}\n\nSource: Al Jazeera"
        self.assertEqual(copy.keep_claim(cut, f"{DIED} {cut}", "Four people died in the crash.", HEAD), cut)
        self.assertEqual(copy.keep_claim(cut, cut, DEK, HEAD), cut)
        self.assertEqual(copy.keep_claim(cut, f"{DIED} {cut}", DEK, "Simrik Air grounds its fleet"), cut)

    def test_apply_keeps_it_through_both_repeat_cuts(self):
        source = f"{HEAD}. {DIED} {REPORT} {DEK}"
        s = {"title": "Nepal helicopter crash kills four", "summary": source, "source": "Al Jazeera", "url": "https://x/1",
             "newsrooms": ["Al Jazeera"], "links": []}
        copy.apply([s], [{"id": 0, "headline": HEAD, "dek": DEK, "linkedin_post": f"{DIED} {REPORT}\n\nSource: Al Jazeera"}])
        self.assertEqual(s["copy_status"], "ok")
        self.assertIn(DIED, s["linkedin_post"])
        self.assertEqual(desk.headline_claims(HEAD, s["dek"], copy.body_of(s["linkedin_post"]), True, True), [])


if __name__ == "__main__":
    unittest.main()
