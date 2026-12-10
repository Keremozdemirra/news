"""Somebody looks at the picture (10 Dec 2026): a hockey rink ran on a mining company, a Philadelphia bank on the West Bank."""
import json
import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from aidaily import covers, desk, entities, photoeye, relevance, templates as T

FIX = Path(__file__).resolve().parent / "fixtures" / "qa" / "good-cover-huang.jpg"
STORY = {"headline": "US in talks with First Quantum on copper smelter", "title": "US in talks with First Quantum on copper smelter",
         "company": "First Quantum", "dek": "", "summary": "", "topic": "Business"}


def says(ok, why="a hockey rink"):
    line = json.dumps({"type": "result", "result": json.dumps({"ok": ok, "why": why}), "modelUsage": {"m": {}}})
    return mock.Mock(return_value=SimpleNamespace(returncode=0, stdout=line, stderr=""))


class Eye(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        for x in (mock.patch.object(desk, "STATE", Path(self.tmp.name)), mock.patch.dict(os.environ, {"PHOTO_EYE": "1"}),
                  mock.patch.dict(desk.CONFIG["growth"], {"photo_eye": True})):
            x.start()
            self.addCleanup(x.stop)

    def test_a_no_is_a_refusal_and_is_asked_once(self):
        run = says(False)
        for _ in range(2):
            self.assertIn("a hockey rink", photoeye.refuses(FIX, "Rink.jpg", STORY, runner=run))
        self.assertEqual(run.call_count, 1)
        self.assertEqual(list(desk._load(desk.STATE / "photo-eye.json", {})["days"].values())[0], {"calls": 1, "refused": 1, "error": 0})

    def test_a_yes_passes(self):
        self.assertEqual(photoeye.refuses(FIX, "Mine.jpg", STORY, runner=says(True)), "")

    def test_a_look_that_fails_keeps_the_photo_and_is_asked_again(self):
        broken = mock.Mock(return_value=SimpleNamespace(returncode=1, stdout="", stderr="x"))
        self.assertEqual(photoeye.refuses(FIX, "Rink.jpg", STORY, runner=broken), "")
        self.assertTrue(photoeye.refuses(FIX, "Rink.jpg", STORY, runner=says(False)))

    def test_off_without_the_environment(self):
        run = says(False)
        with mock.patch.dict(os.environ, {"PHOTO_EYE": ""}):
            self.assertEqual(photoeye.refuses(FIX, "Rink.jpg", STORY, runner=run), "")
        run.assert_not_called()

    def test_a_check_that_cannot_see_raises_the_alarm(self):
        """10 Dec 2026: its first day in CI it had no Pillow, every look failed and nothing said so."""
        broken = mock.Mock(return_value=SimpleNamespace(returncode=1, stdout="", stderr="x"))
        for n in range(4):
            self.assertEqual(photoeye.alarms(desk.now()), [])
            photoeye.refuses(FIX, f"{n}.jpg", STORY, runner=broken)
        self.assertEqual(photoeye.alarms(desk.now())[0][0], "photo-eye-blind")

    def test_every_job_that_looks_has_what_it_needs(self):
        root = Path(__file__).resolve().parent.parent / ".github" / "workflows"
        daily, publish = (root / "daily.yml").read_text(), (root / "publish.yml").read_text()
        self.assertLess(daily.index("requirements-build.txt"), daily.index("PHOTO_EYE"))
        for step in publish.split("      - name: "):
            if "PHOTO_EYE" in step:
                self.assertIn("requirements-build.txt", step)

    def test_the_day_has_a_cap(self):
        run = says(True)
        with mock.patch.object(photoeye, "DAILY_CALLS", 1):
            photoeye.refuses(FIX, "a.jpg", STORY, runner=run)
            photoeye.refuses(FIX, "b.jpg", STORY, runner=run)
        self.assertEqual(run.call_count, 1)

    def test_the_cover_search_takes_the_next_photo(self):
        def fresh(subjects, used, **k):
            f = next((x for x in ("Rink.jpg", "Mine.jpg") if x not in used), "")
            return (FIX, "Photo: x, CC0", f) if f else (None, "", "")
        post = dict(STORY, headlines=[STORY["headline"]])
        with mock.patch.object(entities, "fresh_photo", side_effect=fresh), \
                mock.patch.object(photoeye, "refuses", side_effect=lambda p, f, *a, **k: "no" if f == "Rink.jpg" else ""):
            self.assertEqual(covers.cover_photo(post)[2], "Mine.jpg")

    def test_the_card_picker_takes_the_next_photo(self):
        def fresh(subjects, used, **k):
            f = next((x for x in ("First Quantum rink.jpg", "First Quantum mine.jpg") if x not in used), "")
            return (FIX, "Photo: x, CC0", f) if f else (None, "", "")
        with mock.patch.object(entities, "fresh_photo", side_effect=fresh), mock.patch.object(relevance, "enabled", return_value=False), \
                mock.patch.object(relevance, "categories", return_value=""), mock.patch.object(entities, "_commons_info", return_value={}), \
                mock.patch.object(T, "_company_home", return_value=set()), mock.patch.object(T.homeland, "story_home", return_value=set()), \
                mock.patch.object(T.homeland, "wrong_country", return_value=""), mock.patch.object(T.focus, "prominent_heads", return_value=0), \
                mock.patch.object(photoeye, "refuses", side_effect=lambda p, f, *a, **k: "no" if "rink" in f else ""):
            got = T._look(dict(STORY), [("company", ("First Quantum", False), None)], set(), "", False, STORY["title"], STORY["title"],
                          ["First Quantum"], "", True)
        self.assertEqual(got[2], "First Quantum mine.jpg")


if __name__ == "__main__":
    unittest.main()
