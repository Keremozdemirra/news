"""Every correction from 3 Dec 2026 on carries the check that would have stopped the 2 Dec Huang mistake.

On 2 Dec 2026 four articles were "corrected" to call Jensen Huang Nvidia's former CEO, from the 12 Nov 8-K alone. Nvidia
had reinstated him on 23 Nov; the owner found it. A correction must now name its sources, at least one of them read for
what happened after the fact it relies on, and say what was searched to try to refute it."""
import json
import pathlib
import re
import unittest
from datetime import datetime

HERE = pathlib.Path(__file__).resolve().parent.parent
SINCE = datetime.fromisoformat("2026-12-03T00:00:00+00:00")
URL = re.compile(r"^https?://[^\s/]+\.[^\s/]+/\S*$")


def problems(row):
    """What a correction entry lacks, as short reasons; [] when it carries the check."""
    c = row.get("checked")
    if not isinstance(c, dict):
        return ["no 'checked' block"]
    out = []
    src = c.get("sources") or []
    if len(src) < 2 or not all(isinstance(u, str) and URL.match(u) for u in src):
        out.append("'checked.sources' needs two or more URLs")
    if not (c.get("latest") or "").strip() or len(c.get("latest", "")) < 20:
        out.append("'checked.latest' must say what the newest reporting or filing on the subject says, and its date")
    if not (c.get("refute") or "").strip() or len(c.get("refute", "")) < 20:
        out.append("'checked.refute' must say what was searched to prove the correction wrong, and what came back")
    try:
        at = datetime.fromisoformat(c.get("at", ""))
        if abs((at - datetime.fromisoformat(row["time"])).total_seconds()) > 6 * 3600:
            out.append("'checked.at' must be within 6 hours of the correction")
    except (TypeError, ValueError, KeyError):
        out.append("'checked.at' must be an ISO time")
    return out


class Record(unittest.TestCase):
    def test_every_new_correction_carries_its_check(self):
        rows = json.loads((HERE / "corrections.json").read_text())
        for r in rows:
            if datetime.fromisoformat(r["time"]) >= SINCE:
                self.assertEqual(problems(r), [], r.get("id"))

    def test_the_check_refuses_what_the_huang_correction_had(self):
        huang = {"id": "x", "time": "2026-12-03T14:05:00+00:00", "wrong": "CEO", "right": "former CEO",
                 "checked": {"sources": ["https://www.sec.gov/a-12-nov-8k"], "at": "2026-12-03T14:00:00+00:00"}}
        p = problems(huang)
        self.assertTrue(any("sources" in x for x in p) and any("latest" in x for x in p) and any("refute" in x for x in p))

    def test_a_complete_check_passes(self):
        ok = {"id": "x", "time": "2026-12-03T14:05:00+00:00", "checked": {
            "sources": ["https://www.sec.gov/a", "https://www.nbcnews.com/b"], "at": "2026-12-03T13:00:00+00:00",
            "latest": "Nvidia 8-K of 23 Nov 2026: Huang reinstated as CEO",
            "refute": "searched 'Huang returns Nvidia CEO': reinstatement found, so no correction"}}
        self.assertEqual(problems(ok), [])


if __name__ == "__main__":
    unittest.main()
