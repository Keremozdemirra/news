"""Self-healing (recover.py): each alarm with a safe fix gets it in the next publish run, and every fix leaves one
audit line in state/recoveries.json."""
import json
import os
from datetime import timedelta
from unittest import mock

from aidaily import desk, recover
from tests.test_liveness import Base, T, ago

TODAY = f"{T:%Y-%m-%d}"


class Recover(Base):
    def lines(self):
        return json.loads((desk.STATE / "recoveries.json").read_text())

    def rows(self):
        return [p for p, _ in desk.posts()]

    def fresh(self, slug):
        return TODAY

    # Instagram silent for its limit inside the day window

    def test_instagram_silent_fills_the_slot_without_the_subject_rule_and_logs_it(self):
        self.post(published=ago(hours=4))
        with mock.patch.object(desk, "fill_feed_slot", return_value="p9") as fill:
            done = recover.run(T, self.rows(), live_date=self.fresh)
        fill.assert_called_once_with(strict_subject=False)
        [line] = self.lines()
        self.assertEqual(done, [line])
        self.assertEqual((line["alarm"], line["result"], line["time"]), ("silent-instagram", "queued p9", T.isoformat()))
        self.assertIn("subject-photo rule", line["action"])

    def test_instagram_quiet_inside_its_limit_or_at_night_is_left_alone(self):
        self.post(published=ago(hours=2))
        with mock.patch.object(desk, "fill_feed_slot") as fill:
            self.assertEqual(recover.run(T, self.rows(), live_date=self.fresh), [])
            self.post(published=ago(hours=4))
            night = T.replace(hour=23)
            recover.run(night, [p for p, _ in desk.posts()][:1], live_date=self.fresh)
        fill.assert_not_called()

    def test_a_fix_that_did_not_take_is_tried_once_an_hour_and_logs_its_failure(self):
        self.post(published=ago(hours=4))
        with mock.patch.object(desk, "fill_feed_slot", return_value="") as fill:
            recover.run(T, self.rows(), live_date=self.fresh)
            recover.run(T + timedelta(minutes=10), self.rows(), live_date=self.fresh)
            recover.run(T + timedelta(minutes=61), self.rows(), live_date=self.fresh)
        self.assertEqual(fill.call_count, 2)
        self.assertIn("no candidate passed", self.lines()[0]["result"])

    def test_the_relaxed_pick_takes_a_scene_photo_but_keeps_the_photo_and_audit_gates(self):
        base = {"tier": "web", "status": "web", "score": 99, "published": ago(hours=1), "headlines": ["H"], "gate_version": desk.gate_version()}
        scene = dict(base, id="scene", photo_kind="scene", photo_file="a.jpg")
        nophoto = dict(base, id="nophoto", photo_kind="scene", photo_file="", score=100)
        failing = dict(base, id="failing", photo_kind="place", photo_file="b.jpg", score=100)
        saved = []
        with mock.patch.object(desk, "paused", return_value=False), mock.patch.object(desk, "cooldown_until", return_value=None), \
                mock.patch.object(desk, "feed_room", return_value=1), mock.patch.object(desk, "repeated_on", return_value=False), \
                mock.patch.object(desk, "social_allowed", return_value=True), \
                mock.patch.object(desk, "posts", return_value=[(scene, "s"), (nophoto, "n"), (failing, "f")]), \
                mock.patch.object(desk, "audit", side_effect=lambda p: ["licence"] if p["id"] == "failing" else []), \
                mock.patch.object(desk, "_save", lambda path, p: saved.append(path)), mock.patch("builtins.print"):
            # the strict rule: a scene is not the subject, a card with no photo is a cover (owner, 2026-12-01)
            self.assertEqual(desk.fill_feed_slot(dry=True), "nophoto")
            self.assertEqual(desk.fill_feed_slot(strict_subject=False), "scene")
        self.assertEqual((scene["status"], scene["tier"], saved), ("queued", "instagram", ["s"]))

    # a platform silent while its cooldown is over

    def test_an_expired_cooldown_of_a_silent_platform_is_cleared(self):
        self.sent("threads", hours=6)
        old = {"until": ago(hours=1), "error": "HTTP 429"}
        desk._save(desk.STATE / "cooldown-threads.json", old)
        recover.run(T, self.rows(), live_date=self.fresh)
        got = json.loads((desk.STATE / "cooldown-threads.json").read_text())
        self.assertEqual(got, {"cleared": T.isoformat(), "was": old})
        self.assertIsNone(desk.platform_cooldown("threads"))
        [line] = self.lines()
        self.assertEqual((line["alarm"], line["action"]), ("silent-threads", "clear the expired cooldown"))

    def test_a_running_cooldown_is_kept(self):
        self.sent("threads", hours=10)  # past twice the limit, so it alarms although it is cooling
        cd = {"until": (T + timedelta(hours=2)).isoformat(), "error": "HTTP 429"}
        desk._save(desk.STATE / "cooldown-threads.json", cd)
        self.assertEqual(recover.run(T, self.rows(), live_date=self.fresh), [])
        self.assertEqual(json.loads((desk.STATE / "cooldown-threads.json").read_text()), cd)

    # a game serving a stale day

    def test_a_stale_game_requests_one_rebuild_an_hour(self):
        from aidaily import play
        slug = play.live()[0][0]
        stale = lambda s: "2026-11-26" if s == slug else TODAY  # noqa: E731
        recover.run(T, [], live_date=stale)
        recover.run(T + timedelta(minutes=5), [], live_date=stale)
        [line] = self.lines()
        self.assertEqual((line["alarm"], line["action"]), (f"stale-game-{slug}", "rebuild the site"))
        self.assertIn("serves 2026-11-26", line["result"])

    def test_games_are_not_late_just_after_midnight_and_an_unreadable_page_is_skipped(self):
        def boom(slug):
            raise OSError("down")
        with mock.patch("builtins.print"):
            self.assertEqual(recover.stale_games(T.replace(hour=0, minute=30), lambda s: "2026-11-26"), [])
            self.assertEqual(recover.stale_games(T, boom), [])
        self.assertFalse((desk.STATE / "recoveries.json").exists())

    def test_the_site_build_fingerprint_carries_the_recovery_log(self):
        site = (desk.Path(__file__).resolve().parent.parent / ".github" / "workflows" / "site.yml").read_text()
        self.assertIn("state/recoveries.json", next(line for line in site.splitlines() if "want=$(" in line))

    # wiring

    def test_publish_runs_the_recoveries_first_and_only_in_the_publish_workflow(self):
        order = []
        with mock.patch.object(recover, "run", lambda: order.append("recover")), \
                mock.patch.object(desk, "fill_feed_slot", lambda: order.append("fill")), \
                mock.patch.object(desk, "_publish", lambda c, d: order.append("publish") or 0), \
                mock.patch.object(desk, "paused", return_value=True):
            with mock.patch.dict(os.environ, {"DESK_PUBLISH": "1"}):
                desk.publish()
            with mock.patch.dict(os.environ, {"DESK_PUBLISH": ""}):
                desk.publish()
        self.assertEqual(order, ["recover", "fill", "publish", "fill", "publish"])

    def test_the_log_keeps_the_newest_lines(self):
        with mock.patch.object(recover, "KEEP", 3), mock.patch("builtins.print"):
            for i in range(5):
                recover.log("a", "b", i, T)
        self.assertEqual([r["result"] for r in self.lines()], ["2", "3", "4"])
