"""A ticker on the site or in a caption belongs to the company it stands beside (/c/microsoft/ showed AMZN, 28 Dec 2026)."""
import importlib.util
import json
import unittest
from pathlib import Path

from aidaily import desk, entities, platforms, site, sitepages  # noqa: F401  desk sets up what site needs

AMZN = {"exchange": "NASDAQ", "symbol": "AMZN"}


def post(company, ticker, head):
    return {"id": "2026-12-28-0001-1", "company": company, "ticker": ticker, "headlines": [head], "dek": "", "body": "", "topic": "Tech",
            "published": "2026-12-28T10:00:00+00:00", "status": "web"}


class Listings(unittest.TestCase):
    def test_a_company_page_never_borrows_the_ticker_of_an_article_that_only_names_it(self):
        rows = [post("Amazon", AMZN, "Amazon and Microsoft sign a deal"), post("Microsoft", None, "Microsoft cuts jobs")]
        page = sitepages.company_page("Microsoft", "microsoft", rows, "")
        self.assertNotIn("AMZN", page.split('<div class="prose wide">')[0])

    def test_the_page_of_a_listed_company_shows_its_own_listing(self):
        rows = [post("Amazon", None, "Amazon opens a site"), post("Microsoft", None, "Microsoft and Amazon agree")]
        self.assertIn("NASDAQ: AMZN", sitepages.company_page("Amazon", "amazon", rows, "").split('<div class="prose wide">')[0])

    def test_a_listing_that_is_not_the_companys_own_is_shown_nowhere(self):
        fih = {"exchange": "HKEX", "symbol": "2038"}  # FIH Mobile, a subsidiary
        p = post("Foxconn", fih, "Foxconn hires")
        self.assertIsNone(site.ticker_of(p))
        self.assertEqual(platforms.cashtag(p), "")
        self.assertIsNone(entities.proven("OpenAI", {"exchange": "NYSE", "symbol": "ORCL"}))
        self.assertEqual(entities.proven("Amazon", AMZN), AMZN)

    def test_every_row_names_its_source_and_no_two_companies_share_a_listing(self):
        rows = json.loads((Path(entities.__file__).with_name("listings.json")).read_text())["companies"]
        self.assertTrue(all(r["source"].startswith("http") for r in rows.values()))
        self.assertEqual(len(rows), len({(r["exchange"], r["symbol"]) for r in rows.values()}))

    def test_the_generator_stops_when_a_symbol_no_longer_carries_the_checked_name(self):
        spec = importlib.util.spec_from_file_location("build_listings", Path(__file__).resolve().parent.parent / "scripts" / "build_listings.py")
        b = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(b)
        directory = {("NASDAQ", sym): begins + " - Common Stock" for sym, begins in b.US.values()}
        directory[("NASDAQ", "MSFT")] = "Another Company - Common Stock"
        with self.assertRaisesRegex(SystemExit, "Microsoft MSFT"):
            b.build(directory, {"companies": {}}, "2026-12-28")

    def test_the_large_names_have_their_listing_and_names_that_are_something_else_do_not(self):
        for name, symbol in (("Microsoft", "MSFT"), ("Google", "GOOGL"), ("Meta", "META"), ("TSMC", "TSM"), ("J.P. Morgan", "JPM")):
            self.assertEqual(entities.listing(name)["symbol"], symbol, name)
        for name in ("Compass", "Nasdaq", "Square", "OpenAI", "Megaspeed", "Samsung", "Foxconn", "YouTube"):
            self.assertIsNone(entities.listing(name), name)

    def test_a_foreign_company_shows_its_home_listing(self):
        self.assertEqual(entities.listing("Hyundai Motor"), {"exchange": "KRX", "symbol": "005380"})

    def test_a_ticker_comes_from_the_company_field_never_from_the_text(self):
        p = post("", None, "Police set a price Target outside the Visa office in Block Square")
        self.assertIsNone(site.ticker_of(p))
        self.assertEqual(platforms.cashtag(p), "")


if __name__ == "__main__":
    unittest.main()
