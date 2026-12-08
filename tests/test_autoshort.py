import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from aidaily import autoshort as A
from aidaily import shorts

POST = {"id": "2026-12-08-0707-4", "headlines": ["Reserve Bank keeps cash rate at 4.85%"], "dek": "The board voted unanimously on Tuesday.",
        "body": "Governor Michele Bullock said inflation remains too high. Financial conditions will need to remain restrictive.",
        "sources": ["The Guardian"], "topic": "Economy", "person": "Michele Bullock", "created": "2026-12-08T07:07:00+00:00"}


def skin_image(path, boxes, size="640x480"):
    """A grey picture with skin-toned rectangles (x, y, w, h): stand-ins for heads."""
    vf = ",".join(f"drawbox=x={x}:y={y}:w={w}:h={h}:color=0xdcaa8c:t=fill" for x, y, w, h in boxes) or "null"
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i", f"color=c=0x404850:s={size}", "-vf", vf, "-frames:v", "1", str(path)], check=True)


class Script(unittest.TestCase):
    def test_the_post_s_published_copy_is_the_script_when_no_spoken_script_is_written(self):
        out = A.script_for(POST, write=lambda post: ("", ["not written"]))
        self.assertEqual(out[0], "Reserve Bank keeps cash rate at 4.85%.")
        self.assertGreaterEqual(len(out), 3)                   # the hook, at least one published sentence, the outlet
        self.assertEqual(out[-1], "The Guardian reported the story.")

    def test_a_script_that_passed_the_gate_is_used_as_written(self):
        out = A.script_for(POST, write=lambda post: ("The bank held rates. The Guardian reported it.", []))
        self.assertEqual(out, ["The bank held rates.", "The Guardian reported it."])

    def test_a_model_that_cannot_be_reached_falls_back_to_the_published_copy(self):
        def boom(post):
            raise RuntimeError("claude exited 1")
        self.assertGreater(len(A.script_for(POST, write=boom)), 1)


class Cards(unittest.TestCase):
    def test_a_spoken_number_becomes_the_stat_card(self):
        self.assertEqual(A.callout_for("TikTok's $300 million settlement was used."), ("$300M", ""))
        self.assertEqual(A.callout_for("Rates held at 4.85 percent."), ("4.85%", ""))
        self.assertEqual(A.callout_for("He won in 1974."), ("1974", ""))
        self.assertIsNone(A.callout_for("Two federal judges blocked it on Friday."))

    def test_one_card_per_short_and_never_on_the_hook(self):
        spec = A.shots_for(["Rates held at 4.85 percent.", "It cost $300 million.", "And 5% more."], 3)
        cards = [sh["callout"] for _, shots in spec for sh in shots if sh["callout"]]
        self.assertEqual(cards, [("$300M", "")])
        self.assertIsNone(spec[0][1][0]["callout"])


class Shots(unittest.TestCase):
    def test_pictures_run_in_order_and_the_last_is_held_when_they_run_out(self):
        spec = A.shots_for(["One two three.", "Four five six seven eight nine ten eleven twelve.", "Thirteen fourteen fifteen."], 2)
        order = [sh["pic"] for _, shots in spec for sh in shots]
        self.assertEqual(order, sorted(order))                 # never back to an earlier picture
        self.assertEqual(max(order), 1)                        # two pictures only: the second is held

    def test_a_held_picture_is_the_same_shot_with_no_framing_tricks(self):
        spec = A.shots_for(["One two three.", "Four five six.", "Seven eight nine."], 1)
        shots = [sh for _, shots in spec for sh in shots]
        self.assertEqual({sh["pic"] for sh in shots}, {0})
        self.assertTrue(all("move" not in sh and "z" not in sh for sh in shots))   # newsshort.merge_runs makes it one beat

    def test_cards_stand_in_when_pictures_are_few_and_pictures_are_never_revisited(self):
        sents = ["Rates held steady.", "It cost $300 million.", "The bank said \"inflation remains too high for comfort\" on Tuesday.", "More words here now."]
        cards = A.card_plan(sents, 2, "Michele Bullock")
        self.assertEqual({i: v[0] for i, v in cards.items()}, {1: "figure", 2: "quote"})
        spec = A.shots_for(sents, 1, {1: 1, 2: 2})
        order = [sh["pic"] for _, shots in spec for sh in shots]
        self.assertEqual(order, [0, 1, 2, 2])                  # photo, figure card, quote card, held

    def test_a_card_with_no_picture_left_after_it_is_not_drawn_early_in_the_story(self):
        sents = ["Hook line here.", "Flights start in 2027.", "More words here.", "More words again.", "More.", "Last line."]
        self.assertEqual(A.card_plan(sents, 1), {})            # one picture: the card would hold to the end, so the photo holds instead
        self.assertEqual(set(A.card_plan(["Hook.", "Two.", "Three.", "Four.", "It rose 5% in 2026."], 1)), {4})   # near the end it may stand in

    def test_enough_pictures_need_no_cards(self):
        self.assertEqual(A.card_plan(["One.", "Two $3 million."], 4), {})

    def test_a_short_sentence_gets_one_shot_and_a_long_one_three(self):
        self.assertEqual(A.shot_count("Rates held."), 1)
        self.assertEqual(A.shot_count(" ".join(["word"] * 20)), 3)


class Faces(unittest.TestCase):
    def test_a_lone_head_is_found_with_no_other(self):
        with tempfile.TemporaryDirectory() as t:
            p = Path(t) / "a.jpg"
            skin_image(p, [(240, 80, 150, 190)])
            main, others = A.head_boxes(p)
        self.assertIsNotNone(main)
        self.assertEqual(others, [])

    def test_a_second_head_in_the_frame_is_reported_as_another_face(self):
        with tempfile.TemporaryDirectory() as t:
            p = Path(t) / "b.jpg"
            skin_image(p, [(100, 80, 150, 190), (430, 120, 90, 110)])
            main, others = A.head_boxes(p)
        self.assertIsNotNone(main)
        self.assertEqual(len(others), 1)

    def test_a_picture_with_another_face_is_a_group_picture_with_its_boxes(self):
        with tempfile.TemporaryDirectory() as t:
            p = Path(t) / "c.jpg"
            skin_image(p, [(100, 80, 150, 190), (430, 120, 90, 110)])
            pic = A.mark_faces({"path": p, "name": "Someone at a meeting.jpg"}, True)
        self.assertTrue(pic["group"])
        self.assertTrue(pic["head"] and pic["others"])
        self.assertFalse(pic.get("solo"))

    def test_a_picture_with_no_head_found_is_left_unverified_unless_its_name_says_portrait(self):
        with tempfile.TemporaryDirectory() as t:
            p = Path(t) / "d.jpg"
            skin_image(p, [])
            plain = A.mark_faces({"path": p, "name": "Event.jpg"}, True)
            official = A.mark_faces({"path": p, "name": "Official portrait.jpg"}, True)
        self.assertFalse(plain.get("solo"))
        self.assertTrue(official.get("solo"))


class PlacePictures(unittest.TestCase):
    def _gather(self, file_):
        with tempfile.TemporaryDirectory() as t:
            f = Path(t) / "src.jpg"
            skin_image(f, [])
            from aidaily import covers, entities, newsshort
            with mock.patch.object(covers, "cover_photo", side_effect=[(f, "c", file_, "company"), None]), \
                    mock.patch.object(newsshort, "fetch_photo", return_value=(f, "Photo: X, CC0")), \
                    mock.patch.object(entities, "_commons_info", return_value={}):
                return A.gather(dict(POST, person=""), t)

    def test_a_photograph_of_a_person_under_a_place_subject_is_left_out_not_labelled_as_the_place(self):
        self.assertEqual(self._gather("Dr Nancy Grace Roman with Hubble Space Telescope Model (2020).jpg"), [])

    def test_a_building_is_kept(self):
        self.assertEqual(len(self._gather("RAAF Darwin control tower.jpg")), 1)


class Labels(unittest.TestCase):
    def test_a_person_picture_names_the_person_and_a_venue_picture_the_venue(self):
        self.assertEqual(A.label_for("person", {"person": "Michele Bullock"}, "x.jpg"), {"who": "Michele Bullock"})
        self.assertEqual(A.label_for("place", {"venue": "Federal Court of Australia"}, "x.jpg"), {"place": "Federal Court of Australia"})

    def test_a_company_is_named_only_when_the_file_s_title_names_it(self):
        post = {"company": "SpaceX", "image_query": "Grok chatbot"}
        self.assertEqual(A.label_for("company", post, "SpaceX Headquarters, Hawthorne, CA.jpg"), {"place": "SpaceX"})
        self.assertEqual(A.label_for("company", post, "The New York Times Building at sunset.jpg"), {})


class ProminentFaces(unittest.TestCase):
    def test_a_face_sized_subject_in_a_place_picture_is_found_and_small_ones_are_not(self):
        with tempfile.TemporaryDirectory() as t:
            big, small, none = Path(t) / "a.jpg", Path(t) / "b.jpg", Path(t) / "c.jpg"
            skin_image(big, [(220, 90, 150, 190)])
            skin_image(small, [(300, 200, 40, 50)])
            skin_image(none, [])
            self.assertTrue(A.prominent_face(big))
            self.assertFalse(A.prominent_face(small))
            self.assertFalse(A.prominent_face(none))

    def test_a_backdrop_sized_warm_area_is_not_a_face(self):
        with tempfile.TemporaryDirectory() as t:
            f = Path(t) / "d.jpg"
            skin_image(f, [(0, 0, 640, 400)])
            self.assertFalse(A.prominent_face(f))


class Voice(unittest.TestCase):
    def test_the_voice_is_the_newsreader_unless_the_desk_names_another(self):
        with mock.patch.object(A, "cfg", return_value=""):
            self.assertEqual(A.voice_id(), "CpGtoGY8SdJ5zkY4HAjX")
        with mock.patch.object(A, "cfg", return_value=" abc123 "):
            self.assertEqual(A.voice_id(), "abc123")

    def test_narration_needs_the_switch_a_key_room_in_the_plan_and_credit(self):
        from aidaily import voice
        with mock.patch.object(voice, "on", return_value=False):
            self.assertFalse(A.voice_wanted())
        with mock.patch.object(voice, "on", return_value=True), mock.patch.object(voice, "api_key", return_value=""):
            self.assertFalse(A.voice_wanted())
        with tempfile.TemporaryDirectory() as t, mock.patch.object(voice, "on", return_value=True), mock.patch.object(voice, "api_key", return_value="k"), \
                mock.patch.object(voice, "credits_ok", return_value=False), mock.patch.object(A, "cfg", return_value=2), \
                mock.patch.object(shorts, "_state", return_value={"attempted": {}}), mock.patch.object(A.desk, "STATE", Path(t)):
            self.assertFalse(A.voice_wanted())
        with mock.patch.object(voice, "on", return_value=True), mock.patch.object(voice, "api_key", return_value="k"), \
                mock.patch.object(voice, "credits_ok", return_value=True), mock.patch.object(A, "cfg", return_value=2), \
                mock.patch.object(shorts, "_state", return_value={"attempted": {}}):
            self.assertTrue(A.voice_wanted())

    def test_the_plan_s_daily_cap_stops_the_voice_not_the_short(self):
        from aidaily import desk, voice
        today = f"{desk.now():%Y-%m-%d}T09:00:00"
        state = {"attempted": {"a": {"narrated": True, "at": today}, "b": {"narrated": True, "at": today}}}
        with mock.patch.object(voice, "on", return_value=True), mock.patch.object(voice, "api_key", return_value="k"), \
                mock.patch.object(voice, "credits_ok", return_value=True), mock.patch.object(A, "cfg", return_value=2), \
                mock.patch.object(shorts, "_state", return_value=state):
            self.assertFalse(A.voice_wanted())


class SharedAndCounted(unittest.TestCase):
    def test_both_lanes_count_toward_the_day_s_narrated_videos(self):
        from aidaily import desk
        today = f"{desk.now():%Y-%m-%d}T09:00:00"
        with mock.patch.object(shorts, "_state", return_value={"attempted": {"a": {"narrated": True, "at": today}}}), \
                mock.patch.object(desk, "_load", return_value={"reels": [{"post": "b", "narrated": True, "attempted": today}, {"post": "c", "narrated": False, "attempted": today},
                                                                    {"post": "a", "narrated": True, "attempted": today}]}):
            self.assertEqual(A.narrated_today(), 2)       # a and b: the Short and the trial Reel of story a share one voice

    def test_a_video_built_for_one_lane_is_found_for_the_other(self):
        from aidaily import desk
        with tempfile.TemporaryDirectory() as t:
            media, state = Path(t) / "media", Path(t) / "state"
            (media / "x").mkdir(parents=True)
            state.mkdir()
            (media / "x" / "short.mp4").write_bytes(b"v")
            with mock.patch.object(desk, "MEDIA", media), mock.patch.object(desk, "STATE", state):
                A.register("p1", "x/short.mp4", {"narrated": True, "seconds": 20.0, "credit": "Photo: X"})
                path, info = A.shared("p1")
                self.assertEqual(path.read_bytes(), b"v")
                self.assertTrue(info["narrated"])
                self.assertIsNone(A.shared("other"))

    def test_credits_that_run_out_are_written_for_the_health_check_and_the_video_goes_silent(self):
        from aidaily import desk, voice
        with tempfile.TemporaryDirectory() as t:
            with mock.patch.object(desk, "STATE", Path(t)), mock.patch.object(voice, "on", return_value=True), mock.patch.object(voice, "api_key", return_value="k"), \
                    mock.patch.object(voice, "credits_ok", return_value=False), mock.patch.object(A, "narrated_today", return_value=0), \
                    mock.patch.object(A, "cfg", return_value=12):
                self.assertFalse(A.voice_wanted())
                self.assertIn("exhausted_at", desk._load(Path(t) / "voice.json", {}))


class Silent(unittest.TestCase):
    def test_a_silent_sentence_keeps_its_reading_time_through_the_pipeline(self):
        from aidaily import newsshort as N
        with tempfile.TemporaryDirectory() as t:
            out = N.speak_all(t, ["The bank held rates on Tuesday.", "Inflation remains too high."], "", N.silent_speak)
        self.assertEqual(len(out), 2)
        self.assertTrue(all(secs > 1.0 for _, _, secs in out))      # not trimmed away as silence
        words = out[0][1]
        self.assertEqual([w for w, _, _ in words], "The bank held rates on Tuesday.".split())
        self.assertTrue(all(b > a for _, a, b in words))

    def test_with_no_voice_the_short_is_built_in_the_same_look_silent(self):
        from aidaily import newsshort as N
        seen = {}

        def fake_build(spec, out, key, tmp=None, speak_fn=None, keep=False):
            seen["speak"], seen["spec"] = speak_fn, spec
            return {"seconds": 20.0, "beats": [(0.0, 20.0, 0)]}
        pic = {"path": Path("p.jpg"), "credit": "Photo: X, CC0", "kind": "place", "name": "a.jpg"}
        with mock.patch.object(A, "voice_wanted", return_value=False), mock.patch.object(A, "gather", return_value=[pic]), \
                mock.patch.object(N, "build", fake_build):
            info = {}
            A.build(POST, "/tmp/never-written.mp4", info=info, script="One sentence here. Another sentence here.")
        self.assertIs(seen["speak"], N.silent_speak)
        self.assertFalse(seen["spec"]["voiced"])                # no "Voice: AI" credit on a silent Short
        self.assertFalse(info["narrated"])
        self.assertNotIn("voice", info)

    def test_a_failed_voice_falls_back_to_the_same_look_silent(self):
        from aidaily import newsshort as N
        calls = []

        def fake_build(spec, out, key, tmp=None, speak_fn=None, keep=False):
            calls.append(speak_fn)
            if speak_fn is not silent:
                raise RuntimeError("text-to-speech refused (401)")
            return {"seconds": 20.0, "beats": [(0.0, 20.0, 0)]}
        silent = N.silent_speak
        pic = {"path": Path("p.jpg"), "credit": "Photo: X, CC0", "kind": "place", "name": "a.jpg"}
        with mock.patch.object(A, "voice_for", return_value=(True, {"voiced": True})), mock.patch.object(A, "gather", return_value=[pic]), \
                mock.patch.object(N, "build", fake_build), mock.patch("aidaily.voice.api_key", return_value="k"):
            info = {}
            A.build(POST, "/tmp/never-written.mp4", info=info, script="One sentence here. Another sentence here.")
        self.assertEqual(len(calls), 2)
        self.assertFalse(info["narrated"])


class RunPath(unittest.TestCase):
    def test_every_single_story_structure_takes_the_new_look_and_only_storyless_jobs_keep_theirs(self):
        for structure in ("story", "quote", "explainer", "anything"):
            self.assertTrue(shorts.autoshort_wanted({"structure": structure}))
        for structure in ("brief", "data", "replay", "lasttime"):
            self.assertFalse(shorts.autoshort_wanted({"structure": structure}))

    def test_a_post_with_no_usable_picture_is_set_aside_not_a_crash(self):
        with mock.patch.object(A, "gather", return_value=[]), mock.patch("aidaily.voice.api_key", return_value="k"), \
                mock.patch.object(A, "voice_wanted", return_value=False):
            with self.assertRaises(shorts.PostRefused):
                A.build(POST, "/tmp/never.mp4", script="One sentence here. Another sentence here.")


if __name__ == "__main__":
    unittest.main()
