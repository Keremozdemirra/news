"""Writer quality drift (drift.py): the daily numbers from the queue, the comparison with the previous seven days, the
thresholds that raise `quality-drift`, and that the alarm reaches state/health.json. No model is called here."""
import json
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

from aidaily import desk, drift, status

T = datetime(2026, 11, 30, 12, 0, tzinfo=timezone.utc)
TODAY = "2026-11-30"
YESTERDAY = "2026-11-29"
THIN = "report too thin (1 sentences, 4 words beyond the dek)"
MISMATCH = "report does not support the headline: it is about a drone over Latvia"


def body(words):
    return " ".join(["word"] * words) + ".\n\nSource: Outlet"


def shares(**kw):
    return {c: kw.get(c) for c in drift.CATEGORIES}


def nums(posts, held=0, median=60, **holds):
    h = {c: holds.get(c, 0) for c in drift.CATEGORIES}
    return {"posts": posts, "held": held, "holds": h, "shares": {c: round(h[c] / posts, 4) if posts else None for c in h},
            "median_report_words": median, "models": {}}


def writer(attempted=0, rejected=0, voice=0):
    return {"attempted": attempted, "rejected": rejected, "voice_rejected": voice, "copied_cut": 0,
            "rejection_rate": rejected / attempted if attempted else None,
            "voice_rejection_rate": voice / attempted if attempted else None}


class Classifier(unittest.TestCase):
    def test_the_reasons_the_desk_really_writes_land_in_their_category(self):
        for reason, want in (
            (THIN + "; rewritten, still " + THIN, {"thin"}),
            ("no dek", {"no_dek"}),
            ("voice: stock verb 'underscores'", {"voice_tells"}),
            ("stock phrase 'landscape'", {"voice_tells"}),
            ("hype word 'massive'", {"voice_tells"}),
            ("body has a gap where a word is missing: 'as .'", {"gaps"}),
            ("report opens leaning on a sentence that is not there: 'No player had scored five.'", {"gaps"}),
            (MISMATCH, {"fact_mismatch"}),
            ("rewritten report does not match the headline (the dek and report are about a different call)", {"fact_mismatch"}),
            ("dek: numbers not in source ['9,000']", {"fact_mismatch"}),
            ("headline: copies a source headline ('uk net migration falls')", {"headline_copy"}),
            ("a run of nine words was copied from the source", {"copied_run"}),
            ("photo without a credit line", set()),
        ):
            self.assertEqual(drift.classes(reason), want, reason)

    def test_a_post_with_two_reasons_counts_once_in_each_category(self):
        got = drift.numbers([{"created": TODAY, "held": [THIN, "voice: stock verb 'signals'"], "body": body(5)}])
        self.assertEqual((got["holds"]["thin"], got["holds"]["voice_tells"], got["held"]), (1, 1, 1))


class Numbers(unittest.TestCase):
    def test_shares_and_the_median_report_length(self):
        posts = [{"created": TODAY, "body": body(n), "copy_model": "claude-sonnet-5-5"} for n in (10, 40, 50)]
        posts.append({"created": TODAY, "held": [THIN], "body": body(3), "copy_model": "claude-sonnet-5-5"})
        got = drift.numbers(posts)
        self.assertEqual((got["posts"], got["held"], got["holds"]["thin"], got["shares"]["thin"]), (4, 1, 1, 0.25))
        self.assertEqual(got["median_report_words"], 25)  # of 3, 10, 40, 50
        self.assertEqual(got["models"], {"claude-sonnet-5-5": 4})

    def test_a_post_without_a_recorded_model_is_counted_as_unrecorded(self):
        self.assertEqual(drift.numbers([{"created": TODAY, "body": body(5)}])["models"], {"unrecorded": 1})

    def test_an_empty_day_has_no_shares_and_no_median(self):
        got = drift.numbers([])
        self.assertEqual((got["posts"], got["median_report_words"], got["shares"]["thin"]), (0, None, None))

    def test_only_the_writers_news_posts_on_the_day_are_counted(self):
        rows = [{"created": TODAY + "T05:00:00+00:00", "body": body(5)}, {"created": YESTERDAY + "T05:00:00+00:00"},
                {"created": TODAY + "T06:00:00+00:00", "kind": "data"}, {"created": TODAY + "T07:00:00+00:00", "kind": "story"}]
        self.assertEqual(len(drift.story_posts(rows, {TODAY})), 1)


class Thresholds(unittest.TestCase):
    """Base: 100 posts, 10 thin (10%), 4 fact mismatch (4%), median 60 words; the day: 40 posts."""
    BASE = nums(100, 14, 60, thin=10, fact_mismatch=4, voice_tells=5)
    W0 = writer()

    def alarms(self, today, w_today=None, base=None, w_base=None):
        return drift.alarms(today, base or self.BASE, w_today or self.W0, w_base or self.W0)

    def test_thin_up_by_half_is_an_alarm_and_by_less_is_not(self):
        got = self.alarms(nums(40, thin=6))                  # 15% against 10%: x1.5, +5 points
        self.assertEqual(len(got), 1)
        self.assertIn("thin report holds 15% (6 of 40 posts) against 10%", got[0])
        self.assertEqual(self.alarms(nums(40, thin=5)), [])  # 12.5%: x1.25
        self.assertEqual(self.alarms(nums(40, thin=4)), [])

    def test_thin_needs_enough_posts_and_enough_points_to_count(self):
        base = nums(100, 2, 60, thin=2)                      # 2% base
        self.assertEqual(self.alarms(nums(40, thin=2), base=base), [])  # 5%: x2.5 but two posts only
        self.assertEqual(self.alarms(nums(40, thin=3), base=base)[0][:9], "thin repo")  # 7.5%, three posts, +5.5 points
        self.assertEqual(self.alarms(nums(200, thin=4), base=nums(100, 1, 60, thin=1)), [])  # 2% against 1%: a doubling, not 5 points

    def test_fact_mismatch_doubling_is_an_alarm(self):
        got = self.alarms(nums(40, fact_mismatch=4))         # 10% against 4%
        self.assertEqual(len(got), 1)
        self.assertIn("fact mismatch holds 10% (4 of 40 posts) against 4%", got[0])
        self.assertEqual(self.alarms(nums(40, fact_mismatch=3)), [])  # 7.5%: x1.9
        self.assertEqual(self.alarms(nums(8, fact_mismatch=1)), [])   # one post is never a trend

    def test_any_other_reason_needs_to_double(self):
        self.assertEqual(len(self.alarms(nums(40, voice_tells=5))), 1)  # 12.5% against 5%
        self.assertEqual(self.alarms(nums(40, voice_tells=3)), [])
        self.assertEqual(len(self.alarms(nums(40, headline_copy=4))), 1)  # nothing in the baseline

    def test_the_median_report_down_by_thirty_percent_is_an_alarm(self):
        got = self.alarms(nums(40, median=42))              # exactly 30% down
        self.assertEqual(len(got), 1)
        self.assertIn("median report length 42 words against 60", got[0])
        self.assertEqual(self.alarms(nums(40, median=43)), [])
        self.assertEqual(self.alarms(nums(40, median=90)), [])  # longer is not a drift

    def test_too_little_history_or_too_few_posts_compare_nothing(self):
        self.assertEqual(self.alarms(nums(40, thin=20, median=5), base=nums(19, 0, 60, thin=1)), [])
        self.assertEqual(self.alarms(nums(7, thin=7, median=5)), [])

    def test_the_writers_rejection_rate_and_the_voice_gate_have_their_own_rules(self):
        wb = writer(100, 10, 4)
        self.assertEqual(self.alarms(nums(40), writer(20, 6, 1), w_base=wb)[0][:25], "the writer's checks rejec")  # 30% against 10%
        self.assertEqual(self.alarms(nums(40), writer(20, 2, 0), w_base=wb), [])       # 10%: no move
        self.assertEqual(self.alarms(nums(40), writer(20, 2, 3), w_base=wb)[0][:19], "the voice gate reje")  # 15% against 4%
        self.assertEqual(self.alarms(nums(40), writer(9, 9, 9), w_base=wb), [])        # nine outputs is not a sample
        self.assertEqual(self.alarms(nums(40), writer(20, 20, 20), w_base=writer(29, 0, 0)), [])  # no baseline sample


class Tmp(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.n = 0
        for p in (mock.patch.object(desk, "QUEUE", root / "queue"), mock.patch.object(desk, "STATE", root / "state"),
                  mock.patch.object(desk, "PAUSED", root / "PAUSED"), mock.patch.object(desk, "HERE", root),
                  mock.patch.object(desk, "now", lambda: T)):
            p.start()
            self.addCleanup(p.stop)
        self.addCleanup(self.tmp.cleanup)

    def post(self, day, held=None, words=40, **kw):
        self.n += 1
        p = {"id": f"p{self.n}", "created": f"{day}T08:00:00+00:00", "status": "held" if held else "web",
             "headlines": [f"Story {self.n}"], "body": body(words), "copy_model": "claude-sonnet-5-5", **kw}
        if held:
            p["held"] = held
        path = desk.QUEUE / p["id"] / "post.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(p))
        return p

    def week(self, per_day=10, thin=1):
        """Seven days before YESTERDAY... a calm baseline: per_day posts a day, `thin` of them thin."""
        for d in range(22, 29):
            for i in range(per_day):
                self.post(f"2026-11-{d}", held=[THIN] if i < thin else None, words=60)

    def rows(self):
        return [p for p, _ in desk.posts()]


class Monitor(Tmp):
    def test_a_calm_day_raises_nothing(self):
        self.week()
        for i in range(10):
            self.post(YESTERDAY, held=[THIN] if i == 0 else None, words=60)
        self.assertEqual(drift.problems(T, self.rows()), [])

    def test_a_day_of_thin_reports_raises_quality_drift_with_the_numbers(self):
        self.week(per_day=10, thin=1)                       # 10% thin
        for i in range(10):
            self.post(YESTERDAY, held=[THIN] if i < 5 else None, words=60)  # 50% thin
        got = drift.problems(T, self.rows())
        self.assertEqual([k for k, _ in got], ["quality-drift"])
        self.assertIn("on 2026-11-29", got[0][1])
        self.assertIn("thin report holds 50% (5 of 10 posts) against 10% over the previous 7 days (7 of 70)", got[0][1])
        self.assertIn("claude-sonnet-5-5", got[0][1])

    def test_a_model_that_writes_shorter_reports_raises_it_too(self):
        self.week()
        for _ in range(10):
            self.post(YESTERDAY, words=30)
        got = drift.problems(T, self.rows())
        self.assertIn("median report length 30 words against 60", got[0][1])

    def test_today_is_judged_once_it_has_enough_posts_otherwise_the_last_complete_day(self):
        self.week()
        for _ in range(7):
            self.post(TODAY, held=[THIN])
        self.assertEqual(drift.judged_day(self.rows(), T), YESTERDAY)
        self.post(TODAY, held=[THIN])
        self.assertEqual(drift.judged_day(self.rows(), T), TODAY)

    def test_the_writers_counters_come_from_metrics_json_and_a_rise_in_rejections_raises_it(self):
        self.week()
        for _ in range(10):
            self.post(YESTERDAY, words=60)
        desk._save(desk.STATE / "metrics.json", {"days": {}, "writer": {
            **{f"2026-11-{d}": {"attempted": 10, "rejected": 1, "voice_rejected": 0} for d in range(22, 29)},
            YESTERDAY: {"attempted": 12, "rejected": 6, "voice_rejected": 0}}})
        got = drift.problems(T, self.rows())
        self.assertIn("the writer's checks reject 50% of the writer's output (6 of 12) against 10%", got[0][1])

    def test_finish_adds_to_the_days_counters_and_leaves_the_platform_rows_alone(self):
        desk._save(desk.STATE / "metrics.json", {"days": {TODAY: {"platforms": {}}}, "shorts": {"v": 1}})
        chosen = [{"copy_status": "ok", "copy_model": "claude-sonnet-5-5", "copied_cut": 2},
                  {"copy_status": "fallback", "copy_model": "claude-sonnet-5-5"},
                  {"copy_status": "duplicate"}]
        rejected = [("a", ["headline: stock verb 'signals that'"]), ("b", ["same event as story 0"])]
        drift.record_writer(chosen, rejected, TODAY)
        drift.record_writer(chosen, rejected, TODAY)
        data = json.loads((desk.STATE / "metrics.json").read_text())
        row = data["writer"][TODAY]
        self.assertEqual((row["attempted"], row["rejected"], row["voice_rejected"], row["copied_cut"]), (4, 2, 2, 2))
        self.assertEqual(row["models"], {"claude-sonnet-5-5": 4})
        self.assertEqual(row["rejected_by"], {"voice_tells": 2})
        self.assertEqual((data["days"], data["shorts"]), ({TODAY: {"platforms": {}}}, {"v": 1}))  # insights.daily still sees its own day

    def test_record_writes_the_complete_days_numbers_once(self):
        self.week()
        for i in range(10):
            self.post(YESTERDAY, held=[THIN] if i < 5 else None, words=60)
        row = drift.record(T, self.rows())
        self.assertEqual((row["posts"], row["held"], row["holds"]["thin"]), (10, 5, 5))
        self.assertTrue(row["alarms"])
        self.assertEqual(row["baseline"]["posts"], 70)
        self.assertIsNone(drift.record(T, self.rows()))  # already there
        self.assertEqual(json.loads((desk.STATE / "metrics.json").read_text())["writer"][YESTERDAY]["shares"]["thin"], 0.5)

    def test_the_alarm_reaches_health_json_with_its_numbers(self):
        self.week(per_day=10, thin=1)
        for i in range(10):
            self.post(YESTERDAY, held=[THIN] if i < 5 else None, words=60)
        snap = {"paused": False, "platforms": {}, "errors": [], "queue": {"oldest_due": None}, "instagram": {"cooldown_until": None},
                "workflows": {"tick": {"active": True}}}
        with mock.patch.object(status, "now", lambda: T), mock.patch.object(status.github, "enabled", lambda: False):
            status.health(snap)
        active = json.loads((desk.STATE / "health.json").read_text())["active"]
        self.assertIn("quality-drift", active)
        self.assertIn("thin report holds 50% (5 of 10 posts)", active["quality-drift"])

    def test_a_broken_monitor_never_takes_the_health_check_with_it(self):
        with mock.patch.object(drift, "evaluate", side_effect=ValueError("boom")):
            self.assertEqual(drift.problems(T, self.rows()), [])


if __name__ == "__main__":
    unittest.main()
