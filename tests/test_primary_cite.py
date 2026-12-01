"""A story from an institution's own feed (E038 primary sources): the writer is told it is the institution's statement,
and no headline, dek or report may have a newsroom or this site announce it."""
import unittest

from aidaily import copy, desk


def story(**kw):
    s = {"title": "ECB keeps deposit rate at 2%", "summary": "The Governing Council kept the deposit facility rate at 2%.",
         "source": "European Central Bank", "primary": "European Central Bank", "primary_urls": ["https://www.ecb.europa.eu/x"],
         "reports": [{"outlet": "Reuters", "title": "ECB holds", "summary": "The ECB left its deposit rate at 2%."}]}
    s.update(kw)
    return s


class PrimaryCite(unittest.TestCase):
    def test_the_writer_sees_the_institution_as_the_primary_source(self):
        block = copy.block([story()])
        self.assertIn("primary source: European Central Bank (the institution's own statement; the newsrooms report it)", block)
        self.assertNotIn("primary source:", copy.block([story(primary="", primary_urls=[])]))
        self.assertIn('no sentence says a newsroom\nor this site announced', copy.PROMPT)

    def test_a_newsroom_or_this_site_announcing_is_caught(self):
        for text, outlets in (("Reuters announced the ECB's decision on Thursday.", ["Reuters"]),
                              ("The rate decision was announced by BoardRead.", []),
                              ("The decision was released by the Financial Times.", ["Financial Times"]),
                              ("Bloomberg's announced figures show the cut.", ["Bloomberg"])):
            self.assertTrue(copy.newsroom_announces(text, outlets), text)
        for text in ("The ECB announced it kept rates, Reuters reported.", "Reuters reported the decision.",
                     "The bank announced the cut on Thursday."):
            self.assertEqual(copy.newsroom_announces(text, ["Reuters"]), "", text)

    def test_the_audit_holds_it(self):
        post = {"headlines": ["ECB keeps deposit rate at 2%"], "dek": "Reuters announced the decision on Thursday.",
                "body": "The Governing Council kept the rate at 2%.", "sources": ["Reuters"], "topic": "Economy",
                "created": "2026-12-01T09:00:00+00:00"}
        self.assertIn("dek has a newsroom announce the news: 'Reuters announced'", desk.audit(post))


if __name__ == "__main__":
    unittest.main()
