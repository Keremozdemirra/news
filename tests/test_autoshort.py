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
        self.assertGreaterEqual(len(out), 2)                   # the hook, at least one published sentence
        self.assertFalse(out[-1].endswith("reported the story."))

    def test_a_script_that_passed_the_gate_is_used_as_written(self):
        out = A.script_for(POST, write=lambda post: ("The bank held rates. The Guardian reported it.", []))
        self.assertEqual(out, ["The bank held rates.", "The Guardian reported it."])

    def test_a_model_that_cannot_be_reached_falls_back_to_the_published_copy(self):
        def boom(post):
            raise RuntimeError("claude exited 1")
        self.assertGreater(len(A.script_for(POST, write=boom)), 1)


class FacesOnTheirLines(unittest.TestCase):
    LINES = ["Netanyahu ordered strikes on Tehran.", "He also urges Israel to hit Iran again.", "He gave that order before Eisenkot took office.",
             "Eisenkot now leads the government."]

    def test_another_persons_face_stays_on_the_line_that_names_them(self):
        pics = [{"anchor_name": n, "kind": "person"} for n in ("Benjamin Netanyahu", "Gadi Eisenkot", "Benjamin Netanyahu", "Gadi Eisenkot")]
        out, _ = A.plan_beats(self.LINES, {"id": "x", "headlines": [self.LINES[0]], "person": "Benjamin Netanyahu"}, pics)
        for text, shots in out[:3]:
            for sh in shots:
                self.assertTrue(sh["pic"] >= len(pics) or "Netanyahu" in pics[sh["pic"]]["anchor_name"], (text, sh))

    def test_a_place_shown_lately_is_known(self):
        reg = {"a": {"info": {"files": [{"file": "Capitol.jpg", "kind": "company"}, {"file": "P.jpg", "kind": "person"}]}}, "b": {"info": {}}}
        with mock.patch.object(A.desk, "_load", return_value=reg):
            self.assertEqual(A.recent_places("b"), {"Capitol.jpg"})
            self.assertEqual(A.recent_places("a"), set())


class Cards(unittest.TestCase):
    def test_a_spoken_number_becomes_the_stat_card(self):
        self.assertEqual(A.callout_for("TikTok's $300 million settlement was used."), ("$300M", ""))
        self.assertEqual(A.callout_for("Rates held at 4.85 percent."), ("4.85%", ""))
        self.assertIsNone(A.callout_for("He won in 1974."))  # a year is a date, not a figure
        self.assertIsNone(A.callout_for("Two federal judges blocked it on Friday."))

    def test_one_card_per_short_and_never_on_the_hook(self):
        spec = A.shots_for(["Rates held at 4.85 percent.", "It cost $300 million.", "And 5% more."], 3)
        cards = [sh["callout"] for _, shots in spec for sh in shots if sh["callout"]]
        self.assertEqual(cards, [("$300M", "")])
        self.assertIsNone(spec[0][1][0]["callout"])


STORY = ["UK Conservatives pledge to end stamp duty on shares of most companies.",
         "The plan won backing from the London Stock Exchange, though it would not at first apply to the largest companies.",
         "Party leader Kemi Badenoch and shadow chancellor Andrew Griffith are seeking to regain support in the City of London."]
STORY_POST = {"id": "2026-12-08-2000-2", "headlines": [STORY[0][:-1]], "dek": "The plan won backing from the London Stock Exchange, though it would not at first apply to the largest companies.",
              "body": "Shares would be exempt from the 0.5 percent charge. The Treasury has not said how much revenue it would lose.", "person": "", "topic": "Politics"}
STORY_PICS = [{"anchor_name": "Kemi Badenoch", "kind": "person"}, {"anchor_name": "Andrew Griffith", "kind": "person"},
              {"anchor_name": "London Stock Exchange", "kind": "place"}, {"anchor_name": "London Stock Exchange", "kind": "place"},
              {"anchor_name": "City of London", "kind": "place"}, {"anchor_name": "Treasury", "kind": "place"}]


class Shots(unittest.TestCase):
    def test_this_story_has_four_distinct_visuals_in_20_seconds_with_both_portraits_and_no_beat_over_5_seconds(self):
        shots, cards = A.plan_beats(STORY, STORY_POST, STORY_PICS)
        seq = [sh["pic"] for _, line in shots for sh in line]
        self.assertGreaterEqual(len(set(seq)), 4)
        self.assertIn(0, seq)                                   # the Badenoch portrait
        self.assertIn(1, seq)                                   # the Griffith portrait
        for a, b in zip(seq, seq[1:]):
            self.assertNotEqual(a, b)                           # never the same picture twice in a row
        self.assertEqual(len(seq), len(set(seq)))               # and never repeated at all
        total = sum(A.est_seconds(t) for t in STORY)
        self.assertGreaterEqual(total, 18)
        for text, line in shots:
            self.assertLessEqual(A.est_seconds(text) / len(line), 5.0, text)   # no beat over 5 seconds
        self.assertLessEqual(len(cards), max(1, int(len(seq) * 0.3)))        # cards are the last resort: about 30% at most

    def test_the_hook_changes_picture_inside_its_first_two_seconds(self):
        shots, _ = A.plan_beats(STORY, STORY_POST, STORY_PICS)
        hook = shots[0][1]
        self.assertGreaterEqual(len(hook), 2)
        self.assertLessEqual(A.est_seconds(STORY[0]) / len(hook), 3.0)

    def test_a_portrait_is_set_where_the_script_says_the_name(self):
        shots, _ = A.plan_beats(STORY, STORY_POST, STORY_PICS)
        self.assertEqual(shots[2][1][0]["pic"], 1)              # Griffith, in the line that names him
        self.assertEqual(A.anchor_of({"anchor_name": "Andrew Griffith", "kind": "person"}, STORY), 2)
        self.assertEqual(A.anchor_of({"anchor_name": "London Stock Exchange", "kind": "place"}, STORY), 1)

    def test_with_more_pictures_than_beats_no_card_is_drawn(self):
        pics = STORY_PICS + [{"anchor_name": "", "kind": "place"}] * 5
        self.assertEqual(A.plan_beats(STORY, STORY_POST, pics)[1], [])

    def test_with_two_pictures_a_card_takes_one_beat_between_them_and_never_holds_to_the_end(self):
        post = {"headlines": ["Rates held"], "dek": "", "person": "", "topic": "Economy"}
        sents = ["Rates held at 4.85 percent on Tuesday.", "The board voted unanimously on the decision this week.", "Inflation remains too high for comfort now.",
                 "The governor said conditions will stay restrictive.", "The board next meets in February."]
        shots, cards = A.plan_beats(sents, post, [{"anchor_name": "", "kind": "place"}, {"anchor_name": "", "kind": "place"}])
        seq = [sh["pic"] for _, line in shots for sh in line]
        card_idx = [i for i in set(seq) if i >= 2]
        for c in card_idx:
            self.assertEqual(seq.count(c), 1)                          # a card occupies one beat only
            at_ = seq.index(c)
            self.assertTrue(0 < at_ < len(seq) - 1)                    # a picture before it and one after
        self.assertLess(seq[-1], 2)                                    # the last item is a picture

    def test_years_are_a_period_and_a_short_unit_stays_with_its_figure(self):
        self.assertIsNone(A.change_of("Prices fell 2% from 2010 to 2025."))
        self.assertEqual(A.callout_for("He joined in a \u00a345m move.")[0], "\u00a345M")
        self.assertEqual(A.callout_for("The fund raised $2bn for it.")[0], "$2B")

    def test_few_pictures_use_few_cards_and_the_rest_hold(self):
        shots, cards = A.plan_beats(STORY, STORY_POST, STORY_PICS[:3])
        n_beats = sum(len(line) for _, line in shots)
        self.assertLessEqual(len(cards), max(1, int(n_beats * 0.3)))

    def test_a_number_becomes_a_figure_card_and_a_quotation_a_quote_card_before_key_points(self):
        sents = ["Rates held steady.", "It cost $300 million for the bank this year alone.",
                 "Bullock said \"inflation remains too high for comfort\" on Tuesday, and she added more words to this line."]
        cards = [c[0:2] for c in A.card_candidates(sents, {"headlines": ["x"], "dek": sents[2], "person": "Michele Bullock"})]
        self.assertIn((1, "figure"), cards)
        self.assertIn((2, "quote"), cards)

    def test_a_key_point_is_whole_or_there_is_none(self):
        self.assertEqual(A.key_point("Short point."), "Short point")
        self.assertIsNone(A.key_point("a " * 90))

    def test_beats_needed_keeps_every_beat_under_the_limit(self):
        self.assertEqual(A.beats_needed(1, " ".join(["w"] * 8)), 1)
        self.assertEqual(A.beats_needed(1, " ".join(["w"] * 20)), 2)
        self.assertEqual(A.beats_needed(0, " ".join(["w"] * 8)), 2)       # a hook of two seconds or more is two beats
        self.assertEqual(A.beats_needed(0, "Short hook"), 1)

    def test_names_in_full_are_found_with_their_roles(self):
        from aidaily import entities as E
        with mock.patch.object(E, "is_human", return_value=True):
            got = A.named_people(STORY[2] + " The plan won backing from the London Stock Exchange.")
        self.assertEqual([n for n, _ in got], ["Kemi Badenoch", "Andrew Griffith"])
        self.assertEqual(dict(got)["Andrew Griffith"], "shadow chancellor")

    def test_an_organisation_is_not_a_person(self):
        from aidaily import entities as E
        with mock.patch.object(E, "is_human", return_value=True):
            self.assertEqual(A.named_people("It won backing from the London Stock Exchange and Reserve Bank."), [])


class DataBeats(unittest.TestCase):
    def test_a_stated_change_between_two_numbers_is_found(self):
        self.assertEqual(A.change_of("The rate rose from 4.6% to 4.85% in a year."), ("4.6%", "4.85%"))
        self.assertEqual(A.change_of("Inflation rose to 3.2 percent from 2.8 percent."), ("2.8%", "3.2%"))
        self.assertIsNone(A.change_of("It held at 4.85%."))
        self.assertIsNone(A.change_of("It went from 5% to 5%."))          # no change, no bar

    def test_a_bar_is_offered_only_where_the_story_has_both_numbers(self):
        sents = ["Rates moved.", "The rate rose from 4.6% to 4.85% over the year."]
        kinds = [c[1] for c in A.card_candidates(sents, {"headlines": ["x"], "dek": "", "person": ""})]
        self.assertIn("bars", kinds)
        self.assertNotIn("figure", kinds)                                # the bar takes the line's figure
        self.assertNotIn("bars", [c[1] for c in A.card_candidates(["Rates moved.", "Rates held at 4.85%."], {"headlines": ["x"], "dek": "", "person": ""})])

    def test_a_map_pin_is_offered_only_for_a_real_place_with_coordinates(self):
        post = {"headlines": ["x"], "dek": "", "person": "", "_map": (51.5, -0.1, "London", 1)}
        c = [x for x in A.card_candidates(["Hook line here.", "The plan was backed in London on Tuesday."], post) if x[1] == "map"]
        self.assertEqual(c[0][0], 1)
        self.assertEqual(c[0][2], (51.5, -0.1, "London"))
        self.assertFalse([x for x in A.card_candidates(["Hook line here.", "Second line goes here."], {"headlines": ["x"], "dek": "", "person": ""}) if x[1] == "map"])

    def test_a_city_named_inside_a_longer_name_is_still_found_for_the_map(self):
        from aidaily import entities as E
        sents = ["The plan won backing from the London Stock Exchange.", "Leaders want support in the City of London."]

        def fake(name):
            return (51.5, -0.12, "London") if name == "London" else None
        with mock.patch.object(A, "place_coords", side_effect=fake), mock.patch.object(E, "headline_names", side_effect=lambda line, skip=(): ["London Stock Exchange"] if "Exchange" in line else ["City", "London"]):
            self.assertEqual(A.map_for({"headlines": ["x"]}, sents), (51.5, -0.12, "London", 1))

    def test_place_coordinates_come_from_wikidata_for_settlements_only(self):
        from aidaily import entities as E
        claims = {"P625": [{"mainsnak": {"datavalue": {"value": {"latitude": 51.5, "longitude": -0.12}}}}], "P31": [{"mainsnak": {"datavalue": {"value": {"id": "Q515"}}}}]}
        with mock.patch.object(E, "_entity", return_value=("London", claims)), mock.patch.object(E, "_ancestors", return_value=set()):
            self.assertEqual(A.place_coords("London"), (51.5, -0.12, "London"))
        bad = dict(claims, P31=[{"mainsnak": {"datavalue": {"value": {"id": "Q4830453"}}}}])      # a business
        with mock.patch.object(E, "_entity", return_value=("London Stock Exchange", bad)), mock.patch.object(E, "_ancestors", return_value={"Q43229"}):
            self.assertIsNone(A.place_coords("London Stock Exchange"))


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


class Aim(unittest.TestCase):
    """10 Dec 2026: the "(cropped)" in the cover portrait's name had the Nvidia sign searched for a face; the crop went to the trees beside it."""

    def test_the_cover_s_file_name_and_focus_do_not_aim_another_picture(self):
        from aidaily import focus
        p = dict(POST, photo_file="Someone (cropped).jpg", focus=[0.9, 0.1])
        with mock.patch.object(focus, "detect_face", return_value=(0.85, 0.35, 0.2)), mock.patch.object(focus, "jpeg_size", return_value=(3711, 3020)):
            self.assertEqual(A.aim(p, "", "Nvidia sign.jpg", "x.jpg"), focus.PRIOR_SCENE)
            self.assertEqual(A.aim(p, "Jensen Huang", "Jensen Huang 2.jpg", "x.jpg")[0], 0.85)
            self.assertEqual(A.aim(p, "", "Someone (cropped).jpg", "x.jpg"), (0.9, 0.1))


class NameOnThePicture(unittest.TestCase):
    """10 Dec 2026, a sample Short: Zelenskyy's portrait carried "Marco Rubio, US Secretary of State", because the post was filed under Rubio."""

    FILE = "Volodymyr Zelensky Official portrait (cropped).jpg"

    def test_the_name_comes_from_the_file_and_never_from_the_record_alone(self):
        post = {"person": "Marco Rubio"}
        self.assertEqual(A.label_for("person", post, self.FILE, ["Volodymyr Zelenskyy"]), {"who": "Volodymyr Zelenskyy"})
        self.assertEqual(A.label_for("person", post, self.FILE), {})
        self.assertEqual(A.label_for("person", post, "Marco Rubio, 2025 portrait.jpg"), {"who": "Marco Rubio"})

    def test_the_cover_label_does_not_name_the_other_person(self):
        from aidaily import cards
        s = {"person": "Marco Rubio", "dek": "Marco Rubio spoke on Wednesday.", "_assets": {"file": self.FILE}}
        self.assertEqual(cards._named(s, "US doubts Zelenskyy on the war"), "")
        self.assertEqual(cards._named(dict(s, _assets={"file": "Marco Rubio, 2025.jpg"}), "US doubts Zelenskyy on the war"), "Marco Rubio")

    def test_a_title_is_no_part_of_the_name(self):
        from aidaily import entities as E
        with mock.patch.object(E, "is_human", return_value=True):
            self.assertEqual(A.named_people("Ukrainian President Volodymyr Zelenskyy accused President Donald Trump's administration."),
                             [("Volodymyr Zelenskyy", "president"), ("Donald Trump", "president")])


class SideSubjectPictures(unittest.TestCase):
    def test_a_refused_picture_of_a_side_subject_gives_way_to_the_next(self):
        from aidaily import covers, entities, newsshort, photoeye
        with tempfile.TemporaryDirectory() as t:
            f = Path(t) / "src.jpg"
            skin_image(f, [])
            files = iter(["Trump Tower (Manhattan) 03.jpg", "Example Corp headquarters.jpg"])
            with mock.patch.object(covers, "cover_photo", return_value=None), \
                    mock.patch.object(entities, "fresh_photo", side_effect=lambda *a, **k: (f, "c", next(files, ""))), \
                    mock.patch.object(newsshort, "fetch_photo", return_value=(f, "Photo: X, CC0")), \
                    mock.patch.object(entities, "headline_names", return_value=[]), mock.patch.object(A, "named_people", return_value=[]), \
                    mock.patch.object(entities, "_commons_info", return_value={}), \
                    mock.patch.object(photoeye, "refuses", side_effect=lambda p, name, *a, **k: "glasses" if "Tower" in name else ""):
                got = A.gather(dict(POST, person="", company="Example Corp", orgs=[], venue=""), t)
        self.assertEqual([x["name"] for x in got], ["Example Corp headquarters.jpg"])


class BareSurname(unittest.TestCase):
    """9 Dec 2026: "Trump" looked up as a place found Trump Tower's files, and the Short opened on glasses at the Trump Grill."""

    def _kinds(self, *ids):
        from aidaily import entities
        return mock.patch.object(entities, "_entity", return_value=("x", {"P31": [{"mainsnak": {"datavalue": {"value": {"id": i}}}} for i in ids]}))

    def test_a_known_surname_is_the_person(self):
        self.assertEqual(A.surname_only("Trump", "US Senate rejects bid to block Trump's nuclear deal"), "Donald Trump")

    def test_a_namesake_is_nobody(self):
        self.assertEqual(A.surname_only("Trump", "Judd Trump beats Wu Yize 10-6"), "")

    def test_other_surnames_are_left_out_and_places_are_kept(self):
        with self._kinds("Q101352"):
            self.assertEqual(A.surname_only("Merkel", ""), "")
        with self._kinds("Q515"):
            self.assertIsNone(A.surname_only("Paris", ""))
        self.assertIsNone(A.surname_only("Saudi Arabia", ""))


class Labels(unittest.TestCase):
    def test_a_person_picture_names_the_person_and_a_venue_picture_the_venue(self):
        self.assertEqual(A.label_for("person", {"person": "Michele Bullock"}, "Michele Bullock 2024.jpg"), {"who": "Michele Bullock"})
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
        # an empty state folder: the live trial-reels.json counts today's voiced Reels and filled the cap on a busy day (12 Dec 2026)
        with tempfile.TemporaryDirectory() as t, mock.patch.object(voice, "on", return_value=True), mock.patch.object(voice, "api_key", return_value="k"), \
                mock.patch.object(voice, "credits_ok", return_value=True), mock.patch.object(A, "cfg", return_value=2), \
                mock.patch.object(shorts, "_state", return_value={"attempted": {}}), mock.patch.object(A.desk, "STATE", Path(t)):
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

    def test_a_video_built_under_an_older_design_is_never_posted_again(self):
        from aidaily import desk
        with tempfile.TemporaryDirectory() as t:
            media, state = Path(t) / "media", Path(t) / "state"
            (media / "x").mkdir(parents=True)
            state.mkdir()
            (media / "x" / "short.mp4").write_bytes(b"v")
            with mock.patch.object(desk, "MEDIA", media), mock.patch.object(desk, "STATE", state):
                A.register("p1", "x/short.mp4", {"narrated": False}, lane="short")
                with mock.patch.object(A, "VIDEO_DESIGN", "d-next"):
                    self.assertIsNone(A.shared("p1"))
                    self.assertEqual(A.uploaded_shorts(), [])
                desk._save(state / "built-videos.json", {"p2": {"file": "x/short.mp4", "lane": "short", "at": desk.now().isoformat(timespec="seconds")}})
                self.assertIsNone(A.shared("p2"))            # a record from before designs were stamped
                self.assertEqual(A.uploaded_shorts(), [])

    def test_the_design_stamp_follows_the_source_files_that_draw_the_video(self):
        with tempfile.TemporaryDirectory() as t:
            root = Path(t)
            for name in A.DESIGN_FILES:
                (root / name).write_text(f"# {name}\n")
            first = A.design_stamp(root)
            self.assertEqual(first, A.design_stamp(root))                      # the same files, the same stamp
            self.assertRegex(first, r"^d-[0-9a-f]{10}$")
            (root / "newsshort.py").write_text("# newsshort.py\nWORDMARK_TOP = 62\n")
            self.assertNotEqual(first, A.design_stamp(root))                   # a change to the look makes every older file stale
            self.assertNotEqual(A.design_stamp(root, ("newsshort.py",)), A.design_stamp(root, ("autoshort.py",)))
        self.assertEqual(A.VIDEO_DESIGN, A.design_stamp())                    # computed from the real files at import
        for name in ("newsshort.py", "autoshort.py", "briefmotion.py", "cardvideo.py"):
            self.assertTrue((Path(A.__file__).parent / name).exists(), name)  # a renamed module would silently drop out of the stamp

    def test_a_refused_video_is_dropped_from_the_registry(self):
        from aidaily import desk
        with tempfile.TemporaryDirectory() as t:
            media, state = Path(t) / "media", Path(t) / "state"
            (media / "x").mkdir(parents=True)
            state.mkdir()
            (media / "x" / "short.mp4").write_bytes(b"v")
            with mock.patch.object(desk, "MEDIA", media), mock.patch.object(desk, "STATE", state):
                A.register("p1", "x/short.mp4", {"narrated": True, "beats": [(0, 3, 0)], "beat_keys": ["photo:a.jpg"], "silent_build": False})
                self.assertEqual(A.shared("p1")[1]["beat_keys"], ["photo:a.jpg"])   # the gate gets the beat plan of a shared file
                self.assertTrue(A.unregister("p1"))
                self.assertIsNone(A.shared("p1"))
                self.assertFalse(A.unregister("p1"))

    def test_credits_that_run_out_are_written_for_the_health_check_and_the_video_goes_silent(self):
        from aidaily import desk, voice
        with tempfile.TemporaryDirectory() as t:
            with mock.patch.object(desk, "STATE", Path(t)), mock.patch.object(voice, "on", return_value=True), mock.patch.object(voice, "api_key", return_value="k"), \
                    mock.patch.object(voice, "credits_ok", return_value=False), mock.patch.object(A, "narrated_today", return_value=0), \
                    mock.patch.object(A, "cfg", return_value=12):
                self.assertFalse(A.voice_wanted())
                self.assertIn("exhausted_at", desk._load(Path(t) / "voice.json", {}))


class Silent(unittest.TestCase):
    def test_no_short_goes_out_silent(self):
        """Owner, 11 Dec 2026: no silent Shorts. With no voice the build stops before any frame is made; the story keeps its place."""
        from aidaily import newsshort as N
        pics = [{"path": Path("p%d.jpg" % i), "credit": "Photo: X, CC0", "kind": "place", "name": "a%d.jpg" % i, "anchor_name": ""} for i in range(3)]
        for voiced, fail in ((False, None), (True, RuntimeError("text-to-speech refused (401)"))):
            def fake_voiced(*a, **k):
                raise fail
            with mock.patch.object(A, "voice_for", return_value=(voiced, {"voiced": voiced})), mock.patch.object(A, "gather", return_value=pics), \
                    mock.patch.object(A.narration, "ready", return_value=None), mock.patch.object(N, "build", fake_voiced), \
                    mock.patch.object(N, "build_silent", side_effect=AssertionError("built silent")), mock.patch.object(N, "card_background", return_value=Path("c.png")), \
                    mock.patch.object(N, "end_card", return_value=Path("e.png")), mock.patch("aidaily.voice.api_key", return_value="k"):
                with self.assertRaises(A.NoVoice):
                    A.build(STORY_POST, "/tmp/never-written.mp4", info={}, script=" ".join(STORY))
        self.assertFalse(issubclass(A.NoVoice, __import__("aidaily.shorts", fromlist=["x"]).PostRefused))   # a refusal would set the story aside for the day

    def test_a_silent_sentence_keeps_its_reading_time_through_the_pipeline(self):
        from aidaily import newsshort as N
        with tempfile.TemporaryDirectory() as t:
            out = N.speak_all(t, ["The bank held rates on Tuesday.", "Inflation remains too high."], "", N.silent_speak)
        self.assertEqual(len(out), 2)
        self.assertTrue(all(secs > 1.0 for _, _, secs in out))      # not trimmed away as silence
        words = out[0][1]
        self.assertEqual([w for w, _, _ in words], "The bank held rates on Tuesday.".split())
        self.assertTrue(all(b > a for _, a, b in words))

    def test_with_no_voice_the_short_is_the_reading_first_design(self):
        from aidaily import newsshort as N
        seen = {}

        def fake_silent(spec, out, tmp=None):
            seen["spec"] = spec
            return {"seconds": 20.0, "beats": [(0.0, 3.0, 0)]}
        pics = [{"path": Path("p%d.jpg" % i), "credit": "Photo: X, CC0", "kind": "place", "name": "a%d.jpg" % i, "anchor_name": ""} for i in range(3)]
        with mock.patch.object(A, "SILENT_OK", True), mock.patch.object(A, "voice_for", return_value=(False, {"voiced": False})), mock.patch.object(A, "gather", return_value=pics), \
                mock.patch.object(N, "build_silent", fake_silent), mock.patch.object(N, "card_background", return_value=Path("c.png")), \
                mock.patch.object(N, "end_card", return_value=Path("e.png")):
            info = {}
            A.build(STORY_POST, "/tmp/never-written.mp4", info=info, script=" ".join(STORY))
        spec = seen["spec"]
        self.assertFalse(spec["voiced"])
        kinds = [b["kind"] for b in spec["beats"]]
        self.assertEqual(kinds[0], "headline")
        self.assertEqual(kinds[-1], "end")
        self.assertTrue(3 <= kinds.count("text") <= 5)
        used = [b["pic"] for b in spec["beats"] if b["kind"] != "end"]
        picture_beats = [p for p in used if not spec["pics"][p].get("card")]
        self.assertEqual(len(picture_beats), len(set(picture_beats)))      # a different picture per beat
        for b in spec["beats"]:
            if b["kind"] == "text":
                self.assertTrue(b["text"].endswith(".") and len(b["text"].split()) >= 4)   # a complete sentence, not word-by-word captions
        self.assertFalse(info["narrated"])

    def test_a_failed_voice_falls_back_to_the_silent_design(self):
        from aidaily import newsshort as N
        calls = []

        def fake_voiced(*a, **k):
            raise RuntimeError("text-to-speech refused (401)")

        def fake_silent(spec, out, tmp=None):
            calls.append("silent")
            return {"seconds": 20.0, "beats": [(0.0, 3.0, 0)]}
        pics = [{"path": Path("p%d.jpg" % i), "credit": "Photo: X, CC0", "kind": "place", "name": "a%d.jpg" % i, "anchor_name": ""} for i in range(3)]
        with mock.patch.object(A, "SILENT_OK", True), mock.patch.object(A, "voice_for", return_value=(True, {"voiced": True})), mock.patch.object(A, "gather", return_value=pics), \
                mock.patch.object(N, "build", fake_voiced), mock.patch.object(N, "build_silent", fake_silent), mock.patch.object(N, "card_background", return_value=Path("c.png")), \
                mock.patch.object(N, "end_card", return_value=Path("e.png")), mock.patch("aidaily.voice.api_key", return_value="k"):
            info = {}
            A.build(STORY_POST, "/tmp/never-written.mp4", info=info, script=" ".join(STORY))
        self.assertEqual(calls, ["silent"])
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


class StandsForTheStory(unittest.TestCase):
    """28 Dec 2026: three Shorts opened on somebody else. Each case goes through every way a clip can reach a video."""
    INDIA = {"id": "i", "headlines": ["India builds trade ties with Western nations to counter China"]}
    BELGRADE = {"id": "b", "headlines": ["Von der Leyen speaks in Belgrade with Serbian Acting President \u010cupi\u0107"], "person": "Ursula von der Leyen"}
    MARTIN = {"id": "m", "headlines": ["Canada's Paul Martin, who ended the federal deficit, dies at 88"], "person": "Paul Martin"}
    CASES = [
        (INDIA, dict(source="dvids", title="Georgia National Guard / Argentina, State Partnership", desc="It builds trade ties between Western nations")),
        (BELGRADE, dict(source="ecav", title="Ant\u00f3nio Costa and Ursula von der Leyen receive Volodymyr Zelensky, President of Ukraine", desc="Arrival in Brussels")),
        (MARTIN, dict(source="bluesky", title="Paul Martin was a Prime Minister who ended the federal deficit. A great Canadian.", desc="", aliases=["Carney", "Canada"])),
    ]

    def clip(self, c):
        return dict(c, id="x", age="event", date="2026-12-20", said=f"{c['title']} {c['desc']}")

    def test_the_wrong_clips_are_left_out_on_every_path(self):
        for post, c in self.CASES:
            clip = self.clip(c)
            for desk, found in ((clip, None), (None, clip)):
                with self.subTest(post["id"], desk=bool(desk)), mock.patch("aidaily.videodesk.pick", return_value=desk), \
                        mock.patch.object(A, "discover", return_value=found), mock.patch("aidaily.broll.fetch") as fetch, mock.patch("aidaily.broll.record"):
                    self.assertIsNone(A.footage_of(post))
                    self.assertIsNone(A.story_clip(post, tempfile.mkdtemp()))
                    fetch.assert_not_called()

    def test_the_right_clip_stays(self):
        for post, c in ((self.INDIA, dict(source="commons", title="India and US officials sign a trade pact", desc="")),
                        (self.BELGRADE, dict(source="ecav", title="President von der Leyen in Belgrade: press statement", desc="")),
                        (self.MARTIN, dict(source="commons", title="Paul Martin at the House of Commons", desc=""))):
            self.assertIsNotNone(A.checked_clip(post, self.clip(c)), post["id"])

    def pictures(self, post, *pics):
        with mock.patch("aidaily.entities._commons_info", return_value={}), mock.patch("aidaily.entities._entity", return_value=("", {})), \
                mock.patch("aidaily.entities._depicted_humans", return_value=[]), mock.patch.object(A, "make_card", side_effect=lambda *a: dict(card=True, kind="card")):
            return A.checked_pictures(post, list(pics), None)

    def test_a_portrait_shows_who_its_record_names(self):
        kelly = {"id": "k", "headlines": ["Mark Kelly announces a run"], "person": "Mark Kelly"}
        self.assertEqual(self.pictures(kelly, dict(name="John Kelly official portrait.jpg", kind="person", who="Mark Kelly")), [])
        self.assertEqual(self.pictures(kelly, dict(name="IMG 2231.jpg", kind="person")), [])
        self.assertEqual(self.pictures(kelly, dict(name="Mark Kelly official portrait.jpg", kind="person"))[0]["who"], "Mark Kelly")
        self.assertEqual(len(self.pictures({"headlines": ["Eisenkot forms a government"], "person": "Gadi Eisenkot"}, dict(name="Gadi Eizenkot (2016).jpg", kind="person"))), 1)

    def test_every_usual_spelling_of_a_listed_name_is_that_person(self):
        from aidaily import footage as F
        for n in ("Zelensky", "Zelenskyy", "Zelenskiy", "Zelenskyi", "Zelenski"):
            self.assertTrue(F.names_person("Volodymyr Zelensky", f"Costa receives Volodymyr {n}, President of Ukraine"), n)
            self.assertTrue(A.same_person(n, "Volodymyr Zelensky"), n)
            c = dict(self.CASES[1][1], title=f"Ant\u00f3nio Costa and Ursula von der Leyen receive Volodymyr {n}, President of Ukraine")
            self.assertIsNone(A.checked_clip(self.BELGRADE, self.clip(c)), n)
        for n, text in (("JD Vance", "Vice President J.D. Vance speaks"), ("Recep Tayyip Erdo\u011fan", "Tayyip Erdogan arrives"), ("Luiz In\u00e1cio Lula da Silva", "President Lula speaks")):
            self.assertTrue(F.names_person(n, text), n)
        self.assertFalse(F.names_person("Volodymyr Zelensky", "Volodymyr Zelenko at work"))

    def test_a_person_in_the_headline_is_the_storys_person_without_the_field(self):
        human = mock.patch("aidaily.entities.is_human", side_effect=lambda n: n in ("Paul Martin",))
        martin = {k: v for k, v in self.MARTIN.items() if k != "person"}
        with human:
            self.assertIsNone(A.checked_clip(martin, self.clip(self.CASES[2][1])))
            self.assertIsNotNone(A.checked_clip(martin, self.clip(dict(source="commons", title="Paul Martin at the House of Commons", desc=""))))
            modi = {"id": "n", "headlines": ["Modi opens a semiconductor plant in Gujarat"]}
            self.assertIsNone(A.checked_clip(modi, self.clip(dict(source="commons", title="Semiconductor plant in Gujarat, India", desc=""))))
            self.assertIsNotNone(A.checked_clip(modi, self.clip(dict(source="commons", title="Narendra Modi at a semiconductor plant", desc=""))))
            rule = {"id": "t", "headlines": ["Trump administration asks a court to allow the arch in Washington"]}
            self.assertIsNotNone(A.checked_clip(rule, self.clip(dict(source="commons", title="The arch site in Washington", desc=""))))

    def test_a_possessive_is_still_the_name(self):
        from aidaily import footage as F
        for q in ("'", "\u2019"):
            title = f"Volodymyr Zelenskyy{q}s meeting with Ursula von der Leyen in Brussels"
            self.assertTrue(F.names_person("Volodymyr Zelensky", title), q)
            self.assertIsNone(A.checked_clip(self.BELGRADE, self.clip(dict(source="ecav", title=title, desc=""))), q)
            self.assertTrue(F.names_person("Mary Barra", f"Mary Barra{q}s plan"))
            self.assertTrue(F.names_person("Brooke Rollins", f"Brooke Rollins{q} visit"))
            self.assertTrue(A.same_person(f"Zelenskyy{q}s", "Volodymyr Zelensky"))

    def test_a_surname_alone_in_a_clips_text_is_that_well_known_person(self):
        for t in ("Zelenskiy with President von der Leyen", "President von der Leyen welcomes Zelenskyy", "President von der Leyen and Macron in Paris"):
            self.assertIsNone(A.checked_clip(self.BELGRADE, self.clip(dict(source="ecav", title=t, desc=""))), t)
        for t in ("President von der Leyen on the Trump tariffs", "President von der Leyen and Macron in Belgrade"):
            self.assertIsNotNone(A.checked_clip(self.BELGRADE, self.clip(dict(source="ecav", title=t, desc=""))), t)

    def test_a_full_name_after_an_office_is_looked_up(self):
        from aidaily import footage as F
        people_ = ("Paul Martin", "Hu Henghua", "Sergio Di Clemente")
        with mock.patch("aidaily.entities.is_human", side_effect=lambda n: n in people_):
            for head, who in (("Former Canadian Prime Minister Paul Martin dies in Ottawa", "Paul Martin"),
                              ("Ex-Prime Minister Paul Martin dies in Ottawa", "Paul Martin"),
                              ("Canada mourns former Finance Minister Paul Martin", "Paul Martin"),
                              ("China's party expels ex-Chongqing Mayor Hu Henghua", "Hu Henghua"),
                              ("Argentine General Sergio Di Clemente visits Georgia", "Sergio Di Clemente")):
                self.assertEqual(F.main_people({"headlines": [head]}), [who], head)
            self.assertEqual(F.main_people({"headlines": ["Paul Martin tells Trump that Canada is not for sale"]}), ["Donald Trump", "Paul Martin"])
            self.assertEqual(F.main_people({"headlines": ["SpaceX puts two shares into 9.2 million Trump Accounts"]}), [])
            carney = dict(name="Mark Carney 2025.jpg", kind="person", who="Mark Carney", anchor_name="Mark Carney")
            got = self.pictures({"headlines": ["Former Canadian Prime Minister Paul Martin dies in Ottawa"]}, carney)
            self.assertEqual([p["opens"] for p in got], [True, False])

    def test_a_word_or_a_thing_is_no_person_of_the_headline(self):
        from aidaily import footage as F
        with mock.patch("aidaily.entities.is_human", side_effect=lambda n: n == "Alice Huang"):
            for head, main, named in (
                    ("UN Security Council fails for an 11th time to pick next secretary-general", [], []),
                    ("FCC clears SpaceX to deploy up to 1 million Starmind satellites", [], []),
                    ("Vietnam plans $919 million Trump Tower in Hanoi", [], ["Donald Trump"]),
                    ("Congress overrides Trump's veto of Epstein Files Transparency Act", [], ["Donald Trump"]),
                    ("UAE royal-linked investors quit Trump-linked crypto firm", [], ["Donald Trump"]),
                    ("Trump and Xi hold trade talks and dinner on Tuesday", ["Donald Trump", "Xi Jinping"], ["Donald Trump", "Xi Jinping"]),
                    ("Royal commission finds flawed process let Bondi gunmen get firearms", [], []),
                    ("Johnson wins the vote in the House", [], []),
                    ("Trump Media shareholders approve merger", [], ["Donald Trump"]),
                    ("Tim Cook steps down at Apple", ["Tim Cook"], ["Tim Cook"]),
                    ("Zelenskyy visits Berlin", ["Volodymyr Zelensky"], ["Volodymyr Zelensky"]),
                    ("Filings show nearly 400 Nvidia AI servers at firms tied to Alice Huang", ["Alice Huang"], ["Alice Huang"])):
                p = {"headlines": [head]}
                self.assertEqual((sorted(F.main_people(p)), sorted(F.people_of(p))), (main, named), head)
            huang = {"headlines": ["Filings show nearly 400 Nvidia AI servers at firms tied to Alice Huang"]}
            self.assertEqual(self.pictures(huang, dict(name="Jensen huang stanford 2026-04-30 008 (cropped).jpg", kind="person")), [])

    def test_a_persons_own_post_may_speak_in_the_first_person(self):
        story = {"id": "h", "headlines": ["Carney announces plan to build 500,000 homes a year"], "person": "Mark Carney"}
        mine = dict(source="bluesky", desc="", aliases=["Carney", "Canada"])
        self.assertIsNotNone(A.checked_clip(story, self.clip(dict(mine, title="We will build 500,000 homes a year. That is our plan."))))
        self.assertIsNone(A.checked_clip(story, self.clip(dict(mine, title="Happy holidays to everybody."))))

    def test_a_country_alone_is_no_subject_of_an_armed_forces_clip(self):
        clip = dict(self.CASES[0][1], desc="It builds trade ties between Western nations to counter China")
        self.assertIsNone(A.checked_clip(self.INDIA, self.clip(clip)))
        army = {"id": "a", "headlines": ["China and Philippines hold rival military drills at sea"]}
        self.assertIsNotNone(A.checked_clip(army, self.clip(dict(source="dvids", title="US and Philippines navy exercise", desc=""))))

    def test_a_video_built_before_the_check_changed_is_built_again(self):
        self.assertTrue({"footage.py", "people.py"} <= set(A.DESIGN_FILES))

    def test_somebody_else_never_opens_the_video(self):
        carney = dict(name="Mark Carney 2025.jpg", kind="person", who="Mark Carney", anchor_name="Mark Carney")
        got = self.pictures(self.MARTIN, carney, dict(name="Parliament Hill.jpg", kind="place"))
        self.assertEqual([p["opens"] for p in got], [False, True])
        only = self.pictures(self.MARTIN, carney)
        self.assertEqual([p["kind"] for p in only], ["ground", "person"])
        text = ["Paul Martin has died at 88.", "Mark Carney called him a great Canadian.", "He ended the federal deficit in the 1990s."]
        for pics in (got, only):
            shots, _ = A.plan_beats(text, self.MARTIN, pics)
            self.assertNotEqual(pics[shots[0][1][0]["pic"]].get("who"), "Mark Carney")
            with mock.patch.object(A, "make_card", side_effect=lambda *a: dict(card=True, kind="card")):
                silent = [dict(p) for p in pics]
                beats = A.silent_beats(self.MARTIN, silent, text, tempfile.mkdtemp())
            self.assertNotEqual(silent[beats[0]["pic"]].get("who"), "Mark Carney")


class StoryClipAge(unittest.TestCase):
    """13 Dec 2026: a 2025 bill-signing clip matched a 2026 stopgap story; a Short draws no archive tag, so only event clips play."""

    def test_archive_clip_is_refused(self):
        clip = {"id": "commons-x", "age": "archive", "date": "2025-07-04", "source": "commons"}
        with mock.patch("aidaily.broll.discover", return_value=clip), mock.patch("aidaily.broll.fetch") as fetch:
            self.assertIsNone(A.story_clip({"headlines": ["Trump signs stopgap bill"]}, tempfile.mkdtemp()))
            fetch.assert_not_called()

    def test_event_clip_is_fetched(self):
        clip = {"id": "bluesky-x", "age": "event", "date": "2026-12-10", "source": "bluesky", "aliases": ["Carney", "Canada"],
                "said": "Prime Minister Carney: Canada will have its own foreign intelligence agency"}
        with mock.patch("aidaily.broll.discover", return_value=clip), mock.patch("aidaily.broll.fetch", side_effect=RuntimeError("stop")) as fetch:
            self.assertIsNone(A.story_clip({"headlines": ["Carney says Canada will launch a spy agency"]}, tempfile.mkdtemp()))
            fetch.assert_called_once()


class DeskClipCarriesTheShort(unittest.TestCase):
    SENT = ["Canada and India agree to cut tariffs on most trade.", "Narendra Modi called the agreement a historic milestone.",
            "Prime Minister Mark Carney said tariffs would be reduced or eliminated.", "The two sides concluded talks in ten months."]

    def pics(self, desk):
        clip = {"anchor_name": "", "clip": {"seconds": 24}, "footage": {"id": "c", "desk": desk}}
        return [clip] + [{"anchor_name": ""} for _ in range(3)]

    def test_the_clip_plays_on_every_other_beat_when_the_desk_found_it(self):
        shots, _ = A.plan_beats(self.SENT, {"headlines": [""], "dek": ""}, self.pics(True))
        flat = [s["pic"] for _, sh in shots for s in sh]
        self.assertEqual(flat[0], 0)
        self.assertTrue(all(p == 0 for p in flat[::2]))
        self.assertGreaterEqual(flat.count(0), len(flat) // 2)

    def test_a_searched_clip_keeps_the_old_plan(self):
        shots, _ = A.plan_beats(self.SENT, {"headlines": [""], "dek": ""}, self.pics(False))
        flat = [s["pic"] for _, sh in shots for s in sh]
        self.assertEqual(flat.count(0), 1)


if __name__ == "__main__":
    unittest.main()
