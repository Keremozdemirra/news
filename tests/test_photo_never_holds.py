"""A strong story is never held because of its photo (owner, 2026-12-01). A bad or missing photo changes the card's layout,
never the publish decision; the licence rules stay. Live cases of 2026-12-01 and 2026-12-02 are the fixtures."""
import json
import unittest
from datetime import timedelta
from unittest import mock

from aidaily import desk, entities, gate, photometa, relevance

from test_desk import Tmp, story

PD = "Photo: Shealeah Craighead, Public domain, via Wikimedia Commons"
BY = "Photo: Tony Webster, CC BY 2.0, via Wikimedia Commons"
REPORT = ("The company said the change reaches every customer this week, a decision a court blocked once. Its rivals have not "
          "announced a matching plan so far.")


class FalsePositives(Tmp):
    """The three holds of 2 Dec that were wrong, read back from the post files."""

    def post(self, **kw):
        base = dict(status="held", tier="web", gate=[], layout="photo", body=REPORT, sources=["Axios", "CNBC"])
        base.update(kw)
        self.n = getattr(self, "n", 0) + 1
        post = json.loads(self.write_post(f"p{self.n}", **base).read_text())
        post["photo_meta"] = photometa.build(post["photo_file"], post["credit"])
        return post

    def test_a_portrait_of_a_person_the_headline_names_is_not_a_stranger(self):
        """2026-12-01-2303-1: 'sending it to Trump' names him; post.person is empty because the story is not about him."""
        kw = dict(headlines=["House passes bill to speed energy permits, sending it to Trump"], topic="Politics",
                  dek="The House approved the bipartisan bill Tuesday; it cuts permitting timelines.",
                  photo_file="Donald Trump official portrait.jpg", photo_kind="person", credit=PD, person="")
        self.assertEqual(desk.audit(self.post(**kw)), [])
        held = desk.audit(self.post(**dict(kw, headlines=["House passes bill to speed energy permits"])))
        self.assertTrue(any("person the story does not name" in x for x in held))
        self.assertTrue(desk.photo_only(held))

    def test_the_person_is_read_from_the_dek_and_the_report_too(self):
        self.assertTrue(entities.person_named("Donald Trump official portrait.jpg", "The bill goes to Trump's desk."))
        self.assertFalse(entities.person_named("Donald Trump official portrait.jpg", "The bill goes to the president."))
        self.assertTrue(entities.person_named("Christine Lagarde, 2019.jpg", "Lagarde said"))

    def test_a_company_building_is_not_a_portrait(self):
        """2026-12-01-2339-4: 'Google Headquarters in Ireland ...' matched the 'Firstname Lastname in ...' title pattern."""
        kw = dict(headlines=["Google DeepMind launches CellGemma model for cancer drug research"], topic="AI", company="Google DeepMind",
                  dek="CellGemma is a lightweight open-weights model built to predict how human cells will react.",
                  photo_file="Google Headquarters in Ireland Building Front Entrance.jpg", photo_kind="company",
                  credit="Photo: OutreachPete, CC BY 2.0, via Wikimedia Commons", orgs=["Google", "Google DeepMind"],
                  logo_names=["Google DeepMind", "Google"], sources=["Google DeepMind Blog", "ZDNet", "SiliconANGLE"])
        with mock.patch.object(photometa, "logo_problems", lambda post: []):  # the badges are not what this test is about
            self.assertEqual(desk.audit(self.post(**kw)), [])
        self.assertIn("is of a person", relevance.problem("Yemisi Ogunleye in 2024 World Athletics.jpg", "A marathon", "company"))
        self.assertEqual(relevance.problem("Meta Platforms Office in Dublin.jpg", "Meta cuts jobs", "company"), "")

    def test_a_place_inside_the_subjects_own_location_is_fine(self):
        """2026-12-02-0318-3: the ICC sits in The Hague, which the file names."""
        kw = dict(headlines=["Duterte's lawyer says ICC case should be thrown out"], topic="Politics", person="Rodrigo Duterte",
                  dek="The lawyer for former Philippine President Rodrigo Duterte told judges on Tuesday that he made the population healthier.",
                  photo_file="ICC - The International Criminal Court - The Hague.jpg", photo_kind="place", credit=BY,
                  venue="International Criminal Court", orgs=["International Criminal Court"],
                  body=REPORT + " The lawyer says the court has supplanted the jurisdiction of the Philippines.")
        self.assertEqual(desk.audit(self.post(**kw)), [])
        # without the venue on the record the place stays a mismatch (and a photo problem, which drops the photo)
        held = desk.audit(self.post(**dict(kw, venue="", orgs=[])))
        self.assertTrue(held and desk.photo_only(held))

    def test_another_countrys_landmark_is_still_a_hold(self):
        kw = dict(headlines=["Manila raises rice import tariffs"], topic="Politics", dek="The Philippines will tax imports from Monday.",
                  photo_file="ICC - The International Criminal Court - The Hague.jpg", photo_kind="place", credit=BY)
        held = desk.audit(self.post(**kw))
        self.assertTrue(any("netherlands" in x for x in held))

    def test_a_city_in_the_story_country_is_the_same_place(self):
        """2026-12-02-0420-1: 'Tokyo' on a story about Japan."""
        kw = dict(headlines=["Buffett's $6 billion Japan bet returns more than 500% on average"], topic="Markets",
                  person="Warren Buffett", dek="Buffett spread the $6 billion across five Japanese trading houses and has earned 500% on average.",
                  photo_file="Artefacts at Tokyo Stock Exchange (13864).jpg", photo_kind="place", credit=BY,
                  venue="Tokyo Stock Exchange")
        self.assertEqual(desk.audit(self.post(**kw)), [])
        # the country is no longer enough on its own: without the writer's venue the file shares no name with the story
        # (2f; a Melbourne skyline went out on an RBA story the same way), so the photo drops and the card is type
        bare = desk.audit(self.post(**dict(kw, venue="")))
        self.assertTrue(bare and desk.photo_only(bare) and not any("japan" in x.lower() for x in bare), bare)
        held = desk.audit(self.post(**dict(kw, headlines=["Buffett's $6 billion Korea bet returns more than 500% on average"], venue="")))
        self.assertTrue(any("Tokyo" in x for x in held))

    def test_the_strong_count_is_newsrooms_not_feed_sections(self):
        """2026-12-01-2339-3: TechCrunch AI, TechCrunch Main and Engadget AI are two newsrooms, not a strong story."""
        s = {"score": 8.14, "outlets": ["TechCrunch AI", "TechCrunch Main", "Engadget AI"]}
        self.assertFalse(desk.strong(s))
        self.assertTrue(desk.strong(dict(s, outlets=["TechCrunch AI", "Engadget AI", "The Verge"])))
        self.assertTrue(desk.strong(dict(s, score=9.2)))
        self.assertFalse(desk.strong({"score": 8, "outlets": ["CNBC", "CNBC Investing"]}))


class DropThePhoto(Tmp):
    """Photo-class problems never hold: the card becomes a typographic cover, and only the rest can hold."""

    def held(self, pid="a", hours=2, **kw):
        base = dict(status="held", held=["old"], tier="web", urls=[pid], gate=[], gate_version=desk.gate_version(), topic="Tech",
                    layout="photo", credit_file="Harbour at dusk.jpg", photos=[{"file": "Harbour at dusk.jpg", "credit": "c"}],
                    logo_names=[], created=(desk.now() - timedelta(hours=hours)).isoformat(timespec="seconds"))
        base.update(kw)
        return self.write_post(pid, **base)

    def media(self, pid="a"):
        d = desk.MEDIA / pid
        d.mkdir(parents=True, exist_ok=True)
        (d / "card.jpg").write_bytes(b"old")
        (d / "photo.jpg").write_bytes(b"photo")
        return d

    @staticmethod
    def bad_photo(post):
        """The photo is the only thing wrong, for as long as the post has one."""
        return [desk.PhotoProblem("photo 'x.jpg' is of a person the story does not name")] if post.get("photo_file") else []

    def run_it(self, audit=None, redraw=(True, ""), dry=False):
        crowded = mock.patch.object(desk, "event_crowded", lambda m, s, cap=None: False)
        with mock.patch.object(desk, "audit", audit or self.bad_photo), crowded, \
                mock.patch("aidaily.restyle.redraw", return_value=redraw) as drawn:
            self.drawn = drawn
            return desk.reaudit_held(dry=dry)

    def load(self, path):
        return json.loads(path.read_text())

    def test_a_card_held_only_for_its_photo_goes_out_as_a_typographic_cover(self):
        path = self.held()
        img = self.media()
        self.assertEqual(self.run_it(), ["a"])
        p = self.load(path)
        self.assertEqual((p["status"], p["layout"], p["photos"], p["photo_file"], p["credit"], p["photo_kind"], p["visual"]),
                         ("web", "type", [], "", "", "", "none"))
        self.assertNotIn("photo_meta", p)
        self.assertEqual(p["photo_dropped"]["file"], "Harbour at dusk.jpg")
        self.assertIn("person the story does not name", p["photo_dropped"]["why"][0])
        self.assertFalse((img / "photo.jpg").exists())
        # the card is drawn again from the record without its photo
        drawn = self.drawn.call_args[0][0]
        self.assertEqual((drawn["layout"], drawn["photo_file"]), ("type", ""))

    def test_the_logo_badge_stays(self):
        path = self.held(logo_names=["Acme"])
        self.media()
        self.assertEqual(self.run_it(), ["a"])
        self.assertEqual(self.load(path)["logo_names"], ["Acme"])

    def test_a_missing_logo_file_does_not_cost_the_cover(self):
        path = self.held(logo_names=["Acme"])
        self.media()
        crowded = mock.patch.object(desk, "event_crowded", lambda m, s, cap=None: False)
        with mock.patch.object(desk, "audit", self.bad_photo), crowded, mock.patch(
                "aidaily.restyle.redraw", side_effect=[(False, "its logos are not in the cache"), (True, "")]) as drawn:
            self.assertEqual(desk.reaudit_held(), ["a"])
        self.assertEqual(drawn.call_args[0][0]["logo_names"], [])
        self.assertEqual(self.load(path)["logo_names"], [])

    def test_a_split_card_and_a_video_made_from_the_photo_go_with_it(self):
        path = self.held(layout="split", photos=[{"file": "a.jpg", "credit": "c", "name": "A"}, {"file": "b.jpg", "credit": "c", "name": "B"}],
                         video={"shape": "reel", "file": "v.mp4", "cover": "c.jpg", "photo_file": "Harbour at dusk.jpg"}, ig_stills=True,
                         leader={"name": "A B", "company": "Acme"})
        self.media()
        self.assertEqual(self.run_it(), ["a"])
        p = self.load(path)
        self.assertEqual((p["layout"], p["photos"]), ("type", []))
        for k in ("video", "ig_stills", "leader"):
            self.assertNotIn(k, p)

    def test_a_repeated_photo_counts_as_the_photos_problem(self):
        path = self.held()
        self.media()
        rep = lambda p: [desk.PhotoProblem("photo already ran on b inside 48 hours")] if p.get("photo_file") else []  # noqa: E731
        self.assertEqual(self.run_it(audit=rep), ["a"])
        self.assertEqual(self.load(path)["layout"], "type")

    def test_another_problem_keeps_the_card_as_it_was(self):
        path = self.held()
        self.media()
        mixed = lambda p: self.bad_photo(p) + ["headline cause 'x' is not in the dek or report"]  # noqa: E731
        self.assertEqual(self.run_it(audit=mixed), [])
        p = self.load(path)
        self.assertEqual((p["status"], p["photo_file"], p["layout"]), ("held", "Harbour at dusk.jpg", "photo"))
        self.drawn.assert_not_called()
        # the problem that stays after the photo is gone holds it the same way
        only_words = lambda p: self.bad_photo(p) or ["report too thin (0 sentences)"]  # noqa: E731
        self.assertEqual(self.run_it(audit=only_words), [])
        self.drawn.assert_not_called()

    def test_a_card_that_went_out_is_never_redrawn(self):
        for kw in ({"media_id": "17"}, {"permalink": "https://x"}, {"attempted": "2026-12-02T01:00:00"}):
            path = self.held(**kw)
            self.media()
            self.assertEqual(desk.without_photo(self.load(path), path, self.bad_photo({"photo_file": "x"})), self.bad_photo({"photo_file": "x"}))
            path.unlink()
            path.parent.rmdir()

    def test_a_card_that_cannot_be_redrawn_stays_held_with_the_photo(self):
        path = self.held()
        self.media()
        self.assertEqual(self.run_it(redraw=(False, "visual gate on card: text off the canvas")), [])
        p = self.load(path)
        self.assertEqual((p["status"], p["photo_file"]), ("held", "Harbour at dusk.jpg"))
        self.assertTrue(any("not redrawn" in x for x in p["held"]))
        self.assertTrue((desk.MEDIA / "a" / "photo.jpg").exists())

    def test_where_the_cards_are_not_checked_out_the_card_waits_for_the_daily_job(self):
        """The publish job has no media branch and no Chrome: the old card with the photo must not go out under a
        record that says the photo is gone."""
        path = self.held()
        self.assertEqual(self.run_it(), [])
        self.assertEqual(self.load(path)["photo_file"], "Harbour at dusk.jpg")
        self.drawn.assert_not_called()
        # a build with no images at all (the unit suite, render=False) has nothing to redraw
        post = self.load(path)
        self.assertEqual(desk.without_photo(post, path, self.bad_photo(post), images=False), [])
        self.assertEqual((post["layout"], post["photo_file"]), ("type", ""))

    def test_a_dry_run_reports_without_touching_anything(self):
        path = self.held()
        self.media()
        self.assertEqual(self.run_it(dry=True), ["a"])
        p = self.load(path)
        self.assertEqual((p["status"], p["photo_file"]), ("held", "Harbour at dusk.jpg"))
        self.drawn.assert_not_called()
        self.assertTrue((desk.MEDIA / "a" / "photo.jpg").exists())

    def test_a_licence_problem_never_ships_the_photo(self):
        """ShareAlike, AI-made and uncredited photos are dropped, not published: the audit of the cover has none of them."""
        post = {"id": "z", "headlines": ["Lab ships a model"], "photo_file": "Harbour at dusk.jpg", "credit": "Photo: A, CC BY-SA 4.0, via Wikimedia Commons",
                "photo_kind": "scene", "topic": "Tech", "dek": "The lab said the model runs on its own chips.", "body": REPORT, "created": desk.now().isoformat(),
                "layout": "photo", "photos": [], "tier": "web", "status": "web", "sources": ["A", "B"]}
        problems = desk.audit(post)
        self.assertTrue(desk.photo_only(problems), problems)
        self.assertEqual(desk.without_photo(post, None, problems, images=False), [])
        self.assertEqual((post["photo_file"], post["credit"]), ("", ""))
        self.assertEqual(desk.audit(post), [])

    # the trial record is filed under the web tier before its audit: with tier "instagram" the audit refused the
    # photo-less cover ("may not enter a social queue") and the post stayed held for its photo (found 2 Dec 2026)
    def test_a_queued_post_is_built_without_its_photo_and_logged(self):
        m, s = story(1)
        m.update(photo_file="Harbour at dusk AI generated.jpg", photo_kind="person")
        s.update(topic="Tech", _assets={"credit": "Photo: A, CC BY 4.0, via Wikimedia Commons", "file": "Harbour at dusk AI generated.jpg", "kind": "person"})
        d = self.root / "out"
        (d / "pack").mkdir(parents=True)
        (d / "pack" / "manifest.json").write_text(json.dumps([m]))
        (d / "digest.json").write_text(json.dumps({"final": {"top": [s]}}))
        made = desk.queue(d, batch="b", render=False)
        p = self.load(made[0])
        self.assertNotEqual(p["status"], "held", p.get("held"))
        self.assertEqual((p["photo_file"], p["layout"], p["tier"]), ("", "type", "web"))  # no picture: the site, never social
        self.assertIn("AI-made", p["photo_dropped"]["why"][0])


    def test_a_story_with_no_visual_runs_on_the_site_and_is_never_held_for_it(self):
        """Owner, 2 Dec 2026: no social post without a visual; the story goes to the web tier, status web, not held."""
        m, s = story(1)
        m.update(photo_file="", photo_kind="", _visual="none")
        s.update(topic="Business", _assets={"credit": "", "file": "", "kind": ""})
        d = self.root / "out"
        (d / "pack").mkdir(parents=True)
        (d / "pack" / "manifest.json").write_text(json.dumps([m]))
        (d / "digest.json").write_text(json.dumps({"final": {"top": [s]}}))
        with mock.patch("aidaily.desk.visual_of", return_value=""), mock.patch("aidaily.covers.cover_photo", return_value=None), \
                mock.patch.object(desk, "video_cfg", return_value=False):  # Tmp counts every fixture as pictured
            made = desk.queue(d, batch="b", render=False)
        p = self.load(made[0])
        self.assertEqual((p["tier"], p["status"], p.get("visual")), ("web", "web", "none"), p.get("held"))
        self.assertNotIn("held", p)


class RetryAfterAGateFix(Tmp):
    def held(self, pid, hours=2, **kw):
        base = dict(status="held", held=["old"], tier="instagram", urls=[pid], gate=[], gate_version=1,
                    created=(desk.now() - timedelta(hours=hours)).isoformat(timespec="seconds"), reaudits=desk.REAUDIT_MAX)
        base.update(kw)
        return self.write_post(pid, **base)

    def run_it(self, problems=()):
        with mock.patch.object(desk, "audit", lambda p: list(problems)), mock.patch.object(desk, "event_crowded", lambda m, s, cap=None: False):
            return desk.reaudit_held()

    def test_an_audit_change_bumps_the_audit_version_not_the_visual_gate(self):
        self.assertEqual((desk.gate_version(), desk.AUDIT_VERSION), (gate.GATE_VERSION, 10))  # an audit change moves the second only

    def test_a_card_held_under_an_older_gate_gets_its_tries_back_once(self):
        path = self.held("a")
        self.assertEqual(self.run_it(), ["a"])
        # still failing: the tries are counted from zero and stamped, so the next gate bump is what resets them again
        path = self.held("b", urls=["b"])
        self.assertEqual(self.run_it(["words"]), [])
        p = json.loads(path.read_text())
        self.assertEqual((p["reaudits"], p["reaudit_gate"]), (1, desk.AUDIT_VERSION))
        p["reaudits"] = desk.REAUDIT_MAX
        path.write_text(json.dumps(p))
        self.assertEqual(self.run_it(), [])
        self.assertEqual(json.loads(path.read_text())["status"], "held")

    def test_a_card_drawn_under_the_current_gate_keeps_its_count(self):
        path = self.held("a", audit_version=desk.AUDIT_VERSION)
        self.assertEqual(self.run_it(), [])
        self.assertEqual(json.loads(path.read_text())["reaudits"], desk.REAUDIT_MAX)

    def test_nothing_older_than_the_window_goes_out_whatever_the_gate(self):
        path = self.held("a", hours=desk.REAUDIT_HOURS + 1)
        self.assertEqual(self.run_it(), [])
        self.assertEqual(json.loads(path.read_text())["status"], "held")


if __name__ == "__main__":
    unittest.main()
