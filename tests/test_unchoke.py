"""The desk killed good news before and after the writer (yield audit, 2 Dec 2026). The live cases are the fixtures: the
title screen that took Warren Buffett's death, Michael Caine and the Huang interview takeaways without a log line; the sport
record that overwrote the Powell story; the second pass that held stories for a dek or a line; the audit that held "lowest
since"; holds that sat out a 12-hour window; a writer cluster whose survivor pick() dropped; the unlogged copied-cut step."""
import io
import json
import re
import unittest
from contextlib import redirect_stdout
from datetime import timedelta
from unittest import mock

from aidaily import copy, desk, liveness

from test_desk import Tmp, story


def feed(title, n=3, score=10.0, **kw):
    s = {"url": "https://example.com/" + re.sub(r"\W+", "-", title.lower())[:40], "title": title, "score": score,
         "published": desk.now().isoformat(), "outlets": [f"Newsroom {i}" for i in range(n)], "links": []}
    s.update(kw)
    return s


class TitleScreen(Tmp):
    def kept(self, *titles, **kw):
        out = io.StringIO()
        with redirect_stdout(out):
            got = desk.select([feed(t, **kw) for t in titles])
        return [s["title"] for s in got], out.getvalue()

    def test_the_deaths_and_the_interview_that_the_screen_took_now_reach_the_writer(self):
        titles = ["Warren Buffett, US Billionaire Investor, Dies Aged 96",
                  "Billionaire Investor of Berkshire Hathaway, Dies at 96",
                  "Investing legend Warren Buffett dies at age 96",
                  "Michael Caine in images, after the death of the two-time Oscar-winning British actor",
                  "Five Takeaways From Jensen Huang's Marathon Interview With Lawmakers"]
        for t in titles:  # one at a time: titles of one event dedupe each other inside a run
            kept, log = self.kept(t)
            self.assertEqual(kept, [t])
            self.assertNotIn("select: dropped", log)

    def test_violence_accidents_and_a_death_with_a_circumstance_stay_skipped(self):
        titles = ["Russian strikes kill five in Kyiv", "Three dead after crash near Paris", "Warren Buffett dies after a fall at home",
                  "Israel Hezbollah deaths rise as the war goes on"]
        kept, log = self.kept(*titles)
        self.assertEqual(kept, [])
        # every removal is named with its reason
        for t in titles:
            self.assertRegex(log, rf"select: dropped \(skip topic '[^']+'\): {re.escape(t)}")

    def test_interview_with_is_a_format_only_where_the_title_is_one(self):
        kept, log = self.kept("Interview with the CEO of Stripe", "Exclusive: Interview with a founder",
                              "Lawmakers question Nvidia chief in a long interview with senators")
        self.assertEqual(kept, ["Lawmakers question Nvidia chief in a long interview with senators"])
        self.assertIn("select: dropped (format", log)

    def test_a_widely_carried_story_the_screen_removes_is_named_by_the_alarm(self):
        self.kept("Gunmen kill five at Ohio mall", n=5)   # a crime: still skipped however many carry it (publicevents)
        got = json.loads((desk.STATE / "big-drops.json").read_text())
        self.assertEqual([r["why"] for r in got.values()], ["select: skip topic 'kill five'"])
        t = desk.now()
        alarms = liveness.big_story_dropped([], t)
        self.assertEqual([k for k, _ in alarms], ["big-story-dropped"])
        self.assertIn("Gunmen kill five at Ohio mall (5 newsrooms, dropped as: select: skip topic", alarms[0][1])

    def test_low_ranked_titles_are_not_logged(self):
        kept, log = self.kept("Russian strikes kill five in Kyiv", score=1.0)
        self.assertEqual((kept, log), ([], ""))


class NoOverwrite(Tmp):
    def day(self, name, rows):
        d = self.root / name
        (d / "pack").mkdir(parents=True)
        (d / "pack" / "manifest.json").write_text(json.dumps([m for m, _ in rows]))
        (d / "digest.json").write_text(json.dumps({"final": {"top": [s for _, s in rows]}}))
        return d

    def test_a_second_lane_in_the_same_minute_takes_the_next_number(self):
        news = self.day("news", [story(1, headline="Fed chief Powell says rates stay")])
        sport = self.day("sport", [story(2, headline="Arsenal beat Spurs in the derby")])
        first = desk.queue(news, batch="2026-12-02-0058", render=False)
        second = desk.queue(sport, batch="2026-12-02-0058", render=False)
        self.assertEqual([p.parent.name for p in first], ["2026-12-02-0058-1"])
        self.assertEqual([p.parent.name for p in second], ["2026-12-02-0058-2"])
        self.assertIn("Powell", json.loads(first[0].read_text())["headlines"][0])
        self.assertEqual(json.loads(second[0].read_text())["n"], 2)

    def test_numbers_skip_every_record_that_exists(self):
        for n in (1, 2, 4):
            self.write_post(f"b-{n}")
        self.assertEqual(desk._free_number("b", 1), 3)
        self.assertEqual(desk._free_number("b", 4), 5)


class HeldHeadlineClaims(unittest.TestCase):
    def test_lowest_since_is_not_a_record(self):
        head = "Yen slides to lowest since late July"
        got = desk.headline_claims(head, "The currency weakened.", "The yen lost ground on Tuesday.")
        self.assertFalse([x for x in got if "record" in x], got)
        self.assertTrue([x for x in desk.headline_claims("Yen hits record low", "", "The yen fell.") if "record" in x])

    def test_party_and_company_names_with_first_are_names(self):
        for head in ("New Zealand First wins backing in the poll", "First Brands files for bankruptcy protection"):
            self.assertFalse([x for x in desk.headline_claims(head, "The party rose.", "The vote was held.") if "first" in x], head)

    def test_years_are_labels_not_figures(self):
        self.assertEqual(desk.headline_claims("NBA names Phoenix host of the 2028 All-Star Game", "The league named a host.",
                                              "Phoenix will stage the event."), [])

    def test_a_clean_second_pass_settles_cause_and_outcome_words_but_not_a_death(self):
        head, dek, body = "Dangote refinery shares jump after export approval", "The company said exports start soon.", "Output was steady."
        self.assertTrue(desk.headline_claims(head, dek, body))
        self.assertEqual(desk.headline_claims(head, dek, body, checked=True), [])
        self.assertTrue(desk.headline_claims("Union leader dies", dek, body, checked=True))

    def test_the_audit_reads_the_second_pass_only_for_text_the_writer_checked(self):
        post = {"headlines": ["Dangote refinery shares jump after export approval"], "dek": "The company said exports start soon.",
                "body": "Output was steady.", "second_pass": "yes"}
        post["supported"] = copy.fingerprint(post["headlines"][0], post["dek"], post["body"])
        with mock.patch.object(copy, "switch", lambda name: True):
            self.assertEqual(desk.post_headline_claims(post), [])
            self.assertTrue(desk.post_headline_claims(dict(post, second_pass="unchecked")))
            self.assertTrue(desk.post_headline_claims(dict(post, body="Output was steady, edited.")))  # text changed since the check


class HeldPostsRecover(Tmp):
    def held(self, pid, hours, **kw):
        base = dict(status="held", held=["old"], tier="instagram", urls=[pid], gate=[], gate_version=1, audit_version=5,
                    created=(desk.now() - timedelta(hours=hours)).isoformat(timespec="seconds"))
        base.update(kw)
        return self.write_post(pid, **base)

    def run_it(self):
        with mock.patch.object(desk, "audit", lambda p: []), mock.patch.object(desk, "event_crowded", lambda m, s, cap=None: False):
            return desk.reaudit_held()

    def test_a_post_held_for_two_days_is_released_to_the_site_not_to_instagram(self):
        # two different stories: the re-audit keeps only one post per story (wp/desk, same coverage)
        old, fresh = self.held("old", 48, headlines=["Port of Rotterdam reopens after strike"]), self.held("fresh", 2)
        self.assertCountEqual(self.run_it(), ["old", "fresh"])
        o, f = json.loads(old.read_text()), json.loads(fresh.read_text())
        self.assertEqual((o["status"], o["tier"]), ("web", "web"))
        self.assertEqual((f["status"], f["tier"]), ("queued", "instagram"))

    def test_the_window_is_72_hours(self):
        self.assertEqual(desk.REAUDIT_HOURS, 72)
        self.held("past", 73)
        self.assertEqual(self.run_it(), [])

    def test_a_photo_problem_alone_never_keeps_a_held_post_held(self):
        post = {"id": "p", "headlines": ["Lab ships a model"], "photo_file": "Harbour at dusk.jpg", "credit": "Photo: A, CC BY-SA 4.0, via Wikimedia Commons",
                "photo_kind": "scene", "topic": "Tech", "dek": "The lab said the model runs on its own chips.",
                "body": "The company said the change reaches every customer this week, a decision a court blocked once. Its rivals have not "
                        "announced a matching plan so far.", "created": desk.now().isoformat(), "layout": "photo", "photos": [],
                "tier": "web", "status": "held", "sources": ["A", "B"]}
        self.assertTrue(desk.photo_only(desk.audit(post)))
        self.assertEqual(desk.without_photo(post, None, desk.audit(post), images=False), [])


class Cluster(Tmp):
    """Two stories of one event; the earlier is a skip topic for pick() and the later one is not."""

    def stories(self):
        base = {"outlets": ["Reuters"], "reports": [], "newsrooms": ["Reuters"], "score": 8.0, "summary": "", "copy_status": "ok"}
        a = dict(base, title="Dozens killed as storm hits coast", url="https://x/a", headline="Dozens killed as a storm hits the coast",
                 dek="The storm hit on Monday.")
        b = dict(base, title="Coastal storm: shipping lines reroute vessels", url="https://x/b", outlets=["Bloomberg"],
                 headline="Shipping lines reroute vessels around the coastal storm", dek="", copy_status="duplicate")
        return [a, b]

    @staticmethod
    def fake_apply(stories, rows):
        """The writer's checks have their own tests; here the twin's copy simply passes."""
        stories[0].update(headline=rows[0]["headline"], dek=rows[0]["dek"], copy_status="ok")
        return []

    def promote(self, stories, rejected):
        row = {"headline": "Shipping lines reroute vessels around the coastal storm", "dek": "Ships changed course on Monday.", "same_event": "0"}
        # the thin-report rule has its own tests: here only the skip topic screens
        with mock.patch.object(copy, "apply", self.fake_apply), mock.patch.object(copy, "_screened", lambda s: "killed" in s["headline"]):
            copy._promote_twins(stories, [(0, 1, row)], rejected)

    def test_the_later_story_survives_when_pick_would_drop_the_earlier_one(self):
        a, b = stories = self.stories()
        rejected = [(b["title"], ["same event as story 0"])]
        self.promote(stories, rejected)
        self.assertEqual((a["copy_status"], b["copy_status"]), ("duplicate", "ok"))
        self.assertEqual(b["dek"], "Ships changed course on Monday.")
        self.assertEqual(sorted(b["outlets"]), ["Bloomberg", "Reuters"])
        self.assertEqual(rejected, [(a["title"], ["same event as story 1"])])

    def test_the_earlier_story_stays_when_pick_keeps_it(self):
        a, b = stories = self.stories()
        a.update(title="Storm hits the coast, ports close", headline="Storm hits the coast and ports close")
        rejected = [(b["title"], ["same event as story 0"])]
        self.promote(stories, rejected)
        self.assertEqual((a["copy_status"], b["copy_status"]), ("ok", "duplicate"))
        self.assertEqual(rejected, [(b["title"], ["same event as story 0"])])

    def test_the_survivor_check_is_pick_s_own(self):
        a = self.stories()[0]
        self.assertTrue(desk.drop_reason(a["headline"], a, risk=False))
        self.assertTrue(copy._screened(a))


class RejectedMemory(Tmp):
    def test_a_story_the_writer_turned_down_is_not_asked_again_for_six_hours(self):
        s = feed("Canadian Foreign Affairs Minister Anita Anand says hackers", n=3)
        stories = [s]
        copy_rejected = [(s["title"], ["repeats recent headline R4"])]
        desk.note_rejected(stories, copy_rejected)
        self.assertEqual(desk.select([s]), [])
        # another newsroom reports it: the writer sees it again
        self.assertEqual(desk.select([dict(s, outlets=s["outlets"] + ["Newsroom 9"])]), [dict(s, outlets=s["outlets"] + ["Newsroom 9"])])
        # six hours on, the rest is over
        got = json.loads((desk.STATE / "rejected.json").read_text())
        got[s["url"]]["at"] = (desk.now() - timedelta(hours=7)).isoformat(timespec="seconds")
        (desk.STATE / "rejected.json").write_text(json.dumps(got))
        self.assertEqual(desk.select([s]), [s])

    def test_a_wording_failure_is_not_remembered(self):
        s = feed("Some story", n=3)
        desk.note_rejected([s], [(s["title"], ["number 4.7 not in the source"])])
        self.assertFalse((desk.STATE / "rejected.json").exists())


class CopiedCutIsAStep(unittest.TestCase):
    def test_the_run_log_counts_the_sentences_strip_copied_cut(self):
        from aidaily import __main__ as cli
        chosen = [{"copied_cut": 2}, {"copied_cut": 0}, {}, {"copied_cut": 1}]
        self.assertEqual(cli.copied_cut_line(chosen), "copy: strip_copied cut 3 sentences that repeat a source, in 2 of 4 stories")


if __name__ == "__main__":
    unittest.main()
