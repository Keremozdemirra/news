"""The article's share image (og:image, and the thumb of every Bluesky link card) is the approved full-bleed cover look at
1200x630, not the white split panel of design v3 (owner, 2026-12-08, the EU/AWS article)."""
import re
import unittest
from pathlib import Path

from aidaily import site

POST = {"id": "t-1", "headlines": ["EU puts Azure and Amazon Web Services under Big Tech rules"], "credit": "Photo: A, CC BY 4.0, via Wikimedia Commons",
        "photo_kind": "company", "topic": "Tech"}


class OgCard(unittest.TestCase):
    def test_photo_fills_the_card_under_a_black_fade_with_white_sans_type(self):
        html = site.card_html(POST, Path("/tmp/x.jpg"))
        self.assertIn('class="ph"', html)                         # the photo is the background, full bleed
        self.assertIn("linear-gradient(to top,#000", html)        # the black fade
        self.assertIn("boardread.</div>", html)                   # the wordmark, top left
        self.assertIn("boardread.news", html)
        self.assertNotIn("data-credit", html)                     # the article carries the credit
        self.assertIn(f"width:{site.OG_W}px;height:{site.OG_H}px", html)
        self.assertEqual((site.OG_W, site.OG_H), (1200, 630))

    def test_no_white_panel_no_serif_no_accent(self):
        html = site.card_html(POST, Path("/tmp/x.jpg")) + site.card_html(POST, None)
        for old in ("Newsreader", "background:#FFFFFF", "background:#fff", "class=\"tab\"", "class=\"ln\""):
            self.assertNotIn(old, html)
        # white type and greys only: every hex colour has equal red, green and blue (no accent colour)
        for hexa in re.findall(r"#([0-9a-fA-F]{6})\b", html):
            self.assertEqual(hexa[0:2].lower(), hexa[2:4].lower(), hexa)
            self.assertEqual(hexa[2:4].lower(), hexa[4:6].lower(), hexa)

    def test_without_a_photo_the_headline_stands_on_black(self):
        html = site.card_html(POST, None)
        self.assertNotIn("<img", html)
        self.assertNotIn("data-credit", html)
        self.assertIn("background:#000", html)


class AddedLine(unittest.TestCase):
    def post(self, url):
        from aidaily import contribution
        c = {"type": "earlier", "label": "Earlier on BoardRead", "text": "On 2 Dec: a report.", "source": "BoardRead", "url": url}
        return {"id": "p", "contribution": c}

    def test_a_link_to_an_earlier_page_the_build_lacks_is_dropped_but_the_text_stays(self):
        from unittest import mock
        url = f"{site.SITE}/s/2026-12-02-1446-4/"
        with mock.patch("aidaily.contribution.stored", side_effect=lambda p: p["contribution"]):
            gone = site.added_line(self.post(url), rows=[{"id": "other"}])
            here = site.added_line(self.post(url), rows=[{"id": "2026-12-02-1446-4"}])
            unknown = site.added_line(self.post(url))
        self.assertNotIn("<a ", gone)
        self.assertIn("On 2 Dec: a report.", gone)
        self.assertIn(f'href="{url}"', here)
        self.assertIn(f'href="{url}"', unknown)


class SlogansAndSmallItems(unittest.TestCase):
    def test_the_slogan_is_gone_from_the_site_strings(self):
        self.assertEqual(site.TAGLINE, "BoardRead: business and world news")
        src = (Path(site.__file__).parent / "site.py").read_text()
        self.assertNotIn("moves business", src)
        self.assertNotIn("moves business", (Path(site.__file__).parent / "distribution.py").read_text())

    def test_the_play_footer_has_no_separator_dots_and_sources_have_a_tap_height(self):
        root = Path(site.__file__).resolve().parent.parent
        self.assertNotIn("</a> · <a", (root / "aidaily" / "play.py").read_text().split("playmore")[1].split("script")[0])
        self.assertIn("min-height:24px", (root / "assets-site" / "views.css").read_text())


if __name__ == "__main__":
    unittest.main()
