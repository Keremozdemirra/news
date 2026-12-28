"""The video desk: scan and rank, everything offline, the sources and the file probe faked."""
import unittest
from pathlib import Path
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


def run_scan(cands, posts=(), probe=(30.0, 1080), names=("bluesky",), gates=False, overlay=(False, "clean")):
    """The two gates are off unless a test asks for them: the scan tests below are about sources, file checks and rank."""
    log = []
    src = {n: (lambda now, since, log_, rows=cands: iter(rows)) for n in names}
    with mock.patch.dict(V.SOURCES, src, clear=True), mock.patch.object(F, "probe", return_value=probe), \
            mock.patch.object(V, "broadcast_overlay", return_value=overlay):
        return V.scan(NOW, 24, log, posts=list(posts), news=gates, overlay=gates), log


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

    def test_a_video_below_the_news_floor_is_refused_before_its_file_is_opened(self):
        log = []
        with mock.patch.dict(V.SOURCES, {"bluesky": lambda n, s, l: iter([vid(title="A quiet walk by the lake")])}, clear=True), \
                mock.patch.object(V, "file_problems", side_effect=AssertionError("the file was opened")):
            self.assertEqual(V.scan(NOW, 24, log, posts=[], overlay=False), [])
        self.assertIn("below the news floor", log[0][1])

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
            found = V.scan(NOW, 24, log, posts=[], news=False, overlay=False)
        self.assertEqual(len(found), 1)
        self.assertIn("source failed", log[0][1])


class OneName(unittest.TestCase):
    def test_a_name_of_several_words_is_one_hit(self):
        """17 Dec 2026: a Zelenskyy welcome ran under a Belgrade headline because "Von", "der" and "Leyen" counted as three."""
        rows = V.story_rows(NOW, [story("b", "Von der Leyen tells Serbia in Belgrade to hold free elections")])
        clip = vid(title="President von der Leyen welcomes President Zelenskyy in Brussels", creator="European Union", aliases=[])
        clip["source"] = "ecav"
        self.assertIsNone(V.queue_match(clip, rows))
        clip["title"] = "President von der Leyen in Belgrade: statement on elections in Serbia"
        self.assertEqual(V.queue_match(clip, rows)[1]["id"], "b")

    def test_the_eu_library_is_the_eus_own_account(self):
        clip = dict(vid(title="EC Midday press briefing: SERBIA - EUROJUST mission in Serbia following the blast in Baric: Q&A", aliases=V.EU_ALIASES), source="ecav")
        rows = V.story_rows(NOW, [story("s", "EU sends five officials to help Serbia probe factory blasts")])
        self.assertEqual(V.queue_match(clip, rows)[1]["id"], "s")
        self.assertIsNone(V.queue_match(clip, V.story_rows(NOW, [story("t", "Serbia beat Spain in a factory of goals")])))

    def test_the_clip_names_the_story_in_its_own_words(self):
        """22 Dec 2026: a Georgia National Guard visit to Argentina opened a Short on India's trade, on "build", "nations" and "ties"."""
        rows = V.story_rows(NOW, [story("i", "India builds trade ties with Western nations to counter China")])
        clip = dict(vid(title="Georgia National Guard / Argentina, State Partnership", creator="DVIDS", aliases=[],
                        desc="The visit builds ties between the nations of the Western Hemisphere and supports trade"), source="dvids")
        self.assertIsNone(V.queue_match(clip, rows))
        self.assertIsNotNone(V.queue_match(dict(clip, source="commons", title="India and US officials sign trade ties"), rows))

    def test_a_story_about_a_person_needs_that_person(self):
        """14 Dec 2026: Mark Carney's own post opened the Short on Paul Martin's death."""
        rows = V.story_rows(NOW, [story("m", "Canada's Paul Martin, who ended the federal deficit, dies at 88", person="Paul Martin")])
        text = "Paul Martin ended the federal deficit. Canada mourns a Prime Minister who dies at 88"
        self.assertIsNone(V.queue_match(vid(title=text, aliases=["Carney", "Canada"]), rows))
        self.assertIsNotNone(V.queue_match(vid(title=text, aliases=["Paul Martin"]), rows))

    def test_an_account_is_only_its_own_subjects_news(self):
        rows = V.story_rows(NOW, [story("r", "UK retail sales fall before Black Friday deals")])
        self.assertIsNone(V.queue_match(vid(title="Black Friday deals: sales on every game", creator="PlayStation", aliases=["PlayStation"]), rows))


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


def stills_of(n):
    return [Path(f"/x/s{i}.jpg") for i in range(n)]


class NewsFloor(unittest.TestCase):
    def ok(self, title, creator="Prime Minister of Canada", rows=(), **kw):
        return V.news_value(vid(title=title, creator=creator, **kw), list(rows))

    def test_a_confirmed_queue_story_passes_without_any_other_word(self):
        ok, why = self.ok("Carney and Modi sign the India trade deal in Delhi", rows=V.story_rows(NOW, [story("q1", "Carney signs trade deal with India worth billions")]))
        self.assertTrue(ok)
        self.assertIn("q1", why)

    def test_two_generic_shared_words_do_not_confirm_a_story_for_the_floor_but_the_accounts_own_subject_helps(self):
        rows = V.story_rows(NOW, [story("q2", "FIFA releases the full schedule for the 2027 Women's World Cup in Brazil")])
        ok, _ = self.ok("Where is most of the world's cotton grown? China, India, Brazil", creator="FAO", rows=rows, aliases=["FAO"])
        self.assertFalse(ok)

    def test_promo_words_match_whole_words_only(self):
        self.assertFalse(V.PROMO_WORDS.search("Marines contribute to an attributed drill"))
        self.assertTrue(V.PROMO_WORDS.search("A tribute to the fallen"))

    def test_stakes_with_a_head_of_government_passes(self):
        self.assertTrue(self.ok("Trump says sanctions on Russia stay until the ceasefire holds", creator="x")[0])

    def test_consequence_with_a_major_institution_passes(self):
        self.assertTrue(self.ok("The Federal Reserve says tariffs will raise prices and cost jobs", creator="x")[0])

    def test_stakes_without_a_named_head_or_institution_fails(self):
        ok, why = self.ok("Police arrest two men after a hack of a town website", creator="Town of X")
        self.assertFalse(ok)
        self.assertIn("no head of state", why)

    def test_a_head_of_government_without_stakes_or_consequence_fails(self):
        self.assertFalse(self.ok("Prime Minister Carney met the delegation today", creator="x")[0])

    def test_a_promo_word_pushes_a_stakes_text_below_the_floor(self):
        for t in ("Proud to announce a new program: Trump says sanctions will end the war", "Governor Pritzker celebrates the holiday season with students",
                  "A band plays at the ceremony after the president wins re-election", "Visit to a school: the President on the war"):
            ok, why = self.ok(t, creator="x")
            self.assertFalse(ok, t)
        self.assertIn("promo word", why)

    def test_a_governor_is_not_a_head_of_state_and_a_routine_drill_is_not_stakes(self):
        self.assertFalse(self.ok("Governor says arrests are up", creator="Governor Moore")[0])
        self.assertFalse(self.ok("Pentagon: Marines conduct a live-fire attack drill", creator="DVIDS")[0])

    def test_scan_logs_the_floor_and_keeps_what_clears_it(self):
        found, log = run_scan([vid(id_="a/1", title="Proud to celebrate the holidays with Prime Minister Carney"),
                               vid(id_="a/2", title="Trump says the ceasefire holds, sanctions stay", creator="x")], gates=True)
        self.assertEqual([c["id"] for c in found], ["a/2"])
        self.assertIn("below the news floor", log[0][1])


class Overlay(unittest.TestCase):
    """broadcast_overlay with ffmpeg, tesseract and the picture model faked."""

    def run_it(self, ocr_by_still=None, eye=None, source="bluesky", n=5, tesseract=True, eye_on=False):
        reads = list(ocr_by_still or [""] * 99)
        ocr = lambda path, region: reads[int(Path(path).stem[1:]) % len(reads)] if region == V.OCR_BANDS[0] else ""
        with mock.patch.object(V, "_stills", return_value=stills_of(n)), mock.patch.object(V.shutil, "which", return_value="/bin/tesseract" if tesseract else None), \
                mock.patch.object(V, "eye_enabled", return_value=eye_on), mock.patch.object(V, "overlay_by_eye", side_effect=eye if callable(eye) else None, return_value=eye):
            return V.broadcast_overlay("https://v/x.m3u8", 0, 20, source, ocr=ocr)

    def test_a_network_name_or_a_news_banner_in_the_text_is_tv(self):
        for t in ("C-SPAN2", "FOX NEWS", "BREAKING NEWS", "Sky News", "CNN"):
            hit, why = self.run_it([t])
            self.assertTrue(hit, t)
            self.assertIn("text on screen", why)

    def test_a_clean_clip_passes_and_says_what_looked(self):
        hit, why = self.run_it(["Thank you all for coming", "tariffs are a tax"])
        self.assertFalse(hit)
        self.assertIn("text", why)

    def test_short_lowercase_noise_is_not_a_network(self):
        self.assertFalse(self.run_it(["oan the ard bbc ntv itv"])[0])

    def test_a_live_bug_needs_two_stills_and_the_corner(self):
        seen = {"n": 0}

        def ocr(path, region):
            return "LIVE" if region == V.OCR_CORNERS[1] and int(Path(path).stem[1:]) < seen["n"] else ""
        for n, want in ((1, False), (2, True)):
            seen["n"] = n
            with mock.patch.object(V, "_stills", return_value=stills_of(5)), mock.patch.object(V.shutil, "which", return_value="/x"), mock.patch.object(V, "eye_enabled", return_value=False):
                self.assertEqual(V.broadcast_overlay("u", 0, 20, "telegram", ocr=ocr)[0], want, n)

    def test_a_show_name_and_a_live_strap_in_the_lower_third_are_tv(self):
        self.assertIn("CHRIS HAYES", self.run_it(["ALL IN\nCHRIS HAYES"])[1])
        self.assertFalse(self.run_it(["we will live and work here, live from the heart"])[0])
        with mock.patch.object(V, "_stills", return_value=stills_of(5)), mock.patch.object(V.shutil, "which", return_value="/x"), mock.patch.object(V, "eye_enabled", return_value=False):
            self.assertTrue(V.broadcast_overlay("u", 0, 20, "bluesky", ocr=lambda p, r: "LIVE thine" if r == V.OCR_BANDS[0] else "")[0])

    def test_the_picture_model_catches_a_logo_the_text_misses(self):
        hit, why = self.run_it(["nothing"], eye=(True, "CNN logo bottom right"), eye_on=True)
        self.assertTrue(hit)
        self.assertIn("picture model", why)
        self.assertFalse(self.run_it(["nothing"], eye=(False, ""), eye_on=True)[0])

    def test_when_the_eye_is_on_and_fails_the_account_clip_does_not_go(self):
        hit, why = self.run_it(["nothing"], eye=RuntimeError("cli down"), eye_on=True)
        self.assertTrue(hit)
        self.assertIn("could not check", why)

    def test_nothing_that_can_look_is_a_refusal_for_accounts(self):
        hit, why = self.run_it(tesseract=False, eye_on=False)
        self.assertTrue(hit)
        self.assertIn("could not check", why)

    def test_too_few_stills_is_a_refusal(self):
        self.assertTrue(self.run_it(n=2)[0])

    def test_government_libraries_skip_the_check_entirely(self):
        with mock.patch.object(V, "_stills", side_effect=AssertionError("must not run")):
            for src in ("dvids", "nasa", "ecav"):
                self.assertEqual(V.broadcast_overlay("u", 0, 20, src)[0], False)

    def test_scan_drops_a_flagged_clip_and_logs_why(self):
        found, log = run_scan([vid(title="Trump says the ceasefire holds, sanctions stay", creator="x")], gates=True, overlay=(True, "text on screen: 'C-SPAN'"))
        self.assertEqual(found, [])
        self.assertIn("broadcaster overlay", log[0][1])
        found, _ = run_scan([vid(title="Trump says the ceasefire holds, sanctions stay", creator="x")], gates=True)
        self.assertEqual(len(found), 1)


class DeskClipShape(unittest.TestCase):
    def test_a_desk_clip_carries_every_key_the_clip_library_requires(self):
        # broll.record files the desk clip in state/footage_found.json, which test_broll.Library holds to these keys (14 Dec 2026: "checked"
        # was missing, so the first live desk clip would have turned main's check red)
        from datetime import datetime, timezone
        c = {"source": "ecav", "creator": "European Commission", "id": "I-299408", "file": "https://example.org/v.mp4", "licence": "CC BY 4.0",
             "page": "https://audiovisual.ec.europa.eu/en/video/I-299408", "date": datetime(2026, 12, 13, 23, 37, tzinfo=timezone.utc), "title": "Meeting"}
        clip = V.to_clip(c, {"headlines": ["Von der Leyen meets Xi"]}, 3.0, 21.0)
        for k in ("url", "file", "source", "licence", "author", "page", "match", "seconds", "checked"):
            self.assertTrue(clip.get(k) not in (None, ""), k)


if __name__ == "__main__":
    unittest.main()
