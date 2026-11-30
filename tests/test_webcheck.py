"""The site guards that need no browser: page choice and the link and asset checker (scripts/linkcheck.py,
scripts/webcheck.py). The browser runs themselves are the `webcheck` workflow."""
import importlib.util
import json
import tempfile
import unittest
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent.parent / "scripts"


def load(name):
    spec = importlib.util.spec_from_file_location(name, SCRIPTS / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


LC, WC, LH = load("linkcheck"), load("webcheck"), load("lighthouse_budget")


def write(root, files):
    for rel, text in files.items():
        p = Path(root) / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text)


class Pages(unittest.TestCase):
    def test_the_newest_article_and_the_fixed_pages_are_chosen(self):
        with tempfile.TemporaryDirectory() as d:
            write(d, {"index.html": "x", "latest/index.html": "x", "play/index.html": "x",
                      "s/2026-11-26-1/index.html": "x", "s/2026-11-27-2/index.html": "x"})
            self.assertEqual(WC.pick_pages(d), ["/", "/latest/", "/play/", "/s/2026-11-27-2/"])

    def test_one_page_of_every_type_the_build_made(self):
        with tempfile.TemporaryDirectory() as d:
            write(d, {"index.html": "x", "follow/index.html": "x", "corrections/index.html": "x", "404.html": "x",
                      "s/a/index.html": "x", "t/markets/index.html": "x", "t/ai/index.html": "x", "c/sap/index.html": "x",
                      "archive/index.html": "x", "archive/2026-11-29/index.html": "x", "archive/2026-11-30/index.html": "x",
                      "week/index.html": "x", "week/2026-W48/index.html": "x"})
            self.assertEqual(WC.pick_pages(d), ["/", "/follow/", "/corrections/", "/week/", "/archive/", "/s/a/", "/t/markets/",
                                                "/c/sap/", "/archive/2026-11-30/", "/week/2026-W48/", "/404.html"])

    def test_lighthouse_budget_reads_scores_and_metrics(self):
        ok = {"categories": {c: {"score": 1} for c in LH.SCORES},
              "audits": {"largest-contentful-paint": {"numericValue": 1500}, "cumulative-layout-shift": {"numericValue": 0.001},
                         "total-blocking-time": {"numericValue": 0}, "total-byte-weight": {"numericValue": 270000}}}
        self.assertEqual(LH.verdict("/", ok), [])
        bad = json.loads(json.dumps(ok))
        bad["categories"]["accessibility"]["score"] = 0.9
        bad["audits"]["total-byte-weight"]["numericValue"] = 900000
        del bad["audits"]["cumulative-layout-shift"]
        got = " | ".join(LH.verdict("/", bad))
        for want in ("accessibility 0.9 under 0.95", "total-byte-weight 900000 over 600000 bytes", "cumulative-layout-shift None"):
            self.assertIn(want, got)

    def test_lighthouse_server_gzips_text_like_pages(self):
        import gzip
        import urllib.request
        with tempfile.TemporaryDirectory() as d:
            write(d, {"index.html": "<p>" + "x" * 5000, "a.woff2": "font"})
            srv, base = LH.serve_like_pages(d)
            try:
                with urllib.request.urlopen(urllib.request.Request(base + "/", headers={"Accept-Encoding": "gzip"})) as r:
                    self.assertEqual(r.headers["Content-Encoding"], "gzip")
                    self.assertTrue(gzip.decompress(r.read()).startswith(b"<p>xxx"))
                with urllib.request.urlopen(urllib.request.Request(base + "/a.woff2", headers={"Accept-Encoding": "gzip"})) as r:
                    self.assertIsNone(r.headers["Content-Encoding"])
            finally:
                srv.shutdown()

    def test_lighthouse_skips_noindex_articles(self):
        with tempfile.TemporaryDirectory() as d:
            write(d, {"s/2026-11-30-2/index.html": '<meta name="robots" content="noindex">', "s/2026-11-30-1/index.html": "ok"})
            self.assertEqual(LH.indexable_article(d), "/s/2026-11-30-1/")
            self.assertEqual(LH.newest_article(d), "/s/2026-11-30-2/")
        bad = {"categories": {c: {"score": 0.5 if c == "seo" else 1} for c in LH.SCORES}, "audits": {}}
        self.assertFalse(any("seo" in x for x in LH.verdict("/s/a/", bad, skip=("seo",))))

    def test_noise_is_ignorable_findings_are_not(self):
        self.assertTrue(WC.ignorable("GET /favicon.ico"))
        self.assertFalse(WC.ignorable("Uncaught TypeError: x is undefined"))


class Links(unittest.TestCase):
    def check(self, files, host=None):
        with tempfile.TemporaryDirectory() as d:
            site = Path(d) / "_site"
            write(site, files)
            if host:
                (Path(d) / "desk.json").write_text(json.dumps({"site_url": f"https://{host}"}))
            return LC.check(site)

    PAGE = '<html><head><meta property="og:image" content="/og/a.jpg"></head><body id="top">{}</body></html>'

    def test_a_clean_site_passes(self):
        self.assertEqual(self.check({"index.html": self.PAGE.format('<a href="/s/a/#sec">a</a><img src="/img/a.jpg" srcset="/img/a.jpg 1x, /img/a-2.jpg 2x"><a href="#top">t</a>'),
                                     "s/a/index.html": '<h2 id="sec">x</h2>', "img/a.jpg": "j", "img/a-2.jpg": "j", "og/a.jpg": "j"}), [])

    def test_a_missing_image_a_srcset_candidate_and_the_share_image_are_named(self):
        got = self.check({"index.html": self.PAGE.format('<img src="/img/gone.jpg" srcset="/img/a.jpg 1x, /img/gone-2.jpg 2x">'), "img/a.jpg": "j"})
        self.assertEqual(len(got), 3)
        self.assertTrue(all("missing" in g for g in got), got)

    def test_an_empty_file_is_named(self):
        self.assertIn("empty", self.check({"index.html": self.PAGE.format('<img src="/img/a.jpg">'), "img/a.jpg": "", "og/a.jpg": "j"})[0])

    def test_a_folder_needs_its_index_and_a_fragment_needs_its_id(self):
        got = self.check({"index.html": self.PAGE.format('<a href="/s/a/">a</a><a href="/s/b/#nope">b</a><a href="#nowhere">c</a>'),
                          "s/a/page.html": "x", "s/b/index.html": '<h2 id="yes"></h2>', "og/a.jpg": "j"})
        self.assertEqual(len(got), 3, got)

    def test_css_urls_and_json_ld_images_are_followed(self):
        ld = '<script type="application/ld+json">{"image": ["https://boardread.news/og/x.jpg"], "publisher": {"logo": {"url": "https://boardread.news/logo.png"}}}</script>'
        got = self.check({"index.html": self.PAGE.format(ld), "og/a.jpg": "j", "assets/a.css": "a{background:url(/img/bg.png)}b{background:url(data:image/png;base64,AA)}"},
                         host="boardread.news")
        self.assertEqual(len(got), 3, got)
        self.assertTrue(any("bg.png" in g for g in got))

    def test_external_links_and_mailto_are_not_fetched(self):
        self.assertEqual(self.check({"index.html": self.PAGE.format('<a href="https://example.com/x">x</a><a href="mailto:a@b.c">m</a><a href="//cdn.test/a.js">c</a>'), "og/a.jpg": "j"}), [])

    def test_a_query_string_does_not_hide_a_missing_file(self):
        self.assertEqual(len(self.check({"index.html": self.PAGE.format('<link rel="x" href="/assets/gone.css?v=1">'), "og/a.jpg": "j"})), 1)

    def test_the_committed_checker_runs_on_the_main_entry(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(LC.main([d]), 2)  # not a built site
            write(d, {"index.html": self.PAGE.format("")})
            self.assertEqual(LC.main([d]), 1)  # the og:image is missing


if __name__ == "__main__":
    unittest.main()
