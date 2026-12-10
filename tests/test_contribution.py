"""BoardRead's own contribution (owner's rule, 1 Dec 2026): each kind, the second pass on "why it matters", the text it
puts on the slide, caption, Threads and Bluesky, and the social gate behind growth.require_contribution."""
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from aidaily import contribution as K, desk, platforms, postcheck
from aidaily import templates as T

# a fixture, not Nvidia's print: a quarter that ended 37 days before the 1 Dec 2026 posts that use it, so it is still current
# (the real Jul 26 quarter is STALE_FILING below)
FILING = {"text": "Nvidia reported revenue of $96.22 billion for the quarter ended Oct 25, 2026, in its 10-Q filed Nov 20, 2026, "
                  "against $46.74 billion a year earlier.",
          "label": "U.S. Securities and Exchange Commission (EDGAR)",
          "url": "https://www.sec.gov/Archives/edgar/data/1045810/000104581026000075/0001045810-26-000075-index.htm",
          "evidence": "SEC EDGAR Revenues CIK0001045810 10-Q filed 2026-11-20: 2026-07-27 to 2026-10-25 val 96221000000; "
                      "year earlier 2025-04-28 to 2025-07-27 val 46743000000",
          "kind": "filing"}
STALE_FILING = dict(FILING, text="Nvidia filed a 10-Q on Aug 26, 2026 showing revenue of $96.22 billion for the quarter ended Jul 26, 2026, "
                                 "against $46.74 billion a year earlier.",
                    evidence="SEC EDGAR Revenues CIK0001045810 10-Q filed 2026-08-26: 2026-04-27 to 2026-07-26 val 96221000000; "
                             "year earlier 2025-04-28 to 2025-07-27 val 46743000000")
MARKETS = {"dfr": {"value": 2.5, "since": "2026-09-16"},
           "series": {"ust10": [["2026-10-30", 4.75], ["2026-10-31", 4.91], ["2026-11-27", 4.94], ["2026-11-30", 4.93],
                                ["2026-12-02", 4.80]],
                      "brent": [["2026-10-24", 123.1], ["2026-11-24", 91.8]],
                      "gold": [["2026-09-01", 4319.0], ["2026-10-01", 4105.0]]}}


def post(**kw):
    p = {"id": "2026-12-01-1000-1", "created": "2026-12-01T10:00:00+00:00", "status": "web", "topic": "Business",
         "headlines": ["Nvidia creates three compliance roles ahead of Huang's hearing"],
         "dek": "The new posts are a Chief Compliance Officer and a Chief Security Officer.",
         "body": "The roles report to the board.", "company": "Nvidia", "links": ["https://a.example/1"]}
    p.update(kw)
    return p


class Primary(unittest.TestCase):
    def test_filing_row_counts(self):
        c = K.primary(post(context=[FILING], headlines=["Nvidia revenue jumps on data-centre demand"]))
        self.assertEqual((c["type"], c["label"]), ("primary", "From the filing"))
        self.assertTrue(c["url"].startswith("https://www.sec.gov/"))

    def test_filing_of_another_company_does_not(self):
        # enrich matched "Post Office" to Post Holdings' 10-K (2026-12-01-0628-2)
        row = dict(FILING, text="Post Holdings reported revenue of $8.12 billion for the year ended Sep 30, 2026.",
                   evidence="SEC EDGAR Revenues 10-K filed 2026-11-19: 2025-10-01 to 2026-09-30 val 8120000000")
        p = post(headlines=["Police focus Post Office Horizon inquiry on 15 suspects"], dek="", company="Post Office", context=[row])
        self.assertIsNone(K.primary(p))

    def test_market_wrap_takes_no_company_filing(self):
        row = dict(FILING, text="Nasdaq reported revenue of $2.39 billion for the quarter ended Sep 30, 2026.",
                   evidence="SEC EDGAR Revenues 10-Q filed 2026-10-22: 2026-07-01 to 2026-09-30 val 2390000000")
        p = post(headlines=["Nasdaq edges higher at the open as chip stocks lead"], dek="", company="Nasdaq", context=[row])
        self.assertIsNone(K.primary(p))

    def test_row_without_link_does_not(self):
        self.assertIsNone(K.primary(post(context=[dict(FILING, url="")])))


class Data(unittest.TestCase):
    def test_treasury_story_gets_the_reading_and_a_month_before(self):
        p = post(headlines=["Treasury yields end November mixed, flattening the curve"], dek="", created="2026-11-30T21:00:00+00:00")
        c = K.data(p, MARKETS)
        self.assertEqual(c["label"], "BoardRead check")
        # the 2 Dec reading is after the post: never used
        self.assertEqual(c["text"], "The 10-year Treasury yield was 4.93% on 30 Nov 2026, against 4.91% a month earlier.")
        self.assertEqual(c["source"], "US Treasury")

    def test_ecb_story_gets_the_deposit_rate(self):
        c = K.data(post(headlines=["ECB President Lagarde appears before European Parliament committee"], dek=""), MARKETS)
        self.assertIn("2.50% since 16 Sep 2026", c["text"])

    def test_stale_reading_is_not_used(self):
        p = post(headlines=["Oil prices slide as OPEC talks stall"], dek="", created="2026-12-20T10:00:00+00:00")
        self.assertIsNone(K.data(p, MARKETS))

    def test_gold_medal_and_sport_are_not_gold_prices(self):
        self.assertIsNone(K.data(post(headlines=["Norway wins gold in the relay"], dek=""), MARKETS))
        self.assertIsNone(K.data(post(headlines=["Oil prices fall"], dek="", topic="Sport"), MARKETS))


class Archive(unittest.TestCase):
    def earlier(self, **kw):
        q = post(id="2026-11-29-0900-1", created="2026-11-29T09:00:00+00:00", company="Tata Sons", links=["https://b.example/2"],
                 headlines=["Tata Sons board is expected to advance an IPO proposal on November 30"], dek="")
        q.update(kw)
        return q

    def now(self, **kw):
        return post(company="Tata Sons", headlines=["Tata Sons board approves plan to list the company"],
                    dek="The listing proposal goes to shareholders next.", **kw)

    def test_same_thread_counts(self):
        c = K.archive(self.now(), [self.earlier()])
        self.assertEqual(c["text"], "On 29 Nov: Tata Sons board is expected to advance an IPO proposal on November 30.")
        self.assertTrue(c["url"].endswith("/s/2026-11-29-0900-1/"))

    def test_week_count_is_read_from_the_queue(self):
        older = self.earlier(id="2026-11-28-0900-1", created="2026-11-28T09:00:00+00:00", links=["https://c.example/3"],
                             headlines=["Tata Sons shareholders back plans for an initial public offering next year"])
        c = K.archive(self.now(), [older, self.earlier()])
        self.assertTrue(c["text"].startswith("BoardRead's 3rd report on Tata Sons in seven days. On 29 Nov:"))

    def test_same_subject_other_thread_does_not(self):
        q = self.earlier(headlines=["Tata Sons names a new chair for its steel arm"])
        self.assertIsNone(K.archive(self.now(), [q]))

    def test_same_event_held_or_too_recent_does_not(self):
        self.assertIsNone(K.archive(self.now(), [self.earlier(links=["https://a.example/1"])]))
        self.assertIsNone(K.archive(self.now(), [self.earlier(status="held")]))
        self.assertIsNone(K.archive(self.now(), [self.earlier(created="2026-12-01T09:00:00+00:00")]))


class Why(unittest.TestCase):
    def test_line_with_a_new_name_from_the_report_counts(self):
        p = post(headlines=["Kristersson returns as Sweden's prime minister to lead minority government"],
                 dek="Kristersson was re-elected on Monday after a key party switched sides.",
                 body="The government depends on the Sweden Democrats in parliament.",
                 consequence="The Sweden Democrats hold leverage over the government's legislation because it depends on their votes.")
        self.assertEqual(K.why(p)["label"], "Why it matters")

    def test_restatement_does_not(self):
        p = post(headlines=["LVMH names deputy Damien Bertrand CEO of Louis Vuitton"], dek="Bertrand was a deputy before the appointment.",
                 consequence="Louis Vuitton's staff report to a new chief executive during a wider reorganization of the brand.")
        self.assertIsNone(K.why(p))


class Order(unittest.TestCase):
    def test_primary_beats_the_rest(self):
        p = post(context=[FILING], headlines=["Nvidia shares track Treasury yields"])
        self.assertEqual(K.best(p, MARKETS, [])["type"], "primary")

    def test_card_figure_alone_is_not_a_contribution(self):
        self.assertEqual(postcheck.contribution(post(figure="$96bn", contribution=None)), "")

    def test_stored_value_wins_and_a_broken_one_is_none(self):
        self.assertEqual(postcheck.contribution(post(contribution=K.primary(post(context=[FILING], headlines=["Nvidia revenue jumps on data-centre demand"])))), "primary source")
        self.assertEqual(postcheck.contribution(post(contribution={"type": "data", "label": "x", "text": "y"})), "")


class Shown(unittest.TestCase):
    def c(self):
        return K.data(post(headlines=["Treasury yields end November mixed"], dek="", created="2026-11-30T21:00:00+00:00"), MARKETS)

    def test_caption_line(self):
        self.assertEqual(K.line({"contribution": self.c()}), "BoardRead check: The 10-year Treasury yield was 4.93% on 30 Nov 2026, "
                                                             "against 4.91% a month earlier. Source: US Treasury.")

    def test_primary_line_names_its_source(self):
        self.assertTrue(K.line({"contribution": K.primary(post(context=[FILING], headlines=["Nvidia revenue jumps on data-centre demand"]))}).endswith(
            "Source: U.S. Securities and Exchange Commission (EDGAR)."))

    def test_threads_and_bluesky(self):
        p = post(contribution=self.c(), headlines=["Treasury yields end November mixed"], topic="Markets")
        # the Threads text claims the day's reply line in state/threads-reply-line.json: into a scratch state, not the repository's
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        with mock.patch.object(desk, "STATE", Path(tmp.name)), mock.patch.object(desk, "ai_line", return_value=""), \
                mock.patch.object(platforms, "threads_question", return_value=""):
            self.assertIn("BoardRead check: The 10-year", platforms.threads_text(p))
        self.assertTrue(platforms.bluesky_text(p)[0].startswith("BoardRead check: The 10-year"))

    def test_detail_slide_label_without_a_source_line(self):
        story = {"headline": "Treasury yields end November mixed", "dek": "Yields rose.", "topic": "Markets"}
        html = T.detail(story, "Yields rose.", ["Reuters"], so_what=self.c()["text"], label="BoardRead check", source="US Treasury")
        self.assertIn("BoardRead check", html)
        self.assertNotIn("Source:", html)   # the caption names the source (owner, 10 Dec 2026)

    def test_detail_note_prefers_the_contribution(self):
        self.assertEqual(desk.detail_note({"contribution": self.c()})[0], "BoardRead check")
        self.assertEqual(desk.detail_note({"contribution": None, "so_what": "x"})[1], "")


class Gate(unittest.TestCase):
    def p(self, **kw):
        return post(topic="Business", layout="photo", **kw)

    def test_off_lets_a_post_without_one_through(self):
        with mock.patch.dict(desk.CONFIG, {"growth": {**desk.CONFIG["growth"], "require_contribution": False}}):
            self.assertTrue(desk.social_allowed(self.p(contribution=None)))

    def test_on_keeps_a_post_without_one_on_the_site(self):
        with mock.patch.dict(desk.CONFIG, {"growth": {**desk.CONFIG["growth"], "require_contribution": True}}):
            self.assertFalse(desk.social_allowed(self.p(contribution=None)))
            self.assertTrue(desk.social_allowed(self.p(contribution=K.primary(post(context=[FILING], headlines=["Nvidia revenue jumps on data-centre demand"])))))
            # a story format is BoardRead's own work
            self.assertTrue(desk.social_allowed({"kind": "quiz", "topic": "Business"}))

    def test_switch_ships_off(self):
        self.assertIs(desk.CONFIG["growth"].get("require_contribution"), False)


if __name__ == "__main__":
    unittest.main()
