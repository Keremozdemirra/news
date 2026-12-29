"""Faults a visitor found on boardread.news, 28 Dec 2026."""
import json
import re
import unittest
from pathlib import Path

from aidaily import copy, desk, explainers, history, markets, site, views

ROOT = Path(__file__).resolve().parent.parent


class Faults(unittest.TestCase):
    def test_the_note_of_changes_does_not_take_the_price_change_class(self):
        css = (ROOT / "assets-site" / "views.css").read_text()
        self.assertIn(".chg{font:600 var(--t-meta)/1.3 var(--f);white-space:nowrap}", css)  # a price stays on one line
        self.assertNotIn('class="chg"', Path(history.__file__).read_text())  # the note is a sentence and must wrap

    def test_a_dollar_price_names_the_dollar_once(self):
        for key, unit in (("brent", "/bbl"), ("copper", "/t"), ("gold", "/oz")):
            self.assertTrue(markets.fmt(key, 93.05).startswith("$"))
            self.assertEqual(markets.after(markets.SERIES[key][1]), unit)
        m = {"series": {"copper": [["2026-10-01", 13000.0], ["2026-11-01", 13109.0]]}}
        html = explainers.value_html("copper", m)
        self.assertIn("$13,109</b><small>/t</small>", html)

    def test_a_unit_that_is_a_word_keeps_its_space(self):
        self.assertEqual("412.5" + markets.after("index"), "412.5 index")
        self.assertEqual("3.10" + markets.after("$ per gallon"), "3.10 per gallon")
        self.assertEqual("$93.05" + markets.after("$/bbl"), "$93.05/bbl")

    def test_a_headline_is_not_cut_inside_a_comparison(self):
        h = "Rayson Hi-Tech rises as much as 52% in Hong Kong debut"
        self.assertEqual(copy.trim_unsupported_cause(h, "The memory chip maker jumped in its listing.", ""), h)
        self.assertTrue(desk.CUT_SHORT.search("Rayson Hi-Tech rises as much"))
        self.assertFalse(desk.CUT_SHORT.search(h))
        for f in (ROOT / "queue").glob("*/post.json"):
            p = json.loads(f.read_text())
            self.assertIsNone(desk.CUT_SHORT.search((p.get("headlines") or [""])[0]), p["id"])

    def test_no_page_of_company_news_for_a_country_an_agency_or_an_armed_group(self):
        for name in ("Niger", "Hezbollah", "Houthis", "CIA", "G20", "South Africa", "House Ethics Committee", "US House"):
            self.assertFalse(site.company_like(name), name)
        for name in ("Counterpoint Research", "Korea Exchange", "Board Intelligence", "Cia Hering"):
            self.assertTrue(site.company_like(name), name)

    def test_the_front_tier_puts_the_words_above_the_picture_on_shared_rows(self):
        css = (ROOT / "assets-site" / "views.css").read_text()
        self.assertIn("grid-row:span 2;grid-template-rows:subgrid", css.split(".tier .tcell{")[1].split("}")[0])
        post = lambda i: {"id": f"2026-12-28-000{i}-1", "headlines": [f"Story {i}"], "dek": "d", "topic": "Tech", "score": 9 - i,  # noqa: E731
                          "published": f"2026-12-28T0{9 - i}:00:00+00:00", "sources": ["CNBC"], "_thumb": i == 2}
        html = views.front([post(i) for i in range(4)], {}, None)
        cell = re.search(r'<a class="story-link tcell".*?</a>', html, re.S).group(0)
        self.assertLess(cell.index('<h3 class="h-l">'), cell.rindex("<div>"))

    def test_a_picture_in_the_panel_is_drawn_whole_or_not_at_all_on_a_desktop(self):
        css = (ROOT / "assets-site" / "views.css").read_text()
        # after the rules for every width: before them, the subgrid rule wins and the words are drawn on top of one another
        self.assertLess(css.index(".tier .tcell{display:grid;grid-row:span 2"), css.index("@media(min-width:1001px){\n.tier{"))
        desk_only = css.split("@media(min-width:1001px){\n.tier{")[1].split("@keyframes whole")[0]
        self.assertIn(".tier .tcell>div+div{grid-column:2;grid-row:1/span 2;width:clamp(92px,8vw,128px)", desk_only)  # beside the headline
        self.assertIn(".newspanel .tier .tcell>div+div,.newspanel .rimg{visibility:hidden;animation:whole linear;animation-timeline:view(block);"
                      "animation-range:contain}", desk_only)
        self.assertNotIn("animation-timeline", css.split("@media(min-width:1001px){\n.tier{")[0].split(".panelbox{")[1])  # a phone scrolls the page


    def test_the_panel_keeps_its_own_scroll_and_ends_its_first_view_after_a_whole_story(self):
        css = (ROOT / "assets-site" / "views.css").read_text()
        self.assertIn("owner's decision of 27 Nov 2026, do not remove", css.split(".newspanel{height:var(--ph)}")[0][-260:])
        js = (ROOT / "assets-site" / "site.js").read_text()
        self.assertIn('".leadrow .story-link, .withlead li, .tier, ol > li"', js)
        self.assertIn("0.64 * h), hi = Math.max(360, 0.8 * h)", js)
        self.assertIn(".frail ul{display:flex;flex-direction:column;flex-wrap:wrap;", css)  # the rail shows whole rows

if __name__ == "__main__":
    unittest.main()
