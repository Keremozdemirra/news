"""A story of the day's size reaches every channel (aidaily/bigstory.py). 28 Dec 2026: the US strike on Cuba, 10.9 and four newsrooms
in eight minutes, went to the website only: no Instagram slot had begun, the picture search found nothing, a type card is sent nowhere."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from aidaily import autoshort, bigstory, covers, desk, entities, footage, newsshort, liveness, metaguard, photoeye, platforms, shorts, trialreel as TR
from test_desk import Tmp, story
from test_platforms import Env, post
from test_trialreel import Env as TrialEnv, at

RULE = {"score": 10.5, "sources": 4, "minutes": 30, "per_day": 2}


def coverage(n=4, gap=2):
    base = desk.now().replace(microsecond=0) - desk.timedelta(minutes=30)
    return [[f"Room {i}", (base + desk.timedelta(minutes=i * gap)).isoformat()] for i in range(n)]


def big(**kw):
    return post(**{"id": "big-1", "score": 10.9, "coverage": coverage(), **kw})


def bare(**kw):
    return big(**{"layout": "type", "photo_file": "", "status": "web", "tier": "web", "published": desk.now().isoformat(), **kw})


def on():
    return mock.patch.dict(desk.CONFIG, {"big_story": RULE})


class On(Env):
    def setUp(self):
        super().setUp()
        p = on()
        p.start()
        self.addCleanup(p.stop)
        gate = mock.patch.dict(desk.CONFIG["growth"], {"qa_gate": False})
        gate.start()
        self.addCleanup(gate.stop)


class Definition(On):
    def test_score_and_newsrooms_within_a_short_time(self):
        self.assertTrue(bigstory.is_big(big()))
        self.assertFalse(bigstory.is_big(big(score=10.4)))
        self.assertFalse(bigstory.is_big(big(coverage=coverage(3))))
        self.assertFalse(bigstory.is_big(big(coverage=coverage(4, gap=20))))       # four newsrooms over an hour
        self.assertFalse(bigstory.is_big(big(coverage=[["A", c[1]] for c in coverage()])))  # one newsroom four times
        self.assertFalse(bigstory.is_big(big(kind="story")))
        with mock.patch.dict(desk.CONFIG, {"big_story": dict(RULE, **{"from": "9999"})}):
            self.assertFalse(bigstory.is_big(big()))                                # never reaches back

    def test_the_reserve_is_two_a_day(self):
        early = (desk.now() - desk.timedelta(hours=2)).isoformat()
        self.stored(big(id="a", created=early))
        self.assertTrue(bigstory.has_place(big()))
        self.stored(big(id="b", created=early))
        self.assertFalse(bigstory.has_place(big()))


class Pictures(On):
    STORY = {"person": "Donald Trump", "person_role": "President of the United States", "image_query": "Port of Havana", "dek": "D."}
    HEAD = "Trump says US launched precision strike on military sites in Cuba"

    def find(self, answers, refuse=()):
        asked = []

        def fresh(subjects, used, fetch=True, allow="", **kw):
            asked.append(subjects[0][0])
            f = answers.get(subjects[0][0], "")
            return (Path("/tmp/x.jpg"), "Photo: A, CC BY 2.0, via Wikimedia Commons", f) if f and f not in used else (None, "", "")

        with mock.patch.object(entities, "fresh_photo", side_effect=fresh), mock.patch.object(entities, "photo_is_of", return_value=None), \
                mock.patch.object(photoeye, "refuses", side_effect=lambda p, f, s: "no" if f in refuse else ""):
            return bigstory.picture(self.STORY, self.HEAD), asked

    def test_the_person_first_then_the_place_then_nothing(self):
        files = {"Donald Trump": "Donald Trump official portrait.jpg", "Havana Port": "Havana Port (40389777970).jpg"}
        got, _ = self.find(files)
        self.assertEqual((got[2], got[3]), (files["Donald Trump"], "person"))
        got, asked = self.find(files, refuse={files["Donald Trump"]})       # the picture check still holds
        self.assertEqual((got[2], got[3]), (files["Havana Port"], "place"))
        self.assertLess(asked.index("Donald Trump"), asked.index("Port of Havana"))
        self.assertIsNone(self.find({})[0])

    def test_a_sharealike_file_is_never_taken(self):
        with mock.patch.object(entities, "fresh_photo", return_value=(Path("/tmp/x.jpg"), "Photo: A, CC BY-SA 4.0", "H.jpg")):
            self.assertIsNone(bigstory.picture(self.STORY, self.HEAD))

    def test_only_a_big_story_gets_the_second_look(self):
        found = (Path("/tmp/x.jpg"), "Photo: A, CC0", "T.jpg", "person")
        m = {"headline": self.HEAD, "photo_kind": "", "photo_file": "", "score": 10.9, "url": "u"}
        with mock.patch.object(desk, "video_cfg", return_value=False), mock.patch.object(covers, "cover_photo", return_value=None), \
                mock.patch.object(bigstory, "picture", return_value=found) as look:
            self.assertEqual(desk.ensure_visual(dict(m, score=9), {"timeline": coverage()}), "none")
            self.assertEqual(look.call_count, 0)
            row = dict(m)
            self.assertEqual(desk.ensure_visual(row, {"timeline": coverage()}), "photo+")
            self.assertEqual((row["photo_file"], row["photo_kind"]), ("T.jpg", "person"))


class Channels(On):
    def test_a_big_story_without_a_picture_is_offered_to_no_channel(self):
        """Owner, 2 Dec 2026: no post without a visual. It stays on the site and the health check names it (class Alarm)."""
        self.stored(bare())
        with mock.patch.object(desk, "cross_post") as cross:
            desk.web_social()
        self.assertEqual(cross.call_count, 0)
        row = bare()
        with mock.patch.object(desk, "note_blocked") as blocked:
            desk.cross_post(row, Path("post.json"), names=list(platforms.NAMES))
        self.assertEqual((blocked.call_count, row.get("platforms")), (1, None))
        self.assertFalse(desk.social_allowed(bare()))
        with mock.patch.object(metaguard, "ig_over_cap", return_value=False), mock.patch.object(desk, "feed_room", return_value=1):
            self.assertEqual(desk.fill_feed_slot(), "")

    def test_no_slot_lane_or_daily_count_keeps_it_off_but_the_same_story_twice_does(self):
        with mock.patch.dict(desk.CONFIG, {"platform_daily_max": {"threads": 0}, "platform_topics": {"threads": ["Tech"]}}):
            self.assertEqual(desk.platform_skip(big(topic="World"), "threads"), "")
            self.assertTrue(desk.platform_skip(big(topic="World", score=9), "threads"))
        with mock.patch.object(desk, "story_sent_to", return_value="other"):
            self.assertIn("carried this story", desk.platform_skip(big(), "threads"))


class Instagram(On):
    def test_the_daily_cap_gives_way_and_meta_s_limit_does_not(self):
        with mock.patch.object(metaguard, "ig_over_cap", return_value=False):
            self.assertTrue(desk.ig_has_api_room())
            with mock.patch.object(desk, "published_last_24h", return_value=desk.CONFIG["api_daily_limit"]):
                self.assertFalse(desk.ig_has_api_room())
        with mock.patch.object(metaguard, "ig_over_cap", return_value=True):
            self.assertFalse(desk.ig_has_api_room())

    def test_a_big_story_on_the_site_is_queued_with_no_slot_open_and_an_ordinary_one_is_not(self):
        now = desk.now().isoformat()
        self.stored(post(id="o1", status="web", tier="web", score=12, published=now, layout="photo", photo_kind="person",
                         gate_version=desk.gate_version()))
        with mock.patch.object(desk, "feed_room", return_value=0), mock.patch.object(metaguard, "ig_over_cap", return_value=False):
            self.assertEqual(desk.fill_feed_slot(), "")
            self.stored(big(id="b1", status="web", tier="web", published=now, layout="photo", photo_kind="person", photo_file="B.jpg",
                            gate_version=desk.gate_version()))
            self.assertEqual(desk.fill_feed_slot(), "b1")


class Queue(Tmp):
    def run_queue(self, timeline, visual="photo", **cfg):
        d = self.root / "out"
        (d / "pack").mkdir(parents=True)
        m, s = story(1)
        m["score"] = s["score"] = 10.9
        s["timeline"] = timeline
        (d / "pack" / "manifest.json").write_text(json.dumps([m]))
        (d / "digest.json").write_text(json.dumps({"final": {"top": [s]}}))
        # no slot is open: the state of 07:43 UTC on 28 Dec
        with mock.patch.dict(desk.CONFIG, {"big_story": RULE, **cfg}), mock.patch.object(desk, "feed_room", return_value=0), \
                mock.patch.object(metaguard, "ig_over_cap", return_value=False), mock.patch.object(desk, "audit", return_value=[]):
            (path,) = desk.queue(d, batch="b", render=False)
        return json.loads(path.read_text())

    def test_with_no_slot_open_a_big_story_still_takes_instagram(self):
        got = self.run_queue(coverage())
        self.assertEqual((got["tier"], got["status"]), ("instagram", "queued"))

    def test_without_the_newsrooms_it_waits_as_before(self):
        got = self.run_queue(coverage(2))
        self.assertEqual((got["tier"], got["status"]), ("web", "web"))


class Video(On):
    def test_the_short_takes_a_big_story_whose_card_has_no_picture(self):
        with mock.patch.object(shorts, "facts", return_value=["x"]), mock.patch("aidaily.videodesk.pick", return_value=None):
            self.stored(bare(published=desk.now().isoformat()))
            self.stored(bare(id="small", score=10, headlines=["Another thing happens in the city"], published=desk.now().isoformat()))
            self.assertEqual([p["id"] for p in shorts.candidates()], ["big-1"])


class TrialReels(TrialEnv):
    def test_the_trial_reel_takes_it_first(self):
        self.state()
        rows = [dict(bare(created=at(11).isoformat(), published=at(11).isoformat(), coverage=coverage()), topic="World")]
        rows.append(dict(rows[0], id="other", score=14, coverage=[], layout="photo", photo_file="a.jpg"))
        with on(), mock.patch.object(desk, "posts", return_value=[(p, None) for p in rows]), \
                mock.patch.object(desk, "growth", return_value=False):
            self.assertEqual(TR.candidates(TR._state(), at(12))[0]["id"], "big-1")


class NoEmptyOpening(On):
    """A big story stays a Short and trial Reel candidate without a card picture: the build finds its own, or makes nothing."""

    def refused(self, pictures, build):
        with mock.patch.object(autoshort.shutil, "which", return_value="/usr/bin/ffmpeg"), \
                mock.patch.object(autoshort, "script_for", return_value=["Trump says the strike is over.", "Cuba has not answered."]), \
                mock.patch.object(autoshort, "gather", return_value=pictures), \
                mock.patch.object(autoshort, "clip_with_sound", return_value=(None, None)), \
                mock.patch.object(footage, "main_people", return_value=["Donald Trump"]), \
                mock.patch.object(autoshort, "portrait_of", return_value="Somebody Else"), \
                mock.patch.object(TR, "caption_for", return_value="c"), mock.patch.object(newsshort, "build") as render:
            with self.assertRaisesRegex(shorts.PostRefused, "no picture of the story"):
                build()
        self.assertEqual(render.call_count, 0)

    def test_neither_is_made_with_no_picture_or_on_the_plain_ground(self):
        portrait = {"kind": "person", "name": "Somebody Else.jpg", "who": "Somebody Else", "path": "x.jpg"}
        for pictures in ([], [portrait]):     # none found; only another person's face, which would open on a plain ground
            out = Path(tempfile.mkdtemp()) / "x.mp4"
            self.refused(pictures, lambda: autoshort.build(bare(), out, fetch=False, narrate=False))
            self.refused(pictures, lambda: TR.build(out=out, post=bare(), narrate=False))
            self.assertFalse(out.exists())


class Alarm(On):
    def rows(self, **kw):
        old = (desk.now() - desk.timedelta(minutes=45)).isoformat()
        return [bare(**{"created": old, **kw})]

    def test_a_big_story_still_on_the_site_alone_is_said_out_loud(self):
        t = desk.now()
        ((key, message),) = liveness.big_web_only(self.rows(), t)
        self.assertEqual(key, "big-story-web-only")
        self.assertIn("no visual", message)
        self.assertEqual(liveness.big_web_only(self.rows(platforms={"telegram": {"id": "1"}}), t), [])
        self.assertEqual(liveness.big_web_only(self.rows(score=9), t), [])
        self.assertEqual(liveness.big_web_only(self.rows(created=t.isoformat()), t), [])   # two publish runs have not passed
        self.assertIn(key, [k for k, _ in liveness.problems(t, self.rows())])


if __name__ == "__main__":
    unittest.main()
