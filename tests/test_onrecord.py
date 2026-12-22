"""News that starts from an official recording (aidaily/onrecord.py). No network, no model, no whisper."""
import json
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

from aidaily import clipshort as C
from aidaily import onrecord as R
from aidaily import rank
from aidaily import videodesk as V

NOW = datetime(2026, 12, 15, 18, 0, tzinfo=timezone.utc)
TITLE = "EP Plenary Session MATCH Act: Opening statement by Henna VIRKKUNEN, Executive Vice-President"


def rec(id="I-1", title=TITLE, hours=2, **kw):
    return dict({"source": "ecav", "id": id, "title": title, "desc": "", "date": NOW - timedelta(hours=hours), "holders": ["European Union"], "scopes": [],
                 "embargo": "", "downloadable": True, "url": "https://x/v.mp4", "page": f"https://audiovisual.ec.europa.eu/en/video/{id}"}, **kw)


def unit(a, b, text="These bans will speed China up."):
    return {"a": a, "b": b, "ok": True, "whole": True, "text": text}


def answer(**kw):
    d = dict({"first": 0, "last": 1, "speaker": "Henna Virkkunen", "office": "Executive Vice-President", "headline": "Henna Virkkunen says bans will speed China up",
              "where": "EP Plenary Session", "worth": 8}, **kw)
    return lambda q: json.dumps(d)


class Candidates(unittest.TestCase):
    def test_only_new_open_recordings_with_somebody_speaking(self):
        rows = [rec("I-1"), rec("I-2", "EC Midday press briefing: Recorded cutaways"), rec("I-3", holders=["Reuters"]), rec("I-4", "Family photo, press point"),
                rec("I-5"), rec("I-6", "Visit to a factory")]
        got = R.candidates(NOW, {"I-5": "x"}, recent=lambda n, s, log: rows)
        self.assertEqual([c["id"] for c in got], ["I-1"])

    def test_the_editors_numbers_are_checked(self):
        cands = [rec("I-1"), rec("I-2")]
        self.assertEqual([c["id"] for c in R.choose(cands, lambda q: '{"numbers": [1, 7, "0", 1, 0]}')], ["I-2", "I-1"])
        self.assertEqual(R.choose([], lambda q: 1 / 0), [])


class Judge(unittest.TestCase):
    units = [unit(0, 9), unit(9.4, 20)]

    def judge(self, title=TITLE, **kw):
        found = {}
        return R.judge(self.units, rec(title=title), found, answer(**kw)), found

    def test_news_with_a_certain_speaker(self):
        run, found = self.judge()
        self.assertEqual(run, (0, 1))
        self.assertEqual(found["speaker"], "Henna Virkkunen")

    def test_refusals(self):
        for kw, why in (({"first": None, "why": "routine"}, "no news"), ({"worth": 5}, "worth"), ({"speaker": "Ursula von der Leyen"}, "not certain"),
                        ({"speaker": None}, "not certain"), ({"headline": "Export bans will speed China up"}, "not certain"), ({"last": 9}, "not in the recording"),
                        ({"last": 0}, "clip's rules")):
            with self.assertRaisesRegex(C.Unusable, why):
                self.judge(**kw)

    def test_the_commission_answers_without_a_name_only_in_its_own_briefing(self):
        kw = {"speaker": "European Commission", "office": "", "headline": "European Commission says the US remains its closest ally"}
        self.assertEqual(self.judge("EC Midday press briefing of 21/12/2026: FOREIGN AFFAIRS: Q&A", **kw)[1]["speaker"], "European Commission")
        with self.assertRaisesRegex(C.Unusable, "not certain"):
            self.judge("Doorstep by Andrej PLENKOVIC", **kw)


class Run(unittest.TestCase):
    def item(self, c, tmp, ask):
        if c["id"] == "I-2":
            raise C.Unusable("music")
        return {"title": "Henna Virkkunen says bans will speed China up", "url": c["page"], "published": c["date"].isoformat(), "summary": "s", "text": "the words",
                "worth": 8, "ref": c["id"], "speaker": "Henna Virkkunen"}

    def test_a_recording_is_offered_once_and_the_item_reaches_the_hourly_run(self):
        with tempfile.TemporaryDirectory() as d:
            kw = dict(now=NOW, recent=lambda n, s, log: [rec("I-1"), rec("I-2"), rec("I-3")], hear_fn=self.item)
            st = R.run(d, ask=lambda q: '{"numbers": [0, 1]}', **kw)
            self.assertEqual(([i["ref"] for i in st["items"]], set(st["heard"])), (["I-1"], {"I-1", "I-2", "I-3"}))
            self.assertEqual(len(R.run(d, ask=lambda q: 1 / 0, **kw)["items"]), 1)  # nothing new: the editor is not asked
            with mock.patch("aidaily.fulltext._store") as store:
                got = R.items(d, NOW)
            store.assert_called_once_with("https://audiovisual.ec.europa.eu/en/video/I-1", "the words")
            self.assertEqual(got[0]["source_id"], "eu-av")
            self.assertEqual(R.items(d, NOW + timedelta(hours=60)), [])

    def test_no_file_no_items(self):
        self.assertEqual(R.items("/nonexistent", NOW), [])


class Reach(unittest.TestCase):
    def test_a_statement_outranks_the_same_news_without_its_voice(self):
        it = {"title": "Henna Virkkunen says bans will speed China up", "url": "https://a/1", "published": NOW, "summary": "", "source_id": "eu-av"}
        plain = {k: v for k, v in R.SOURCE.items() if k != "own_voice"}
        a, b = (rank.rank([it], {"eu-av": s}, NOW)[0]["score"] for s in (R.SOURCE, plain))
        self.assertAlmostEqual(a - b, rank.OWN_VOICE_BONUS, places=2)

    def test_the_story_finds_its_own_recording(self):
        p = {"id": "2026-12-15-1800-1", "headlines": ["Chip bans will backfire"], "urls": ["https://audiovisual.ec.europa.eu/en/video/I-1"]}
        self.assertEqual(V.queue_match(dict(rec("I-1"), aliases=[]), [p])[1], p)
        self.assertIsNone(V.queue_match(dict(rec("I-11"), aliases=[]), [p]))


if __name__ == "__main__":
    unittest.main()
