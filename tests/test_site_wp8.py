"""Site UX and tech audit of 2026-12-02 (WP8): one signup per page, related news by named entity, no empty block or repeated story,
no body of state ranked as a company, a truthful lastmod on every list page, the indexable counter, the /follow/ Email row.
The fixtures use the real headlines of the cases the audit and the owner found."""
import json
import os
import re
import tempfile
import unittest
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

os.environ.setdefault("DESK_SITE_OFFLINE", "1")
from aidaily import desk, play, seo, site, status, views
from test_desk import Tmp

NOW = datetime(2026, 12, 2, 10, 0, tzinfo=timezone.utc)
SIGNUP = re.compile(r'<form\b[^>]*action="[^"]*buttondown')


def row(pid, headline, hours=1, **kw):
    """A post as site.published() returns it (the fields the site code reads), published `hours` before NOW."""
    d = dict(id=pid, headlines=[headline], dek="", topic="Politics", status="web", sources=["Reuters", "BBC"], score=5, _thumb=False,
             published=(NOW - timedelta(hours=hours)).isoformat(), source_urls=["https://www.reuters.com/a", "https://www.bbc.com/b"])
    d.update(kw)
    return d


# the five stories of /s/2026-12-01-2011-2/ and its false neighbours, as they were on the live site
ALASKA = row("2026-12-01-2011-2", "Supreme Court justices divide over Alaska's seizure of a pilot's plane", 4, company="Alaska",
             orgs=["US Supreme Court", "Alaska"], dek="The dispute turns on the Excessive Fines Clause, which prohibits unduly harsh financial penalties.")
QUEBEC = row("2026-11-27-1738-1", "Canada's Supreme Court largely upholds Quebec's religious symbols ban", 90, orgs=[],
             dek="The 6-1 ruling found Quebec could shield Bill 21 from most court challenges.")
BOMBAY = row("2026-11-27-1412-1", "Bombay High Court refuses Tata Trusts a stay on Tata Sons board meeting", 91, topic="Business", company="Tata Sons",
             orgs=["Tata Sons", "Sir Dorabji Tata Trust", "RD Tata Trust"], dek="The board meets on Monday, and any outcome is subject to the court's final ruling.")
ASYLUM = row("2026-11-27-1042-2", "Supreme Court to weigh whether Trump asylum changes deny due process", 92, person="Donald Trump",
             dek="NPR reports an asylum ban, mass firings and new legal maneuvers have all but ended asylum in the US.")
TATA = row("2026-11-29-0536-1", "Tata Sons board is expected to advance an IPO proposal on November 30", 60, topic="Business", company="Tata Sons",
           orgs=["Tata Sons", "Bombay High Court"], dek="The proposal would list the holding company, and Noel Tata opposes it.")
NVIDIA_A = row("2026-11-27-1852-1", "Nvidia Blackwell chips turn up at Shanghai data center tied to Alice Huang", 70, topic="Tech", company="Nvidia",
               orgs=["Nvidia", "Gigabyte"], dek="Two Chinese companies installed the chips at the Yangtze River Delta Project.")
NVIDIA_B = row("2026-11-26-1446-7", "Nvidia halts chip shipments to four Southeast Asian countries", 80, topic="Tech",
               dek="The halt follows a new U.S. rule requiring licenses for companies in those countries to buy advanced A.I. chips.")
FRANCE_A = row("2026-12-01-1216-3", "France blocks 54 Russian media websites sanctioned by the EU", 20,
               dek="The media regulator ordered 54 sanctioned Russian sites delisted and blocked.")
FRANCE_B = row("2026-11-27-1227-5", "France enters recession after GDP falls 0.2% in third quarter", 100, topic="Economy",
               dek="The country has now posted two consecutive quarters of negative growth.")
CANADA = row("2026-12-01-0353-1", "Canada says AI tools appear involved in intrusion into government networks", 30, topic="Tech",
             dek="The intrusion hit several departments, officials said.")


class Related(unittest.TestCase):
    def ids(self, p, rows):
        return [o["id"] for o in site.related(p, rows)]

    def test_the_alaska_plane_story_lists_neither_quebec_nor_bombay_for_the_word_court(self):
        rows = [ALASKA, QUEBEC, BOMBAY, ASYLUM]
        self.assertEqual(self.ids(ALASKA, rows), [])
        self.assertEqual(site.shared_entities(ALASKA, QUEBEC), set())
        self.assertEqual(site.shared_entities(ALASKA, ASYLUM), set())  # "US Supreme Court" is all generic words

    def test_the_court_stories_do_not_pull_each_other_either_way(self):
        rows = [ALASKA, QUEBEC, BOMBAY, ASYLUM]
        for p in (QUEBEC, BOMBAY, ASYLUM):
            self.assertFalse({"2026-12-01-2011-2"} & set(self.ids(p, rows)), p["id"])

    def test_a_shared_company_or_court_by_name_still_relates(self):
        self.assertEqual(self.ids(BOMBAY, [BOMBAY, TATA, QUEBEC]), [TATA["id"]])  # Tata Sons, and the Bombay High Court by name
        self.assertEqual(self.ids(NVIDIA_B, [NVIDIA_B, NVIDIA_A]), [NVIDIA_A["id"]])  # an untagged story: the first word of its headline is the name
        self.assertIn("nvidia", site.shared_entities(NVIDIA_B, NVIDIA_A))

    def test_a_country_alone_is_not_a_shared_entity(self):
        self.assertEqual(self.ids(FRANCE_A, [FRANCE_A, FRANCE_B]), [])  # a Russian-media block and a recession share France only
        self.assertEqual(site.shared_entities(CANADA, QUEBEC), set())  # nor do Canada's Supreme Court and a Canadian cyber intrusion

    def test_a_company_tag_made_of_generic_words_does_not_match_by_itself(self):
        a = row("h1", "House passes bill to speed energy permits, sending it to Trump", company="House", orgs=["House", "White House"])
        b = row("h2", "House votes 419-4 for bill to force release of remaining Epstein files", company="House", orgs=["House", "Justice Department"])
        self.assertEqual(self.ids(a, [a, b]), [])
        self.assertEqual(site.entities_of(a) & {"house", "white house"}, set())

    def test_old_posts_without_orgs_company_or_person_still_have_their_text_names(self):
        a = row("o1", "Samsung plans to show its first humanoid robot at CES in January", topic="Tech", dek="The Samsung robot has two arms.")
        b = row("o2", "Samsung unveils humanoid robot ahead of CES", topic="Tech", dek="Samsung shows the robot.")
        self.assertEqual(self.ids(a, [a, b]), ["o2"])

    def test_empty_and_one_row_inputs(self):
        self.assertEqual(site.related(ALASKA, []), [])
        self.assertEqual(site.related(ALASKA, [ALASKA]), [])
        bare = row("b", "A story with nothing named in it at all", dek="")
        self.assertEqual(site.related(bare, [bare, ALASKA]), [])

    def test_every_related_item_shares_an_entity_on_the_real_posts(self):
        """The scorecard's 7b over every story of the repository's own posts: nothing listed without a shared entity."""
        news = [p for p in site.published() if not site.is_sport(p)]
        for p in news[:60]:
            for o in site.related(p, news):
                self.assertTrue(site.shared_entities(p, o), (p["id"], o["id"]))


class Bodies(unittest.TestCase):
    def test_house_estonia_and_a_party_are_not_companies(self):
        for name in ("House", "Estonia", "People's Party", "Senate", "White House", "Bank of Japan", "European Central Bank", "Labour Party"):
            self.assertFalse(site.company_like(name), name)
        for name in ("Nvidia", "Tata Sons", "Party City", "Union Pacific", "Western Union", "Iceland Foods", "Georgia-Pacific", "Meta",
                     "Bank of America", "Bank of Montreal", "Bank of Ireland", "Bank of New York Mellon", "Congress Group",
                     "Assembly Biosciences"):
            self.assertTrue(site.company_like(name), name)
        # "america" is a generic word of its own (half the news carries it), so "Bank of America" alone gives no related-news key
        for name in ("Bank of Montreal", "Bank of Ireland"):
            self.assertNotEqual(site._entity_key(name), "", name)

    def test_named_central_banks_are_not_companies(self):
        for name in ("Bank of England", "Bank of Canada", "Bank of Korea", "the Bank of Japan"):
            self.assertFalse(site.company_like(name), name)

    def test_a_country_with_a_ticker_or_logo_is_the_company(self):
        self.assertTrue(site.company_like("Iceland", [{"logo_names": ["Iceland"]}]))
        self.assertTrue(site.company_like("Georgia", [{"ticker": "NYSE:X"}]))
        self.assertFalse(site.company_like("Georgia", [{"logo_names": []}]))

    def test_the_week_ranking_and_the_company_pages_leave_them_out(self):
        rows = [row(f"{n}-{i}", f"{n} story {i}", hours=i + 1, company=n) for n in ("House", "Estonia", "Nvidia", "Apple", "Tata Sons", "People's Party")
                for i in range(3)]
        rows.sort(key=lambda p: p["published"], reverse=True)
        self.assertEqual({n for n, _, _ in site.most_covered(rows, 20)}, {"Nvidia", "Apple", "Tata Sons"})
        self.assertEqual(sorted(site.companies(rows)), ["apple", "nvidia", "tata-sons"])
        self.assertIn("nvidia", site.covered_list(rows, site.companies(rows), 5))
        self.assertNotIn("House", site.covered_list(rows, site.companies(rows), 5))


def post(self, pid, hours_ago, **kw):
    d = dict(status="published", published=(NOW - timedelta(hours=hours_ago)).isoformat(), headlines=[f"Story {pid}"], dek="Dek.",
             body="First.\nSecond.", sources=["CNBC", "Financial Times"], source_urls=["https://www.cnbc.com/a", "https://www.ft.com/b"], topic="Business", score=5)
    d.update(kw)
    # the build's content gate wants a headline's figures in the dek or the report: the headline is the first line of the report here
    d["body"] = f'{d["headlines"][0]}.\n{d["body"]}'
    self.write_post(pid, **d)
    (desk.MEDIA / pid).mkdir(parents=True, exist_ok=True)


class Built(Tmp):
    """One build of a small site with every page type the real one has: front, sections, articles with and without a photo or a company,
    company and person pages, sport, week, archive, the fixed pages, the 404, the status page."""
    PER = 4

    def setUp(self):
        super().setUp()
        clock = mock.patch.object(desk, "now", return_value=NOW)
        clock.start()
        self.addCleanup(clock.stop)
        per = mock.patch.object(site, "PER", self.PER)
        per.start()
        self.addCleanup(per.stop)
        for i in range(3):
            post(self, f"2026-12-02-0{i}00-1", 1 + i, headlines=[f"Nvidia story {'one two three'.split()[i]} about chips"], company="Nvidia", topic="Tech", score=9 - i)
            post(self, f"2026-12-02-0{i}30-1", 1.5 + i, headlines=[f"Apple story {'one two three'.split()[i]} about phones"], company="Apple", topic="Tech")
        post(self, "2026-12-01-2011-2", 14, headlines=[ALASKA["headlines"][0]], dek=ALASKA["dek"], company="Alaska", orgs=ALASKA["orgs"], topic="Politics")
        post(self, "2026-11-27-1738-1", 20, headlines=[QUEBEC["headlines"][0]], dek=QUEBEC["dek"], topic="Politics")
        post(self, "2026-11-27-1412-1", 21, headlines=[BOMBAY["headlines"][0]], dek=BOMBAY["dek"], company="Tata Sons", orgs=BOMBAY["orgs"], topic="Business")
        post(self, "2026-12-01-2303-1", 15, headlines=["House passes bill to speed energy permits, sending it to Trump"], company="House", topic="Politics")
        post(self, "2026-12-01-2339-2", 16, headlines=["House votes 419-4 for bill to force release of remaining Epstein files"], company="House", topic="Politics")
        post(self, "2026-12-01-1359-1", 17, headlines=["Estonia closes its Friendship Bridge border crossing with Russia"], company="Estonia", topic="World")
        post(self, "2026-12-01-1400-1", 18, headlines=["Estonia asks the EU for help at the border"], company="Estonia", topic="World")
        for i in range(10):
            post(self, f"2026-11-30-1{i}00-1", 30 + i, headlines=[f"Markets wrap {'abcdefghij'[i]}"], topic="Markets")
        post(self, "2026-12-01-0900-1", 19, headlines=["The club wins the cup"], topic="Sport", sources=["BBC", "Sky"], source_urls=["https://www.bbc.com/a", "https://www.sky.com/b"])
        self.out = self.build()

    def build(self, newsletter_url=""):
        stub = lambda *a: a[-1].write_bytes(b"jpg") or True  # noqa: E731
        crop = lambda ph, dest, *a, **k: dest.write_bytes(b"jpg") or True  # noqa: E731
        with mock.patch.object(site, "og_image", side_effect=stub), mock.patch.object(site, "share_card", side_effect=stub), \
                mock.patch.object(site, "crop_image", side_effect=crop), mock.patch.dict(desk.CONFIG, {"newsletter_url": newsletter_url}), \
                mock.patch.object(status, "fetch_runs", return_value=[]), mock.patch.object(play, "hub_card", return_value=None):  # no Chrome here
            out = site.build(self.root / "_site")
        status.write(out / "status", runs=[])  # the command line does this after the build
        return out

    def pages(self):
        return {str(f.relative_to(self.out)): f.read_text() for f in self.out.rglob("*.html")}

    def test_every_built_page_has_at_most_one_signup_form_and_the_chrome_pages_exactly_one(self):
        pages = self.pages()
        self.assertGreater(len(pages), 25)
        counts = {k: len(SIGNUP.findall(v)) for k, v in pages.items()}
        self.assertEqual({k: n for k, n in counts.items() if n > 1}, {})
        for k in ("index.html", "about/index.html", "follow/index.html", "latest/index.html", "week/index.html", "board/index.html",
                  "s/2026-12-01-2011-2/index.html", "t/tech/index.html", "c/nvidia/index.html", "corrections/index.html", "status/index.html"):
            self.assertEqual(counts.get(k), 1, k)
        self.assertEqual(counts["404.html"], 1)

    def test_the_audit_names_a_page_with_two_forms(self):
        self.assertEqual([e for e in seo.audit(self.out, site.SITE) if "signup" in e[2]], [])
        f = self.out / "s" / "2026-12-01-2011-2" / "index.html"
        f.write_text(f.read_text().replace("</main>", site.signup_form("second") + "</main>"))
        found = [e for e in seo.audit(self.out, site.SITE) if "signup" in e[2]]
        self.assertEqual(found, [("error", "/s/2026-12-01-2011-2/", "2 email signup forms on one page")])

    def test_the_alaska_article_has_no_related_block_with_court_stories(self):
        h = self.pages()["s/2026-12-01-2011-2/index.html"]
        self.assertNotIn("Related news", h)
        self.assertIn('class="related more"', h)  # the section's newest stories under the section's own name, not "related"
        for gone in ("Bombay", "Trump asylum"):
            self.assertNotIn(gone, h)

    def test_house_and_estonia_have_no_company_page_and_no_ranking_row(self):
        for d in ("c/house", "c/estonia"):
            self.assertFalse((self.out / d).exists(), d)
        self.assertTrue((self.out / "c" / "nvidia" / "index.html").exists())
        wk = self.pages()["week/index.html"]
        self.assertNotRegex(wk, r'<h3?[^>]*>\s*(House|Estonia)\b|class="h-s">(House|Estonia)<')
        h = self.pages()["s/2026-12-01-2303-1/index.html"]
        self.assertNotIn('href="/c/house/"', h)

    def test_the_front_page_lists_no_story_twice_in_the_panel_or_in_the_rail_and_the_rail_is_the_newest(self):
        h = self.pages()["index.html"]
        panel = re.search(r'<div class="topstories">.*?</div>\s*</div>\s*(?=<aside)', h, re.S)
        rail = re.search(r'<aside class="frail.*?</aside>', h, re.S)
        self.assertTrue(rail and panel)
        in_panel = re.findall(r'<a class="(?:row[^"]*|story-link(?: tcell)?)" href="/s/([^/"]+)/"', panel.group(0))
        in_rail = re.findall(r'href="/s/([^/"]+)/"', rail.group(0))
        self.assertTrue(in_rail)
        self.assertEqual(len(in_panel), len(set(in_panel)))
        self.assertEqual(len(in_rail), len(set(in_rail)))
        on_latest = re.findall(r'<a class="row[^"]*" href="/s/([^/"]+)/"', self.pages()["latest/index.html"])
        self.assertEqual(len(on_latest), self.PER)
        self.assertEqual(in_rail[:self.PER], on_latest)  # the same newest stories as /latest/, in the same order

    def test_the_board_hero_has_no_empty_photo_block(self):
        h = self.pages()["board/index.html"]
        self.assertIn('<section class="hero', h)
        self.assertNotRegex(h, r'<div class=["\']?ph["\']?>\s*</div>')
        self.assertIn("nophoto", h)  # none of the fixture articles has a photo

    def test_later_pages_of_a_list_carry_their_own_newest_date(self):
        sm = ET.fromstring((self.out / "sitemap.xml").read_bytes())
        ns = {"s": "http://www.sitemaps.org/schemas/sitemap/0.9"}
        mod = {u.find("s:loc", ns).text: (u.find("s:lastmod", ns).text if u.find("s:lastmod", ns) is not None else None) for u in sm.findall("s:url", ns)}
        p1, p2, p3 = (mod[f"{site.SITE}/latest/" + x] for x in ("", "page/2/", "page/3/"))
        self.assertEqual(len({p1, p2, p3}), 3)
        self.assertGreater(p1, p2)
        self.assertGreater(p2, p3)
        self.assertEqual([e for e in seo.audit(self.out, site.SITE) if "lastmod of its first page" in e[2]], [])
        rows = [p for p, _ in desk.posts() if p.get("topic") != "Sport"]
        rows.sort(key=lambda p: p["published"], reverse=True)
        self.assertEqual(p2, site.iso(rows[self.PER]["published"]))  # the newest article that page shows

    def test_the_follow_page_has_an_email_row_that_leads_to_the_signup(self):
        h = self.pages()["follow/index.html"]
        m = re.search(r'<li><a href="(#em-foot)"[^>]*>.*?<b>Email</b>.*?</li>', h, re.S)
        self.assertTrue(m, "no Email row")
        self.assertIn('id="em-foot"', h)  # the footer form is the target
        self.assertNotIn("weekly top ten by email", h)
        self.assertIn("The daily email, weekdays at 17:30 UTC.", m.group(0))

    def test_the_email_row_uses_the_newsletter_address_when_there_is_one(self):
        out = self.build("https://news.example/subscribe")
        h = (out / "follow" / "index.html").read_text()
        self.assertRegex(h, r'<li><a href="https://news.example/subscribe"[^>]*>.*?<b>Email</b>')

    def test_the_built_xml_files_are_well_formed_and_audited(self):
        for name in ("sitemap.xml", "news-sitemap.xml", "feed.xml"):
            ET.fromstring((self.out / name).read_bytes())
        (self.out / "news-sitemap.xml").write_text("<urlset><url></urlset>")
        self.assertTrue([e for e in seo.audit(self.out, site.SITE) if e[0] == "error" and "not well-formed" in e[2]])

    def test_every_internal_link_and_asset_of_every_page_exists(self):
        from importlib import util
        spec = util.spec_from_file_location("linkcheck", Path(__file__).resolve().parent.parent / "scripts" / "linkcheck.py")
        lc = util.module_from_spec(spec)
        spec.loader.exec_module(lc)
        self.assertEqual([e for e in seo.audit(self.out, site.SITE) if e[0] == "error"], [])
        # the #fragments of the explainers point at the rate series the offline fixture does not have
        self.assertEqual([f for f in lc.check(self.out) if "on /numbers/" not in f], [])

    def test_the_status_json_counts_what_search_can_see(self):
        s = json.loads((self.out / "status" / "status.json").read_text())
        ix = s["indexing"]
        self.assertEqual(ix["window_hours"], 48)
        self.assertGreater(ix["articles"], 10)
        self.assertEqual(sum(ix["own_words"]["buckets"].values()), ix["articles"])


class Indexing(unittest.TestCase):
    def test_the_distribution_and_the_counts_at_each_bar(self):
        def article(pid, hours, words, **kw):
            return row(pid, f"Story {pid} about Nvidia", hours, topic="Business", dek=" ".join(["w"] * words), body="", so_what="", **kw)
        rows = [article("a", 1, 10), article("b", 2, 35), article("c", 3, 45), article("d", 4, 65), article("e", 5, 90),
                article("f", 6, 90, short=True), article("g", 7, 90, sources=["Reuters"], source_urls=["https://www.reuters.com/a"]),
                article("old", 60, 90)]
        r = site.indexing(rows, NOW)
        self.assertEqual(r["articles"], 7)  # "old" is outside the 48 hours
        self.assertEqual(r["indexable"], 2)  # d and e
        self.assertEqual(r["share"], round(2 / 7, 3))
        self.assertEqual(r["all_articles"], 8)
        self.assertEqual(r["own_words"]["buckets"], {"0-19": 1, "20-39": 1, "40-59": 1, "60-79": 1, "80+": 3})
        self.assertEqual(r["own_words"]["median"], 65)
        self.assertEqual(r["blocked_by"], {"own words": 3, "short": 1, "newsrooms": 1, "linked sources": 1})
        self.assertEqual(r["indexable_at_min_words"], {"30": 4, "40": 3, "50": 2, "60": 2, "80": 1})
        self.assertEqual([p["id"] for p in rows if not site.index_blockers(p)], [p["id"] for p in rows if site.indexable(p)])

    def test_nothing_published_gives_no_share_and_no_crash(self):
        r = site.indexing([], NOW)
        self.assertEqual((r["articles"], r["indexable"], r["share"], r["own_words"]["median"]), (0, 0, None, None))
        self.assertEqual(sum(r["own_words"]["buckets"].values()), 0)

    def test_the_blockers_agree_with_indexable_on_the_real_posts(self):
        for p in site.published():
            self.assertEqual(not site.index_blockers(p), bool(site.indexable(p)), p["id"])


class SeoWarnings(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)

    def feed(self, *stamps):
        items = "".join(f"<item><pubDate>{s}</pubDate></item>" for s in stamps)
        (self.root / "feed.xml").write_text(f'<rss version="2.0"><channel>{items}</channel></rss>')

    def news(self, *dates):
        body = "".join(f"<url><loc>{site.SITE}/s/{i}/</loc><news:news><news:publication><news:name>B</news:name><news:language>en</news:language></news:publication>"
                       f"<news:publication_date>{d}</news:publication_date><news:title>T</news:title></news:news></url>" for i, d in enumerate(dates))
        (self.root / "news-sitemap.xml").write_text('<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9" '
                                                    f'xmlns:news="http://www.google.com/schemas/sitemap-news/0.9">{body}</urlset>')

    def warnings(self):
        return [m for lv, _, m in seo.audit(self.root, site.SITE, now=NOW) if lv == "warn" and "newer than its newest" in m]

    def test_a_news_sitemap_behind_the_feed_is_named(self):
        # 2026-12-02: newest news item 23:42Z, feed to 08:30Z
        self.feed("Wed, 02 Dec 2026 08:30:38 +0000", "Wed, 02 Dec 2026 07:00:00 +0000", "Wed, 02 Dec 2026 02:00:00 +0000", "Tue, 01 Dec 2026 23:42:09 +0000")
        self.news("2026-12-01T23:42:09Z")
        self.assertEqual(len(self.warnings()), 1)

    def test_a_fresh_empty_or_quiet_news_sitemap_is_not(self):
        self.feed("Wed, 02 Dec 2026 08:30:38 +0000", "Wed, 02 Dec 2026 07:00:00 +0000", "Wed, 02 Dec 2026 02:00:00 +0000")
        self.news("2026-12-02T08:00:00Z")
        self.assertEqual(self.warnings(), [])  # 30 minutes behind
        self.feed("Wed, 02 Dec 2026 08:30:38 +0000", "Wed, 02 Dec 2026 07:00:00 +0000")
        self.news("2026-12-01T23:42:09Z")
        self.assertEqual(self.warnings(), [])  # only two newer stories
        self.feed()
        self.assertEqual(self.warnings(), [])  # an empty feed
        self.feed("Wed, 02 Dec 2026 08:30:38 +0000", "Wed, 02 Dec 2026 07:00:00 +0000", "Wed, 02 Dec 2026 06:00:00 +0000")
        self.news()
        self.assertEqual(len(self.warnings()), 1)  # nothing indexable at all while the desk publishes


class EmptySite(Tmp):
    def test_a_site_with_no_articles_builds_a_noindex_front_page_outside_the_sitemap(self):
        stub = lambda *a: a[-1].write_bytes(b"jpg") or True  # noqa: E731
        with mock.patch.object(site, "og_image", side_effect=stub), mock.patch.object(site, "share_card", side_effect=stub), \
                mock.patch.object(status, "fetch_runs", return_value=[]), mock.patch.object(play, "hub_card", return_value=None):
            out = site.build(self.root / "_site")
        status.write(out / "status", runs=[])
        h = (out / "index.html").read_text()
        self.assertIn("No articles yet.", h)
        self.assertIn('<meta name="robots" content="noindex">', h)
        self.assertEqual(len(SIGNUP.findall(h)), 1)
        self.assertNotIn(f"<loc>{site.SITE}/</loc>", (out / "sitemap.xml").read_text())
        self.assertEqual([e for e in seo.audit(out, site.SITE) if e[0] == "error"], [])
        self.assertEqual(json.loads((out / "status" / "status.json").read_text())["indexing"]["articles"], 0)

    def test_the_rail_is_left_out_when_the_panel_already_shows_every_story(self):
        rows = [dict(row(f"r{i}", f"Story number {i} of the day", hours=i + 1), _thumb=False) for i in range(6)]
        h = views.front(rows, {}, None)
        self.assertNotIn('class="frail', h)
        self.assertIn('class="topstories"', h)


if __name__ == "__main__":
    unittest.main()
