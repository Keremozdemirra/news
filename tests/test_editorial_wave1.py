"""Excellence audit wave 1 (2026-11-30): E004, a headline may not assert a result, cause or total the dek and report do not
carry; E005, only articles with about 80 words of their own and two linked sources reach search, and no sitemap page is thin."""
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from aidaily import desk, site  # noqa: E402


class HeadlineClaims(unittest.TestCase):
    def test_a_number_the_text_never_states(self):
        got = desk.headline_claims("Clariant agrees to buy Ashland for $4.7 billion", "Ashland is listed in New York.",
                                   "Minerals Technologies is the buyer of the adsorbents business.")
        self.assertIn("headline number 4.7 is not in the dek or report", got)

    def test_a_number_written_another_way_is_carried(self):
        self.assertEqual(desk.headline_claims("Sales rise to $1,200 million", "Sales rose to $1200 million.", "Up from last year."), [])
        self.assertEqual(desk.headline_claims("Magnitude 5.0 quake shakes Los Angeles", "The quake measured 5 and shook the city.", ""), [])

    def test_names_with_digits_are_not_figures(self):
        self.assertEqual(desk.headline_claims("G7 ministers meet on Q3 data", "The ministers met in Rome.", "They met on data."), [])

    def test_a_cause_the_text_does_not_carry(self):
        got = desk.headline_claims("Wizards fire coach Brian Keefe after loss to the Magic",
                                   "Keefe was dismissed on Saturday.", "He coached the Wizards for two seasons and they fired him.")
        self.assertTrue(any("headline cause 'after loss to the Magic'" in x for x in got), got)

    def test_a_cause_the_text_carries(self):
        self.assertEqual(desk.headline_claims("Wizards fire coach Brian Keefe after loss to the Magic",
                                              "The Magic beat Washington on Friday and the team fired Keefe.", ""), [])

    def test_an_outcome_needs_a_word_of_its_kind(self):
        got = desk.headline_claims("France enters recession after GDP falls 0.2% in third quarter",
                                   "Two quarters of negative growth.", "The bureau reported the figure.")
        self.assertIn("headline claims a fall the dek and report do not state", got)
        self.assertNotIn("headline claims a fall the dek and report do not state",
                         desk.headline_claims("GDP falls 0.2%", "Output shrank 0.2% in the quarter.", ""))

    def test_words_that_only_look_like_outcomes(self):
        # the Korean currency, an infinitive and a noun are no claims
        self.assertEqual(desk.headline_claims("FSS inspects E9Pay after 2.5 billion won hacking loss",
                                              "A hack cost E9Pay 2.5 billion won, a loss the FSS now inspects.", ""), [])
        self.assertEqual(desk.headline_claims("Poll shows PP and Vox likely to win a majority", "A poll was published.", "It covers seats."), [])
        self.assertEqual(desk.headline_claims("Amazon and Meta talk about lifting the block on Muse", "They talk.", "Muse is an agent."), [])

    def test_audit_holds_new_posts_only(self):
        post = {"headlines": ["Clariant agrees to buy Ashland for $4.7 billion"], "dek": "Ashland is listed in New York.",
                "body": "Minerals Technologies is the buyer.", "topic": "Business"}
        new = desk.audit({**post, "created": "2026-12-01T09:00:00+00:00"})
        old = desk.audit({**post, "created": "2026-11-29T09:00:00+00:00"})
        self.assertTrue(any("headline number 4.7" in x for x in new), new)
        self.assertFalse(any("headline number" in x for x in old), old)


def article(words, rooms=("Reuters", "BBC"), urls=("https://reuters.com/a", "https://bbc.co.uk/b"), **kw):
    return {"id": "x", "headlines": ["H"], "dek": " ".join(["word"] * 10), "body": " ".join(["word"] * (words - 10)),
            "sources": list(rooms), "source_urls": list(urls), "topic": "Business", **kw}


class IndexGate(unittest.TestCase):
    def test_min_words_and_two_linked_sources(self):
        self.assertTrue(site.indexable(article(site.MIN_WORDS)))
        self.assertFalse(site.indexable(article(site.MIN_WORDS - 1)))
        self.assertIn(site.MIN_WORDS, (60, 80))  # 60 is the 7-day bridge (TODO 2026-12-07 in site.py), 80 the bar
        self.assertFalse(site.indexable(article(120, urls=("https://reuters.com/a", "https://www.reuters.com/b"))))
        self.assertFalse(site.indexable(article(120, rooms=("Reuters",))))
        self.assertFalse(site.indexable(article(120, short=True)))

    def test_own_words_leave_the_headline_out(self):
        self.assertEqual(site.own_words({"headlines": ["Four words of headline"], "dek": "Two words.", "body": "Three more words."}), 5)

    def test_a_thin_page_stays_out_of_the_sitemap(self):
        with tempfile.TemporaryDirectory() as d:
            for path, n in (("archive", 30), ("about", 200)):
                (Path(d) / path).mkdir()
                (Path(d) / path / "index.html").write_text(f"<nav>menu menu</nav><main>{' word' * n}</main>")
            self.assertFalse(site.worth_listing(d, f"{site.SITE}/archive/"))
            self.assertTrue(site.worth_listing(d, f"{site.SITE}/about/"))

    def test_the_closed_panel_and_menus_are_not_counted(self):
        self.assertEqual(site.page_words("<main><nav>a b c</nav><p>one two</p><details><summary>x</summary>y z</details></main>"), 2)


class BusinessAngle(unittest.TestCase):
    def test_business_sections_need_no_angle(self):
        for t in ("Markets", "Economy", "Business", "Tech", "AI"):
            self.assertTrue(site.indexable(article(90, topic=t)), t)

    def test_sport_culture_politics_and_world_need_one(self):
        for t in sorted(site.OFF_BUSINESS):
            self.assertFalse(site.indexable(article(90, topic=t, headlines=["Spurs beat Lakers 99-96 to reach the quarter-finals"])), t)

    def test_a_money_figure_a_market_a_company_word_or_a_regulation_is_one(self):
        for head in ("Sunrise on the Reaping takes $83.6 million at the box office", "NBA plans a 2 billion arena fund",
                     "Nvidia CEO is due to testify before Congress", "Swiss voters approve looser arms export rules",
                     "UK plans to charge streaming viewers the licence fee"):
            self.assertTrue(site.business_angle({"topic": "Politics", "headlines": [head], "dek": ""}), head)

    def test_a_ticker_is_one_but_the_company_field_is_not(self):
        p = {"topic": "Sport", "headlines": ["Barcelona beat Deportivo 5-1"], "dek": "Raphinha scored three.", "company": "Barcelona"}
        self.assertFalse(site.business_angle(p))
        self.assertTrue(site.business_angle(dict(p, ticker={"symbol": "MANU"})))

    def test_sport_words_that_look_like_business(self):
        for head in ("England won the series by seven runs", "Leeds agree a new deal with Calvert-Lewin", "Lakers trade for a guard"):
            self.assertFalse(site.business_angle({"topic": "Sport", "headlines": [head], "dek": ""}), head)


class HowMade(unittest.TestCase):
    def test_one_line_that_opens_into_the_panel(self):
        got = site.how_made({"id": "x", "headlines": ["H"], "sources": ["Reuters"], "source_urls": []}, {"feeds": 145})
        self.assertTrue(got.startswith('<details class="made"><summary><span class="how">How it was made</span></summary>'))  # the disclosure is under the sources
        self.assertNotIn(" open", got.split(">", 1)[0])
        self.assertIn("Report an error", got)


if __name__ == "__main__":
    unittest.main()
