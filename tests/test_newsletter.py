"""The daily email: the brief's stories with absolute links and named newsrooms, sent at most once a day, and only
when the switch is on and the key is set."""
import io
import json
import os
import re
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

from aidaily import desk, newsletter

DAY = "2026-12-01"


def row(i, sources=("Reuters", "Bloomberg"), topic="Business", hour=10):
    return {"id": f"{DAY}-{hour:02d}{i:02d}-1", "status": "published", "published": f"{DAY}T{hour:02d}:{i:02d}:00+00:00",
            "headlines": [f"Company {i} cuts [guidance] by {i}%"], "dek": f"The *board* said the cut follows a weak quarter {i}.",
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
    def __init__(self):
        self.posts = []

    def __call__(self, req, timeout=None, context=None):
        if req.get_method() == "HEAD":
            return Resp()
        self.posts.append(req)
        return Resp(json.dumps({"id": "em_1", "status": "about_to_send"}).encode())


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.state = Path(self.tmp.name) / "newsletter.json"
        self.rows = [row(i) for i in range(1, 9)]
        for p in [mock.patch.object(newsletter, "STATE", self.state),
                  mock.patch.object(newsletter, "stories", lambda day: list(self.rows)),
                  mock.patch.dict(desk.CONFIG["growth"], {"newsletter": True}),
                  mock.patch.dict(os.environ, {"BUTTONDOWN_API_KEY": "bd-test-key"})]:
            p.start()
            self.addCleanup(p.stop)
        self.addCleanup(self.tmp.cleanup)

    def run_(self, **kw):
        out = io.StringIO()
        with redirect_stdout(out):
            got = newsletter.run(day=DAY, **kw)
        return got, out.getvalue()


class Body(Base):
    def test_links_are_absolute_story_pages(self):
        text = newsletter.body(self.rows, DAY)
        links = re.findall(r"\]\(([^)]+)\)", text)
        self.assertEqual(len(links), len(self.rows))
        for p, url in zip(self.rows, links):
            self.assertEqual(url, f"{desk.CONFIG['site_url']}/s/{p['id']}/")
            self.assertTrue(url.startswith("https://"))
        self.assertIn(f"{desk.CONFIG['site_url']}/brief/{DAY}/", text)

    def test_no_story_repeated(self):
        text = newsletter.body(self.rows, DAY)
        heads = re.findall(r"^## \[(.+)\]\(", text, re.M)
        self.assertEqual(len(heads), len(set(heads)))
        for p in self.rows:
            self.assertEqual(text.count(f"/s/{p['id']}/"), 1)

    def test_each_story_names_its_newsrooms(self):
        self.rows[2]["sources"] = ["Financial Times", "Google News", "BBC"]
        text = newsletter.body(self.rows, DAY)
        self.assertEqual(text.count("Sources: Reuters, Bloomberg"), len(self.rows) - 1)
        self.assertIn("Sources: Financial Times, BBC", text)  # the aggregator is not a newsroom

    def test_subject_is_the_lead_headline_and_markdown_is_escaped(self):
        self.assertEqual(newsletter.subject(self.rows), self.rows[0]["headlines"][0])
        text = newsletter.body(self.rows, DAY)
        self.assertTrue(text.startswith(newsletter.MODE))
        self.assertIn(r"cuts \[guidance\]", text)
        self.assertIn(r"The \*board\*", text)

    def test_house_copy(self):
        """The email's own words (everything but the stories) carry no filler, greeting or sales line."""
        chrome = newsletter.body([], DAY).replace(newsletter.MODE, "")
        self.assertFalse(desk.SLOP.search(newsletter.body(self.rows, DAY)))
        self.assertNotRegex(chrome, r"(?i)\b(hello|hi there|welcome|happy|don't miss|stay tuned|in this issue|let's|dive)\b|!")
        self.assertEqual(len([l for l in chrome.splitlines() if l.strip()]), 4)  # date, rule, brief link, AI line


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
        self.assertEqual(payload["subject"], self.rows[0]["headlines"][0])
        saved = json.loads(self.state.read_text())
        self.assertEqual((saved["date"], saved["id"]), (DAY, "em_1"))
        self.assertIn("sent", out)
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
        self.assertFalse(self.state.exists())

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


class Workflow(unittest.TestCase):
    def test_key_reaches_only_the_send_step(self):
        y = (Path(desk.HERE) / ".github" / "workflows" / "newsletter.yml").read_text()
        self.assertEqual(y.count("secrets."), 1)
        self.assertIn('cron: "30 17 * * 1-5"', y)
        self.assertIn("workflow_dispatch", y)
        step = y.split("- name: Send", 1)[1].split("- name:", 1)[0]
        self.assertIn("BUTTONDOWN_API_KEY: ${{ secrets.BUTTONDOWN_API_KEY }}", step)
        self.assertIn("python3 -m aidaily newsletter --send", step)


if __name__ == "__main__":
    unittest.main()
