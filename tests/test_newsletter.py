"""The daily email: the brief's stories with absolute links and named newsrooms, sent at most once a day, and only
when the switch is on and the key is set."""
import io
import json
import os
import re
import tempfile
import unittest
from contextlib import redirect_stdout
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

from aidaily import desk, newsletter

DAY = "2026-12-01"  # a Tuesday
EVENING = datetime(2026, 12, 1, 17, 40, tzinfo=timezone.utc)
TOPICS = ["Markets", "Business", "AI", "World", "Tech", "Economy", "Politics", "Culture"]


def row(i, sources=("Reuters", "Bloomberg"), topic="Business", hour=10):
    return {"id": f"{DAY}-{hour:02d}{i:02d}-1", "status": "published", "published": f"{DAY}T{hour:02d}:{i:02d}:00+00:00",
            "headlines": [f"Company {i} cuts [guidance] by {i}% after a weak quarter"], "cover": f"Company {i} cuts [guidance] by {i}%",
            "dek": f"The *board* said the cut follows a weak quarter {i}.",
            "body": "Body text.", "sources": list(sources), "topic": topic, "score": 10 + i}


class Resp:
    def __init__(self, data=b"{}", status=200):
        self.data, self.status = data, status

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def read(self):
        return self.data


class Opener:
    """The live site answers 200 for every page; Buttondown answers with a created email."""
    def __init__(self, statuses=("sent",)):
        self.posts, self.gets, self.reads = [], [], []  # reads: the subscriber-count GETs, kept apart from the email status reads
        self.counts = {"regular": 12, "unactivated": 3}
        self.statuses = list(statuses)  # what Buttondown answers to each status read, the last one repeating

    def __call__(self, req, timeout=None, context=None):
        if req.get_method() == "HEAD":
            return Resp()
        if req.get_method() == "GET" and "/subscribers" in req.full_url:
            self.reads.append(req)
            return Resp(json.dumps({"results": [], "count": self.counts[req.full_url.rsplit("type=", 1)[1]]}).encode())
        if req.get_method() == "GET":
            self.gets.append(req)
            st = self.statuses.pop(0) if len(self.statuses) > 1 else self.statuses[0]
            return Resp(json.dumps({"id": "em_1", "status": st}).encode())
        self.posts.append(req)
        return Resp(json.dumps({"id": "em_1", "status": "about_to_send"}).encode())


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.state = Path(self.tmp.name) / "newsletter.json"
        self.rows = [row(i, topic=TOPICS[i - 1]) for i in range(1, 9)]
        for p in [mock.patch.object(newsletter, "STATE", self.state),
                  mock.patch.object(newsletter, "numbers", lambda day, m=None: ["EUR/USD 1.1623, up 0.0021 (ECB, 1 Dec)"] * 3),
                  mock.patch.object(newsletter, "stories", lambda day: list(self.rows)),
                  mock.patch.dict(desk.CONFIG["growth"], {"newsletter": True}),
                  mock.patch.dict(os.environ, {"BUTTONDOWN_API_KEY": "bd-test-key"})]:
            p.start()
            self.addCleanup(p.stop)
        self.addCleanup(self.tmp.cleanup)

    def run_(self, **kw):
        out = io.StringIO()
        with redirect_stdout(out):
            got = newsletter.run(day=DAY, sleep=lambda s: None, now=kw.pop("now", EVENING), **kw)
        return got, out.getvalue()


class Body(Base):
    def test_links_are_absolute_story_pages(self):
        text = newsletter.body(self.rows, DAY)
        links = re.findall(r"\]\(([^)]+)\)", text)
        self.assertEqual(len(links), len(self.rows))
        for url in links:
            self.assertTrue(url.startswith("https://"))
        for p in self.rows:
            self.assertIn(f"({desk.CONFIG['site_url']}/s/{p['id']}/)", text)
        self.assertIn(f"{desk.CONFIG['site_url']}/brief/{DAY}/", text)

    def test_no_story_repeated(self):
        text = newsletter.body(self.rows, DAY)
        for p in self.rows:
            self.assertEqual(text.count(f"/s/{p['id']}/"), 1)

    def test_stories_sit_under_four_sections_in_order_each_with_cover_headline_and_one_sentence(self):
        text = newsletter.body(self.rows, DAY)
        heads = re.findall(r"^## (.+)$", text, re.M)
        self.assertEqual(heads, ["By the numbers", "Markets", "Business", "AI & Tech", "World"])
        # Economy joins Markets, Culture joins Business, Tech joins AI, Politics joins World
        by = dict(newsletter.sections(self.rows))
        self.assertEqual([p["topic"] for p in by["Markets"]], ["Markets", "Economy"])
        self.assertEqual([p["topic"] for p in by["World"]], ["World", "Politics"])
        self.assertIn(r"**[Company 1 cuts \[guidance\] by 1%](", text)  # the cover headline, not the full one
        self.assertNotIn("after a weak quarter]", text)
        self.assertIn(r"The \*board\* said the cut follows a weak quarter 1.", text)

    def test_a_story_without_a_cover_headline_uses_its_headline(self):
        del self.rows[0]["cover"]
        self.assertIn("**[Company 1 cuts \\[guidance\\] by 1% after a weak quarter](", newsletter.body(self.rows, DAY))

    def test_each_story_names_its_newsrooms(self):
        self.rows[2]["sources"] = ["Financial Times", "Google News", "BBC"]
        text = newsletter.body(self.rows, DAY)
        self.assertEqual(text.count("Sources: Reuters, Bloomberg"), len(self.rows) - 1)
        self.assertIn("Sources: Financial Times, BBC", text)  # the aggregator is not a newsroom

    def test_the_dek_is_never_cut_at_an_abbreviation_and_many_sources_are_counted(self):
        self.rows[0]["dek"] = "Schumer beat Maryland Sen. Chris Van Hollen on Dec. 1."
        self.rows[0]["sources"] = ["A", "B", "C", "D", "E"]
        text = newsletter.body(self.rows, DAY)
        self.assertIn("beat Maryland Sen. Chris Van Hollen on Dec. 1.", text)
        self.assertIn("Sources: A, B, C and 2 more", text)

    def test_the_intro_counts_what_is_in_the_email(self):
        text = newsletter.body(self.rows, DAY)
        self.assertIn("Tuesday 1 December. 8 stories from 2 newsrooms, about a 1-minute read.", text)

    def test_subject_names_the_top_two_stories_plainly(self):
        subj = newsletter.subject(self.rows, DAY)
        self.assertEqual(subj, r"BoardRead, Tue 1 Dec: Company 1 cuts [guidance] by 1%; Company 2 cuts [guidance] by 2%")
        self.assertNotIn("\\", subj)  # the subject is not markdown
        long = [dict(r, cover=f"Cover headline {i} that runs to a good many characters in one line") for i, r in enumerate(self.rows)]
        self.assertEqual(newsletter.subject(long, DAY), "Tue 1 Dec: Cover headline 0 that runs to a good many characters in one line")  # over the limit: one story, no brand
        self.assertEqual(newsletter.subject(self.rows[:1], DAY), "BoardRead, Tue 1 Dec: Company 1 cuts [guidance] by 1%")

    def test_the_markdown_is_escaped(self):
        text = newsletter.body(self.rows, DAY)
        self.assertTrue(text.startswith(newsletter.MODE))
        self.assertIn(r"cuts \[guidance\]", text)

    def test_house_copy(self):
        """The email's own words (everything but the stories) carry no filler, greeting or sales line."""
        full = newsletter.body(self.rows, DAY)
        self.assertFalse(desk.SLOP.search(full))
        chrome = newsletter.body([], DAY).replace(newsletter.MODE, "")
        self.assertNotRegex(full.replace(newsletter.MODE, ""), r"(?i)\b(hello|hi there|welcome|happy|don't miss|stay tuned|in this issue|let's|dive|subscribe|forward this)\b|!")
        self.assertEqual([l for l in chrome.splitlines() if l.strip()][:1], ["Tuesday 1 December."])
        self.assertEqual(len([l for l in chrome.splitlines() if l.strip()]), 4)  # date, rule, brief link, AI line


class Numbers(unittest.TestCase):
    """By the numbers: official daily series only, each dated within two days of the send; nothing stale, nothing weekly."""
    def data(self, **dates):
        pts = lambda d, v: [[d, v - 0.01], [d, v]]  # noqa: E731
        return {"series": {"eurusd": pts(dates.get("eurusd", "2026-12-01"), 1.16), "ust10": pts(dates.get("ust10", "2026-12-01"), 4.02),
                           "usdjpy": pts(dates.get("usdjpy", "2026-12-01"), 150.1), "brent": pts(dates.get("brent", "2026-11-24"), 68.4),
                           "gold": pts("2026-12-01", 3600), "gasoline": pts("2026-12-01", 3.1)}}

    def test_fresh_daily_series_only_with_their_dates(self):
        got = newsletter.numbers("2026-12-02", self.data())
        self.assertEqual([g.split(" ")[0] for g in got], ["EUR/USD", "US", "USD/JPY"])  # US 10-year
        self.assertIn("(ECB, 1 Dec)", got[0])
        self.assertTrue(all("Brent" not in g and "Gold" not in g and "gasoline" not in g.lower() for g in got))

    def test_stale_series_are_left_out_and_few_means_no_block(self):
        got = newsletter.numbers("2026-12-04", self.data())  # Friday: everything but the 1 Dec rates is out of range
        self.assertEqual(got, [])

    def test_monday_allows_fridays_close(self):
        d = self.data(eurusd="2026-11-27", ust10="2026-11-27", usdjpy="2026-11-27")
        self.assertEqual(len(newsletter.numbers("2026-11-30", d)), 3)
        self.assertEqual(newsletter.numbers("2026-12-01", d), [])


class RealStories(unittest.TestCase):
    def test_the_selection_is_the_sites_brief(self):
        from aidaily import site, sitepages
        posts = [row(i) for i in range(1, 12)] + [row(20, topic="Sport")]
        withdrawn = {posts[0]["id"]: [{"id": posts[0]["id"], "time": f"{DAY}T12:00:00+00:00", "withdrawn": True}]}
        with mock.patch.object(site, "published", return_value=posts), mock.patch.object(site, "load_corrections", return_value=withdrawn):
            got = newsletter.stories(DAY)
        expect = sitepages.brief_rows([p for p in posts[1:] if p["topic"] != "Sport"], DAY)
        self.assertEqual([p["id"] for p in got], [p["id"] for p in expect])
        self.assertEqual(len(got), sitepages.BRIEF_N)


class Subscribers(Base):
    """The list size is read once a day by the first run that holds the key (2 Dec 2026: no code read it)."""
    def next_day(self, op):
        nxt = datetime(2026, 12, 2, 17, 40, tzinfo=timezone.utc)
        with redirect_stdout(io.StringIO()):
            newsletter.run(send=True, day="2026-12-02", opener=op, sleep=lambda s: None, now=nxt)

    def test_the_count_is_read_once_a_day_and_kept_through_the_send(self):
        op = Opener()
        self.run_(send=True, opener=op)
        saved = json.loads(self.state.read_text())
        self.assertEqual(saved["subscribers"], {DAY: {"subscribers": 12, "pending": 3}})
        self.assertEqual([r.full_url.rsplit("?", 1)[1] for r in op.reads], ["type=regular", "type=unactivated"])
        self.assertEqual(op.reads[0].get_header("Authorization"), "Token bd-test-key")
        self.run_(send=True, opener=op)  # the same day again: no second read
        self.assertEqual(len(op.reads), 2)

    def test_a_next_day_adds_a_row_and_the_history_keeps_them_all(self):
        op = Opener()
        self.run_(send=True, opener=op)
        op.counts = {"regular": 15, "unactivated": 1}
        self.next_day(op)
        saved = json.loads(self.state.read_text())
        self.assertEqual(saved["subscribers"]["2026-12-01"]["subscribers"], 12)
        self.assertEqual(saved["subscribers"]["2026-12-02"], {"subscribers": 15, "pending": 1})
        self.assertEqual(saved["history"][-1]["date"], DAY)

    def test_an_answer_without_a_count_is_an_error_never_zero(self):
        def opener(req, timeout=None, context=None):
            return Resp(json.dumps({"results": []}).encode())
        with self.assertRaises(RuntimeError):
            newsletter.subscriber_counts("k", opener)
        with redirect_stdout(io.StringIO()):
            state = newsletter.record_subscribers({"date": "x"}, "k", DAY, opener)
        self.assertEqual(state, {"date": "x"})  # left as it was; the next run of the day tries again

    def test_a_failed_read_does_not_stop_the_send_and_hides_the_key(self):
        op = Opener()

        def opener(req, timeout=None, context=None):
            if "/subscribers" in req.full_url:
                raise OSError("down bd-test-key")
            return op(req, timeout, context)
        _, out = self.run_(send=True, opener=opener)
        self.assertEqual(len(op.posts), 1)
        self.assertNotIn("bd-test-key", out)
        self.assertNotIn("subscribers", json.loads(self.state.read_text()))

    def test_no_key_no_read_and_a_dry_run_reads_nothing(self):
        op = Opener()
        self.run_(opener=op)
        self.assertEqual(op.reads, [])

    def test_the_run_records_who_started_it_and_the_history_keeps_it(self):
        op = Opener()
        env = {"GITHUB_EVENT_NAME": "workflow_dispatch", "GITHUB_TRIGGERING_ACTOR": "github-actions[bot]"}
        with mock.patch.dict(os.environ, env):
            self.run_(send=True, opener=op)
        saved = json.loads(self.state.read_text())
        self.assertEqual(saved["trigger"], {"event": "workflow_dispatch", "actor": "github-actions[bot]"})
        self.next_day(op)
        old = json.loads(self.state.read_text())["history"][-1]
        self.assertEqual((old["date"], old["trigger"]["actor"]), (DAY, "github-actions[bot]"))
        self.assertIn("at", old)  # when it was created: the check for an unattended 17:30 send reads it


class Send(Base):
    def test_sends_once_and_records_the_day(self):
        op = Opener()
        got, out = self.run_(send=True, opener=op)
        self.assertEqual(len(op.posts), 1)
        req = op.posts[0]
        self.assertEqual(req.full_url, "https://api.buttondown.com/v1/emails")
        self.assertEqual(req.get_header("Authorization"), "Token bd-test-key")
        payload = json.loads(req.data)
        self.assertEqual(payload["status"], "about_to_send")
        self.assertEqual(payload["subject"], newsletter.subject(self.rows, DAY))
        saved = json.loads(self.state.read_text())
        self.assertEqual((saved["date"], saved["id"], saved["status"]), (DAY, "em_1", "sent"))  # read back, not assumed
        self.assertIn("confirmed", saved)
        self.assertEqual(len(op.gets), 1)
        self.assertEqual(op.gets[0].full_url, "https://api.buttondown.com/v1/emails/em_1")
        self.assertIn("Buttondown says sent", out)
        got, out = self.run_(send=True, opener=op)
        self.assertEqual(len(op.posts), 1)
        self.assertIn("already sent", out)

    def test_day_is_marked_before_the_call(self):
        seen = []

        def opener(req, timeout=None, context=None):
            if req.get_method() == "HEAD":
                return Resp()
            seen.append(json.loads(self.state.read_text())["date"])
            raise OSError("connection reset")
        _, out = self.run_(send=True, opener=opener)
        self.assertEqual(seen, [DAY])
        saved = json.loads(self.state.read_text())
        self.assertIn("error", saved)
        self.assertNotIn("bd-test-key", self.state.read_text())
        op = Opener()
        self.run_(send=True, opener=op)  # the retry finds the day marked
        self.assertEqual(op.posts, [])

    def test_no_key_no_send(self):
        op = Opener()
        with mock.patch.dict(os.environ, {"BUTTONDOWN_API_KEY": ""}):
            got, out = self.run_(send=True, opener=op)
        self.assertIsNone(got)
        self.assertEqual(op.posts, [])
        self.assertIn("BUTTONDOWN_API_KEY is not set, nothing sent", out)
        self.assertFalse(self.state.exists())

    def test_switch_off_nothing_sent(self):
        op = Opener()
        with mock.patch.dict(desk.CONFIG["growth"], {"newsletter": False}):
            got, out = self.run_(send=True, opener=op)
        self.assertIsNone(got)
        self.assertEqual(op.posts, [])
        self.assertIn("switched off", out)
        self.assertFalse(self.state.exists())

    def test_dry_run_sends_nothing(self):
        op = Opener()
        _, out = self.run_(send=False, opener=op)
        self.assertEqual(op.posts, [])
        self.assertIn("Subject: ", out)
        self.assertFalse(self.state.exists())

    def test_too_few_live_stories_sends_nothing(self):
        op = Opener()

        def opener(req, timeout=None, context=None):
            if req.get_method() == "HEAD" and any(p["id"] in req.full_url for p in self.rows[:4]):
                raise OSError("404")
            return op(req, timeout, context)
        _, out = self.run_(send=True, opener=opener)
        self.assertEqual(op.posts, [])
        self.assertIn("fewer than 5", out)
        # no send recorded; the day's subscriber count is the only thing written
        self.assertEqual(list(json.loads(self.state.read_text())), ["subscribers"])

    def test_a_quiet_day_is_recorded_and_a_later_run_still_sends(self):
        self.rows = self.rows[:2]  # Christmas Day, an empty batch: two stories
        op = Opener()
        _, out = self.run_(send=True, opener=op)
        self.assertEqual(op.posts, [])
        self.assertIn("fewer than 5", out)
        saved = json.loads(self.state.read_text())
        self.assertEqual((saved["date"], bool(saved.get("quiet"))), (DAY, True))
        self.rows = [row(i) for i in range(1, 9)]  # the evening brings the stories: the day is not marked as sent
        self.run_(send=True, opener=op)
        self.assertEqual(len(op.posts), 1)

    def test_the_switch_is_on_in_desk_json(self):
        cfg = json.loads((Path(desk.HERE) / "desk.json").read_text())
        self.assertIs(cfg["growth"].get("newsletter"), True)


class Delivery(Base):
    """2026-12-01: the state stayed at about_to_send for a day; nothing ever read the delivery back."""
    def test_it_polls_until_sent(self):
        op = Opener(["about_to_send", "in_flight", "sent"])
        got, _ = self.run_(send=True, opener=op)
        self.assertEqual((got["status"], len(op.gets)), ("sent", 3))
        self.assertNotIn("error", got)

    def test_an_errored_email_is_recorded_as_failed_and_never_resent(self):
        op = Opener(["errored"])
        got, out = self.run_(send=True, opener=op)
        self.assertIn("errored", got["error"])
        self.assertEqual(len(op.posts), 1)
        self.run_(send=True, opener=op)
        self.assertEqual(len(op.posts), 1)

    def test_still_pending_after_the_polls_stays_pending_without_an_error(self):
        op = Opener(["about_to_send"])
        got, _ = self.run_(send=True, opener=op)
        self.assertEqual((got["status"], len(op.gets)), ("about_to_send", newsletter.POLLS))
        self.assertNotIn("error", got)
        self.assertNotIn("confirmed", got)

    def test_an_unreadable_status_changes_nothing(self):
        def opener(req, timeout=None, context=None):
            if req.get_method() == "GET":
                raise OSError("timed out")
            return Opener()(req, timeout, context)
        got, out = self.run_(send=True, opener=opener)
        self.assertEqual(got["status"], "about_to_send")
        self.assertNotIn("error", got)
        self.assertIn("not readable", out)

    def test_a_later_run_settles_an_email_left_pending_and_does_not_send_again(self):
        self.state.write_text(json.dumps({"date": DAY, "id": "em_1", "status": "about_to_send", "at": "2026-12-01T17:31:00+00:00"}))
        op = Opener(["sent"])
        got, out = self.run_(send=True, opener=op, now=datetime(2026, 12, 1, 18, 30, tzinfo=timezone.utc))
        self.assertIsNone(got)
        self.assertEqual(op.posts, [])
        saved = json.loads(self.state.read_text())
        self.assertEqual(saved["status"], "sent")
        self.assertIn("confirmed", saved)

    def test_the_next_days_run_settles_yesterdays_pending_email_then_sends_today(self):
        self.state.write_text(json.dumps({"date": "2026-11-28", "id": "em_0", "status": "about_to_send"}))
        op = Opener(["sent"])
        got, _ = self.run_(send=True, opener=op)
        self.assertEqual(got["history"], [{"date": "2026-11-28", "id": "em_0", "status": "sent", "confirmed": got["history"][0]["confirmed"]}])
        self.assertEqual(len(op.posts), 1)


class Timing(Base):
    """A manual dispatch at 13:40 on 2026-12-01 sent the day's email four hours before the footer's promised time."""
    def test_nothing_is_sent_before_1725_utc(self):
        op = Opener()
        got, out = self.run_(send=True, opener=op, now=datetime(2026, 12, 1, 13, 40, tzinfo=timezone.utc))
        self.assertIsNone(got)
        self.assertEqual(op.posts, [])
        self.assertIn("not before 17:25 UTC", out)
        self.run_(send=True, opener=op, now=datetime(2026, 12, 1, 17, 25, tzinfo=timezone.utc))
        self.assertEqual(len(op.posts), 1)

    def test_nothing_is_sent_on_a_weekend(self):
        op = Opener()
        out = io.StringIO()
        with redirect_stdout(out):
            newsletter.run(send=True, day="2026-12-05", opener=op, sleep=lambda s: None, now=datetime(2026, 12, 5, 17, 40, tzinfo=timezone.utc))
        self.assertEqual(op.posts, [])
        self.assertIn("weekday", out.getvalue())

    def test_the_footer_promise_matches(self):
        from aidaily import site
        src = Path(site.__file__).read_text()
        self.assertIn("17:30 UTC", src)
        self.assertGreaterEqual((17, 30), newsletter.SEND_FROM)


class Workflow(unittest.TestCase):
    def test_key_reaches_only_the_send_step(self):
        y = (Path(desk.HERE) / ".github" / "workflows" / "newsletter.yml").read_text()
        self.assertEqual(y.count("secrets."), 1)
        self.assertIn('cron: "30 17 * * 1-5"', y)
        self.assertIn("workflow_dispatch", y)
        step = y.split("- name: Send", 1)[1].split("- name:", 1)[0]
        self.assertIn("BUTTONDOWN_API_KEY: ${{ secrets.BUTTONDOWN_API_KEY }}", step)
        self.assertIn("python3 -m aidaily newsletter --send", step)

    def test_the_tick_starts_it_again_at_1830_so_a_pending_email_is_settled(self):
        y = (Path(desk.HERE) / "scripts" / "tick_step.py").read_text()  # the tick's rules moved here from tick.yml (2 Dec 2026)
        self.assertIn("1730", y)
        self.assertIn("1830", y)


if __name__ == "__main__":
    unittest.main()
