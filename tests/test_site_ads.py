"""Google AdSense behind growth.adsense: off, every page is byte for byte what it was; on, the front page and articles carry
Google's tag under Google's documented nonce CSP, and the privacy page says so."""
import re
import unittest
from unittest import mock

from aidaily import desk
from aidaily import site as S

STRICT = ("default-src 'none'; img-src 'self' data:; font-src 'self'; style-src 'self' 'unsafe-inline'; script-src 'self'; "
          "connect-src 'self'; manifest-src 'self'; form-action 'self' https://buttondown.com; base-uri 'none'")
GOOGLE = ("object-src 'none'; script-src 'nonce-{n}' 'unsafe-inline' 'unsafe-eval' 'strict-dynamic' https: http:; "
          "base-uri 'none'")
SLOTS = {"article": "1111111111", "front": "2222222222"}


def on(slots=SLOTS):
    return mock.patch.dict(desk.CONFIG, {"growth": {**desk.CONFIG.get("growth", {}), "adsense": True}, "adsense_slots": slots})


def csp_of(html_):
    return re.search(r'http-equiv="Content-Security-Policy" content="([^"]*)"', html_).group(1)


class Off(unittest.TestCase):
    def test_the_switch_ships_off_with_no_slot(self):
        self.assertIs(desk.CONFIG["growth"]["adsense"], False)
        self.assertEqual(desk.CONFIG["adsense_slots"], {})
        self.assertFalse(S.ads_on())

    def test_the_policy_is_the_strict_one_byte_for_byte(self):
        self.assertEqual(S.CSP, STRICT)
        for ads in (False, True):
            h = S.page("T", "<p>x</p>", path="/s/a/", ads=ads)
            self.assertEqual(csp_of(h), STRICT)
            self.assertNotIn("googlesyndication", h)
            self.assertNotIn("nonce", h)
        self.assertEqual(S.ad_slot("article"), "")
        self.assertEqual(S.ad_slot("front"), "")

    def test_the_privacy_page_says_no_advertising(self):
        h = S.privacy_page()
        self.assertIn("No analytics. No advertising.", h)
        self.assertIn("Last updated 30 November 2026.", h)
        self.assertNotIn("AdSense", h)


class On(unittest.TestCase):
    def test_an_ad_page_carries_google_tag_under_google_policy(self):
        with on():
            h = S.page("T", S.ad_slot("article"), path="/s/a/", ads=True)
        n = re.search(r"'nonce-([A-Za-z0-9_-]{20,})'", csp_of(h)).group(1)
        self.assertEqual(csp_of(h), GOOGLE.format(n=n))
        self.assertIn(f'<script nonce="{n}" async src="https://pagead2.googlesyndication.com/pagead/js/adsbygoogle.js?client=ca-pub-5377850198821989" '
                      'crossorigin="anonymous"></script>', h)
        tags = re.findall(r"<script\b[^>]*>", h)
        self.assertTrue(tags)
        self.assertTrue(all(f'nonce="{n}"' in t for t in tags), tags)  # 'strict-dynamic' runs only what carries the nonce
        self.assertIn("/assets/ads.js", h)
        self.assertIn('<meta name="referrer" content="strict-origin-when-cross-origin">', h)  # Google's message needs a cross-origin referrer

    def test_the_nonce_differs_per_page(self):
        with on():
            a, b = (csp_of(S.page("T", "<p>x</p>", path="/", ads=True)) for _ in range(2))
        self.assertNotEqual(a, b)

    def test_other_pages_keep_the_strict_policy(self):
        with on():
            h = S.page("Privacy", S.privacy_page(), path="/privacy/")
        self.assertEqual(csp_of(h), STRICT)
        self.assertNotIn("googlesyndication", h)

    def test_a_slot_is_manual_labelled_and_needs_an_id(self):
        with on():
            a = S.ad_slot("article")
            self.assertIn('<p class="ad-lab">Advertisement</p>', a)
            self.assertIn('<ins class="adsbygoogle" data-ad-client="ca-pub-5377850198821989" data-ad-slot="1111111111"></ins>', a)
            self.assertNotIn("data-ad-format", a)  # a fixed-height unit: the stylesheet reserves the height
            self.assertEqual(S.ad_slot("nowhere"), "")
            h = S.page("T", "<p>x</p>", path="/s/a/", ads=True)
            self.assertNotIn("/assets/ads.js", h)  # no slot on the page, no slot script
        with on({}):
            self.assertEqual(S.ad_slot("article"), "")
        css = (S.ASSETS / "site.css").read_text()
        self.assertRegex(css, r"\.ad \.adsbygoogle\{[^}]*height:280px")
        self.assertIn(".ad", (S.ASSETS / "reader.js").read_text())  # the reader layer drops the slot

    def test_the_privacy_page_describes_google_ads(self):
        with on():
            h = S.privacy_page()
        self.assertNotIn("No advertising", h)
        self.assertNotIn("almost nothing", h)
        self.assertNotIn("Nothing is sold, and nothing here is used to profile you", h)
        self.assertIn("show ads from Google AdSense", h)
        self.assertIn("Google and its partners use cookies and similar technologies", h)
        self.assertIn("consent message", h)
        self.assertIn('href="https://policies.google.com/technologies/partner-sites"', h)
        self.assertIn("How Google uses information from sites or apps that use our services", h)
        self.assertIn('href="https://adssettings.google.com/"', h)
        self.assertIn("<li><b>Google:</b>", h)


if __name__ == "__main__":
    unittest.main()
