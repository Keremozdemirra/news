"""Stories never repeat an earlier story: the 30 Nov and 3 Dec 2026 "Who is this?" about Jensen Huang, from the records
the desk really wrote (the fields storyrepeat reads, copied from queue/)."""
import unittest
from datetime import datetime, timezone

from aidaily import desk, storyrepeat as SR

NV = "Nvidia"


def post(pid, created, head, person="", company=NV, **kw):
    return {"id": pid, "status": kw.pop("status", "published"), "created": created, "person": person, "company": company,
            "headlines": [head], "urls": kw.pop("urls", [f"https://x/{pid}"]), **kw}


def story(pid, created, refs, status="published", **kw):
    return {"id": pid, "kind": "story", "status": status, "created": created, "refs": refs, "headlines": ["Who is this"], "urls": [],
            "media_id": "m" + pid if status in ("published", "deleted") else "", **kw}


HUANG_30 = post("2026-11-30-0007-1", "2026-11-30T00:08:39+00:00", "Nvidia CEO Jensen Huang is due to testify before Congress this week",
                "Jensen Huang", urls=["https://www.theinformation.com/articles/jensen-huangs-congressional-testimony-dominates-busy-week"])
HUANG_1 = post("2026-12-01-1216-1", "2026-12-01T12:16:23+00:00", "Nvidia's Huang is due before House committees in closed-door sessions",
               "Jensen Huang", urls=["https://www.theguardian.com/us-news/live/2026/dec/01/nvidia-jensen-huang-house-committees"])
HUANG_3 = post("2026-12-03-0127-1", "2026-12-03T01:27:44+00:00", "Jensen Huang jokes on stage at GTC DC after testifying to Congress",
               "Jensen Huang", urls=["https://www.cnbc.com/2026/12/02/jensen-huang-nvidia-gtc.html"], status="web")
ALICE = post("2026-12-03-0300-1", "2026-12-03T03:00:00+00:00", "Filings show 400 Nvidia servers at firms tied to Alice Huang", "Alice Huang")
TRUMP = post("2026-12-03-0400-1", "2026-12-03T04:00:00+00:00", "Trump signs an order on chips", "Donald Trump", company="")
WHOIS_30 = story("2026-11-30-whois", "2026-11-30T11:02:15+00:00", [HUANG_30["id"]], person="Jensen Huang")
LAST12_30 = story("2026-11-30-last12", "2026-11-30T06:56:38+00:00", [HUANG_30["id"], "2026-11-30-0227-1"])


def rows(*items):
    return [(dict(p), None) for p in items]


def at(text):
    return datetime.fromisoformat(text).replace(tzinfo=timezone.utc)


class StoryRepeat(unittest.TestCase):
    def check(self, kind, cand, prior, when, **kw):
        everything = rows(HUANG_30, HUANG_1, HUANG_3, ALICE, TRUMP, *prior)
        by_id = {p["id"]: p for p, _ in everything}
        return SR.repeat_of(SR.index(everything), kind, [by_id[r] for r in cand], at=at(when), **kw)

    def test_the_3_dec_whois_on_jensen_huang_is_a_repeat_of_30_nov(self):
        why = self.check("whois", [HUANG_3["id"]], [WHOIS_30], "2026-12-03T11:01:58", person="Jensen Huang")
        self.assertIn("2026-11-30-whois: same person", why)

    def test_a_different_person_or_a_namesake_is_not(self):
        self.assertEqual(self.check("whois", [ALICE["id"]], [WHOIS_30], "2026-12-03T11:01:58", person="Alice Huang"), "")
        self.assertEqual(self.check("whois", [TRUMP["id"]], [WHOIS_30], "2026-12-03T11:01:58"), "")

    def test_the_person_comes_back_after_the_window(self):
        self.assertEqual(self.check("whois", [HUANG_3["id"]], [WHOIS_30], "2026-12-20T11:00:00", person="Jensen Huang"), "")

    def test_the_same_post_is_a_spotlight_once_and_a_list_frame_keeps_it_for_a_day(self):
        self.assertIn("already showed", self.check("number", [HUANG_30["id"]], [WHOIS_30], "2026-12-20T11:00:00"))
        self.assertIn("in the last 24 hours", self.check("whois", [HUANG_30["id"]], [LAST12_30], "2026-11-30T11:02:15"))
        self.assertEqual(self.check("whois", [HUANG_30["id"]], [LAST12_30], "2026-12-02T11:02:15", person="Jensen Huang"), "")

    def test_the_same_event_under_another_post_is_a_repeat(self):
        # two reports of one event under two links, about the same person: half the headline's words are shared
        again = post("2026-11-30-1214-9", "2026-11-30T12:14:00+00:00", "Jensen Huang is due to testify before Congress this week",
                     "Jensen Huang")
        everything = rows(HUANG_30, again, story("2026-11-30-fill", "2026-11-30T09:00:00+00:00", [HUANG_30["id"]]))
        why = SR.repeat_of(SR.index(everything), "fill", [again], at=at("2026-11-30T13:00:00"))
        self.assertIn("same event", why)
        # the same words about two different people are not
        alice = dict(again, person="Alice Huang", id="2026-11-30-1214-8")
        self.assertEqual(SR.repeat_of(SR.index(everything), "fill", [alice], at=at("2026-11-30T13:00:00")), "")

    def test_a_deleted_story_counts_and_a_held_or_expired_one_does_not(self):
        deleted = story("2026-11-30-whois", "2026-11-30T11:02:15+00:00", [HUANG_30["id"]], status="deleted", person="Jensen Huang")
        self.assertIn("same person", self.check("whois", [HUANG_3["id"]], [deleted], "2026-12-03T11:00:00", person="Jensen Huang"))
        for status in ("held", "expired", "skipped"):
            held = story("2026-11-30-whois", "2026-11-30T11:02:15+00:00", [HUANG_30["id"]], status=status, person="Jensen Huang")
            self.assertEqual(self.check("whois", [HUANG_3["id"]], [held], "2026-12-03T11:00:00", person="Jensen Huang"), "")

    def test_the_answer_frame_is_not_a_repeat_of_its_question(self):
        q = story("2026-12-03-whois", "2026-12-03T11:01:58+00:00", [ALICE["id"]], person="Alice Huang")
        self.assertEqual(self.check("whois", [ALICE["id"]], [q], "2026-12-03T11:02:58", pid="2026-12-03-whois-a",
                                    after="2026-12-03-whois", person="Alice Huang"), "")

    def test_a_story_the_page_took_after_instagram_let_it_expire_counts(self):
        page = story("2026-11-30-whois", "2026-11-30T11:02:15+00:00", [HUANG_30["id"]], status="expired", person="Jensen Huang",
                     fb_story={"id": "fb1", "at": "2026-11-30T11:30:00+00:00"})
        self.assertIn("same person", self.check("whois", [HUANG_3["id"]], [page], "2026-12-03T11:00:00", person="Jensen Huang"))
        unsent = dict(page, fb_story=None)
        self.assertEqual(self.check("whois", [HUANG_3["id"]], [unsent], "2026-12-03T11:00:00", person="Jensen Huang"), "")

    def test_names_match_as_people_do(self):
        for a, b in (("Jensen Huang", "Jen-Hsun Huang"), ("Chuck Schumer", "Charles Schumer"), ("Pablo Hernández de Cos", "Pablo Hernandez de Cos"),
                     ("Huang", "Jensen Huang"), ("Chuck Schumer", "Charles E. Schumer")):
            self.assertTrue(SR.same_person(a, b), (a, b))
        for a, b in (("Alice Huang", "Jensen Huang"), ("Chuck Schumer", "Chuck Grassley"), ("Donald Trump", "Eric Trump")):
            self.assertFalse(SR.same_person(a, b), (a, b))
        sch = post("2026-12-07-0748-3", "2026-12-07T07:48:00+00:00", "Schumer won't run", "Charles Schumer", company="")
        everything = rows(sch, story("2026-12-07-person", "2026-12-07T13:30:00+00:00", [sch["id"]], person="Charles Schumer"))
        other = dict(sch, id="2026-12-08-0100-1", person="Chuck Schumer")
        self.assertIn("same person", SR.repeat_of(SR.index(everything), "whois", [other], at=at("2026-12-08T11:00:00")))

    def test_a_list_row_then_a_whois_on_the_same_person_within_a_day_is_a_repeat(self):
        last12 = story("2026-12-03-last12", "2026-12-03T06:15:00+00:00", [HUANG_3["id"], ALICE["id"]])
        why = self.check("whois", [HUANG_1["id"]], [last12], "2026-12-03T11:00:00", person="Jensen Huang")
        self.assertIn("same person", why)
        self.assertEqual(self.check("whois", [HUANG_1["id"]], [last12], "2026-12-05T11:00:00", person="Jensen Huang"), "")
        # a quiz on a post that names a person, then a person feature on them
        quiz = story("2026-12-03-quiz", "2026-12-03T11:00:00+00:00", [HUANG_3["id"]])
        self.assertIn("same person", self.check("person", [HUANG_1["id"]], [quiz], "2026-12-03T13:30:00", person="Jensen Huang"))

    def test_list_frames_do_not_lead_with_the_same_post_or_share_more_than_two_rows(self):
        a = [HUANG_30["id"], HUANG_1["id"], HUANG_3["id"], ALICE["id"], TRUMP["id"]]
        top5 = story("2026-12-03-top5", "2026-12-03T19:30:00+00:00", a)
        everything = rows(HUANG_30, HUANG_1, HUANG_3, ALICE, TRUMP, top5)
        idx = SR.index(everything)
        now = at("2026-12-03T20:00:00")
        self.assertIn("led with", SR.list_repeat(idx, [a[0], "x1", "x2"], at=now))
        self.assertIn("3 rows in common", SR.list_repeat(idx, ["y", a[1], a[2], a[3]], at=now))
        self.assertEqual(SR.list_repeat(idx, ["y", a[1], a[2], "z"], at=now), "")
        self.assertEqual(SR.list_repeat(idx, [a[0], "x1", "x2"], at=at("2026-12-05T20:00:00")), "")  # a day later
        picked = SR.pick_list(idx, [dict(p) for p, _ in everything[:5]], 3, at=now)
        self.assertNotEqual(picked[0]["id"], a[0])
        self.assertLessEqual(len({p["id"] for p in picked} & set(a)), 2)

    def test_a_record_with_no_timestamp_is_dated_by_its_id_and_never_blocks_for_good(self):
        old = story("2026-11-30-whois", "", [HUANG_30["id"]], person="Jensen Huang")
        old.pop("created")
        self.assertEqual(SR._when(old).date().isoformat(), "2026-11-30")
        recent = self.check("whois", [HUANG_3["id"]], [old], "2026-12-03T11:00:00", person="Jensen Huang")
        self.assertIn("same person", recent)  # dated by its id: 3 days, inside the 14
        self.assertEqual(self.check("whois", [HUANG_3["id"]], [old], "2027-01-20T11:00:00", person="Jensen Huang"), "")
        nameless = dict(old, id="x-y-z-whois")
        self.assertIsNone(SR._when(nameless))
        self.assertEqual(self.check("whois", [HUANG_3["id"]], [nameless], "2026-12-03T11:00:00", person="Jensen Huang"), "")

    def test_a_quiz_whose_answer_a_list_row_printed_is_refused(self):
        """7 Dec 2026: Top 5 row 4 said "NYT says TikTok's $300 million settlement...", then Guess the company asked which company."""
        tiktok = post("2026-12-07-0821-3", "2026-12-07T08:21:00+00:00", "NYT says TikTok's $300 million settlement funded Trump's D.C. projects",
                      company="TikTok")
        rows_ = rows(HUANG_30, tiktok)
        top5 = story("2026-12-07-top5", "2026-12-07T19:30:00+00:00", ["2026-12-07-x1", "2026-12-07-x2", "2026-12-07-x3", tiktok["id"]])
        idx = SR.index(rows_ + [(top5, None)])
        for kind in ("quiz", "fill", "bigger"):
            why = SR.repeat_of(idx, kind, [tiktok], at=at("2026-12-08T09:00:00"))
            self.assertIn("the answer was on screen", why, kind)
        self.assertEqual(SR.repeat_of(idx, "quiz", [tiktok], at=at("2026-12-08T20:00:00")), "")  # a day later
        # the company named in a row, from another post of the same company, is the same giveaway
        other = post("2026-12-07-0900-1", "2026-12-07T09:00:00+00:00", "TikTok sells its US arm", company="TikTok")
        self.assertIn("was named there", SR.repeat_of(idx, "quiz", [other], at=at("2026-12-07T20:00:00")))
        self.assertEqual(SR.repeat_of(idx, "company", [other], at=at("2026-12-07T20:00:00")), "")  # a company file gives nothing away

    def test_the_days_top_story_may_be_a_lower_row_of_a_later_list_but_not_its_lead(self):
        a, b, c, d, e_ = (post(f"2026-12-07-000{i}-1", f"2026-12-07T0{i}:00:00+00:00", f"Story {i}", person=f"Person {i}", company="")
                          for i in range(5))
        last12 = story("2026-12-07-last12", "2026-12-07T06:15:00+00:00", [a["id"], b["id"], c["id"]])
        idx = SR.index(rows(a, b, c, d, e_, last12))
        picked = SR.pick_list(idx, [a, b, c, d, e_], 4, at=at("2026-12-07T16:00:00"))
        self.assertNotEqual(picked[0]["id"], a["id"])
        self.assertIn(a["id"], [p["id"] for p in picked])  # the top story is still in the frame
        self.assertLessEqual(len({p["id"] for p in picked} & {a["id"], b["id"], c["id"]}), 2)

    def test_a_number_about_a_post_a_list_showed_as_a_row_is_refused(self):
        # 7 Dec 08:40: TikTok was row 3 of Last 12 hours and then the Number
        tik = post("2026-12-07-0800-1", "2026-12-07T08:00:00+00:00", "NYT says TikTok's $300 million settlement funded D.C. projects", company="TikTok")
        last12 = story("2026-12-07-last12", "2026-12-07T08:40:00+00:00", ["2026-12-07-0700-1", "2026-12-07-0710-1", tik["id"]])
        everything = rows(tik, last12)
        why = SR.repeat_of(SR.index(everything), "number", [tik], at=at("2026-12-07T08:41:00"))
        self.assertIn("was a row there", why)
        self.assertEqual(SR.repeat_of(SR.index(everything), "number", [tik], at=at("2026-12-08T09:00:00")), "")

    def test_a_post_is_in_at_most_two_stories_a_day_in_every_format_and_row(self):
        a = post("2026-12-07-0100-1", "2026-12-07T01:00:00+00:00", "Schumer will not seek re-election", "Chuck Schumer", company="")
        b = post("2026-12-07-0200-1", "2026-12-07T02:00:00+00:00", "A second post", company="")
        c = post("2026-12-07-0300-1", "2026-12-07T03:00:00+00:00", "A third post", company="")
        s1 = story("2026-12-07-last12", "2026-12-07T08:40:00+00:00", [a["id"], b["id"]])
        s2 = story("2026-12-07-today", "2026-12-07T16:00:00+00:00", [b["id"], a["id"], c["id"]])
        ev = rows(a, b, c, s1, s2)
        idx = SR.index(ev)
        now = at("2026-12-07T19:40:00")
        self.assertEqual(SR.capped(idx, now), {a["id"], b["id"]})
        self.assertIn("already in 2 stories", SR.list_repeat(idx, [a["id"], c["id"]], pid="2026-12-07-top5", at=now))
        self.assertEqual([p["id"] for p in SR.pick_list(idx, [a, b, c], 3, at=now)], [c["id"]])
        self.assertIn("already in 2 stories", SR.repeat_of(idx, "number", [b], at=now))
        self.assertIn(c["id"], SR.capped(SR.index(rows(a, b, c, s1, s2, story("2026-12-07-top5", "2026-12-07T19:40:00+00:00", [c["id"], a["id"]]))), at("2026-12-07T20:00:00")))
        # the answer frame of a question is one story with it, and the day ends
        ans = story("2026-12-07-quiz-a", "2026-12-07T10:00:00+00:00", [c["id"]], after="2026-12-07-quiz")
        self.assertNotIn(c["id"], SR.capped(SR.index(rows(a, b, c, s1, s2, ans)), now))
        self.assertEqual(SR.capped(idx, at("2026-12-08T23:00:00")), set())


    def test_replaying_the_real_queue_blocks_the_two_deleted_stories(self):
        """The records of 30 Nov to 7 Dec as they stand in queue/: every "Who is this?" after the first is refused."""
        import json
        by_id = {}
        for f in desk.QUEUE.glob("*/post.json"):
            p = json.loads(f.read_text())
            by_id[p["id"]] = p
        if "2026-12-03-whois" not in by_id:
            self.skipTest("queue/ no longer holds the 30 Nov to 3 Dec stories")
        everything = [(p, None) for p in by_id.values()]
        idx = SR.index(everything)
        refused = {}
        for s in sorted((p for p in by_id.values() if p.get("kind") == "story" and SR.spotlight_kind(p["id"]) and p.get("refs")),
                        key=lambda p: p["created"]):
            when = at(s["created"][:19])
            why = SR.repeat_of([q for q in idx if q["at"] < when], SR.spotlight_kind(s["id"]), [by_id[r] for r in s["refs"] if r in by_id],
                               pid=s["id"], person=s.get("person", ""), company=s.get("company", ""), after=s.get("after", ""), at=when)
            if why:
                refused[s["id"]] = why
        self.assertIn("same person", refused["2026-12-03-whois"])
        self.assertIn("same person", refused["2026-12-03-whois-a"])
        self.assertNotIn("2026-12-04-person", refused)


if __name__ == "__main__":
    unittest.main()
