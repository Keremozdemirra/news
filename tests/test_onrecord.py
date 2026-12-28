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
    return lambda q: json.dumps({"certain": kw.get("certain", True), "why": "a journalist asks"} if ">> " in q else d)


class Candidates(unittest.TestCase):
    def test_only_new_open_recordings_with_somebody_speaking(self):
        rows = [rec("I-1"), rec("I-2", "EC Midday press briefing: Recorded cutaways"), rec("I-3", holders=["Reuters"]), rec("I-4", "Family photo, press point"),
                rec("I-5"), rec("I-6", "Visit to a factory")]
        got = R.candidates(NOW, {"I-5": "x"}, recent=lambda n, s, log: rows)
        self.assertEqual([c["id"] for c in got], ["I-1"])

    def test_the_white_house_list_keeps_speech_in_the_public_domain_once(self):
        def page(n, title, day="2026-12-15", filed="2026-12-15T17:00:00Z", artist="The White House", licence="Public domain", w=1920, h=1080, sec=600):
            meta = {"DateTimeOriginal": day, "Artist": artist, "LicenseShortName": licence, "Credit": "YouTube"}
            return {"pageid": n, "title": f"File:{title}.webm", "imageinfo": [{"timestamp": filed, "mediatype": "VIDEO", "url": f"https://u/{n}.webm", "width": w,
                    "height": h, "duration": sec, "extmetadata": {k: {"value": v} for k, v in meta.items()}}]}
        rows = [page(1, "President Trump Makes an Announcement on Trump Accounts"), page(2, "President Trump Makes an Announcement, Dec. 15, 2026"),
                page(3, "Press Conference", day="2026-12-02", sec=5), page(4, "Remarks, cut", w=1080, h=1920, sec=6), page(5, "Andrea Bocelli Performs Ode to Joy", sec=7),
                page(6, "Remarks", artist="Fox News", sec=8), page(7, "Remarks in Phoenix", licence="CC BY-SA 4.0", sec=9), page(8, "President Trump Gaggles with Press", sec=10)]
        with mock.patch("aidaily.footage._json", return_value={"query": {"pages": {str(r["pageid"]): r for r in rows}}}):
            got = R.candidates(NOW, recent=V.whitehouse_recent)
        self.assertEqual({c["url"] for c in got}, {"https://u/1.webm", "https://u/8.webm"})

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
                        ({"last": 0}, "clip's rules"), ({"certain": False}, "not certainly Henna Virkkunen's own words")):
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
        other = dict(rec("I-1"), aliases=[], title="Statement by President Emmanuel Macron", desc="")
        self.assertIsNone(V.queue_match(other, [dict(p, person="Paul Martin")]))  # a cited page is no pass for another person's face
        self.assertEqual(V.told_from(rec("I-1"), ["https://a/1", p["urls"][0] + "#t=812"]), (True, 812))
        self.assertEqual(V.told_from(rec("I-1"), ["https://a/1"]), (False, 0))

    def test_the_banner_is_cut_off_the_white_houses_picture_only(self):
        from aidaily import broll
        self.assertIn("crop=iw", " ".join(broll.trim({"source": "whitehouse"})))
        self.assertEqual(broll.trim({"source": "ecav"}), [])

    def test_a_long_recording_is_heard_in_stretches_on_the_recordings_clock(self):
        seg = lambda *a, **k: [{"a": 10.0, "b": 12.0, "words": [], "text": "x"}]  # noqa: E731
        with mock.patch.object(C, "transcribe"), mock.patch.object(C, "segments", seg), mock.patch.object(C, "cut"):
            self.assertEqual([x["a"] for x in C.scan_all("w", "/tmp/x", "m", 700)], [10.0, 10.0 + C.SCAN_SECONDS, 10.0 + 2 * C.SCAN_SECONDS])
            self.assertEqual(len(C.scan_all("w", "/tmp/x", "m", 200)), 1)


if __name__ == "__main__":
    unittest.main()
