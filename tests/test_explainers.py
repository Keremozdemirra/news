"""Evergreen explainers (E040): one page per official series, linked from /numbers/ and from articles that name it."""
import re
import unittest

from aidaily import explainers as X
from test_markets import data


def art(pid, headline, body=""):
    return {"id": pid, "headlines": [headline], "dek": "", "body": body}


class Explainers(unittest.TestCase):
    def test_eight_to_twelve_pages_each_with_a_primary_source(self):
        self.assertTrue(8 <= len(X.EXPLAINERS) <= 12)
        for slug, (q, key, words, how, (name, url)) in X.EXPLAINERS.items():
            self.assertTrue(q.endswith("?"), slug)
            self.assertTrue(url.startswith("https://www.ecb.europa.eu/") or url.startswith("https://home.treasury.gov/")
                            or url.startswith("https://www.eia.gov/") or url.startswith("https://www.worldbank.org/"), slug)
            self.assertTrue(words and how and name, slug)

    def test_a_page_shows_the_value_the_source_and_the_articles_that_name_it(self):
        rows = [art("a", "Brent climbs above $90"), art("b", "Gold miners merge", "Bullion rose.")]
        h = X.page("brent-crude", data(True), rows)
        self.assertIn("What is Brent crude?", h)
        self.assertIn('href="https://www.eia.gov/dnav/pet/hist/RBRTED.htm"', h)
        self.assertIn('<a href="/s/a/">Brent climbs above $90</a>', h)
        self.assertNotIn("/s/b/", h)
        self.assertIn('class="mv"', h)
        self.assertIn('href="/numbers/#brent"', h)
        self.assertEqual(h.count('href="/explain/'), len(X.EXPLAINERS) - 1)

    def test_with_data_lists_only_series_the_build_holds(self):
        self.assertEqual(X.with_data({}), [])
        self.assertIn("brent-crude", X.with_data(data(True)))

    def test_no_data_says_so(self):
        self.assertIn("No current figure", X.page("copper-price", {}, []))
        self.assertIn("No current figure", X.page("us-yield-curve", {}, []))

    def test_articles_link_at_most_two_explainers_on_whole_words(self):
        self.assertEqual(X.for_story(art("a", "ECB holds rates as euro slips")), ["euro-dollar", "ecb-deposit-rate"])
        self.assertEqual(X.for_story(art("b", "Goldman Sachs hires")), [])
        self.assertEqual(X.for_story(art("c", "Copper hits a record")), ["copper-price"])
        self.assertIn('href="/explain/copper-price/"', X.links_html(["copper-price"]))
        self.assertEqual(X.links_html([]), "")


if __name__ == "__main__":
    unittest.main()
