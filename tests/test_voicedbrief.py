import json
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

from aidaily import desk, spoken
from aidaily import voicedbrief as B

NOW = datetime(2026, 12, 1, 22, 0, tzinfo=timezone.utc)
POST = {"id": "2026-12-01-1216-1", "status": "published", "score": 9.4, "topic": "Politics", "sources": ["AP", "Bloomberg"],
        "headlines": ["Nvidia's Huang is due before House committees in closed-door sessions"], "dek": "The sessions are closed.", "body": "The interview was first requested in early November by the committee.",
        "published": "2026-12-01T12:16:00+00:00", "photo_file": "Nvidia sign.jpg", "photo_kind": "company",
        "credit": "Photo: Will Buckner, CC BY 2.0, via Wikimedia Commons"}


def alignment(text, step=0.1):
    return {"characters": list(text), "character_start_times_seconds": [i * step for i in range(len(text))],
            "character_end_times_seconds": [i * step + step for i in range(len(text))]}


class Switch(unittest.TestCase):
    def test_off_in_the_committed_config(self):
        cfg = json.load(open(Path(desk.__file__).resolve().parent.parent / "desk.json"))["growth"]
        self.assertIs(cfg.get("voiced_video"), False)  # until the output clears the quality bar

    def test_off_means_off(self):
        with mock.patch.dict(desk.CONFIG, {"growth": {}}):
            self.assertFalse(B.on())
        with mock.patch.dict(desk.CONFIG, {"growth": {"voiced_video": True}}):
            self.assertTrue(B.on())


class Voice(unittest.TestCase):
    def test_words_come_from_the_characters_timings(self):
        ws = B.words_of(alignment("It is  Nvidia."))
        self.assertEqual([w for w, _, _ in ws], ["It", "is", "Nvidia."])
        self.assertAlmostEqual(ws[2][1], 0.7)
        self.assertAlmostEqual(ws[2][2], 1.4)

    def test_delivery_tags_are_not_words(self):
        ws = B.words_of(alignment("Up [short pause] two"))
        self.assertEqual([w for w, _, _ in ws], ["Up", "two"])

    def test_refusal_names_the_status_and_never_the_key(self):
        post = lambda *a, **k: (401, json.dumps({"detail": {"status": "invalid_api_key"}}).encode())  # noqa: E731
        with self.assertRaises(B.VO.VoiceError) as cm:
            B.speak("Hello.", "/tmp/never.mp3", "sk-SECRET-KEY", post=post)
        self.assertIn("401", str(cm.exception))
        self.assertNotIn("SECRET", str(cm.exception))

    def test_request_uses_the_chosen_voice_model_and_settings(self):
        seen = {}

        def post(url, headers, body, timeout=60):
            seen.update(url=url, body=json.loads(body))
            return 500, b"{}"
        with self.assertRaises(B.VO.VoiceError):
            B.speak("Hello.", "/tmp/never.mp3", "k", post=post)
        self.assertIn("/v1/text-to-speech/CpGtoGY8SdJ5zkY4HAjX/with-timestamps", seen["url"])
        self.assertEqual(seen["body"]["model_id"], "eleven_v4")
        self.assertEqual(seen["body"]["voice_settings"], {"stability": 0.6, "similarity_boost": 0.8})


class Captions(unittest.TestCase):
    def words(self, text, step=0.3):
        return [(w, i * step, i * step + 0.25) for i, w in enumerate(text.split())]

    def test_chunks_fit_two_short_lines(self):
        text = ("Apple says OpenAI took at least four hundred eighty-one of its trade secrets. Filed Monday in San Jose, "
                "the suit says the secrets came in a talent raid to power a hardware push.")
        for chunk in B.chunks(self.words(text)):
            self.assertLessEqual(len(chunk), B.MAX_CHUNK_WORDS)
            lines = B.lines_of(chunk)
            self.assertLessEqual(len(lines), 2)
            for line in lines:
                self.assertLessEqual(len(" ".join(line)), B.MAX_CHUNK_CHARS)

    def test_a_sentence_end_closes_a_chunk(self):
        got = B.chunks(self.words("It fell. Then it rose again."))
        self.assertEqual([[w for w, _, _ in c] for c in got], [["It", "fell."], ["Then", "it", "rose", "again."]])

    def test_every_word_is_captioned_once_in_order(self):
        ws = self.words("Estonia has closed the Friendship Bridge border crossing with Russia, Bloomberg reports.")
        flat = [w for c in B.chunks(ws) for w, _, _ in c]
        self.assertEqual(flat, [w for w, _, _ in ws])

    def test_the_domain_is_shown_as_written(self):
        ws = self.words("Every source is listed at boardread dot news.")
        self.assertEqual([w for c in B.chunks(ws) for w, _, _ in c][-1], "boardread.news.")

    def test_the_active_word_is_marked(self):
        html = B.caption_html([("It", 0, 1), ("fell.", 1, 2)], 1)
        self.assertIn('class="w past">It', html)
        self.assertIn('class="w on">fell.', html)


class Script(unittest.TestCase):
    def test_the_closer_is_spoken_in_words_and_passes_the_numbers_rule(self):
        line = B.closer(NOW)
        self.assertEqual(line, "That's the brief for Tuesday, the first of December. Every source is listed at boardread dot news.")
        self.assertIsNone(spoken.WRITTEN_NUMBER.search(line))

    def test_every_day_of_a_month_has_an_ordinal(self):
        for d in range(1, 32):
            self.assertIn(d, B.ORDINALS)

    def test_characters(self):
        self.assertEqual(B.characters(["abc", "de"]), 5)


class Budget(unittest.TestCase):
    SUB = {"character_limit": 62571, "character_count": 3796}

    def test_a_brief_fits_early_in_the_month(self):
        self.assertTrue(B.budget(self.SUB, 1150)[0])

    def test_the_cap_leaves_fifteen_percent(self):
        limit = 62571
        edge = int(B.PLAN_CAP * limit)
        self.assertTrue(B.budget({"character_limit": limit, "character_count": edge - 1150}, 1150)[0])
        self.assertFalse(B.budget({"character_limit": limit, "character_count": edge - 1149}, 1150)[0])

    def test_an_unreadable_plan_counts_as_no(self):
        self.assertFalse(B.budget({}, 100)[0])
        self.assertFalse(B.budget({"character_limit": 0, "character_count": 0}, 100)[0])


class Picking(unittest.TestCase):
    def setUp(self):
        self.p = mock.patch.object(desk, "now", return_value=NOW)
        self.p.start()
        self.q = mock.patch.object(desk, "social_allowed", return_value=True)
        self.q.start()

    def tearDown(self):
        self.p.stop()
        self.q.stop()

    def test_the_baseline_post_is_eligible(self):
        self.assertEqual(B.eligible(POST, 8.8, NOW.replace(hour=0)), "")

    def test_one_newsroom_is_not_verified(self):
        self.assertIn("newsrooms", B.eligible(dict(POST, sources=["AP"]), 8.8, NOW.replace(hour=0)))

    def test_a_share_alike_photo_is_out(self):
        self.assertTrue(B.eligible(dict(POST, credit="Photo: A, CC BY-SA 4.0, via Wikimedia Commons"), 8.8, NOW.replace(hour=0)))

    def test_pick_orders_by_score_and_caps_a_topic_at_two(self):
        rows = [dict(POST, id=f"x{i}", score=9 + i / 10, topic="Politics" if i >= 1 else "Tech", headlines=[f"Story {i} has a named company"],
                     published="2026-12-01T12:16:00+00:00") for i in range(5)]
        with mock.patch.object(B, "eligible", return_value=""):
            got = B.pick(rows, 3, floor=0)
        self.assertEqual([p["id"] for p in got], ["x4", "x3", "x0"])

    def test_a_story_used_in_the_last_brief_waits(self):
        rows = [dict(POST, id="a"), dict(POST, id="b", score=9)]
        with mock.patch.object(B, "eligible", return_value=""):
            self.assertEqual([p["id"] for p in B.pick(rows, 3, floor=0, used={"a"})], ["b"])


class Metadata(unittest.TestCase):
    INFO = {"scenes": [{"id": "2026-12-01-1216-1", "headline": POST["headlines"][0], "start": 0.0, "seconds": 22.0,
                        "credit": POST["credit"]},
                       {"id": "b", "headline": "Estonia closes its Friendship Bridge border crossing", "start": 22.0, "seconds": 21.0, "credit": ""},
                       {"id": "c", "headline": "Ford to end car production in Germany", "start": 43.0, "seconds": 20.0, "credit": ""}]}

    def test_the_synthetic_voice_is_declared_twice(self):
        posts = [POST, dict(POST, id="b"), dict(POST, id="c")]
        with mock.patch.object(desk, "story_url", return_value="https://boardread.news/x"):
            meta = B.metadata(self.INFO, NOW, posts)
        self.assertIs(meta["status"]["containsSyntheticMedia"], True)  # YouTube's altered or synthetic content label
        self.assertIn("synthetic voice", meta["snippet"]["description"])
        self.assertIn("written by AI", meta["snippet"]["description"])

    def test_chapters_start_at_zero_and_there_are_three(self):
        ch = B.chapters(self.INFO)
        self.assertTrue(ch[0].startswith("0:00 "))
        self.assertEqual(len(ch), 3)
        self.assertTrue(ch[1].startswith("0:22 "))

    def test_title_within_youtube_limit(self):
        self.assertLessEqual(len(B.title(self.INFO, NOW)), 100)


if __name__ == "__main__":
    unittest.main()
