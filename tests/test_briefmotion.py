import json
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from aidaily import audio, spoken
from aidaily import briefmotion as BM
from aidaily import voicedbrief as B

POST = {"id": "x", "headlines": ["Ford to end car production in Germany, cutting 2,300 jobs"], "person": "", "company": "Ford",
        "photo_file": "Ford World Headquarters.jpg"}


class Figure(unittest.TestCase):
    def test_the_headlines_own_number(self):
        self.assertEqual(BM.stat_of("Ford to end car production in Germany, cutting 2,300 jobs"), ("2,300", "jobs"))
        self.assertEqual(BM.stat_of("Thames Water creditors offer 40% debt writedown in revised rescue plan"), ("40%", "debt writedown"))
        self.assertEqual(BM.stat_of("Apple's amended suit accuses OpenAI of taking at least 481 trade secrets"), ("481", "trade secrets"))
        self.assertEqual(BM.stat_of("Nvidia reports $96.22 billion in revenue")[0], "$96.22B")

    def test_years_and_small_counts_are_no_figure(self):
        self.assertIsNone(BM.stat_of("Estonia closes its border crossing with Russia"))
        self.assertIsNone(BM.stat_of("The 2026 budget has three parts and 5 amendments"))

    def test_the_count_keeps_the_figures_shape(self):
        self.assertEqual(BM.count_text("$96.22B", 0.5), "$48.11B")
        self.assertEqual(BM.count_text("2,300", 1.0), "2,300")
        self.assertEqual(BM.count_text("40%", 0.0), "0%")
        self.assertEqual(BM.count_text("no number", 0.3), "no number")


class Cuts(unittest.TestCase):
    def words(self, text, step=0.4):
        return [(w, i * step, i * step + step - 0.05) for i, w in enumerate(text.split())]

    def test_one_beat_a_sentence_cut_a_breath_before_it(self):
        ws = self.words("One two three four five six. Seven eight nine ten eleven twelve. Last words here now ok yes.", step=0.6)
        spans = BM.beat_spans(ws, ws[-1][2] + 0.5)
        self.assertEqual(len(spans), 3)
        self.assertAlmostEqual(spans[1][0], ws[6][1] - 0.12, places=2)
        self.assertEqual(spans[0][0], 0.0)
        self.assertEqual([a[1] for a in spans[:-1]], [b[0] for b in spans[1:]])  # no gap, no overlap

    def test_a_short_sentence_joins_its_neighbour(self):
        ws = self.words("Long sentence goes on for a while here now. Short one. Another long sentence goes on for a while too.")
        spans = BM.beat_spans(ws, ws[-1][2] + 0.5)
        self.assertTrue(all(e - s >= BM.MIN_BEAT for s, e in spans))

    def test_the_last_beat_runs_to_the_end_of_the_scene(self):
        ws = self.words("One two three four five six seven. Eight nine ten eleven twelve thirteen fourteen.")
        self.assertEqual(BM.beat_spans(ws, 9.0)[-1][1], 9.0)


class Plan(unittest.TestCase):
    def test_the_first_beat_is_the_photo_with_the_headline(self):
        kinds = BM.plan(4, [1, 2], ("compare", None, 2), None)
        self.assertEqual(kinds[0], ("photo", 0, "push"))
        self.assertEqual(kinds[1][0], "data")

    def test_never_the_same_photo_twice_in_a_row_while_another_is_left(self):
        kinds = BM.plan(5, [1, 2, 3], None, None)
        for a, b in zip(kinds, kinds[1:]):
            self.assertNotEqual(a, b)
            self.assertFalse(a[0] == b[0] == "photo" and a[1] == b[1])

    def test_a_clip_takes_a_beat_when_there_is_one(self):
        self.assertIn("clip", [k[0] for k in BM.plan(4, [1], None, {"path": "x"})])

    def test_every_beat_has_a_kind(self):
        self.assertEqual(len(BM.plan(6, [1], None, None)), 6)

    def test_repeats_of_a_portrait_become_one_beat(self):
        spans, kinds = BM.merge_repeats([(0, 6), (6, 12)], [("photo", 0, "push"), ("photo", 0, "detail")], [{"wh": 960}])
        self.assertEqual(spans, [(0, 12)])
        self.assertEqual(len(kinds), 1)

    def test_a_long_wide_shot_may_be_punched_in(self):
        spans, kinds = BM.merge_repeats([(0, 7), (7, 14)], [("photo", 0, "push"), ("photo", 0, "detail")], [{"wh": 840}])
        self.assertEqual(len(spans), 2)


class Window(unittest.TestCase):
    def test_the_window_follows_the_photo_between_its_limits(self):
        self.assertEqual(BM.window_height(3000, 2000), BM.WIN_H_MIN)  # 720 would leave the lower third empty
        self.assertEqual(BM.window_height(2000, 2000), BM.WIN_H_MAX)
        self.assertEqual(BM.window_height(2000, 1700) % 2, 0)

    def test_the_window_clears_the_caption_band(self):
        self.assertLessEqual(BM.WIN_Y + BM.WIN_H_MAX, B.CAP_Y)


class Extras(unittest.TestCase):
    def info(self, name, lic="CC BY 2.0", artist="A Person", width=3000, cats="Ford Motor Company|Ford World Headquarters"):
        meta = {"LicenseShortName": {"value": lic}, "Artist": {"value": artist}, "Credit": {"value": "Own work"},
                "Categories": {"value": cats}}
        return {"extmetadata": meta, "width": width, "height": 2000, "thumbwidth": 2000, "thumbheight": 1333, "thumburl": f"https://x/{name}"}

    def run_extras(self, members, infos, want=2):
        def get_json(url):
            return {"query": {"categorymembers": [{"title": f"File:{m}"} for m in members]}}

        def get_info(name, width=None):
            return infos[name] if name in infos else self.info(name)
        with tempfile.TemporaryDirectory() as d:
            return BM.extra_photos(POST, d, want=want, get_json=get_json, get_info=get_info, get_bytes=lambda u: b"jpg")

    def test_free_photos_of_the_same_category_come_back_with_credits(self):
        got = self.run_extras(["Ford plant 1.jpg", "Ford plant 2.jpg", "Ford plant 3.jpg"], {})
        self.assertEqual(len(got), 2)
        self.assertIn("CC BY 2.0", got[0][1])
        self.assertTrue(got[0][1].endswith(". Edited"))

    def test_share_alike_agency_and_small_files_are_out(self):
        infos = {"a.jpg": self.info("a", lic="CC BY-SA 4.0"), "b.jpg": self.info("b", artist="Reuters"), "c.jpg": self.info("c", width=900)}
        self.assertEqual(self.run_extras(["a.jpg", "b.jpg", "c.jpg"], infos), [])

    def test_logos_and_maps_are_thrown_out_by_name(self):
        self.assertEqual(self.run_extras(["Ford logo.jpg", "Map of Ford plants.jpg", "Ford brochure.png"], {}), [])

    def test_the_stories_own_file_is_not_offered_again(self):
        self.assertEqual(self.run_extras(["Ford World Headquarters.jpg"], {}), [])

    def test_a_category_that_does_not_name_the_subject_is_not_used(self):
        infos = {"Ford World Headquarters.jpg": self.info("h", cats="Buildings in Michigan|Self-published work")}
        with mock.patch.object(BM, "category_names", return_value=["Buildings in Michigan"]):
            self.assertEqual(self.run_extras(["x.jpg"], infos), [])

    def test_no_network_means_no_extras_not_an_error(self):
        def boom(*a, **k):
            raise OSError("offline")
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(BM.extra_photos(POST, d, get_json=boom, get_info=boom), [])

    def test_upload_categories_are_not_subjects(self):
        info = self.info("x", cats="CC-BY-2.0|Self-published work|Files by A Person|Ford Motor Company|Photographs by year")
        self.assertEqual(BM.category_names(info), ["Ford Motor Company"])


class Captions(unittest.TestCase):
    def test_no_pill_and_regular_weight(self):
        html = B.caption_html([("It", 0, 1), ("fell.", 1, 2)], 0)
        self.assertNotIn("border-radius", html)
        self.assertNotIn("background:#f4f4f2", html)
        self.assertIn("font-weight:600", html)

    def test_two_lines_at_most(self):
        words = [(w, i * 0.3, i * 0.3 + 0.2) for i, w in enumerate(
            "Estonia has closed the Friendship Bridge, its road border crossing with Russia, and Tallinn blames Moscow.".split())]
        for chunk in B.chunks(words):
            self.assertLessEqual(len(B.lines_of(chunk)), 2)


class Bed(unittest.TestCase):
    def test_no_file_means_silence(self):
        with tempfile.TemporaryDirectory() as d, mock.patch.object(B, "cfg", side_effect=lambda n, dflt: dflt):
            wav = B.bed_track(d, 2.0, [])
            self.assertAlmostEqual(B.VO.duration(wav), 2.0, delta=0.1)
            self.assertLess(audio.loudness(wav), -60)

    def test_a_bed_file_is_looped_to_the_length_and_sits_under_the_voice(self):
        with tempfile.TemporaryDirectory() as d:
            src = Path(d) / "tone.wav"
            subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i", "sine=f=220:d=1", str(src)], check=True)
            cfg = {"voiced_bed": str(src), "voiced_bed_db": -20.0}
            with mock.patch.object(B, "cfg", side_effect=lambda n, dflt: cfg.get(n, dflt)):
                wav = B.bed_track(d, 4.0, [])
            self.assertAlmostEqual(B.VO.duration(wav), 4.0, delta=0.15)
            self.assertLess(audio.loudness(wav), -30)  # the voice is -16 LUFS

    def test_off_by_default_in_the_committed_config(self):
        cfg = json.load(open(Path(B.desk.__file__).resolve().parent.parent / "desk.json"))["growth"]
        self.assertFalse(cfg.get("voiced_bed"))


class Scripts(unittest.TestCase):
    def test_each_place_in_the_brief_gets_its_own_structure(self):
        seen = []

        def ask(prompt):
            seen.append(prompt)
            return "{}"
        post = {"headlines": ["h"], "dek": "d", "body": "b", "sources": ["AP"]}
        for v in range(3):
            spoken.write(post, ask=ask, tries=1, variant=v)
        starts = [p.split("Structure for this one: ")[1].split("\n")[0] for p in seen]
        self.assertEqual(len(set(starts)), 3)
        self.assertTrue(all("PUBLISHED states" in p for p in seen))

    def test_without_a_variant_the_prompt_is_unchanged(self):
        seen = []
        spoken.write({"headlines": ["h"], "dek": "d", "body": "b", "sources": ["AP"]}, ask=lambda p: seen.append(p) or "{}", tries=1)
        self.assertNotIn("Structure for this one", seen[0])


if __name__ == "__main__":
    unittest.main()
