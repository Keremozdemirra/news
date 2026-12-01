"""The site's browser-side security: one Content-Security-Policy on every page, the games included; no inline script,
no inline event handler, nothing loaded from another host (so nothing that would need an SRI hash)."""
import re
import tempfile
import unittest
from pathlib import Path

from aidaily import play
from aidaily import site as S

ROOT = Path(__file__).resolve().parent.parent
PAGES = sorted((ROOT / "games").glob("*/index.html")) + sorted((ROOT / "assets-site").rglob("*.html"))
INLINE = re.compile(r"<script(?![^>]*\bsrc=)(?![^>]*type=\"application/(?:ld\+)?json\")[^>]*>", re.I)
HANDLER = re.compile(r"<[a-z][^>]*\son[a-z]+\s*=", re.I)
REMOTE = re.compile(r"<(?:script|link|img|iframe|source|video|audio)[^>]+(?:src|href)=\"(?:https?:)?//(?!boardread\.news)", re.I)


class Policy(unittest.TestCase):
    def test_the_policy_allows_this_origin_only(self):
        self.assertIn("default-src 'none'", S.CSP)
        self.assertIn("script-src 'self';", S.CSP)
        self.assertIn("base-uri 'none'", S.CSP)
        # the one outside host is Buttondown, and only as a form target: nothing loads from it
        self.assertIn("form-action 'self' https://buttondown.com;", S.CSP)
        self.assertNotRegex(S.CSP.replace("https://buttondown.com", ""), r"https?:|\*|'unsafe-eval'")
        self.assertNotRegex(S.CSP.split("script-src", 1)[1].split(";")[0], "unsafe-inline")

    def test_every_site_page_carries_it(self):
        html = S.page("T", "<p>x</p>", "d", "/x/")
        self.assertIn(S.SECURITY_META, html)
        self.assertEqual(len(INLINE.findall(html)), 0)

    def test_every_game_page_gets_it_when_copied(self):
        for src in sorted((ROOT / "games").glob("*/index.html")):
            with tempfile.TemporaryDirectory() as d:
                page = Path(d) / "index.html"
                page.write_text(src.read_text())
                play.secure(page)
                play.secure(page)  # twice: one policy, not two
                self.assertEqual(page.read_text().count("Content-Security-Policy"), 1, src.parent.name)

    def test_no_inline_script_handler_or_remote_asset_in_the_sources(self):
        for f in PAGES:
            t = f.read_text()
            rel = f.relative_to(ROOT)
            self.assertEqual(INLINE.findall(t), [], rel)
            self.assertIsNone(HANDLER.search(t), rel)
            self.assertIsNone(REMOTE.search(t), rel)


if __name__ == "__main__":
    unittest.main()
