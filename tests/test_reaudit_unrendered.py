"""2026-12-28-0025-1: held "empty body" before the newsroom count reached the check. The fix let its page through, and the
row stayed held, because an unrendered post was never looked at again."""
import json
import unittest
from datetime import timedelta
from pathlib import Path
from unittest import mock

from aidaily import desk
from test_desk import Tmp


class Unrendered(Tmp):
    def held(self, **extra):
        post = {"id": "2026-12-28-0025-1", "status": "held", "unrendered": True, "score": 8.9, "tier": "instagram",
                "headlines": ["Beau Greaves beats Jack Drayton 4-2, first woman in PDC World last 16"],
                "dek": "Greaves finished the match on double four at Alexandra Palace, her third win of the event, "
                       "which is a first for a woman.",
                "body": "", "sources": ["The Guardian", "Sky Sports", "BBC Sport"], "urls": ["https://a.example/1"],
                "source_urls": ["https://a.example/1"], "topic": "Politics", "held": ["site page held back: empty body"],
                "created": (desk.now() - timedelta(hours=1)).isoformat(), **extra}
        path = desk.QUEUE / post["id"] / "post.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(post))
        return path

    def run_it(self):
        with mock.patch.object(desk, "audit", return_value=[]), mock.patch.object(desk, "headline_claims", return_value=[]):
            return desk.reaudit_held()

    def test_a_page_that_can_be_built_now_goes_to_the_site_alone(self):
        path = self.held()
        self.assertEqual(self.run_it(), ["2026-12-28-0025-1"])
        post = json.loads(path.read_text())
        self.assertEqual((post["status"], post["tier"]), ("web", "web"))  # nothing was drawn: never a platform
        self.assertNotIn("held", post)
        self.assertEqual(post["visual"], "none")

    def test_a_page_that_still_cannot_be_built_stays_held(self):
        path = self.held(dek="Too short to be a report.")
        self.assertEqual(self.run_it(), [])
        self.assertEqual(json.loads(path.read_text())["status"], "held")


if __name__ == "__main__":
    unittest.main()
