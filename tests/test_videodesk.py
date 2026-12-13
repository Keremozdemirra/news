"""The video desk: scan and rank, everything offline, the sources and the file probe faked."""
import unittest
from datetime import datetime, timedelta, timezone
from unittest import mock

from aidaily import footage as F, videodesk as V

NOW = datetime(2026, 12, 13, 12, 0, tzinfo=timezone.utc)


def vid(source="bluesky", id_="a/1", title="Prime Minister Carney signs the trade deal with India", hours_ago=3, **kw):
    c = {"source": source, "id": id_, "title": title, "desc": "", "date": NOW - timedelta(hours=hours_ago), "creator": "Prime Minister of Canada",
         "licence": "the account's own post", "url": "https://v.example/p.m3u8", "own": True, "aliases": ["Carney"],
         "page": f"https://bsky.app/{id_}"}
    c.update(kw)
    return c


def story(id_, head, status="published", hours_ago=5, **kw):
    return dict({"id": id_, "headlines": [head], "status": status, "kind": "", "created": (NOW - timedelta(hours=hours_ago)).isoformat()}, **kw)


def run_scan(cands, posts=(), probe=(30.0, 1080), names=("bluesky",)):
    log = []
    src = {n: (lambda now, since, log_, rows=cands: iter(rows)) for n in names}
    with mock.patch.dict(V.SOURCES, src, clear=True), mock.patch.object(F, "probe", return_value=probe):
        return V.scan(NOW, 24, log, posts=list(posts)), log


class Scan(unittest.TestCase):
    def test_a_good_video_comes_back_with_every_field(self):
        found, _ = run_scan([vid()])
        c = found[0]
        self.assertEqual((c["source"], c["account"], c["seconds"], c["height"], c["file"]), ("bluesky", "Prime Minister of Canada", 30.0, 1080, "https://v.example/p.m3u8"))
        for k in ("title", "page", "date", "licence", "score", "why", "queue"):
            self.assertIn(k, c)

    def test_a_video_under_720p_or_outside_the_length_limits_is_refused_with_its_reason(self):
        for probe, word in (((30, 480), "480 p"), ((3, 1080), "duration"), ((F.MAX_SECONDS + 1, 1080), "duration")):
            found, log = run_scan([vid()], probe=probe)
            self.assertEqual(found, [])
            self.assertIn(word, log[0][1])

    def test_a_post_older_than_the_window_is_refused(self):
        found, log = run_scan([vid(hours_ago=30)])
        self.assertEqual(found, [])
        self.assertIn("outside the window", log[0][1])

    def test_a_promo_and_a_courtesy_credit_are_refused_as_footage_match_refuses_them(self):
        found, log = run_scan([vid(id_="a/2", title="Watch the new trailer"), vid(id_="a/3", title="Rally in Ottawa, video courtesy of CTV")])
        self.assertEqual(found, [])
        self.assertEqual(len(log), 2)

    def test_a_cross_post_of_the_same_text_counts_once(self):
        found, _ = run_scan([vid(id_="a/1"), vid(id_="b/9", source="bluesky")])
        self.assertEqual(len(found), 1)

    def test_a_dvids_page_not_marked_public_domain_is_refused(self):
        c = vid(source="dvids", id_="1", title="Marines cross the river", own=False, url="")
        with mock.patch.object(F, "dvids_file", return_value=""), mock.patch.object(V, "DVIDS_PAUSE", 0):
            found, log = run_scan([c], names=("dvids",))
        self.assertEqual(found, [])
        self.assertIn("public domain", log[0][1])

    def test_a_failing_source_is_a_note_and_the_others_still_answer(self):
        def boom(now, since, log):
            raise OSError("down")
        log = []
        with mock.patch.dict(V.SOURCES, {"ecav": boom, "bluesky": lambda n, s, l: iter([vid()])}, clear=True), mock.patch.object(F, "probe", return_value=(30, 1080)):
            found = V.scan(NOW, 24, log, posts=[])
        self.assertEqual(len(found), 1)
        self.assertIn("source failed", log[0][1])


class Rank(unittest.TestCase):
    def test_a_video_that_confirms_a_queued_story_ranks_first_and_names_it(self):
        queued = story("2026-12-13-0900-1", "Carney signs trade deal with India worth billions")
        found, _ = run_scan([vid(id_="a/5", title="A quiet statement", creator="x"),
                             vid(id_="a/6", title="Carney and Modi sign the India trade deal in Delhi")], posts=[queued])
        self.assertEqual(found[0]["id"], "a/6")
        self.assertEqual(found[0]["queue"], "2026-12-13-0900-1")
        self.assertIn("confirms queue story", found[0]["why"][0])

    def test_two_generic_shared_words_do_not_confirm_a_story(self):
        queued = story("q1", "Markets close higher, 11 Dec 2026")
        self.assertIsNone(V.queue_match(vid(title="Marines close the year with 2026 drills"), V.story_rows(NOW, [queued])))

    def test_the_account_of_a_head_of_government_counts_and_a_congress_clip_is_flagged(self):
        score, why, _ = V.rank(vid(title="Le Canada et l'Inde ont conclu un accord", creator="Mark Carney"), [])
        self.assertGreaterEqual(score, 3)
        score2, why2, _ = V.rank(vid(title="Hearing next week", creator="Elizabeth Warren", page="https://bsky.app/profile/warren.senate.gov/post/x"), [])
        self.assertLess(score2, 0)
        self.assertIn("C-SPAN", why2[-1])

    def test_roundups_withdrawn_and_old_posts_are_not_stories_we_have(self):
        self.assertIsNone(V.queue_match(vid(title="Carney signs India trade deal"), [story("x-data", "Carney signs India trade deal")]))
        rows = V.story_rows(NOW, [story("y", "Carney trade India deal", status="deleted"),
                                  story("z", "Carney trade India deal", hours_ago=100), story("w", "Carney trade India deal", kind="story")])
        self.assertEqual(rows, [])

    def test_a_head_of_government_and_stakes_words_beat_a_routine_clip(self):
        score_a, why_a, _ = V.rank(vid(title="Trump says the ceasefire holds, sanctions stay"), [])
        score_b, why_b, _ = V.rank(vid(title="Marines conduct a live-fire attack drill", creator="DVIDS"), [])
        self.assertGreater(score_a, score_b)
        self.assertTrue(any("Donald Trump" in w.title() or "donald trump" in w for w in why_a))
        self.assertTrue(any("routine" in w for w in why_b))

    def test_report_lists_counts_by_source_and_queue_matches(self):
        found, log = run_scan([vid()], posts=[story("q", "Carney signs trade deal with India")])
        text = V.report(found, log, 24)
        self.assertIn("1 usable video(s)  bluesky 1", text)
        self.assertIn("confirm a story already in the queue: 1", text)


if __name__ == "__main__":
    unittest.main()
