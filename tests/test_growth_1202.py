"""Growth plan 2026-12-02: the authorship line and what BoardRead added on the article page, the rankings pages and the
"Cite this" block, signup source fields, the Threads entity tag and reply line, the newsletter referral and UTM links."""
import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest import mock

from aidaily import cite, desk, newsletter, platforms, rankingspage, site
from test_platforms import Env, post as tpost
from test_seo_google import art


def growth(**kw):
    return mock.patch.dict(desk.CONFIG, {"growth": {**desk.CONFIG.get("growth", {}), **kw}})


class ArticleLines(unittest.TestCase):
    def page(self, p):
        with mock.patch.object(site, "CORRECTIONS", {}):
            return site.story(p, [p, art("z")], cos={}, counts={})

    def test_the_authorship_line_is_visible_and_links_the_policy_pages(self):
        h = self.page(art())
        self.assertIn('<p class="process"><b>Written by an AI model, not a person,</b>', h)
        for path in ("/about/", "/standards/", "/corrections/"):
            self.assertIn(f'href="{site.BASE}{path}"', h.split('class="process"')[1].split("</p>")[0])
        self.assertLess(h.index('class="process"'), h.index('class="art-body"'))

    def test_json_ld_author_publisher_and_backstory_agree_with_the_line(self):
        ld = site.article_ld(art(), None)
        self.assertEqual(ld["author"]["name"], "BoardRead")
        self.assertEqual(ld["publisher"]["name"], "BoardRead")
        self.assertIn("AI model, not a person", ld["backstory"])
        self.assertIn("reuters", ld["backstory"].lower())

    def test_added_line_only_when_the_desk_stored_a_contribution(self):
        self.assertNotIn('class="added"', self.page(art()))
        c = {"type": "primary", "label": "From the filing", "text": "Revenue was $5 billion.", "source": "SEC", "url": "https://www.sec.gov/x"}
        h = self.page({**art(), "contribution": c})
        self.assertIn('<p class="added"><b>From the filing.</b> Revenue was $5 billion. <a href="https://www.sec.gov/x"', h)
        self.assertNotIn('class="added"', self.page({**art(), "contribution": {"type": "primary", "label": "x", "text": "t"}}))  # no source


class Signup(unittest.TestCase):
    def test_every_form_names_its_surface(self):
        h = site.signup_form("site-article")
        self.assertIn('name="utm_source" value="site"', h)
        self.assertIn('name="utm_medium" value="site-article"', h)

    def test_the_surface_label_is_clean(self):
        self.assertIn('value="foot"', site.signup_source('foot"><script>'.replace("<script>", "")))


class Rankings(unittest.TestCase):
    def test_pages_carry_sources_dates_and_a_citation(self):
        items = rankingspage.datasets({}, date(2026, 12, 2))
        slug, ds, rows = items[0]
        self.assertEqual(slug, "private-ai-valuations")
        h = rankingspage.page(slug, ds, rows)
        self.assertEqual(h.count('class="rk-src"'), len(rows))
        self.assertIn("Cite this", h)
        self.assertIn("Read 1 Dec 2026", h)
        self.assertIn(f'{site.SITE}/rankings/{slug}/', h)
        self.assertNotIn("<form", h)

    def test_a_ranking_without_enough_sourced_rows_is_not_listed(self):
        self.assertEqual([s for s, *_ in rankingspage.datasets({}, date(2026, 12, 2))], ["private-ai-valuations"])

    def test_build_writes_pages_and_sitemap_rows(self):
        sm = []
        with tempfile.TemporaryDirectory() as d, mock.patch.object(site, "page", lambda t, b, *a, **k: b):
            self.assertEqual(rankingspage.build(Path(d), sm, {}), 1)
            self.assertTrue((Path(d) / "rankings/index.html").exists())
            self.assertTrue((Path(d) / "rankings/private-ai-valuations/index.html").exists())
        self.assertEqual([u.rsplit("/", 3)[-2:] for u, _ in sm][-1], ["rankings", ""])

    def test_cite_block_text(self):
        h = cite.block("A title", "https://x.test/p/", "Read 1 Dec 2026", "ECB")
        self.assertIn("BoardRead. &quot;A title&quot;. Read 1 Dec 2026. Figures: ECB.", h)
        self.assertNotIn("https://x.test/p/</a></p><p", h)


class ThreadsGrowth(Env):
    def on(self, **kw):
        p = growth(**kw)
        p.start()
        self.addCleanup(p.stop)

    def test_tag_is_the_stories_company_when_the_headline_names_it(self):
        self.on(threads_entity_tag=True)
        self.assertEqual(platforms.threads_tag(tpost(company="Nvidia", headlines=["Nvidia tells lawmakers x"])), "Nvidia")
        # a company the headline and dek never name falls back to the section tag
        self.assertEqual(platforms.threads_tag(tpost(company="Acme", topic="Business")), "business")
        self.assertEqual(platforms.threads_tag(tpost(company="A.B. & Co", headlines=["A.B. & Co sells"])), "business")

    def test_tag_off_is_the_section_tag(self):
        self.on(threads_entity_tag=False)
        self.assertEqual(platforms.threads_tag(tpost(company="Nvidia", headlines=["Nvidia tells lawmakers x"])), "business")

    def test_reply_line_is_off_by_default(self):
        self.assertNotIn("Reply", platforms.threads_text(tpost()))

    def test_reply_line_goes_on_one_post_a_day(self):
        self.on(threads_reply_line=True)
        a, b = tpost(id="2026-12-02-0900-1"), tpost(id="2026-12-02-1000-1")
        with mock.patch.object(desk, "now", lambda: desk.datetime(2026, 12, 2, 9, 0, tzinfo=desk.timezone.utc)):
            self.assertEqual(platforms.threads_reply_line(a), platforms.REPLY_LINE)
            self.assertEqual(platforms.threads_reply_line(a), platforms.REPLY_LINE)  # a rerun of the same post
            self.assertEqual(platforms.threads_reply_line(b), "")
        self.assertNotIn("?", platforms.REPLY_LINE + platforms.REPLY_LINE_COMPANY)


class NewsletterGrowth(unittest.TestCase):
    def test_links_carry_the_email_label_when_utm_is_on(self):
        with growth(utm=True):
            self.assertIn("?utm_source=newsletter&utm_medium=email", newsletter.link({"id": "a"}))
            self.assertIn("utm_medium=social", desk.story_url("a", "bluesky"))
        with growth(utm=False):
            self.assertEqual(newsletter.link({"id": "a"}), desk.story_url("a"))

    def test_referral_line_follows_its_switch(self):
        with growth(newsletter_referral=False):
            self.assertNotIn("referral_code", newsletter.body([], "2026-12-02"))
        with growth(newsletter_referral=True):
            self.assertIn("?referral_code={{ subscriber.referral_code }}", newsletter.body([], "2026-12-02"))


if __name__ == "__main__":
    unittest.main()
