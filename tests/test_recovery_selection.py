"""Audit 2026-12-02, work package 6: recovery of held posts and the choice of what goes where. Real cases from the queue as fixtures:
the Huang posts (event cap, subject cap), the Tesla/SpaceX, Nidal Hasan and Netflix holds (recovery), the Instagram posts under 8.8
(the floor). Nothing here starts Chrome."""
import importlib.util
import json
import unittest
from datetime import timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from aidaily import desk, liveness

from test_desk import FakeIG as _FakeIG, Tmp


def setUpModule():
    gate = mock.patch.dict(desk.CONFIG["growth"], {"qa_gate": False})   # no post here carries a verdict; the gate has tests/test_qa.py
    gate.start()
    unittest.addModuleCleanup(gate.stop)


class FakeIG(_FakeIG):
    def post_carousel(self, urls, caption, **kw):  # alt texts and the like: the fixture carries a photo
        return super().post_carousel(urls, caption)

REAL = json.loads(Path(__file__).resolve().parent.parent.joinpath("desk.json").read_text())

# the 2026-11-30 to 2026-12-02 Nvidia posts, as they were stored
PREVIEW_1 = ("Nvidia CEO Jensen Huang is due to testify before Congress this week", "Politics")      # 2026-11-30-0007-1, Instagram
PREVIEW_2 = ("Nvidia's Huang is due before House committees in closed-door sessions", "Politics")     # 2026-12-01-1216-1, Instagram
SERVERS = ("Filings show nearly 400 Nvidia AI servers at firms tied to Alice Huang", "Tech")          # 2026-12-02-0318-1, Instagram
OUTCOME = ("Jensen Huang tells lawmakers he did not believe Alice Huang was a Chinese spy", "Business")  # 2026-12-01-1621-1, site only
ROLES = ("Nvidia creates three compliance roles ahead of Huang's congressional hearings", "Business")  # 2026-11-30-1830-1, Threads
HEARINGS = ("Congress returns for a week of Nvidia hearings and a Senate leader vote", "Politics")     # 2026-11-30-1214-2, Threads


def ago(hours=0, minutes=0):
    return (desk.now() - timedelta(hours=hours, minutes=minutes)).isoformat(timespec="seconds")


class Fixtures(Tmp):
    def post(self, pid, head, topic="Politics", status="web", hours=2, sent=(), **kw):
        """A post as the queue stores it: created `hours` ago; `sent` is {platform: hours ago} for the platforms that took it."""
        plat = {n: {"id": f"{n}-{pid}", "at": ago(hours=h)} for n, h in dict(sent).items()}
        base = dict(headlines=[head], topic=topic, status=status, urls=[f"https://x/{pid}"], created=ago(hours=hours),
                    company="Nvidia", person="Jensen Huang", score=9.0, tier="web", dek="Lawmakers plan a week of hearings in Washington.",
                    **({"platforms": plat} if plat else {}))
        if status == "published":
            base.update(tier="instagram", published=ago(hours=hours), media_id="m")
        base.update(kw)
        return self.write_post(pid, **base)

    def load(self, path):
        return json.loads(path.read_text())


class EventKey(Fixtures):
    """5e: one event is one event whatever section the model filed it under, and only what was sent counts."""

    def crowded(self, head, topic, **s):
        return desk.event_crowded({"headline": head}, dict({"topic": topic, "headline": head, "dek": "", "company": "Nvidia"}, **s))

    def test_the_event_cap_is_the_one_in_desk_json(self):
        self.assertEqual((desk.EVENT_CAP, REAL["event_cap"]), (1, 1))

    def test_the_huang_hearings_are_one_event_under_politics_and_tech(self):
        self.post("0007", *PREVIEW_1, status="published", hours=13, person="Jensen Huang")
        self.assertTrue(self.crowded(*SERVERS))                    # Tech, 13 h after a Politics post: was let through
        self.assertTrue(self.crowded(*PREVIEW_2))                  # Politics again
        self.assertTrue(self.crowded(*OUTCOME))                    # the outcome is a second post on the event, not an official step

    def test_a_post_over_a_day_old_is_another_day(self):
        self.post("0007", *PREVIEW_1, status="published", hours=25)
        self.assertFalse(self.crowded(*SERVERS))

    def test_a_site_story_nothing_has_sent_is_no_social_post(self):
        # 10.0 is over social_min_score, and no platform took it: counting it kept Instagram from the next story on the event
        self.post("1621", *OUTCOME, status="web", score=10.0, hours=3)
        self.assertFalse(self.crowded(*SERVERS))

    def test_a_send_to_any_platform_counts_even_at_a_score_under_the_social_bar(self):
        self.post("1830", *ROLES, status="web", score=8.2, hours=5, sent={"threads": 4})  # Threads floor is 8.0, the bar 8.8
        self.assertTrue(self.crowded(*SERVERS))

    def test_a_queued_instagram_post_counts(self):
        self.post("q", *PREVIEW_2, status="queued", tier="instagram", publish_after=ago(minutes=-30), hours=1)
        self.assertTrue(self.crowded(*SERVERS))

    def test_a_post_is_not_its_own_earlier_post(self):
        path = self.post("0007", *PREVIEW_1, status="published", hours=3)
        me = self.load(path)
        self.assertFalse(desk.event_crowded({"headline": PREVIEW_1[0]}, me))

    def test_two_sections_that_share_only_a_country_or_a_recurring_name_are_two_events(self):
        self.post("e", "Spain's election turnout reaches a record 67.7%", "Politics", status="published", hours=3, company="", person="")
        self.post("t", "Trump says China talks continue", "Politics", status="published", hours=3, company="", person="")
        self.assertFalse(desk.event_crowded({"headline": "Spain's economy grows 0.6%"}, {"topic": "Economy", "dek": ""}))
        self.assertFalse(desk.event_crowded({"headline": "Trump signs order on China chips"}, {"topic": "Business", "dek": ""}))

    def test_an_official_step_still_goes_after_the_preview(self):
        self.post("e", "Spain election turnout reaches record 67.7% by 6 p.m.", "Politics", status="published", hours=3, company="", person="")
        self.assertFalse(desk.event_crowded({"headline": "Spain's People's Party wins election result"}, {"topic": "Politics", "dek": ""}))
        self.assertTrue(desk.event_crowded({"headline": "Spain's Vox gains in survey ahead of election"}, {"topic": "Politics", "dek": ""}))

    def test_same_event_ignores_the_label_for_a_name_and_not_for_a_country(self):
        mine = ("Tech", {"nvidia", "huang", "alice"})
        self.assertTrue(desk.same_event(mine, ("Politics", {"nvidia", "huang"})))
        self.assertFalse(desk.same_event(("Economy", {"spain"}), ("Politics", {"spain"})))
        self.assertTrue(desk.same_event(("Politics", {"spain"}), ("Politics", {"spain"})))        # the same section: as before
        self.assertFalse(desk.same_event(("Politics", {"trump"}), ("World", {"trump"})))


class SubjectCap(Fixtures):
    """4f: no company or person more than twice on a platform in 24 hours."""

    def setUp(self):
        super().setUp()
        cfg = mock.patch.dict(desk.CONFIG, {"subject_daily_max": REAL["subject_daily_max"], "breaking_score": 14})
        cfg.start()
        self.addCleanup(cfg.stop)

    def threads_day(self):
        """30 Nov on Threads: 01:01, 19:11 and 22:11 about Nvidia and Jensen Huang."""
        self.post("0007", *PREVIEW_1, status="published", hours=21, sent={"threads": 21})
        self.post("1830", *ROLES, hours=3, sent={"threads": 3})
        return self.load(self.post("1214", *HEARINGS, hours=10, score=8.47))

    def test_the_third_nvidia_post_in_21_hours_stays_off_threads(self):
        third = self.threads_day()
        self.assertEqual(sorted(desk.subject_over_cap(third, "threads")), ["0007", "1830"])
        self.assertIn("took 2 posts about the same subject", desk.platform_skip(third, "threads"))

    def test_the_second_is_fine_and_so_is_the_day_after(self):
        self.post("0007", *PREVIEW_1, status="published", hours=21, sent={"threads": 21})
        second = self.load(self.post("1830", *ROLES, hours=3))
        self.assertEqual(desk.subject_over_cap(second, "threads"), [])
        self.post("1830b", *ROLES, hours=3, sent={"threads": 3})
        third = self.load(self.post("x", *HEARINGS, hours=1))
        self.assertTrue(desk.subject_over_cap(third, "threads"))
        with mock.patch.object(desk, "now", return_value=desk.now() + timedelta(hours=4)):   # the first send is 25 h old
            self.assertEqual(desk.subject_over_cap(third, "threads"), [])

    def test_a_breaking_story_goes_past_the_cap(self):
        third = self.threads_day()
        third["score"] = 14.2
        self.assertEqual(desk.subject_over_cap(third, "threads"), [])

    def test_another_company_or_person_is_not_the_subject(self):
        self.threads_day()
        other = {"id": "o", "company": "Cerebras", "person": "", "score": 8.4}
        self.assertEqual(desk.subject_over_cap(other, "threads"), [])
        self.assertEqual(desk.subject_over_cap({"id": "p", "company": "", "person": "", "score": 9}, "threads"), [])  # no subject, no cap

    def test_naming_variants_are_one_subject_but_two_people_with_one_surname_are_not(self):
        self.post("a", *PREVIEW_1, hours=3, sent={"threads": 3}, company="NVIDIA Corp", person="")
        self.post("b", *ROLES, hours=2, sent={"threads": 2}, company="", person="Huang")
        self.post("e", *HEARINGS, hours=2, sent={"threads": 2}, company="", person="Jensen Huang")
        both = {"id": "f", "company": "Nvidia Inc.", "person": "Huang", "score": 9}
        self.assertEqual(sorted(desk.subject_over_cap(both, "threads")), ["a", "b", "e"])
        self.assertEqual(sorted(desk.subject_over_cap({"id": "d", "company": "", "person": "Jensen Huang", "score": 9}, "threads")), ["b", "e"])
        self.assertEqual(desk.subject_over_cap({"id": "c", "company": "Nvidia", "person": "", "score": 9}, "threads"), [])    # one send: under the cap

    def test_a_platform_without_a_cap_has_none(self):
        third = self.threads_day()
        self.assertEqual(desk.subject_over_cap(third, "facebook"), [])

    def test_a_failed_send_that_may_have_gone_out_counts_and_a_deleted_post_does_not(self):
        p = self.post("a", *ROLES, hours=3)
        d = self.load(p)
        d["platforms"] = {"threads": {"attempted": ago(hours=3)}}
        p.write_text(json.dumps(d))
        self.post("b", *PREVIEW_1, hours=3, sent={"threads": 3}, status="deleted")
        probe = {"id": "c", "company": "Nvidia", "person": "", "score": 9}
        self.assertEqual(desk.subject_over_cap(probe, "threads"), [])       # one send that may have gone out, one withdrawn: under the cap
        self.post("e", *HEARINGS, hours=3, sent={"threads": 3})
        self.assertEqual(sorted(desk.subject_over_cap(probe, "threads")), ["a", "e"])

    def test_instagram_counts_its_published_and_queued_feed_posts(self):
        self.post("0007", *PREVIEW_1, status="published", hours=5)
        self.post("1216", *PREVIEW_2, status="queued", tier="instagram", publish_after=ago(minutes=-20), hours=1)
        probe = {"id": "c", "company": "Nvidia", "person": "", "score": 9}
        self.assertEqual(sorted(desk.subject_over_cap(probe, "instagram")), ["0007", "1216"])


class Recovery(Fixtures):
    """G2: a held post that passes the audit does not stay held, and is not sent to a platform when its news is over."""

    def held(self, pid, head, hours, **kw):
        base = dict(status="held", held=["no photo"], tier="web", reaudits=0, audit_version=desk.AUDIT_VERSION, gate_version=1)
        base.update(kw)
        return self.post(pid, head, hours=hours, **base)

    def run_it(self, problems=(), crowded=False):
        with mock.patch.object(desk, "audit", lambda p: list(problems)), mock.patch.object(desk, "event_crowded", lambda m, s, cap=None: crowded):
            return desk.reaudit_held()

    def test_the_window_is_the_one_in_desk_json(self):
        self.assertEqual((desk.reaudit_hours(), REAL["reaudit_hours"]), (72, 72))
        self.assertEqual((desk.reaudit_hours({"score": 9.6}), desk.reaudit_hours({"score": 8.0, "sources": ["A", "B", "C"]}),
                          desk.reaudit_hours({"score": 8.0}), REAL["reaudit_strong_hours"]), (96, 96, 72, 96))

    def test_the_hasan_ruling_held_for_no_photo_is_released_to_the_site_only(self):
        # 2026-12-01-0209-1, score 11.9: held for a rule the owner withdrew, 20 h old when the fix landed, found 34 h old
        path = self.held("0209", "Kansas judge delays Nidal Hasan's execution by firing squad", hours=34, score=11.9, company="", person="Nidal Hasan")
        self.assertEqual(self.run_it(), ["0209"])
        p = self.load(path)
        self.assertEqual((p["status"], p["tier"], p["released_late"]), ("web", "web", True))
        self.assertNotIn("held", p)
        self.assertFalse(desk.social_allowed(p))
        self.assertIn("released late", desk.social_block(p))

    def test_an_instagram_card_released_after_its_news_is_over_goes_to_the_site_only(self):
        path = self.held("kr", "Kristersson returns as Sweden's prime minister to lead minority government", hours=27, tier="instagram", score=9.15, company="", person="Ulf Kristersson")
        self.assertEqual(self.run_it(), ["kr"])
        p = self.load(path)
        self.assertEqual((p["status"], p["tier"]), ("web", "web"))

    def test_a_release_past_the_story_life_is_dated_when_it_was_written(self):
        """The site sorts and dates a page by `published`: a 28 h old story released now must not appear as new."""
        path = self.held("kr", "Kristersson returns as Sweden's prime minister to lead minority government", hours=28, score=9.15, company="", person="Ulf Kristersson")
        created = self.load(path)["created"]
        self.assertEqual(self.run_it(), ["kr"])
        self.assertEqual(self.load(path)["published"], created)
        fresh = self.held("fr", "Dutch regulator fines a Rotterdam port operator", hours=10, urls=["f"], company="", person="", dek="The terminal firm must pay within thirty days.")
        self.assertEqual(self.run_it(), ["fr"])
        self.assertGreater(self.load(fresh)["published"], self.load(fresh)["created"])

    def test_a_story_that_only_means_something_on_its_own_day_is_not_released_late(self):
        """The 2 Dec 2026 dry run: a toss report 28 h old, 'Most Asian markets gained Tuesday' and 'Asian tech stocks rise...' on Wednesday."""
        cases = [("0813", "Bangladesh bat first against South Africa in first ODI", "Sport"),
                 ("0849", "Asian tech stocks rise as investors return to AI shares", "Markets"),
                 ("0850", "Most Asian markets gained Tuesday", "Markets"),
                 ("0851", "Asian markets close higher after Wall Street rally", "Markets"),
                 ("0852", "Kristersson wins Sweden's confidence vote today", "Politics")]
        paths = [self.held(i, h, hours=28, topic=t, score=10.0, urls=[i], company="", person="") for i, h, t in cases]
        self.assertEqual(self.run_it(), [])
        self.assertEqual([self.load(x)["status"] for x in paths], ["held"] * len(cases))
        # the same wraps are fine while they are still the news
        self.held("new", "Asian tech stocks rise as investors return to AI shares", hours=5, topic="Markets", urls=["n"], company="", person="")
        self.assertEqual(self.run_it(), ["new"])

    def test_one_story_released_once_best_first(self):
        """Four posts on Anthropic's post-quantum finding, different headlines and links: the best of them goes, the rest stay held."""
        rows = [("2205-2", "Anthropic plans to announce quantum algorithm that breaks ML-KEM", 8.16,
                 "ML-KEM, called Kyber, is a widely used post-quantum encryption standard from NIST."),
                ("0705-1", "Anthropic finds a theoretical way to crack advanced encryption", 9.57,
                 "Discoveries made by Anthropic's AI could point to future weaknesses in post-quantum encryption standards."),
                ("0849-2", "Anthropic says Claude found weaknesses in US post-quantum encryption standards", 8.13,
                 "Anthropic says none of the weaknesses found so far poses an imminent threat to today's communications.")]
        paths = {i: self.held(i, h, hours=30, topic="AI", score=s, dek=d, urls=[i], company="Anthropic", person="") for i, h, s, d in rows}
        self.assertEqual(self.run_it(), ["0705-1"])
        self.assertEqual({i: self.load(x)["status"] for i, x in paths.items()}, {"2205-2": "held", "0705-1": "web", "0849-2": "held"})
        self.assertEqual(self.run_it(), [])
        # a different Anthropic story is not a duplicate of them
        other = self.held("1642-1", "Anthropic delays pretraining of its next AI model until January", hours=30, topic="AI", score=8.8, urls=["o"], company="Anthropic",
                          person="", dek="Anthropic CEO Dario Amodei says the pretraining delay is at least six weeks.")
        self.assertEqual(self.run_it(), ["1642-1"])

    def test_a_run_releases_at_most_the_cap_and_the_rest_wait_without_losing_a_try(self):
        rows = [("Alpha Mining opens a copper smelter in Chile", "Production starts next spring."),
                ("Beta Foods recalls frozen pizza over listeria fears", "Regulators traced the outbreak to one plant."),
                ("Gamma Steel signs a hydrogen supply deal with Sweden's utility", "Deliveries begin in 2028."),
                ("Delta Air orders forty regional jets from Embraer", "Deposits were paid in November."),
                ("Epsilon Bank settles a money laundering probe in Latvia", "The fine is smaller than analysts feared.")]
        paths = [self.held(f"s{i}", h, hours=30, urls=[f"s{i}"], score=9 - i * 0.1, company=h.split()[0], person="", dek=dk) for i, (h, dk) in enumerate(rows)]
        self.assertEqual(self.run_it(), ["s0", "s1", "s2"])
        self.assertEqual([self.load(x).get("reaudits") for x in paths], [1, 1, 1, 0, 0])
        self.assertEqual(self.run_it(), ["s3", "s4"])

    def test_a_card_released_within_the_social_window_is_not_marked(self):
        path = self.held("a", "Nvidia names a chief compliance officer", hours=5, tier="instagram")
        self.assertEqual(self.run_it(), ["a"])
        p = self.load(path)
        self.assertEqual(p["status"], "queued")
        self.assertNotIn("released_late", p)

    def test_a_post_over_the_window_stays_held(self):
        path = self.held("old", "Nvidia names a chief compliance officer", hours=desk.reaudit_hours() + 1, score=8.6)
        self.assertEqual(self.run_it(), [])
        self.assertEqual(self.load(path)["status"], "held")

    def test_a_strong_story_is_looked_at_for_48_hours(self):
        """Tesla and SpaceX, 10.5: the fix that drops its NYSE-flag photo landed when it was 38 h old."""
        head = "Tesla and SpaceX agree an all-stock merger, the WSJ says"
        path = self.held("tesla", head, hours=40, score=10.5, company="Tesla", person="")
        self.assertEqual(self.run_it(), ["tesla"])
        self.assertEqual(self.load(path)["status"], "web")
        path = self.held("older", head, hours=49, score=10.5, urls=["o"])
        self.assertEqual(self.run_it(), [])
        self.assertEqual(self.load(path)["status"], "held")
        three = self.held("three", "Rival bid emerges for a Rotterdam port operator, three newsrooms say", hours=40, score=8.0, urls=["t"], dek="Dutch bidders circle the Rotterdam terminal.", sources=["Reuters", "Bloomberg", "CNBC"])   # three newsrooms count
        self.assertEqual(self.run_it(), ["three"])

    def test_a_card_that_still_fails_stays_held_and_counts_a_try(self):
        path = self.held("a", "Nvidia names a chief compliance officer", hours=30)
        self.assertEqual(self.run_it(["words"]), [])
        p = self.load(path)
        self.assertEqual((p["status"], p["reaudits"], p["held"]), ("held", 1, ["words"]))

    def test_a_photo_hold_the_publish_job_cannot_redraw_does_not_use_up_a_try(self):
        """2026-12-02-0750-1 sat at 3 of 3 after the publish job (every five minutes, no media checkout) audited it three times in 15 minutes."""
        path = self.held("tesla", "Tesla and SpaceX agree an all-stock merger, the WSJ says", hours=20, score=10.5)
        photo = [desk.PhotoProblem("photo 'New York Stock Exchange Flag.jpg' is not a news photo of the subject")]
        for _ in range(5):
            with mock.patch.object(desk, "audit", lambda p: list(photo)):
                self.assertEqual(desk.reaudit_held(), [])
        p = self.load(path)
        self.assertEqual((p["status"], p["reaudits"]), ("held", 0))

    def test_a_headline_figure_the_page_does_not_carry_is_not_let_out_on_the_writers_stamp(self):
        """2026-12-01-1111-1: the audit passes it on the source check, and its dek is about the film 6 Underground."""
        head = "Florence court orders Netflix to pay more than €400,000 over David joke"
        path = self.held("1111", head, hours=25, score=9.5, company="Netflix", person="", dek="6 Underground is a 2019 action thriller by Michael Bay starring Ryan Reynolds.",
                         body="The film stars Ryan Reynolds and was released in 2019.")
        self.assertEqual(self.run_it(), [])
        p = self.load(path)
        self.assertEqual(p["status"], "held")
        self.assertTrue(p["held"][0].startswith("headline number 400000 is not in the dek or report"), p["held"])
        # the same story with its figure on the page goes out
        ok = self.held("1111b", head, hours=25, score=9.5, company="Netflix", person="", urls=["b"], dek="The court in Florence set the fine at €400,000.",
                       body="The Florence court ordered Netflix to pay €400,000 over a joke about David.")
        self.assertEqual(self.run_it(), ["1111b"])
        self.assertEqual(self.load(ok)["status"], "web")

    def test_a_duplicate_of_a_live_post_stays_held(self):
        self.post("live", "Nvidia names a chief compliance officer", hours=3, urls=["u"])
        path = self.held("dup", "Nvidia names a chief compliance officer", hours=3, urls=["u"])
        self.assertEqual(self.run_it(), [])
        self.assertEqual(self.load(path)["status"], "held")

    def test_the_rerun_changes_nothing(self):
        self.held("a", "Nvidia names a chief compliance officer", hours=30)
        self.assertEqual(self.run_it(), ["a"])
        self.assertEqual(self.run_it(), [])

    def test_an_old_record_without_the_new_fields_is_read(self):
        path = self.held("r", "Nvidia names a chief compliance officer", hours=3, tier="instagram")
        p = self.load(path)
        for k in ("reaudits", "audit_version", "gate_version"):
            p.pop(k, None)
        path.write_text(json.dumps(p))
        self.assertEqual(self.run_it(), ["r"])

    def test_the_audit_version_gives_its_tries_back(self):
        self.assertEqual(desk.AUDIT_VERSION, 11)
        path = self.held("a", "Nvidia names a chief compliance officer", hours=30, reaudits=desk.REAUDIT_MAX, audit_version=5)
        self.assertEqual(self.run_it(), ["a"])
        self.assertEqual(self.load(path)["status"], "web")


class StrongHeld(unittest.TestCase):
    """The alarm for a strong story that stays held (liveness)."""

    def row(self, pid, head, held, score=10.5, minutes=200, **kw):
        t = desk.now()
        return dict({"id": pid, "headlines": [head], "status": "held", "score": score, "held": held, "urls": [f"https://x/{pid}"],
                     "created": (t - timedelta(minutes=minutes)).isoformat()}, **kw)

    def test_a_held_story_at_nine_or_more_is_named_with_its_reasons(self):
        t = desk.now()
        rows = [self.row("1758", "Tesla and SpaceX agree an all-stock merger, the WSJ says", ["photo 'New York Stock Exchange Flag.jpg' is not a news photo of the subject"]),
                self.row("low", "A smaller story", ["no photo"], score=8.9)]
        [(key, msg)] = liveness.strong_held(rows, t)
        self.assertEqual(key, "strong-story-held")
        self.assertIn("1758", msg)
        self.assertIn("New York Stock Exchange Flag.jpg", msg)
        self.assertNotIn("low", msg)

    def test_it_waits_two_runs_and_not_for_a_story_another_post_carries(self):
        t = desk.now()
        self.assertEqual(liveness.strong_held([self.row("new", "Tesla and SpaceX agree a merger", ["x"], minutes=40)], t), [])
        held = self.row("held", "Tesla and SpaceX agree an all-stock merger, the WSJ says", ["x"], urls=["https://x/a"])
        live = dict(held, id="live", status="web", urls=["https://x/a"], held=None)
        self.assertEqual(liveness.strong_held([held, live], t), [])

    def test_a_story_older_than_two_days_is_no_longer_news_to_name(self):
        t = desk.now()
        self.assertEqual(liveness.strong_held([self.row("old", "Tesla and SpaceX agree a merger", ["x"], minutes=60 * 49)], t), [])

    def test_it_is_among_the_alarms(self):
        t = desk.now()
        rows = [self.row("1758", "Tesla and SpaceX agree an all-stock merger, the WSJ says", ["x"])]
        self.assertIn("strong-story-held", [k for k, _ in liveness.problems(t, rows)])


class Floor(Fixtures):
    """5f, G7: the Instagram floor is one number, and the best story takes the slot."""

    def setUp(self):
        super().setUp()
        cfg = mock.patch.dict(desk.CONFIG, {"instagram_min_score": REAL["instagram_min_score"]})
        cfg.start()
        self.addCleanup(cfg.stop)

    def web(self, pid, head, score, topic="Business", hours=2, **kw):
        fields = dict(published=ago(hours=hours), layout="photo", photo_file=f"{pid}.jpg", photo_kind="company",
                      gate_version=desk.gate_version(), company=f"Co {pid}", person="")
        return self.post(pid, head, topic, status="web", hours=hours, score=score, **{**fields, **kw})

    def ids(self, **kw):
        return sorted(p["id"] for p, _ in desk.feed_fill_candidates(**kw))

    def test_the_floor_in_desk_json_is_the_floor_applied(self):
        self.assertEqual(REAL["instagram_min_score"], 8.8)
        self.assertEqual(desk.ig_floor(), 8.8)
        with mock.patch.dict(desk.CONFIG, {"instagram_min_score": 9.1}):
            self.assertEqual(desk.ig_floor(), 9.1)
        with mock.patch.dict(desk.CONFIG, {"instagram_min_score": None}):   # no key: the documented social bar
            desk.CONFIG.pop("instagram_min_score")
            self.assertEqual(desk.ig_floor(), desk.CONFIG["social_min_score"])

    def test_nothing_under_the_floor_fills_a_slot(self):
        for pid, score in (("a", 8.1), ("b", 8.79), ("c", 8.8), ("d", 10.9)):   # the scores of the 11 Instagram posts under 8.8 were 8.07 to 8.6
            self.web(pid, f"Story {pid} about its company", score)
        self.assertEqual(self.ids(), ["c", "d"])

    def test_a_type_cover_and_a_stock_scene_are_not_offered(self):
        # the owner, 2 Dec 2026 (2026-12-02-0900-1): a type cover with two logo badges is "a very bad post"; main allows only
        # IG_COVER_LAYOUTS on the feed until the new covers ship, so the typographic 11.0 waits and the photo story goes
        self.web("p", "Story p about its company", 9.0)
        self.post("t", "Story t about another firm", status="web", hours=2, score=11.0, published=ago(hours=2), layout="type", photos=[],
                  photo_file="", photo_kind="", gate_version=desk.gate_version(), company="Co t", person="")
        self.web("s", "Story s about a stock scene", 12.0, photo_kind="scene")
        self.assertEqual(self.ids(), ["p"])

    def test_the_slot_may_take_a_story_up_to_twelve_hours_old(self):
        self.web("a", "Story a about its company", 9.5, hours=11)
        self.web("b", "Story b about its company", 9.5, hours=13)
        self.assertEqual(self.ids(), ["a"])

    def test_a_story_whose_event_or_subject_the_feed_already_carried_is_not_offered(self):
        self.post("hear", *PREVIEW_2, status="published", hours=5)
        self.web("o", OUTCOME[0], 10.0, company="Nvidia", person="Jensen Huang")
        self.web("x", "Cerebras files for a new listing in the United States", 9.2)
        self.assertEqual(self.ids(), ["x"])

    def test_the_batch_story_takes_no_room_while_a_better_one_waits_on_the_site(self):
        """A fresh 8.82 Business story and the 10.9 on the site (Kim Jong Un accepts Xi's invitation): the 10.9 gets the slot."""
        self.web("kim", "Kim Jong Un accepts Xi invitation", 10.9, topic="Politics")
        fresh = ({"url": "u1", "score": 8.82}, {"topic": "Business"})
        better = ({"url": "u2", "score": 10.0}, {"topic": "Politics"})
        self.assertEqual(desk.slot_room_urls([fresh], 1), set())
        self.assertEqual(desk.slot_room_urls([better], 1), set())           # 10.0 Politics against 10.9 Politics
        self.assertEqual(desk.slot_room_urls([({"url": "u3", "score": 11.5}, {"topic": "Politics"})], 1), {"u3"})

    def test_the_batch_story_takes_the_slot_when_nothing_better_waits_and_not_under_the_floor(self):
        rows = [({"url": "hi", "score": 9.3}, {"topic": "Politics"}), ({"url": "lo", "score": 8.4}, {"topic": "Business"})]
        self.assertEqual(desk.slot_room_urls(rows, 1), {"hi"})
        self.assertEqual(desk.slot_room_urls(rows[1:], 1), set())            # 8.4 is under 8.8 although min_score is 7.0
        self.assertEqual(desk.slot_room_urls(rows, 2), {"hi"})

    def test_a_due_post_under_the_floor_goes_to_the_site_and_the_next_one_goes_out(self):
        low = self.post("low", "Story low about its company", "Business", status="queued", tier="instagram", score=8.3, publish_after=ago(minutes=5),
                        company="Co low", person="")
        high = self.post("high", "Story high about its company", "Business", status="queued", tier="instagram", score=9.1,
                         publish_after=ago(minutes=4), company="Co high", person="")
        ig = FakeIG()
        self.assertEqual(desk.publish(client=ig), 1)
        l, h = self.load(low), self.load(high)
        self.assertEqual((l["status"], l["tier"]), ("web", "web"))
        self.assertIn("floor", l["web_reason"])
        self.assertEqual(h["status"], "published")
        self.assertEqual(len(ig.posted), 1)

    def test_a_post_that_clears_the_floor_keeps_its_slot(self):
        ok = self.post("ok", "Story ok about its company", "Business", status="queued", tier="instagram", score=8.8, publish_after=ago(minutes=5),
                       company="Co ok", person="")
        self.assertEqual(desk.publish(client=FakeIG()), 1)
        self.assertEqual(self.load(ok)["status"], "published")

    def test_the_fill_queues_the_best_candidate(self):
        self.web("a", "Story a about its company", 9.0)
        self.web("b", "Story b about its company", 9.7)
        with mock.patch.object(desk, "cooldown_until", return_value=None), mock.patch.object(desk, "feed_room", return_value=1):
            self.assertEqual(desk.fill_feed_slot(), "b")


class Checks(Fixtures):
    """The scorecard checks 4f, 5a, 5c, 5e and 5f (scripts/scorecard_checks/e_gates_recovery.py) on the cases they were written for."""

    @classmethod
    def setUpClass(cls):
        root = Path(__file__).resolve().parent.parent
        spec = importlib.util.spec_from_file_location("e_gates_recovery", root / "scripts" / "scorecard_checks" / "e_gates_recovery.py")
        cls.mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cls.mod)
        cls.root = root

    def setUp(self):
        super().setUp()
        cfg = mock.patch.dict(desk.CONFIG, {"subject_daily_max": REAL["subject_daily_max"], "instagram_min_score": 8.8, "breaking_score": 14})
        cfg.start()
        self.addCleanup(cfg.stop)

    def run_check(self, name):
        ctx = SimpleNamespace(posts=[p for p, _ in desk.posts()], root=self.root, live=False, now=desk.now())
        return self.mod.CHECKS[name](ctx)

    def test_4f_names_the_third_threads_post_on_nvidia_and_passes_without_it(self):
        self.post("0007", *PREVIEW_1, status="published", hours=21, sent={"threads": 21})
        self.post("1830", *ROLES, hours=3, sent={"threads": 3})
        met, why = self.run_check("4f")
        self.assertTrue(met, why)
        self.post("1214", *HEARINGS, hours=10, sent={"threads": 1})
        met, why = self.run_check("4f")
        self.assertFalse(met)
        self.assertIn("threads: nvidia x3", why)

    def test_5e_names_the_two_instagram_posts_on_the_huang_hearings_under_two_labels(self):
        self.post("1216", *PREVIEW_2, status="published", hours=20)
        self.assertTrue(self.run_check("5e")[0])
        self.post("0318", *SERVERS, status="published", hours=2)
        met, why = self.run_check("5e")
        self.assertFalse(met)
        self.assertIn("1216 + 0318", why)

    def test_5f_names_a_post_under_the_floor_with_a_better_story_waiting(self):
        self.post("low", "Story low about its company", "Business", status="published", hours=1, score=8.3, company="Co low", person="")
        self.assertTrue(self.run_check("5f")[0])   # nothing above the floor was waiting
        self.post("kim", "Kim Jong Un accepts Xi invitation", "Politics", status="web", hours=3, score=10.9, company="", person="Kim Jong Un",
                  published=ago(hours=3))
        met, why = self.run_check("5f")
        self.assertFalse(met)
        self.assertIn("low (8.30, 1 waiting)", why)

    def test_5a_counts_a_held_post_that_passes_the_audit_after_a_day_and_not_one_held_on_purpose(self):
        head = "Kansas judge delays Nidal Hasan's execution by firing squad"
        self.post("hasan", head, "Politics", status="held", hours=30, score=11.9, held=["no photo"], dek="A judge in Kansas set the date back.",
                  body="The judge in Kansas City delayed the execution.", company="", person="Nidal Hasan")
        with mock.patch.object(desk, "audit", lambda p: []):
            met, why = self.run_check("5a")
            self.assertFalse(met)
            self.assertIn("hasan (30 h, 11.9)", why)
            self.post("nfx", "Florence court orders Netflix to pay more than €400,000 over David joke", "Business", status="held", hours=30, score=9.5,
                      held=["x"], dek="6 Underground is a 2019 action thriller.", body="The film stars Ryan Reynolds.", urls=["n"])
            met, why = self.run_check("5a")
            self.assertIn("1 of 2 held posts", why)   # the Netflix card is not counted among the stranded
            self.assertNotIn("nfx", why)

    def test_5c_names_a_strong_held_story_and_5c_needs_the_drop_record(self):
        self.post("tesla", "Tesla and SpaceX agree an all-stock merger, the WSJ says", "Business", status="held", hours=5, score=10.5, held=["photo"],
                  company="Tesla", person="")
        met, why = self.run_check("5c")
        self.assertFalse(met)
        self.assertIn("tesla", why)


if __name__ == "__main__":
    unittest.main()
