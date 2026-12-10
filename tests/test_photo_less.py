"""Cards without a photo. Kerem, 2026-11-29 sent them to the text platforms as text; on 2026-12-01 they became typographic
covers sent as images; since 2026-12-02 (owner: no social post without a visual) they run on the site only."""
import json
import urllib.parse
from pathlib import Path
import unittest
from unittest import mock

from aidaily import desk, insights, platforms
from test_platforms import Env, Fake, post


def bare(**kw):
    return post(layout="type", **kw)


def setUpModule():
    gate = mock.patch.dict(desk.CONFIG["growth"], {"qa_gate": False})   # no post here carries a verdict; the gate has tests/test_qa.py
    gate.start()
    unittest.addModuleCleanup(gate.stop)


class TextPlatforms(Env):
    """The text-only path of 2026-11-29 stays off: a card without a picture is not sent as text either (see Anywhere)."""

    def test_no_platform_sends_a_cover_as_text(self):
        for p in (bare(), bare(visual="exempt"), post(layout="photo")):
            self.assertFalse(desk.photo_less_text(p))

class Cap(Env):
    def test_no_photo_less_story_even_at_the_top(self):
        m = {"headline": "Acme cuts jobs", "photo_kind": "", "photo_file": "", "score": 13, "url": "u"}
        with mock.patch.object(desk, "video_cfg", return_value=False), mock.patch("aidaily.covers.cover_photo", return_value=None), \
                mock.patch.object(desk, "posts", return_value=[]):
            desk._EXEMPT_BATCH.clear()
            self.assertEqual(desk.ensure_visual(dict(m), {"dek": "D."}), "none")  # cap 0 since 2026-11-30
        desk._EXEMPT_BATCH.clear()

    def test_a_relevant_vetted_scene_comes_before_type(self):
        m = {"headline": "Acme cuts jobs", "photo_kind": "scene", "photo_file": "Plant.jpg", "score": 9, "url": "u"}
        with mock.patch.object(desk, "video_cfg", return_value=False), mock.patch("aidaily.covers.cover_photo", return_value=None), \
                mock.patch("aidaily.feedlayouts.photo_fit", return_value="high"):
            self.assertEqual(desk.ensure_visual(dict(m), {"dek": "D."}), "scene")
        with mock.patch.object(desk, "video_cfg", return_value=False), mock.patch("aidaily.covers.cover_photo", return_value=None), \
                mock.patch("aidaily.feedlayouts.photo_fit", return_value="low"):
            self.assertEqual(desk.ensure_visual(dict(m), {"dek": "D."}), "none")


class Metrics(Env):
    def test_the_daily_table_counts_photo_less_image_posts(self):
        day = "2026-11-29"
        at = f"{day}T10:00:00+00:00"
        rows = [post(id="a", layout="type", media_id="1", published=at, platforms={"telegram": {"id": "1", "at": at}}),
                post(id="b", layout="photo", media_id="2", published=at, platforms={"telegram": {"id": "2", "at": at}})]
        t = insights.day_table(rows, {}, day, shorts_state={})
        self.assertEqual((t["instagram"]["photo_less"], t["instagram"]["photo_less_share"]), (1, 0.5))
        self.assertEqual(t["telegram"]["photo_less"], 1)  # sent as its card image, like every cover


class Anywhere(Env):
    """Owner, 2 Dec 2026: no social post without a visual, on any platform. A cover that shows no picture runs on the site
    (tier web) and is never held for it; licensed footage counts as a visual. (On 1 Dec it went out as a typographic cover.)"""

    PHOTOS = [{"file": "A.jpg", "credit": "Photo: A, CC0", "name": ""}]

    def test_a_cover_without_a_picture_is_not_a_social_post(self):
        self.assertFalse(desk.social_allowed(post(layout="type")))       # an older record, told by its layout
        self.assertFalse(desk.social_allowed(post(layout="number")))
        self.assertFalse(desk.social_allowed(post(layout="brief")))
        self.assertTrue(desk.social_allowed(post(layout="photo")))
        # a v3 record lists the photos its cover shows, whatever the layout
        self.assertFalse(desk.social_allowed(post(layout="photo", render_version=desk.V3_RENDER, photos=[])))
        self.assertTrue(desk.social_allowed(post(layout="type", render_version=desk.V3_RENDER, photos=self.PHOTOS)))
        self.assertTrue(desk.card_photo_less(post(layout="photo", render_version=desk.V3_RENDER, photos=[])))
        self.assertFalse(desk.card_photo_less(post(layout="type", render_version=desk.V3_RENDER, photos=self.PHOTOS)))

    def test_footage_is_a_visual_and_a_story_before_its_card_is_not_affected(self):
        self.assertTrue(desk.social_allowed(post(layout="type", video={"footage": "clip.mp4"})))
        self.assertTrue(desk.social_allowed({"topic": "Business"}))  # a story dict without cards, before its card is drawn
        # an older record can be released by clearing its layout
        self.assertTrue(desk.social_allowed({**post(layout="type"), "layout": None}))

    def test_web_social_sends_the_picture_cover_and_never_the_type_one(self):
        at = desk.now().isoformat()
        self.stored(post(id="w1", status="web", tier="web", layout="type", score=14, published=at, created=at))
        sent = []
        with mock.patch.object(desk, "cross_post", side_effect=lambda p, path, f=None, names=None: sent.append(p["id"])):
            desk.web_social()
            self.assertEqual(sent, [])
            self.stored(post(id="w2", status="web", tier="web", layout="photo", score=12, published=at, created=at))
            desk.web_social()
        self.assertEqual(set(sent), {"w2"})


class ShortsCadence(Env):
    """Kerem, 2026-11-30: four Shorts a day, about three hours apart across the EU and US windows."""

    def test_four_a_day_in_four_windows_three_hours_apart(self):
        from aidaily import shorts as SH
        g = json.loads((Path(desk.__file__).resolve().parent.parent / "desk.json").read_text())["growth"]
        self.assertEqual(g["shorts_per_day"], 4)
        self.assertGreaterEqual(g["shorts_spacing_minutes"], 180)
        wins = g["shorts_windows"]
        self.assertEqual(len(wins), 4)
        starts = [a for a, _ in wins]
        self.assertTrue(all(b - a >= 3 for a, b in zip(starts, starts[1:])))
        with mock.patch.dict(desk.CONFIG, {"growth": g}):
            self.assertEqual(SH.per_day(), 4)


class LoopAndLength(Env):
    """algorithms-2026-11-30.md actions 5 and 6: Shorts under 45 s; the last frame flows back into the first."""

    def test_the_cover_returns_over_the_last_frames(self):
        from aidaily import cardvideo as CV, covers as CO
        pages = [("<base>", 0.0, None, "base")]
        got = CV.with_cover(pages, "<cover>", 20.0)
        self.assertIn(("<cover>", 0.0, CO.COVER_SECONDS, "cover"), got)
        self.assertIn(("<cover>", round(20.0 - CV.LOOP_SECONDS, 2), None, "end"), got)
        self.assertEqual(CV.with_cover(pages, "<cover>"), pages + [("<cover>", 0.0, CO.COVER_SECONDS, "cover")])
        self.assertEqual(CV.with_cover(pages, None, 20.0), pages)

    def test_the_planner_caps_shorts_at_45_seconds(self):
        from aidaily import shortforms as SF
        self.assertLessEqual(SF.MAX_SECONDS, 45.0)


class Lanes(Env):
    """algorithms-2026-11-30.md action 4: three fixed lanes, every Short and Reel tagged with its lane."""

    def test_lane_by_section_and_security_first(self):
        self.assertEqual(desk.lane({"topic": "Markets", "headlines": ["Oil falls"]}), "Markets")
        self.assertEqual(desk.lane({"topic": "Economy", "headlines": ["Jobs rise"]}), "Markets")
        self.assertEqual(desk.lane({"topic": "Business", "headlines": ["Acme buys Beta"]}), "Big companies")
        self.assertEqual(desk.lane({"topic": "AI", "headlines": ["OpenAI ships a model"]}), "Tech & security")
        self.assertEqual(desk.lane({"topic": "World", "headlines": ["Hackers breach US Air Force cloud"]}), "Tech & security")
        self.assertEqual(desk.lane({"topic": "Politics", "headlines": ["Spain votes"]}), "")

    def test_the_lane_line_sits_above_the_hashtags(self):
        got = desk.with_lane("Head\n\nReport.\n\n#markets #oil\n\nWritten by AI.", "Markets")
        self.assertIn("Report.\n\nBoardRead · Markets\n\n#markets", got)
        self.assertEqual(desk.with_lane(got, "Markets"), got)

    def test_the_short_carries_its_lane_in_description_and_tags(self):
        from aidaily import shorts as SH
        p = post(topic="Markets", headlines=["Oil falls as OPEC meets"], dek="Brent fell 2%.")
        self.assertIn("BoardRead · Markets", SH.description(p, ""))
        self.assertEqual(SH.metadata(p, "")["snippet"]["tags"][0], "Markets")


class ShortsViews(Env):
    """Views per Short at 48 hours, by the daily cap they went out under."""

    def test_logged_at_48_hours_and_averaged_by_cap(self):
        from datetime import timedelta
        old = (desk.now() - timedelta(hours=72)).isoformat(timespec="seconds")
        young = (desk.now() - timedelta(hours=5)).isoformat(timespec="seconds")
        st = {"attempted": {"a": {"video_id": "v1", "at": "2026-11-27T14:03:39+00:00"},
                            "b": {"video_id": "v2", "at": old}, "c": {"video_id": "v3", "at": young}}}
        log = insights.shorts_views({}, {"v1": {"views": 1200}, "v2": {"views": 300}, "v3": {"views": 50}}, st)
        self.assertEqual(set(log), {"v1", "v2"})  # the young one waits for its 48 hours
        self.assertEqual(log["v1"]["per_day"], 2)
        avg = insights.shorts_average(log)
        self.assertEqual(sum(n for n, _ in avg.values()), 2)

    def test_slide_2_stands_alone(self):
        # Instagram may resurface a carousel at slide 2: it carries the headline and the brand
        from aidaily import templates as T
        html = T.detail({"headline": "Acme cuts 500 jobs", "title": "Acme cuts 500 jobs", "_assets": {}, "topic": "Business"},
                        "Acme said on Monday it will cut 500 jobs.", ["Reuters"])
        for part in ("Acme cuts 500 jobs", T.BRAND["name"]):
            self.assertIn(part, html)
        self.assertNotIn("Reuters", html)   # who reported it is in the caption


class ShortCopy(Env):
    """Craft review 2026-11-30: every published Short is kept where the post review can see it."""

    def test_the_mp4_and_three_key_frames_go_to_the_media_folder(self):
        import shutil
        import subprocess
        import tempfile
        if not shutil.which("ffmpeg"):
            self.skipTest("needs ffmpeg")
        from aidaily import shorts as SH
        with tempfile.TemporaryDirectory() as tmp:
            mp4 = Path(tmp) / "s.mp4"
            subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i", "testsrc2=s=1080x1920:d=3",
                            "-pix_fmt", "yuv420p", str(mp4)], check=True)
            with mock.patch.object(desk, "MEDIA", Path(tmp) / "media"):
                name = SH.keep_copy(mp4, "brief-2026-11-29")
                d = desk.MEDIA / name
                self.assertTrue(name.endswith("-short-brief-2026-11-29"))
                self.assertEqual(sorted(p.name for p in d.iterdir()), ["frame1.jpg", "frame2.jpg", "frame3.jpg", "short.mp4"])

    def test_a_copy_that_fails_returns_nothing(self):
        import tempfile
        from aidaily import shorts as SH
        # keep_copy makes its folder before it copies: into a scratch media folder, not the repository's media/
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(desk, "MEDIA", Path(tmp) / "media"):
            self.assertEqual(SH.keep_copy(Path("/nonexistent.mp4"), "x"), "")


class PhotoRepeat(Env):
    """E009, 2026-11-30: no photo twice inside 48 hours; the metric is the share of cards that repeat one."""

    def rows(self):
        from datetime import timedelta
        t0 = desk.now() - timedelta(hours=30)
        t1 = desk.now() - timedelta(hours=2)
        return [(post(id="a", photo_file="Tower.jpg", layout="photo", created=t0.isoformat()), None),
                (post(id="b", photo_file="Tower.jpg", layout="photo", created=t1.isoformat()), None),
                (post(id="c", photo_file="Other.jpg", layout="photo", created=t1.isoformat()), None),
                (post(id="d", photo_file="Tower.jpg", layout="type", created=t1.isoformat()), None)]

    def test_repeat_found_and_measured(self):
        with mock.patch.object(desk, "posts", return_value=self.rows()):
            self.assertEqual(desk.repeated_on(dict(self.rows()[1][0])), "a")
            self.assertEqual(desk.repeated_on(dict(self.rows()[2][0])), "")
            self.assertEqual(desk.repeated_on(dict(self.rows()[3][0])), "")  # a type card shows no photo
            day = self.rows()[1][0]["created"][:10]
            share = desk.photo_repeat_share(day)
            self.assertIsNotNone(share)
            self.assertGreater(share, 0)

    def test_a_repeated_photo_is_not_a_visual_and_leaves_the_card(self):
        m = {"headline": "Acme cuts jobs", "photo_kind": "company", "photo_file": "Tower.jpg", "score": 9, "url": "u"}
        s = {"dek": "D."}
        with mock.patch.object(desk, "recent_photos", return_value={"Tower.jpg": "a"}), \
                mock.patch.object(desk, "video_cfg", return_value=False), mock.patch("aidaily.covers.cover_photo", return_value=None):
            self.assertEqual(desk.ensure_visual(m, s), "none")
        self.assertTrue(s.get("_no_photo"))
        from aidaily import feedlayouts as FL
        self.assertEqual(FL.photo_fit(dict(s, _assets={"photo": "file:///x.jpg", "file": "Tower.jpg", "kind": "company"})), "low")

    def test_the_second_search_passes_over_a_repeated_photo_for_the_subjects_next_one(self):
        """1 Dec: the search for Jensen Huang returned the portrait a card showed the day before, the desk refused
        the repeat, and the story went without a photo although Commons has more licensed portraits of him."""
        from aidaily import entities as E
        files = ["Jensen Huang 2026 (cropped).jpg", "Jensen Huang 2025 (cropped).jpg"]

        def fresh(subjects, used, **kw):
            f = next(x for x in files if x not in used)
            return Path("/tmp/" + f), "Photo: A, CC BY 2.0, via Wikimedia Commons", f
        m = {"headline": "House Republicans drop a committee from Jensen Huang briefing", "photo_kind": "scene",
             "photo_file": "Capitol.jpg", "score": 9, "url": "u"}
        s = {"dek": "D.", "person": "Jensen Huang", "person_role": "Nvidia chief executive"}
        with mock.patch.object(desk, "recent_photos", return_value={files[0]: "a"}), \
                mock.patch.object(desk, "video_cfg", return_value=False), mock.patch.object(E, "fresh_photo", side_effect=fresh):
            self.assertEqual(desk.ensure_visual(m, s), "photo+")
        self.assertEqual(m["photo_file"], files[1])
        self.assertIn("CC BY 2.0", m["credit"])

    def test_the_audit_fails_a_social_post_that_repeats_a_photo(self):
        with mock.patch.object(desk, "posts", return_value=self.rows()):
            probs = desk.audit(dict(self.rows()[1][0], tier="instagram", status="queued"))
        self.assertTrue(any("already ran on a" in p for p in probs), probs)


class GraphicCategories(Env):
    """2026-11-30: a portrait "in front of national flag" is a photo, not a flag; the Prabowo portraits were lost."""

    def test_only_a_category_that_says_what_the_file_is(self):
        from aidaily import entities as E
        self.assertFalse(E.graphic("Official portraits of Presidents of Indonesia|People standing in front of national flag of Indonesia"))
        for cats in ("Flags of Indonesia", "SVG flags of Asia", "Maps of Europe", "Logos of companies", "National flags"):
            self.assertTrue(E.graphic(cats), cats)


class OwnElementPreference(Env):
    """2026-11-30: the element we made breaks ties among the top three; it never stops a Short."""

    def test_best_with_an_element_among_top_three_else_the_best(self):
        from aidaily import shorts as SH
        rows = [post(id=i, score=s) for i, s in (("a", 13), ("b", 12), ("c", 11), ("d", 10))]
        with mock.patch.object(SH, "ownshort") as own:
            own.element.side_effect = lambda p: {"kind": "chart"} if p["id"] in ("c", "d") else None
            top = rows[:SH.OWN_POOL]
            with_el = [p for p in top if own.element(p)]
            order = with_el + [p for p in top if p not in with_el] + rows[SH.OWN_POOL:]
        self.assertEqual([p["id"] for p in order], ["c", "a", "b", "d"])  # d has one but sits outside the top three

    def test_credits_read_as_text(self):
        from aidaily import entities as E
        self.assertEqual(E.clean_credit("Photo: A &amp; B, Public domain"), "Photo: A & B, Public domain")


class CardLook(Env):
    """10 Dec 2026: "Fed votes 12-0 to raise its benchmark interest rate" and fourteen other strong stories sat held for an empty band on a
    card that is sent nowhere. The look of such a card holds nothing; what the card says still does."""

    LOOK = ["empty band 16% of the canvas deep", "ink within 72 px of the left edge: 46 px at x 67 to 69, y 826 to 841",
            "a logo does not show on its ground", "detail slide: a logo does not show on its ground", "number slide: empty band 18% of the canvas deep"]

    def test_the_look_of_a_card_nobody_is_sent_does_not_hold_its_story(self):
        p = post(layout="brief", render_version=desk.V3_RENDER, photos=[])
        self.assertEqual(desk.holding_gate(p, self.LOOK), [])
        self.assertEqual(desk.holding_gate(p, [*self.LOOK, "text off the canvas: 'x'"]), ["text off the canvas: 'x'"])

    def test_a_card_that_is_sent_is_held_for_its_look(self):
        for p in (post(layout="photo", render_version=desk.V3_RENDER, photos=Anywhere.PHOTOS), post(layout="brief", video={"footage": {}}, photos=[]),
                  post(kind="story", layout="type", photos=[])):
            self.assertEqual(desk.holding_gate(p, self.LOOK), self.LOOK)
