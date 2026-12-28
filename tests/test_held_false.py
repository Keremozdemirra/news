"""Held stories scoring 8 or more, 14 to 28 Dec 2026, that no check had a reason to stop. Headlines, deks and reports are the
stored ones; the writer's cut sentence is rebuilt, since a post keeps no draft."""
import json
import unittest

from aidaily import copy, desk
from test_desk import Tmp, story

# 2026-12-24-1204-1: the report kept the other stakes and lost the sentence with the headline's
HEAD = "Goldman Sachs to buy 81.5% of Tmap Mobility for about 600 billion won"
DEK = "Goldman Sachs is set to pay around 600 billion won ($449 million) for control from SK Square, which owns 69.8% of the operator."
REPORT = ("Tmap Mobility said Thursday the deal values it at about 730 billion won. Financial investors hold 21.7% and KB Kookmin Bank "
          "owns 7.1%, and SK Square will buy out the financial investors under the deal.")
SAID = "Goldman Sachs agreed to buy 81.5% of Tmap Mobility."


def audited(**post):
    base = {"headlines": ["Ports reopen after storm"], "dek": "Ships queued outside the harbour.", "body": "", "topic": "Economy",
            "sources": ["CNA"], "created": "2026-12-28T10:00:00+00:00"}
    return desk.audit({**base, **post})


class Figure(unittest.TestCase):
    def test_the_sentence_that_states_the_headline_figure_is_kept(self):
        source = f"{SAID} {DEK} {REPORT}"
        s = {"title": "SK Square sells control of Tmap Mobility to a US bank", "summary": source, "source": "CNA", "url": "https://x/1", "newsrooms": ["CNA"], "links": []}
        copy.apply([s], [{"id": 0, "headline": HEAD, "dek": DEK, "linkedin_post": f"{SAID} {REPORT}\n\nSource: CNA"}])
        self.assertEqual(s["copy_status"], "ok")
        self.assertEqual(desk.figure_conflicts(HEAD, f"{s['dek']} {copy.body_of(s['linkedin_post'])}", HEAD), [])

    def test_nothing_is_added_when_the_writer_never_stated_it(self):
        self.assertEqual(copy.keep_figure(REPORT, REPORT, DEK, HEAD), REPORT)
        self.assertTrue(desk.figure_conflicts(HEAD, f"{DEK} {REPORT}", HEAD))


class Labels(unittest.TestCase):
    def test_culture_is_read_in_the_dek_too(self):
        got = audited(headlines=["Avengers: Doomsday post-credits scene limited to Infinity Vision"], topic="Culture",
                      dek="Disney confirmed to IGN that other screenings of the film will not include the scene.")
        self.assertNotIn("Culture label on a story with no culture in it", got)
        self.assertIn("Culture label on a story with no culture in it", audited(topic="Culture"))

    def test_a_company_announces_its_own_news(self):
        head = "Anthropic releases Claude Opus 5.6 and Sonnet 5.6 at unchanged prices"
        got = audited(headlines=[head], company="Anthropic", sources=["Anthropic", "CNBC"], topic="AI")
        self.assertFalse([x for x in got if "newsroom announce" in x], got)
        got = audited(headlines=["CNBC releases figures on the deal"], company="Anthropic", sources=["Anthropic", "CNBC"])
        self.assertTrue([x for x in got if "newsroom announce" in x], got)


class Leaning(unittest.TestCase):
    def test_what_the_sentence_itself_or_the_dek_has_said_is_not_leaning(self):
        self.assertFalse(copy.leans_alone("The Dodgers and Giants had held special uniform exemptions for Pride Night since 2023, "
                                          "and those exceptions are now gone.", "Commissioner Rob Manfred sent a memo."))
        self.assertFalse(copy.leans_alone("The three new fabs use 2nm+ technology.", "Samsung will build three more plants."))

    def test_what_nobody_said_still_is(self):
        for first in ("The two countries are to sign the agreement this week.", "It is the first such deal.",
                      "Those exceptions are now gone.", "The three new fabs also use it."):
            self.assertTrue(copy.leans_alone(first, "The negotiator spoke in Doral."), first)


class CardFigure(Tmp):
    def test_a_figure_the_article_does_not_state_is_left_off(self):
        d = self.root / "out"
        (d / "pack").mkdir(parents=True)
        m, s = story(1)
        s["figure"] = "$35,900"
        (d / "pack" / "manifest.json").write_text(json.dumps([m]))
        (d / "digest.json").write_text(json.dumps({"final": {"top": [s]}}))
        (path,) = desk.queue(d, batch="b", render=False)
        post = json.loads(path.read_text())
        self.assertEqual(post["figure"], "")
        self.assertFalse([x for x in post.get("held") or [] if x.startswith("figure states")])


if __name__ == "__main__":
    unittest.main()
