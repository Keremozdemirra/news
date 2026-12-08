"""F3 public edit history (aidaily/history.py) and F5 trust record (aidaily/trust.py)."""
import json
import os
import re
import subprocess
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

os.environ.setdefault("DESK_SITE_OFFLINE", "1")
from aidaily import desk, history, site, trust
from test_desk import Tmp

NOW = datetime(2026, 11, 30, 12, 0, tzinfo=timezone.utc)


def post(pid="2026-11-26-0900-1", **kw):
    d = dict(id=pid, status="published", published="2026-11-26T09:00:00+00:00", headlines=["Acme buys Beta"], dek="Acme agrees a deal.",
             body="Acme will buy Beta for 5 billion.\nThe deal closes in March.", sources=["CNBC", "Financial Times"],
             source_urls=["https://www.cnbc.com/a", "https://www.ft.com/b"], topic="Business", score=5, created="2026-11-26T08:50:00+00:00")
    d.update(kw)
    return d


class Derive(unittest.TestCase):
    def snaps(self, *rows):
        return [(f"sha{i}", ts, subj, p) for i, (ts, subj, p) in enumerate(rows)]

    def test_unchanged_text_is_one_version(self):
        v = history.derive(self.snaps(("2026-11-26T09:00:00+00:00", "a", post()), ("2026-11-26T10:00:00+00:00", "b", post(score=9))))
        self.assertEqual(len(v), 1)
        self.assertEqual(v[0]["kind"], "published")

    def test_unpublished_snapshots_are_not_versions(self):
        v = history.derive(self.snaps(("2026-11-26T08:00:00+00:00", "q", post(status="queued", published=None)),
                                      ("2026-11-26T09:00:00+00:00", "p", post()),
                                      ("2026-11-26T09:30:00+00:00", "e", post(dek="Acme agrees a bigger deal."))))
        self.assertEqual([x["kind"] for x in v], ["published", "revision"])
        self.assertEqual(v[0]["at"], "2026-11-26T09:00:00+00:00")

    def test_correction_in_the_same_window_gives_the_reason(self):
        fix = {"id": "x", "time": "2026-11-26T10:46:37+00:00", "wrong": "w", "right": "The sentence is removed."}
        v = history.derive(self.snaps(("2026-11-26T09:00:00+00:00", "p", post()),
                                      ("2026-11-26T10:46:37+00:00", "fix", post(body="Acme will buy Beta for 5 billion."))), [fix])
        self.assertEqual(v[1]["kind"], "correction")
        self.assertEqual(v[1]["reason"], "The sentence is removed.")

    def test_a_correction_is_dated_as_the_corrections_page_dates_it(self):
        fix = {"id": "x", "time": "2026-11-26T10:00:00+00:00", "right": "Fixed."}
        v = history.derive(self.snaps(("2026-11-26T09:00:00+00:00", "p", post()),
                                      ("2026-11-26T10:12:00+00:00", "fix", post(body="Acme will buy Beta for 5 billion."))), [fix])
        self.assertEqual(v[1]["at"], "2026-11-26T10:00:00+00:00")

    def test_a_correction_explains_one_change_only(self):
        fix = {"id": "x", "time": "2026-11-26T10:46:37+00:00", "right": "Fixed."}
        v = history.derive(self.snaps(("2026-11-26T09:00:00+00:00", "p", post()), ("2026-11-26T10:46:37+00:00", "f", post(dek="One.")),
                                      ("2026-11-26T10:47:00+00:00", "g", post(dek="Two."))), [fix])
        self.assertEqual([x["kind"] for x in v], ["published", "correction", "revision"])

    def test_a_recorded_rewrite_gives_the_reason(self):
        rw = [{"at": "2026-11-26T09:29:00+00:00", "why": "a sentence restated the dek"}]
        v = history.derive(self.snaps(("2026-11-26T09:00:00+00:00", "p", post()),
                                      ("2026-11-26T09:30:00+00:00", "w", post(dek="New dek.", rewritten=rw))))
        self.assertEqual(v[1]["kind"], "rewrite")
        self.assertIn("a sentence restated the dek", v[1]["reason"])

    def test_no_recorded_reason_says_so(self):
        v = history.derive(self.snaps(("2026-11-26T09:00:00+00:00", "p", post()), ("2026-11-26T11:00:00+00:00", "desk: tidy", post(headlines=["Acme buys Beta Ltd"]))))
        self.assertIn("No reason was recorded", v[1]["reason"])
        self.assertIn("desk: tidy", v[1]["reason"])

    def test_the_numbers_section_counts_as_text(self):
        ctx = [{"text": "Acme reported revenue of 3 billion.", "label": "SEC", "url": "https://sec.gov/x"}]
        v = history.derive(self.snaps(("2026-11-26T09:00:00+00:00", "p", post(context=ctx)), ("2026-11-26T12:00:00+00:00", "c", post(context=[]))))
        self.assertEqual(len(v), 2)
        self.assertEqual(v[0]["numbers"], "Acme reported revenue of 3 billion.")
        self.assertEqual(v[1]["numbers"], "")


class Diff(unittest.TestCase):
    def test_words_are_marked_with_text_and_not_colour_alone(self):
        h = history.diff_html("Acme will buy Beta for 5 billion.", "Acme will buy Beta for 6 billion.")
        self.assertIn("<del>", h)
        self.assertIn("<ins>", h)
        self.assertIn("Deleted: </span>5", h)
        self.assertIn("Inserted: </span>6", h)
        self.assertIn("{-", h)
        self.assertIn("{+", h)

    def test_equal_text_has_no_marks(self):
        self.assertNotIn("<del>", history.diff_html("same words", "same words"))

    def test_html_in_text_is_escaped(self):
        self.assertIn("&lt;b&gt;", history.diff_html("a", "a <b>"))

    def test_paragraphs_survive(self):
        self.assertIn("<br>", history.diff_html("One.\nTwo.", "One.\nTwo now."))

    def test_removed_paragraph_is_a_deletion(self):
        h = history.diff_html("One.\nTwo.", "One.")
        self.assertIn("Deleted: </span>Two.", h)


def git(repo, *a, **env):
    subprocess.run(["git", "-C", str(repo), *a], check=True, capture_output=True, env={**os.environ, **env})


class FromGit(unittest.TestCase):
    """The ledger is derived from real commits of queue/<id>/post.json."""

    def test_refresh_reads_commits_and_skips_shallow_clones(self):
        with tempfile.TemporaryDirectory() as t, mock.patch.object(desk, "STATE", Path(t) / "state"), mock.patch.object(desk, "HERE", Path(t)):
            repo = Path(t)
            git(repo, "init", "-q")
            git(repo, "config", "user.email", "a@b.c")
            git(repo, "config", "user.name", "t")
            f = repo / "queue" / "p1" / "post.json"
            f.parent.mkdir(parents=True)
            for i, body in enumerate(["One.", "One.", "One. Two."]):
                f.write_text(json.dumps(post("p1", body=body)))
                git(repo, "add", "-A")
                git(repo, "commit", "-q", "--allow-empty", "-m", f"c{i}", GIT_COMMITTER_DATE=f"2026-11-26T1{i}:00:00+00:00")
            (repo / "corrections.json").write_text("[]")
            ledger = history.refresh(repo)
            self.assertEqual(list(ledger), ["p1"])
            self.assertEqual(len(ledger["p1"]), 2)
            self.assertEqual(ledger["p1"][1]["body"], "One. Two.")
            self.assertEqual(json.loads((desk.STATE / "history.json").read_text())["p1"][1]["sha"], ledger["p1"][1]["sha"])

    def test_a_shallow_clone_is_refused(self):
        with mock.patch.object(history, "git", return_value="true\n"):
            with self.assertRaises(RuntimeError):
                history.git_snapshots(Path("."))


class Trust(unittest.TestCase):
    def rows(self, n, days_ago=1, **kw):
        return [post(f"2026-11-2{i % 10}-{i:04d}-1", published=(NOW - timedelta(days=days_ago, hours=i)).isoformat(),
                     created=(NOW - timedelta(days=days_ago, hours=i + 1)).isoformat(), **kw) for i in range(n)]

    def fix(self, p, hours, withdrawn=False):
        return {"id": p["id"], "time": (datetime.fromisoformat(p["published"]) + timedelta(hours=hours)).isoformat(), "wrong": "w", "right": "r", "withdrawn": withdrawn}

    def test_too_few_stories_gives_no_rate(self):
        pub = self.rows(5)
        m = trust.compute(pub, pub, {pub[0]["id"]: [self.fix(pub[0], 1)]}, NOW)
        self.assertIsNone(m["windows"]["7"]["per_100"])
        self.assertIsNone(m["windows"]["7"]["median_sources"] if len(pub) < trust.MIN_CASES else None)

    def test_rate_per_100_counts_corrections_not_withdrawals(self):
        pub = self.rows(25)
        corr = {pub[0]["id"]: [self.fix(pub[0], 2)], pub[1]["id"]: [self.fix(pub[1], 2, withdrawn=True)]}
        m = trust.compute(pub, pub, corr, NOW)
        self.assertEqual(m["windows"]["7"]["per_100"], 4.0)
        self.assertEqual(m["windows"]["7"]["corrections"], 1)
        self.assertEqual(m["withdrawals"], 1)

    def test_windows_split_by_date(self):
        old, new = self.rows(25, days_ago=20), self.rows(25, days_ago=1)
        new = [dict(p, id=p["id"] + "n") for p in new]
        m = trust.compute(old + new, old + new, {}, NOW)
        self.assertEqual(m["windows"]["7"]["stories"], 25)
        self.assertEqual(m["windows"]["30"]["stories"], 50)

    def test_median_time_needs_enough_cases(self):
        pub = self.rows(25)
        few = {p["id"]: [self.fix(p, 3)] for p in pub[:3]}
        self.assertIsNone(trust.compute(pub, pub, few, NOW)["windows"]["7"]["time_to_correction_hours"])
        many = {p["id"]: [self.fix(p, h)] for p, h in zip(pub[:5], (1, 2, 3, 4, 10))}
        self.assertEqual(trust.compute(pub, pub, many, NOW)["windows"]["7"]["time_to_correction_hours"], 3)

    def test_sources_and_primary_share(self):
        pub = self.rows(10)
        for p in pub[:4]:
            p["context"] = [{"text": "x", "label": "SEC", "url": "https://sec.gov/x"}]
        w = trust.compute(pub, pub, {}, NOW)["windows"]["7"]
        self.assertEqual(w["median_sources"], 2)
        self.assertEqual(w["primary_share"], 40.0)

    def test_holds_are_classified_and_counted_once_per_check(self):
        pub = self.rows(6)
        pub[0]["held"] = ["headline number 5 is not in the dek or report", "headline claims a deal the dek and report do not state"]
        pub[1]["held"] = ["report too thin (0 sentences, 0 words beyond the dek)"]
        pub[2]["held"] = ["no photo", "something never seen before"]
        m = trust.compute(pub, pub, {}, NOW)
        self.assertEqual(m["held"]["E004"], 1)
        self.assertEqual(m["held"]["thin report"], 1)
        self.assertEqual(m["held"]["photo checks"], 1)
        self.assertEqual(m["held"]["other"], 1)
        self.assertEqual(m["any_hold"], 3)
        self.assertEqual(m["candidates"], 6)

    def test_candidates_leave_out_stories_and_old_posts(self):
        pub = self.rows(6)
        m = trust.compute(pub, pub + [post("s1", kind="story"), post("old", created="2026-09-01T00:00:00+00:00")], {}, NOW)
        self.assertEqual(m["candidates"], 6)

    def test_last_ten_corrections_newest_first(self):
        pub = self.rows(14)
        corr = {p["id"]: [self.fix(p, i + 1)] for i, p in enumerate(pub)}
        m = trust.compute(pub, pub, corr, NOW)
        self.assertEqual(len(m["recent"]), 10)
        times = [r["time"] for r in m["recent"]]
        self.assertEqual(times, sorted(times, reverse=True))

    def test_page_says_too_few_cases_and_defines_every_metric(self):
        pub = self.rows(3)
        m = trust.compute(pub, pub, {}, NOW)
        h = trust.body(m, "", {})
        self.assertIn("too few cases", h)
        self.assertEqual(h.count('class="tdef"') >= 5, True)
        self.assertIn("gate_facts", h)
        self.assertIn("E004", h)
        self.assertNotRegex(h, r"\bNaN\b|None")


class Pages(Tmp):
    """The build writes /trust/, /trust/trust.json and the history pages; both are off when their switch is."""

    def setUp(self):
        super().setUp()
        clock = mock.patch.object(desk, "now", return_value=datetime(2026, 11, 26, 23, 0, tzinfo=timezone.utc))
        clock.start()
        self.addCleanup(clock.stop)
        for i, hours in enumerate((1, 2, 3)):
            pid = f"2026-11-26-0{i}00-1"
            self.write_post(pid, status="published", published=(desk.now() - timedelta(hours=hours)).isoformat(), headlines=[f"Story {i}"], dek="Dek.",
                            body="First sentence here.\nSecond sentence here.", sources=["CNBC", "Financial Times"], source_urls=["https://www.cnbc.com/a", "https://www.ft.com/b"],
                            topic="Business", score=5, created=(desk.now() - timedelta(hours=hours + 1)).isoformat())
            (desk.MEDIA / pid).mkdir(parents=True, exist_ok=True)
        (desk.HERE / "corrections.json").write_text(json.dumps([{"id": "2026-11-26-0100-1", "time": "2026-11-26T22:00:00+00:00", "wrong": "w", "right": "Fixed text."}]))
        v1 = {"headline": "Story 1", "dek": "Dek.", "body": "First sentence here.", "numbers": ""}
        v2 = dict(v1, body="First sentence here.\nSecond sentence here.")
        desk.STATE.mkdir(parents=True, exist_ok=True)
        (desk.STATE / "history.json").write_text(json.dumps({"2026-11-26-0100-1": [
            {"at": "2026-11-26T21:00:00+00:00", "sha": "a" * 40, "kind": "published", "reason": "Published.", **v1},
            {"at": "2026-11-26T22:00:00+00:00", "sha": "b" * 40, "kind": "correction", "reason": "Correction: Fixed text.", **v2}]}))
        history._cache.clear()

    def build(self, **sw):
        stub = lambda *a: a[-1].write_bytes(b"jpg") or True  # noqa: E731
        with mock.patch.object(site, "og_image", side_effect=stub), mock.patch.object(site, "share_card", side_effect=stub), \
                mock.patch.dict(desk.CONFIG["growth"], {"edit_history": True, "trust_page": True, **sw}):
            return site.build(self.root / "_site")

    def test_switches_on(self):
        out = self.build()
        art = (out / "s/2026-11-26-0100-1/index.html").read_text()
        self.assertIn("Changed 1 time</a>", art)
        self.assertIn("/s/2026-11-26-0100-1/history/", art)
        hist = (out / "s/2026-11-26-0100-1/history/index.html").read_text()
        self.assertIn("Inserted: </span>Second", hist)
        self.assertIn("Fixed text.", hist)
        self.assertNotIn("Why:</b> Correction:", hist)  # the heading already says Correction
        self.assertIn("noindex", hist)
        self.assertNotIn("Changed 1 time", (out / "s/2026-11-26-0000-1/index.html").read_text())
        t = (out / "trust/index.html").read_text()
        self.assertIn("Trust record", t)
        self.assertIn("too few cases", t)
        self.assertIn('href="/trust/"', (out / "index.html").read_text())
        self.assertIn('href="/trust/"', (out / "corrections/index.html").read_text())
        self.assertEqual(json.loads((out / "trust/trust.json").read_text())["windows"]["7"]["stories"], 3)
        self.assertIn("/trust/", (out / "sitemap.xml").read_text())
        self.assertNotIn("/history/", (out / "sitemap.xml").read_text())

    def test_switches_off(self):
        out = self.build(edit_history=False, trust_page=False)
        self.assertNotIn("Changed 1 time", (out / "s/2026-11-26-0100-1/index.html").read_text())
        self.assertFalse((out / "trust").exists())
        self.assertFalse((out / "s/2026-11-26-0100-1/history").exists())
        self.assertNotIn("/trust/", (out / "index.html").read_text())


if __name__ == "__main__":
    unittest.main()
