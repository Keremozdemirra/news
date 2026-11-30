import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

from aidaily import desk, sourcewatch

T0 = datetime(2026, 11, 30, 2, tzinfo=timezone.utc)
URL = "https://news.example/a"


def page(num="4.2", extra="", title="Inflation hits 4.2% in October"):
    return (f"<html><head><title>{title}</title></head><body><nav>menu 99</nav>"
            f"<p>Consumer prices rose by {num} percent over the year to October, the statistics office said on Tuesday.</p>"
            f"<p>Economists had expected a smaller increase and the central bank meets again next month.</p>{extra}</body></html>")


class Fake:
    def __init__(self, html):
        self.html = html

    def page(self, url):
        return self.html


POST = {"id": "2026-11-29-1000-1", "headlines": ["Prices rise 4.2 percent"], "body": "Prices rose by 4.2 percent.",
        "source_urls": [URL], "created": "2026-11-29T10:00:00+00:00", "status": "published"}


class Watch(unittest.TestCase):
    def setUp(self):
        self.path = Path(tempfile.mkdtemp()) / "sourcewatch.json"

    def night(self, html, hours=0):
        return sourcewatch.run(T0 + timedelta(hours=hours), Fake(html), self.path, {URL: [POST]})

    def test_fingerprint_holds_no_sentence_text(self):
        fp = sourcewatch.fingerprint(page())
        self.assertNotIn("consumer", str(fp).lower())
        self.assertEqual(list(fp["sents"].values()), [["4.2"]])

    def test_first_night_is_a_baseline_second_night_flags_a_number_the_article_states(self):
        self.assertEqual(self.night(page()), [])
        flags = self.night(page("4.4", title="Inflation hits 4.4% in October"), 24)
        self.assertEqual([(f["kind"], f["detail"]) for f in flags], [("number changed", "4.2 -> 4.4"), ("number changed", "headline 4.2% -> 4.4%")])
        self.assertEqual(self.night(page("4.4", title="Inflation hits 4.4% in October"), 48), [])  # a flag is recorded once

    def test_a_number_the_article_does_not_use_is_not_a_flag(self):
        post = dict(POST, headlines=["Prices rise"], body="Prices rose.")
        sourcewatch.run(T0, Fake(page()), self.path, {URL: [post]})
        self.assertEqual(sourcewatch.run(T0 + timedelta(hours=24), Fake(page("4.4")), self.path, {URL: [post]}), [])

    def test_correction_wording_flags(self):
        self.night(page())
        flags = self.night(page(extra="<p>Correction: an earlier version of this article misstated the month.</p>"), 24)
        self.assertEqual([f["kind"] for f in flags], ["correction note"])

    def test_unreachable_page_is_never_a_flag(self):
        self.night(page())
        self.assertEqual(self.night(None, 24), [])

    def test_open_flags_clear_on_ack_or_a_later_correction(self):
        self.night(page())
        self.night(page("4.4"), 24)
        t = T0 + timedelta(hours=25)
        self.assertEqual(len(sourcewatch.open_flags(t, desk._load(self.path, {}))), 1)
        sourcewatch.ack(POST["id"], self.path)
        self.assertEqual(sourcewatch.open_flags(t, desk._load(self.path, {})), [])

    def test_problem_line_names_the_article_and_the_change(self):
        self.night(page())
        self.night(page("4.4"), 24)
        with mock.patch.object(desk, "STATE", self.path.parent):
            (key, msg), = sourcewatch.problems(T0 + timedelta(hours=25))
        self.assertEqual(key, "source-changed")
        self.assertIn("2026-11-29-1000-1", msg)
        self.assertIn("4.2 -> 4.4", msg)


if __name__ == "__main__":
    unittest.main()
