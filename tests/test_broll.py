import json
import unittest
from unittest import mock

from aidaily import broll, desk
from test_desk import Tmp

OIL = {"id": "pumpjack", "file": "Pumpjack.webm", "path": "a/ab", "source": "commons", "licence": "CC0", "author": "T. Farley",
       "page": "https://commons.wikimedia.org/wiki/File:Pumpjack.webm", "start": 2, "seconds": 30, "people": False,
       "match": r"\b(oil|crude|opec|drilling)\b", "skip": r"\b(gas|lng)\b", "alt": "A pumpjack at an OPEC member's oil field"}
PORT = dict(OIL, id="terminal", licence="CC BY 4.0", author="R. Abrams", seconds=12,
            match=r"\b(ports?|containers?|shipping|freight)\b", skip="", alt="Rotterdam container terminal")
CROWD = dict(OIL, id="crowd", people=True, match=r"\boil\b")
SKYLINE = dict(OIL, id="skyline", place=["Singapore"], match=r"\b(property|economy)\b", skip="", alt="The Marina Bay skyline")
DATA = {"clips": [OIL, PORT, CROWD, SKYLINE]}


class Fit(unittest.TestCase):
    def test_the_clip_must_fit_the_headline(self):
        self.assertEqual(broll.pick("Oil prices rise as OPEC cuts output", data=DATA)["id"], "pumpjack")
        self.assertIsNone(broll.pick("Australia clears law requiring LNG exporters to keep 20% for domestic use", data=DATA))
        self.assertIsNone(broll.pick("OPEC and gas groups merge", data=DATA))  # an oil field is no picture of gas
        self.assertIsNone(broll.pick("Eagles beat Cowboys on a late field goal", data=DATA))

    def test_people_place_and_length(self):
        self.assertNotEqual(broll.pick("Oil prices rise as OPEC cuts output", data=DATA, used=["pumpjack"])["id"], "crowd")
        self.assertIsNone(broll.pick("Hong Kong's Marina Bay economy grows", data=DATA))   # a place-named clip only on an article about that place
        self.assertEqual(broll.pick("Singapore's Marina Bay economy grows", data=DATA)["id"], "skyline")
        self.assertIsNone(broll.pick("Port strike at Rotterdam halts container traffic", data=DATA, min_seconds=20))
        self.assertEqual(broll.pick("Port strike at Rotterdam halts container traffic", data=DATA, min_seconds=8)["id"], "terminal")

    def test_a_clip_is_not_reused_while_another_fits_and_never_more_than_twice_a_day(self):
        two = {"clips": [OIL, dict(OIL, id="pumpjack-2")]}
        h = "Oil prices rise as OPEC cuts output"
        self.assertEqual(broll.pick(h, data=two, used=["pumpjack"])["id"], "pumpjack-2")
        self.assertEqual(broll.pick(h, data={"clips": [OIL]}, used=["pumpjack"])["id"], "pumpjack")
        self.assertIsNone(broll.pick(h, data={"clips": [OIL]}, used=["pumpjack", "pumpjack"]))

    def test_credit_says_archive_and_names_the_licence(self):
        self.assertEqual(broll.credit(OIL), "Archive footage from before this event. Video: T. Farley, CC0, via Wikimedia Commons")
        self.assertTrue(broll.credit(PORT).endswith("CC BY 4.0, via Wikimedia Commons. Edited"))

    def test_transcode_url(self):
        self.assertEqual(broll.source_url(dict(OIL, file="Malmö kombiterminal 01.webm", path="f/fa")),
                         "https://upload.wikimedia.org/wikipedia/commons/transcoded/f/fa/Malm%C3%B6_kombiterminal_01.webm/"
                         "Malm%C3%B6_kombiterminal_01.webm.1080p.vp9.webm")

    def test_licence_read_again_at_render(self):
        def info(lic, artist="T. Farley", credit="Own work"):
            return lambda f: {"query": {"pages": {"1": {"imageinfo": [{"extmetadata": {
                "LicenseShortName": {"value": lic}, "Artist": {"value": artist}, "Credit": {"value": credit}}}]}}}}
        self.assertEqual(broll.still_ok(OIL, info("CC0")), (True, ""))
        ok, why = broll.still_ok(OIL, info("CC BY-SA 4.0"))
        self.assertFalse(ok)
        self.assertIn("CC BY-SA", why)
        self.assertFalse(broll.still_ok(OIL, lambda f: 1 / 0)[0])


class WrongClipsNeverPublish(unittest.TestCase):
    """The library's clips are matched on the story's specific subject, as the search is: the named person, company, product, mission or
    place (not a country, an agency or a date) must be in the clip's title or description, else there is no clip (owner, 8 Dec 2026)."""

    def test_the_four_wrong_pairs_of_the_1_8_dec_measurement_have_no_clip(self):
        for head in ("Declan Rice signs new Arsenal contract to 2031",                                   # a rice harvest
                     "Trump grants 63 pardons and commutations on Thursday",                             # a traffic timelapse
                     "NASA releases first seven images from Roman Space Telescope",                      # an Artemis launch
                     "Documents say Nvidia chips trained AI for Iranian-owned satellite",                # the ISS
                     "Pentagon says China tested a new space weapon in orbit in October",                # the ISS
                     "US trade deficit rises to $120.3 billion in October",                              # a container ship: no subject at all
                     "Five carmakers recall 94,584 vehicles in South Korea"):                            # a traffic timelapse
            self.assertIsNone(broll.pick(head), head)
            self.assertEqual([c["id"] for c in broll.load()["clips"] if broll.fits(c, head)], [], head)

    def test_the_whole_shipped_library_matches_no_headline_of_1_8_dec(self):
        import glob
        n = 0
        for f in glob.glob(str(__import__("pathlib").Path(__file__).resolve().parent.parent / "queue" / "2026-12-0[1-8]-*" / "post.json")):
            p = json.loads(open(f).read())
            if p.get("kind") or not p.get("headlines"):
                continue
            n += 1
            self.assertIsNone(broll.pick(p["headlines"][0]), p["headlines"][0])
        if not n:
            self.skipTest("no queue records here")

    def test_a_clip_whose_own_title_names_the_subject_still_matches(self):
        clip = dict(OIL, id="hurricane-erin", alt="Hurricane Erin seen from the space station", match=r"\bhurricanes?\b")
        self.assertEqual(broll.pick("Hurricane Erin batters the Carolinas as flooding spreads", data={"clips": [clip]})["id"], "hurricane-erin")
        self.assertIsNone(broll.pick("Hurricane Nora batters the coast as flooding spreads", data={"clips": [clip]}))   # another storm
        self.assertIsNone(broll.pick("Hurricanes batter the coast as flooding spreads", data={"clips": [clip]}))        # no named subject


class Library(unittest.TestCase):
    def test_every_shipped_clip_is_complete_and_open(self):
        clips = broll.load()["clips"]
        self.assertGreaterEqual(len(clips), 8)
        ids = [c["id"] for c in clips]
        self.assertEqual(len(ids), len(set(ids)))
        for c in clips:
            fed = c.get("tier") == "pd-federal"  # the US federal tier (pdclips.py) is checked in test_pdclips: it has a url, not a Commons path
            dyn = bool(c.get("dynamic"))  # discover() clips (state/footage_found.json: official accounts, DVIDS, NASA) carry a url, not a Commons path
            for k in (("url", "terms") if fed else ("url", "file") if dyn else ("file", "path")) + ("source", "licence", "author", "page", "match", "seconds", "checked"):
                self.assertTrue(c.get(k) not in (None, ""), f"{c['id']}: {k}")
            if not fed and not dyn:
                self.assertRegex(c["licence"], r"^(CC0|CC BY \d\.\d|Public domain)$", c["id"])
            if not (dyn and c["source"] in __import__("aidaily.footage", fromlist=["x"]).OFFICIAL):  # an official's own camera may show people (fits())
                self.assertFalse(c.get("people"), c["id"])
            self.assertGreaterEqual(c["seconds"] - c.get("start", 0), 8, c["id"])


class Checks(unittest.TestCase):
    def post(self, **v):
        rec = {"shape": "card", "file": "video.mp4", "cover": "cover.jpg", "spec": [], "headline": "Oil prices rise as OPEC cuts output",
               "photo_file": "P.jpg", "credit": "Photo: A, CC0, via Wikimedia Commons",
               "footage": {"id": "pumpjack", "credit": broll.credit(OIL)}}
        rec.update(v)
        return {"id": "a", "headlines": ["Oil prices rise as OPEC cuts output"], "photo_file": "P.jpg",
                "credit": "Photo: A, CC0, via Wikimedia Commons", "video": rec}

    def test_footage_must_still_be_in_the_library_and_fit(self):
        with mock.patch.object(broll, "load", return_value=DATA):
            self.assertEqual(desk.video_problems(self.post()), [])
            self.assertTrue(desk.video_problems(self.post(footage={"id": "gone", "credit": "x"})))
            self.assertTrue(desk.video_problems(self.post(footage={"id": "pumpjack", "credit": "Video: someone else"})))
            p = self.post()
            p["headlines"] = ["Gas prices rise"]
            p["video"]["headline"] = "Gas prices rise"
            self.assertTrue(desk.video_problems(p))


class MakeVideo(unittest.TestCase):
    def test_footage_that_fails_falls_back_to_the_moving_photo(self):
        from aidaily import cardvideo as CV
        import tempfile
        from pathlib import Path
        built = []

        def fake_build(story, out, shape="card", seconds=8, footage=None, layout=None, cover_html=None):
            built.append((footage, story["_assets"]["credit"]))
            Path(out).write_bytes(b"x")
            return Path(out)
        s = {"title": "Oil prices rise", "headline": "Oil prices rise", "_assets": {"credit": "Photo: A, CC0", "file": "P.jpg"}}
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.object(CV, "eligible", return_value=""), \
                mock.patch.object(CV, "build", side_effect=fake_build), mock.patch.object(CV, "cover"), \
                mock.patch.object(CV, "audit_file", return_value=[]), mock.patch.object(CV, "focus", return_value=(0.5, 0.5)), \
                mock.patch.object(broll, "fetch", side_effect=RuntimeError("429")), mock.patch.object(desk, "video_shape", return_value="card"):
            rec = desk.make_video(s, Path(tmp), "a", clip=OIL)
        self.assertEqual(built, [(None, "Photo: A, CC0")])
        self.assertNotIn("footage", rec)

    def test_off_switch(self):
        with mock.patch.dict(desk.CONFIG, {"video": {"footage": False}}):
            self.assertIsNone(desk.pick_footage({"title": "Oil prices rise"}, "a", 8))


class Cap(Tmp):
    def test_footage_videos_do_not_use_the_moving_photo_cap(self):
        rec = {"shape": "card", "file": "video.mp4"}
        self.write_post("a", video=rec)
        self.write_post("b", video=dict(rec, footage={"id": "container-ship-at-sea"}))
        self.assertEqual(desk.videos_last_24h(), 1)


class Found(unittest.TestCase):
    """Clips found by search for one story (broll.discover): licensed, checked on the file, recorded, read again at the audit."""

    def setUp(self):
        import tempfile
        from pathlib import Path
        self.tmp = Path(tempfile.mkdtemp())
        p = mock.patch.object(desk, "STATE", self.tmp)
        p.start()
        self.addCleanup(p.stop)

    CAND = {"source": "nasa", "id": "JPL-1-Roman", "title": "Roman Space Telescope shipped", "desc": "d", "date": __import__("datetime").datetime(2026, 11, 1, tzinfo=__import__("datetime").timezone.utc),
            "center": "JPL", "creator": "NASA/JPL-Caltech", "licence": "NASA media, not subject to copyright in the US", "page": "https://images.nasa.gov/details/JPL-1", "age": "archive"}
    POST = {"headlines": ["NASA releases first seven images from Roman Space Telescope"], "company": "NASA", "person": ""}

    def discover(self, people=False, dur=60.0, height=1080, cand=None):
        from aidaily import footage as F
        with mock.patch.object(F, "match", return_value=(cand or dict(self.CAND), [])), mock.patch.object(F, "nasa_files", return_value=[("https://x/y.mp4", "")]), \
                mock.patch.object(F, "probe", return_value=(dur, height)), mock.patch.object(F, "pick_start", return_value=2.0), \
                mock.patch.object(F, "shows_people", return_value=people):
            return broll.discover(self.POST)

    def test_a_clip_that_passes_is_recorded_in_the_librarys_shape_and_fits_only_its_headline(self):
        clip = self.discover()
        self.assertTrue(clip["dynamic"] and not clip["people"])
        self.assertEqual((clip["start"], clip["url"], clip["author"]), (2.0, "https://x/y.mp4", "NASA/JPL-Caltech"))
        self.assertIn(clip["id"], [c["id"] for c in broll.load()["clips"]])   # the audit finds it again (desk.video_problems)
        self.assertTrue(broll.fits(clip, self.POST["headlines"][0]))
        self.assertFalse(broll.fits(clip, "Another story about NASA"))
        self.assertEqual(broll.pick(self.POST["headlines"][0])["id"], clip["id"])

    def test_an_account_clip_with_a_broadcasters_marks_is_dropped_and_government_footage_is_not_checked(self):
        from aidaily import footage as F, videodesk
        own = dict(self.CAND, source="bluesky", id="acct/1", url="https://v/x.m3u8", own=True, creator="Senator X", licence="the account's own post")
        for verdict, want in (((True, "text on screen: 'C-SPAN'"), False), ((False, "clean"), True)):
            with mock.patch.object(videodesk, "broadcast_overlay", return_value=verdict) as ov:
                log = []
                with mock.patch.object(F, "match", return_value=(dict(own), [])), mock.patch.object(F, "probe", return_value=(60.0, 1080)), \
                        mock.patch.object(F, "shows_people", return_value=False):
                    clip = broll.discover(self.POST, log=log)
                self.assertEqual(clip is not None, want)
                self.assertEqual(ov.call_args.args[3], "bluesky")
                if not want:
                    self.assertIn("broadcaster overlay", log[0][1])
        with mock.patch.object(videodesk, "broadcast_overlay", side_effect=AssertionError("nasa is not checked")):
            self.assertIsNotNone(self.discover())

    def test_a_face_a_short_file_or_low_resolution_means_no_clip(self):
        self.assertIsNone(self.discover(people=True))
        self.assertIsNone(self.discover(dur=7))
        self.assertIsNone(self.discover(height=480))
        self.assertEqual(broll.found(), [])

    def test_the_credit_names_the_internet_archive_and_the_url_is_used_as_it_is(self):
        arc = dict(OIL, id="archive-x", source="archive", licence="public domain", author="NOAA", url="https://archive.org/download/x/x.mp4")
        self.assertEqual(broll.credit(arc), "Archive footage from before this event. Video: NOAA, public domain, via the Internet Archive")
        self.assertEqual(broll.source_url(arc), "https://archive.org/download/x/x.mp4")

    def test_a_story_that_names_a_specific_subject_takes_a_found_clip_before_the_librarys_b_roll(self):
        clip = dict(OIL, id="dyn", dynamic=True, **{"for": ["Oil prices rise as OPEC cuts output"]})
        with mock.patch.object(broll, "discover", return_value=clip) as d:
            got = broll.best({"headlines": ["Oil prices rise as OPEC cuts output"], "company": "OPEC"}, search=True)
        self.assertEqual(got["id"], "dyn")
        d.assert_called_once()
        with mock.patch.object(broll, "discover") as d:   # a story with only a country and a date names nothing to search for
            broll.best({"headlines": ["US trade deficit rises to $120.3 billion in October"]}, search=True)
        d.assert_not_called()


class Sources(unittest.TestCase):
    def test_a_generic_subject_is_no_subject(self):
        from aidaily import footage as F
        ok, why = F.relevance({"headlines": ["US trade deficit rises to $120.3 billion in October"]}, "Hurricane Milton views", "October view of the storm")
        self.assertFalse(ok)
        self.assertIn("no specific subject", why)
        ok, _ = F.relevance({"headlines": ["NASA releases first seven images from Roman Space Telescope"]}, "ART II SLS at Pad", "NASA rocket seven images release")
        self.assertFalse(ok)   # NASA alone is in every NASA title
        # a name that is only in a long description is no match (an actress's biography under a football headline, 1-8 Dec measurement)
        ok, why = F.relevance({"headlines": ["England play Ukraine in Spain in Women's World Cup playoff first leg"]}, "Tala Birell bio",
                              "She played in England and Spain, a first leg of her career, a Ukraine native, playoff, world")
        self.assertFalse(ok)
        self.assertIn("title", why)
        ok, _ = F.relevance({"headlines": ["Roman Space Telescope sends first seven images"]}, "Roman Space Telescope first images arrive", "seven new images")
        self.assertTrue(ok)

    def test_a_country_is_no_subject_for_footage(self):
        from aidaily import footage as F
        ok, why = F.relevance({"headlines": ["Australia's fiscal authorities expect A$14 billion less revenue over four years"]},
                              "Documentary: Australian outback and the search for life on Mars", "revenue authorities expect")
        self.assertFalse(ok)
        self.assertIn("no specific subject", why)

    def test_an_internet_archive_item_needs_a_public_domain_mark_and_a_federal_author(self):
        from aidaily import footage as F
        good = {"licence": "http://creativecommons.org/publicdomain/mark/1.0/", "creator": "NOAA", "title": "Hurricane flight", "desc": "NOAA hurricane hunters"}
        self.assertEqual(F.archive_check(good), [])
        self.assertTrue(F.archive_check(dict(good, licence="")))                      # no mark
        self.assertTrue(F.archive_check(dict(good, creator="A. Person", title="x", desc="x")))   # no US federal author: the uploader's claim
        self.assertTrue(F.archive_check(dict(good, desc="Courtesy of a studio")))     # someone holds rights

    def test_federal_footage_may_be_older_than_three_years_other_footage_may_not(self):
        from datetime import datetime, timezone
        from aidaily import footage as F
        now = datetime(2026, 12, 8, tzinfo=timezone.utc)
        old = datetime(2012, 6, 1, tzinfo=timezone.utc)
        self.assertIsNone(F.age_class(old, now))
        self.assertEqual(F.age_class(old, now, F.ARCHIVE_FEDERAL_DAYS), "archive")

    def test_the_european_commission_service_is_not_a_source(self):
        from aidaily import footage as F
        self.assertNotIn("ec", F.match.__defaults__[1])   # sources=("nasa", "commons", "archive")


class FootagePost(unittest.TestCase):
    def test_a_clip_is_a_video_without_a_photo_of_the_story(self):
        from aidaily import cardvideo as CV
        self.assertEqual(CV.eligible({"_assets": {}}, footage=True), "")
        self.assertNotEqual(CV.eligible({"headline": "x", "title": "x", "_assets": {"photo": "", "credit": "", "file": "", "kind": ""}}), "")

    def test_the_overlay_of_a_clip_card_is_the_full_bleed_look_with_the_clips_credit(self):
        from aidaily import cards
        s = {"headline": "US trade deficit rises to $120.3 billion in October", "title": "x", "topic": "Economy", "_footage": True,
             "_assets": {"photo": "", "credit": broll.credit(OIL), "file": "", "kind": ""}}
        html = cards.cover(s, "photo", 1350, True)
        body = html.split("</style>", 1)[1]
        for bad in ("data-plate", 'class="tab', 'class="serif', "#FFD"):
            self.assertNotIn(bad, body)
        self.assertIn("Archive footage from before this event", html)
        self.assertIn("boardread.", html)
        self.assertIn("c-grad", html)

    def test_the_queue_makes_a_footage_post_a_video_post_whatever_the_instagram_mix_says(self):
        import inspect
        src = inspect.getsource(desk.queue)
        self.assertIn('footage_post = m.get("_visual") == "footage"', src)
        self.assertIn("fmt = video_shape()", src)


class FootageFraming(unittest.TestCase):
    def test_subtitles_survive_both_edges_and_clean_footage_keeps_cover(self):
        import shutil
        import subprocess
        import tempfile
        from pathlib import Path
        from aidaily import newsshort

        if not (shutil.which("ffmpeg") and shutil.which("ffprobe")):
            self.skipTest("needs ffmpeg and ffprobe")
        # A bitmap subtitle keeps the fixture independent of installed fonts and drawtext.
        glyphs = {"H": [17, 17, 17, 31, 17, 17, 17], "E": [31, 16, 16, 30, 16, 16, 31],
                  "L": [16, 16, 16, 16, 16, 16, 31], "O": [14, 17, 17, 17, 17, 17, 14]}
        plain = (bytes([32]) * 210 + bytes([160]) * 220 + bytes([32]) * 210) * 360
        caption = bytearray(plain)
        for start in (8, 516):
            for i, char in enumerate("HELLO"):
                for y, bits in enumerate(glyphs[char]):
                    for x in range(5):
                        if bits & (16 >> x):
                            for dy in range(4):
                                k = (300 + y * 4 + dy) * 640 + start + i * 24 + x * 4
                                caption[k:k + 4] = bytes([255]) * 4

        def ffmpeg(*args, data=None):
            return subprocess.run(["ffmpeg", "-v", "error", *args], input=data, capture_output=True, check=True).stdout

        with tempfile.TemporaryDirectory() as tmp:
            src, base = Path(tmp) / "in.mp4", Path(tmp) / "overlay.png"
            ffmpeg("-f", "rawvideo", "-pix_fmt", "gray", "-s", "640x360", "-r", "10", "-i", "-",
                   "-pix_fmt", "yuv420p", "-c:v", "libx264", str(src), data=plain * 10 + caption * 10)
            ffmpeg("-f", "lavfi", "-i", "color=black@0:s=1080x1920,format=rgba", "-frames:v", "1", str(base))
            for offset in (0, 1):
                out = newsshort.clip_beat(tmp, f"beat{offset}", {"path": src}, offset, 0.5, base, [])
                pixels = ffmpeg("-i", str(out), "-frames:v", "1", "-vf", "scale=640:1138,format=gray", "-f", "rawvideo", "-")
                for x in (8, 516):
                    patch = [pixels[y * 640 + x:y * 640 + x + 116] for y in range(567, 595)]
                    if offset:
                        self.assertGreater(sum(v > 210 for row in patch for v in row), 650)
                    else:
                        self.assertTrue(all(145 < v < 175 for row in patch for v in row))


if __name__ == "__main__":
    unittest.main()
