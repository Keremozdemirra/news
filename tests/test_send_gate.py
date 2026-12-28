"""Send-time gate parity (WP2, audit 2026-12-02): no platform carries a post whose page the site would hold back, and every hold
reason names the check that failed. Fixtures are the real cases of the audit: 2026-11-30-1028-1 (empty body, went out and its
page answered 404), 2026-12-01-1915-1 and 2133-2 (held by the site, one 09:00 slot from going out), 2026-12-02-0750-1 (Gold
Fields, held as a website-only topic while its report was empty)."""
import json
import os
from datetime import timedelta
import unittest
from unittest import mock

from aidaily import desk, platforms, site
from test_desk import Tmp, story
from test_platforms import SECRETS

WILSON = "Morgan Stanley's Wilson says investors should buy US stocks now"
OPENAI = "OpenAI is on pace to burn $45 billion in cash in 2026, The Information says"
CHARACTER = "Bankrupt Character.AI plans to sell user data for $10M to an unnamed buyer"
GOLD = "Gold Fields raises the cash part of its bid for Northern Star Resources"


def setUpModule():
    gate = mock.patch.dict(desk.CONFIG["growth"], {"qa_gate": False})   # no post here carries a verdict; the gate has tests/test_qa.py
    gate.start()
    unittest.addModuleCleanup(gate.stop)


def stamp(**kw):
    return (desk.now() - timedelta(**kw)).isoformat(timespec="seconds")


def post(head, dek, body, **kw):
    """A built post as the queue stores it, written by the writer's check (`supported`) unless the case says otherwise."""
    p = {"id": "x", "created": stamp(minutes=30), "headlines": [head], "dek": dek, "body": body, "topic": "Business", "score": 9.0,
         "status": "web", "tier": "web", "published": stamp(minutes=20), "so_what": ""}
    p.update(kw)
    p.setdefault("supported", desk.copy.fingerprint(head, dek, body))
    return p


WILSON_POST = post(WILSON, "Strategists see a rally because the Fed is unlikely to raise rates as much as markets expect.", "",
                   id="2026-11-30-1028-1")
OPENAI_POST = post(OPENAI, "OpenAI is spending aggressively to keep pace with rivals such as Anthropic.",
                   "The people familiar say OpenAI is on track to burn $40 billion in cash in 2027.", id="2026-12-01-1915-1")
CHARACTER_POST = post(CHARACTER, "The chatbot company agreed a sale of its customers' records to a buyer that was not identified.",
                      "The company would receive $10 million for the data, the filing says.", id="2026-12-01-2133-2")
GOLD_POST = post(GOLD, "The miner offers more cash and less stock for the Australian gold producer.", "", id="2026-12-02-0750-1",
                 short=True, tier="instagram", status="held")


class Holds(Tmp):
    def test_an_empty_body_is_held_and_named_by_both_checks(self):
        self.assertEqual(desk.site_holds(WILSON_POST), ["empty body"])
        self.assertFalse(desk.social_allowed(WILSON_POST))
        got = list(desk.social_blocks(WILSON_POST))
        self.assertEqual(got, ["copy check: no report under the dek", "site page held back: empty body"])

    def test_a_strong_story_with_a_dek_and_no_report_gets_its_page_and_still_goes_to_no_platform(self):
        """2026-12-08-1251-1 (8.9) and 1625-1 (11.1) sat held "empty body" with a checked dek: the health check called them strong stories
        held with nothing out. The page carries the dek; the copy check keeps every platform off it."""
        strong = post("Strategists see a US stock rally", WILSON_POST["dek"], "", id="strong-1", score=9.7, urls=["https://example.com/a"])
        self.assertEqual(desk.site_holds(strong), [])
        self.assertEqual(site.quarantine([strong, OPENAI_POST])[1], [])  # noqa: E501
        self.assertEqual(list(desk.social_blocks(strong)), ["copy check: no report under the dek"])
        self.assertFalse(desk.social_allowed(strong))

    def test_a_weak_story_or_a_short_dek_with_no_report_stays_held(self):
        weak = dict(WILSON_POST, score=7.0, urls=["https://example.com/a"])
        self.assertEqual(desk.site_holds(weak), ["empty body"])
        self.assertEqual(desk.site_holds(dict(WILSON_POST, score=9.7, urls=["https://example.com/a"], dek="Wilson says buy.")), ["empty body"])
        self.assertEqual(desk.site_holds(dict(WILSON_POST, score=9.7, urls=[], source_urls=[])), ["empty body"])

    def test_the_headline_claims_of_the_site_hold_a_post_on_every_platform(self):
        self.assertEqual(desk.site_holds(CHARACTER_POST), ["headline: headline claims a bankruptcy the dek and report do not state"])
        self.assertFalse(desk.social_allowed(CHARACTER_POST))
        self.assertEqual(site.quarantine([CHARACTER_POST, OPENAI_POST])[1][0]["id"], CHARACTER_POST["id"])

    def test_a_headline_figure_for_another_year_than_the_report_is_not_a_contradiction(self):
        """1915-1: both newsrooms said $45 billion for 2026 (the story's cross-check agrees); the report gives $40 billion for 2027."""
        self.assertEqual(desk.site_holds(OPENAI_POST), [])
        self.assertTrue(desk.social_allowed(OPENAI_POST))
        self.assertEqual([p["id"] for p in site.quarantine([OPENAI_POST, WILSON_POST])[0]], [OPENAI_POST["id"]])

    def test_the_same_year_or_no_year_in_the_report_stays_a_contradiction(self):
        for body in ("The people familiar say OpenAI is on track to burn $40 billion in cash in 2026.",
                     "The people familiar say OpenAI is on track to burn $40 billion in cash.",
                     "It burns $40 billion in 2027. Last year it burned $44 billion in 2026."):
            why = desk.headline_claims(OPENAI, OPENAI_POST["dek"], body, numbers_grounded=True)
            self.assertTrue(any(w.startswith("headline figure 45 billion contradicts") for w in why), body)

    def test_another_year_never_hides_a_contradiction_in_the_headline_year(self):
        """A rival of the headline's own year stays a rival beside one for another year: $44 billion for 2026 against $45 billion."""
        why = desk.headline_claims(OPENAI, OPENAI_POST["dek"], "It burns $40 billion in 2027. This year it burns $44 billion in 2026.",
                                   numbers_grounded=True)
        self.assertEqual(why, ["headline figure 45 billion contradicts the 44 billion the dek and report state"])

    def test_percentages_and_several_years_follow_the_same_rule(self):
        head = "Inflation to hit 4.5% in 2026, the bank says"
        self.assertEqual(desk.figure_conflicts("Inflation to hit 4.5% in, the bank says", "It sees 3.8% in 2027.", head), [])
        self.assertTrue(desk.figure_conflicts("Inflation to hit 4.5% in, the bank says", "It sees 3.8% in 2026.", head))
        multi = "Sales to reach $45 billion in 2026 and 2027"
        self.assertTrue(desk.figure_conflicts("Sales to reach $45 billion in and", "It expects $40 billion in 2027.", multi))
        self.assertEqual(desk.figure_conflicts("Sales to reach $45 billion in", "It expects $40 billion in 2027.", None)[0][:15], "headline figure")

    def test_a_headline_the_page_replaces_is_no_headline_for_a_platform(self):
        p = dict(CHARACTER_POST, cover="Character.AI plans to sell user data for $10M")
        shown, why = site.supported_headline(p)
        self.assertEqual((why, shown.get("headline_shown")), ([], p["cover"]))  # the site shows the cover headline
        self.assertEqual(len(desk.site_holds(p)), 1)
        self.assertIn("another headline", desk.site_holds(p)[0])
        self.assertFalse(desk.social_allowed(p))

    def test_a_correction_that_withdraws_the_article_takes_the_page_off_every_platform(self):
        (desk.HERE / "corrections.json").write_text(json.dumps([{"id": OPENAI_POST["id"], "time": stamp(minutes=1), "withdrawn": True,
                                                                  "wrong": "x", "right": "y"}]))
        self.assertEqual(desk.site_holds(OPENAI_POST), ["withdrawn in corrections.json"])
        self.assertFalse(desk.social_allowed(OPENAI_POST))
        self.assertTrue(desk.social_allowed(dict(OPENAI_POST, id="another")))

    def test_a_missing_or_broken_corrections_file_is_no_withdrawal(self):
        self.assertTrue(desk.social_allowed(OPENAI_POST))
        (desk.HERE / "corrections.json").write_text("{not json")
        self.assertTrue(desk.social_allowed(OPENAI_POST))
        (desk.HERE / "corrections.json").write_text('{"id": "x"}')
        self.assertTrue(desk.social_allowed(OPENAI_POST))

    def test_formats_and_stories_have_no_page_and_no_site_verdict(self):
        for item in ({"kind": "story", "headlines": ["x"], "topic": "Tech"}, {"kind": "data", "headlines": ["x"], "body": ""},
                     {"headline": "A story dict", "topic": "Tech"}, {}, {"id": "no-headline", "body": "", "topic": "Tech"}):
            self.assertEqual(desk.site_holds(item), [], item)
            self.assertTrue(desk.social_allowed(item), item)

    def test_posts_from_before_the_headline_gate_keep_their_old_verdict_but_an_empty_body_never_passes(self):
        old = dict(CHARACTER_POST, created="2026-11-29T10:00:00+00:00")
        self.assertEqual(desk.site_holds(old), [])
        self.assertEqual(desk.site_holds(dict(old, body="")), ["empty body"])

    def test_the_other_blocks_name_themselves(self):
        self.assertEqual(list(desk.social_blocks(dict(OPENAI_POST, withdrawn={"at": "x"}))), ["withdrawn: taken down by the owner"])
        self.assertEqual(list(desk.social_blocks(dict(OPENAI_POST, event_capped=True)))[0][:9], "event cap")
        sport = dict(OPENAI_POST, topic="Sport", score=1)
        self.assertEqual(list(desk.social_blocks(sport)), ["Sport is a website-only topic and may not enter a social queue"])

    def test_every_post_social_allowed_has_a_page_on_the_site(self):
        """The parity the send path rests on: whatever social_allowed lets out, site.quarantine lets in (same checks, one source)."""
        rows = [WILSON_POST, OPENAI_POST, CHARACTER_POST, GOLD_POST,
                dict(OPENAI_POST, id="a", body="The people familiar say OpenAI is on track to burn $40 billion in cash in 2026."),
                dict(OPENAI_POST, id="b", dek=""), dict(OPENAI_POST, id="c", body="{{ body }}"),
                dict(OPENAI_POST, id="d", headlines=[""]), dict(OPENAI_POST, id="e", cover="OpenAI burns cash"),
                dict(CHARACTER_POST, id="f", cover="Character.AI plans to sell user data"),
                post("Apple buys speech startup", "Apple bought the startup.", "The deal was announced on Monday.", id="g")]
        fine = [post("Fine", "A dek here.", "A report sentence here.", id=f"ok{i}") for i in range(6)]  # the build stops only when half fail
        for p in rows:
            ok, held = site.quarantine([p] + fine)
            if desk.social_allowed(p):
                self.assertIn(p["id"], [q["id"] for q in ok], p["id"])
            if desk.site_holds(p) and not p.get("cover"):  # a cover headline the page shows instead is the one stricter case
                self.assertIn(p["id"], [h["id"] for h in held], p["id"])


class Audit(Tmp):
    def test_the_gold_fields_hold_names_the_failed_check_not_the_topic(self):
        """0750-1 was held as "Business is a website-only topic" while its report was empty."""
        got = desk.audit(dict(GOLD_POST, status="queued"))
        self.assertIn("copy check: no report under the dek", got)
        self.assertIn("site page held back: empty body", got)
        self.assertFalse([x for x in got if "website-only topic" in x])

    def test_a_sport_post_is_still_named_by_its_topic(self):
        got = desk.audit(dict(OPENAI_POST, tier="instagram", status="queued", topic="Sport", score=1))
        self.assertIn("Sport is a website-only topic and may not enter a social queue", got)

    def test_a_web_post_is_not_held_by_the_social_checks(self):
        self.assertFalse([x for x in desk.audit(dict(WILSON_POST)) if "copy check" in x or "site page" in x])


class Queue(Tmp):
    def day(self, rows):
        d = self.root / f"out{len(list(self.root.glob('out*')))}"
        (d / "pack").mkdir(parents=True)
        for m, s in rows:
            (d / "pack" / m["file"]).write_bytes(b"x")
        (d / "pack" / "manifest.json").write_text(json.dumps([m for m, _ in rows]))
        (d / "digest.json").write_text(json.dumps({"final": {"top": [s for _, s in rows]}}))
        return d

    def gold(self, i=1, score=9.6):
        m, s = story(i, headline=GOLD)
        m["score"] = s["score"] = score
        s.update(topic="Business", dek="The miner offers more cash and less stock for the Australian gold producer.", linkedin_post="",
                 outlets=["Wall Street Journal", "Bloomberg"])
        return m, s

    def test_a_strong_story_without_a_report_gets_its_page_on_the_web_tier_and_takes_no_slot(self):
        """The batch's probe carries the story's urls, so site.dek_is_report sees what the saved record shows (2026-12-08-2035-4 was held
        "empty body" after the fix landed). The copy check still keeps every platform off it."""
        blocked, ok = self.gold(1, 9.9), story(2)
        ok[0]["score"] = ok[1]["score"] = 9.0
        ok[1]["topic"] = "Tech"
        made = [json.loads(p.read_text()) for p in desk.queue(self.day([blocked, ok]), batch="b", render=False)]
        by = {p["headlines"][0]: p for p in made}
        gold = by[GOLD]
        self.assertEqual((gold["status"], gold["tier"]), ("web", "web"))
        self.assertFalse(gold.get("held"))
        self.assertFalse(gold.get("unrendered"))
        self.assertIn("no report under the dek", gold.get("web_reason", ""))
        self.assertNotIn("publish_after", gold)  # it took no Instagram slot: the next story kept the first one
        self.assertEqual(by[story(2)[0]["headline"]]["tier"], "instagram")

    def test_a_story_whose_page_the_site_would_hold_back_is_held_with_its_real_reason_and_takes_no_slot(self):
        blocked, ok = self.gold(1, 9.9), story(2)
        ok[0]["score"] = ok[1]["score"] = 9.0
        ok[1]["topic"] = "Tech"
        real = desk.site_holds
        with mock.patch.object(desk, "site_holds", side_effect=lambda p: ["empty body"] if p["headlines"][0] == GOLD else real(p)):
            made = [json.loads(p.read_text()) for p in desk.queue(self.day([blocked, ok]), batch="b", render=False)]
        by = {p["headlines"][0]: p for p in made}
        gold = by[GOLD]
        self.assertEqual((gold["status"], gold["tier"]), ("held", "web"))
        self.assertEqual(gold["held"], ["site page held back: empty body"])
        self.assertTrue(gold["unrendered"])
        self.assertFalse([x for x in gold["held"] if "website-only" in x])
        self.assertNotIn("publish_after", gold)
        self.assertEqual(by[story(2)[0]["headline"]]["tier"], "instagram")

    def test_no_card_is_drawn_for_a_post_that_cannot_go_anywhere(self):
        drawn = []
        m, s = self.gold()
        with mock.patch.object(desk, "_card", side_effect=lambda *a, **k: drawn.append("card") or ("photo", [])), \
                mock.patch.object(desk, "ensure_visual", return_value="photo"), mock.patch.object(desk.R, "shoot", side_effect=lambda *a, **k: drawn.append("shot")), \
                mock.patch.object(desk.R, "jpeg", side_effect=lambda *a, **k: drawn.append("jpeg")), mock.patch.object(desk.R, "thumb"), \
                mock.patch.object(desk, "site_holds", return_value=["empty body"]):
            (path,) = desk.queue(self.day([(m, s)]), batch="b", render=True)
        self.assertEqual(drawn, [])
        self.assertEqual(json.loads(path.read_text())["status"], "held")

    def test_a_held_unrendered_post_is_not_queued_again_by_the_reaudit(self):
        m, s = self.gold()
        with mock.patch.object(desk, "site_holds", return_value=["empty body"]):
            (path,) = desk.queue(self.day([(m, s)]), batch="b", render=False)
            self.assertEqual(desk.reaudit_held(), [])  # the page still cannot be built
        self.assertEqual(json.loads(path.read_text())["status"], "held")

    def test_a_post_whose_words_fail_only_the_copy_check_is_not_carried_by_instagram_and_names_the_reason(self):
        # since main's accuracy audit (2 Dec 2026) a body defect such as a lowercase sentence start is held on the site too,
        # so the post is not published; it must still leave the Instagram tier with the real reason
        m, s = story(1)
        m["score"] = s["score"] = 9.9
        s["topic"] = "Tech"
        s["linkedin_post"] = ("The company said the change reaches every customer this week. its rivals have not announced a matching "
                              "plan so far, a decision a court blocked once.\n\nSource: Outlet 1")
        (path,) = desk.queue(self.day([(m, s)]), batch="b", render=False)
        got = json.loads(path.read_text())
        self.assertEqual((got["status"], got["tier"]), ("held", "web"))
        self.assertTrue(got["web_reason"].startswith("copy check: body: sentence opens in lowercase"), got["web_reason"])
        self.assertTrue(got["held"][0].startswith("body: lowercase start"), got["held"])
        self.assertNotIn("unrendered", got)

    def test_a_clean_story_is_queued_for_instagram_as_before(self):
        m, s = story(1)
        m["score"] = s["score"] = 9.9
        s["topic"] = "Tech"
        (path,) = desk.queue(self.day([(m, s)]), batch="b", render=False)
        got = json.loads(path.read_text())
        self.assertEqual((got["status"], got["tier"]), ("queued", "instagram"))
        self.assertNotIn("web_reason", got)


class Sends(Tmp):
    def setUp(self):
        super().setUp()
        for p in (mock.patch.dict(os.environ, SECRETS), mock.patch.dict(desk.CONFIG, {"platforms": {n: True for n in platforms.NAMES},
                                                                                       "lead_when_ig_blocked": False, "facebook_daily_min": 0})):
            p.start()
            self.addCleanup(p.stop)
        self.sent = []

        class Fake:
            def __init__(self, name, sent):
                self.name, self.sent = name, sent

            def post(self, post):
                self.sent.append((self.name, post["id"]))
                return {"id": f"{self.name}-{post['id']}", "url": ""}
        self.fact = {n: (lambda n=n: Fake(n, self.sent)) for n in platforms.NAMES}

    def put(self, p, pid, score=None):
        self.write_post(pid, **{**{k: v for k, v in p.items() if k != "id"}, "score": desk.CONFIG["social_min_score"] + 1 if score is None else score,
                                "urls": [pid]})

    def test_the_web_path_sends_what_the_site_publishes_and_names_what_it_keeps_back(self):
        for p, pid in ((WILSON_POST, "wilson"), (CHARACTER_POST, "character"), (OPENAI_POST, "openai")):
            self.put(p, pid, score=8.9 if pid == "wilson" else None)  # below desk.STRONG_SCORE: a weak story with no report stays held
        with mock.patch("builtins.print") as out:
            desk.web_social(self.fact)
        self.assertEqual({pid for _, pid in self.sent}, {"openai"})
        said = "\n".join(str(c.args[0]) for c in out.call_args_list if c.args)
        self.assertIn("wilson: not sent (web posts): copy check: no report under the dek; site page held back: empty body", said)
        self.assertIn("character: not sent (web posts): site page held back: headline: headline claims a bankruptcy", said)
        self.assertNotIn("openai: not sent", said)

    def test_cross_post_refuses_a_held_back_page_on_every_platform_and_says_why(self):
        self.put(WILSON_POST, "wilson")
        path = desk.QUEUE / "wilson" / "post.json"
        with mock.patch("builtins.print") as out:
            desk.cross_post(json.loads(path.read_text()), path, self.fact)
        self.assertEqual(self.sent, [])
        self.assertIn("not sent (cross-post): copy check", str(out.call_args_list[0].args[0]))

    def test_a_queued_post_the_site_would_hold_is_not_posted_to_instagram_and_named_in_the_log(self):
        from test_desk import FakeIG
        p = self.write_post("wilson", **{**{k: v for k, v in WILSON_POST.items() if k != "id"}, "status": "queued", "tier": "instagram",
                                         "publish_after": stamp(minutes=1), "score": 8.9})
        ig = FakeIG()
        with mock.patch("builtins.print") as out:
            desk.publish(client=ig)
        self.assertEqual(ig.posted, [])
        said = "\n".join(str(c.args[0]) for c in out.call_args_list if c.args)
        self.assertIn("wilson: not sent (Instagram): copy check: no report under the dek; site page held back: empty body", said)
        self.assertEqual(said.count("wilson: not sent (Instagram)"), 1)
        self.assertEqual(json.loads(p.read_text())["status"], "queued")
