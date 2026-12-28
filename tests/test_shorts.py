import json
import shutil
import tempfile
import unittest
from datetime import timedelta
from pathlib import Path
from unittest import mock

from aidaily import cardvideo as CV
from aidaily import desk, platforms, render
from aidaily import shorts as SH
from test_desk import Tmp

CREDIT = "Photo: Jane Roe, CC BY 4.0, via Wikimedia Commons"
GROWTH_ON = {"shorts": True, "shorts_per_day": 2, "shorts_spacing_minutes": 180, "shorts_max_age_hours": 12,
             "shorts_windows": [[0, 24]]}  # the posting windows are tested on their own


def post(**kw):
    p = {"id": "a", "headlines": ["Spain holds snap election, its fifth general vote in over a decade"],
         "dek": "Center-right leader Alberto Núñez Feijóo is bidding to end Pedro Sánchez's eight-year run in power.",
         "body": "Sánchez called the snap vote, arguing his minority government needs broader support.",
         "sources": ["Bloomberg", "France 24"], "topic": "Politics", "photo_file": "Roe.jpg", "credit": CREDIT,
         "coverage": [["Bloomberg", "2026-11-28T06:00:00+00:00"], ["France 24", "2026-11-28T06:20:00+00:00"]]}
    p.update(kw)
    return p


class Content(unittest.TestCase):
    def test_facts_skip_the_headline_repeat_and_long_sentences(self):
        p = post(dek="Spain holds a snap election, its fifth general vote in over a decade.",
                 body="x " * 150 + ". Spain votes on a Sunday for the fifth time since 2015.")
        self.assertEqual(SH.facts(p), ["Spain votes on a Sunday for the fifth time since 2015."])

    def test_beats_stay_well_under_a_minute(self):
        names = [n for n, _ in SH.beats(post())]
        self.assertEqual(names, ["head", "fact0", "fact1", "sources", "end"])
        self.assertLess(sum(d for _, d in SH.beats(post(dek="w " * 60, body="v " * 60))), 40)

    def test_outlets_line(self):
        self.assertEqual(SH.outlets_line(post()), "Bloomberg and France 24")
        self.assertEqual(SH.outlets_line(post(sources=["A", "B", "C"])), "A, B and C")
        self.assertEqual(SH.outlets_line(post(sources=[])), "")


class Metadata(unittest.TestCase):
    def test_resource_matches_the_channel_rules(self):
        with mock.patch.dict(desk.CONFIG, {"site_url": "https://boardread.news"}):
            m = SH.metadata(post(), CREDIT)
        self.assertEqual(m["snippet"]["categoryId"], "25")
        self.assertIs(m["status"]["selfDeclaredMadeForKids"], False)
        self.assertIs(m["status"]["containsSyntheticMedia"], True)  # the conservative disclosure (playbook move 4)
        d = m["snippet"]["description"]
        self.assertIn("https://boardread.news/s/a/", d)
        self.assertIn("Reported by Bloomberg and France 24.", d)
        self.assertIn("CC BY 4.0, via Wikimedia Commons. Edited", d)
        self.assertIn("#Shorts", d)
        self.assertTrue(d.startswith(post()["dek"]))  # the news sentence first, then sources, then the link
        self.assertLess(d.index("Reported by"), d.index("https://boardread.news/s/a/"))
        self.assertNotRegex(m["snippet"]["title"].lower(), r"written by ai|ai[- ]generated")
        # Kerem, 2026-11-27: the description discloses, the title does not
        with mock.patch.dict(desk.CONFIG, {"site_url": "https://boardread.news", "growth": {"shorts_ai_line": True}}):
            d = SH.metadata(post(), CREDIT)["snippet"]["description"]
            self.assertTrue(d.endswith(SH.hashtags(post()) + "\n\nWritten by AI from the sources listed."))  # last, after the hashtags
            self.assertTrue(SH.metadata(post(dek="é" * 6000), CREDIT)["snippet"]["description"].endswith("sources listed."))
        with mock.patch.dict(desk.CONFIG, {"site_url": "https://boardread.news", "growth": {"shorts_ai_line": False}}):
            self.assertNotIn("Written by AI", SH.metadata(post(), CREDIT)["snippet"]["description"])

    def test_title_and_description_limits(self):
        p = post(headlines=["<b>" + "word " * 40 + "</b>"], dek="é" * 6000)
        self.assertLessEqual(len(SH.title(p)), 100)
        self.assertNotIn("<", SH.title(p))
        self.assertFalse(SH.title(p).endswith("…"))  # cut at a word, never an ellipsis (E065)
        self.assertLessEqual(len(SH.title(p)), SH.TITLE_TARGET)
        self.assertLessEqual(len(SH.description(p, CREDIT).encode("utf-8")), 5000)


class RateDate(unittest.TestCase):
    def test_a_rate_not_yet_in_force_is_not_called_unchanged(self):
        from datetime import date
        m = {"dfr": {"value": 2.75, "since": "2026-12-23"}, "series": {}}
        row = lambda day: next(r for r in desk._close_rows(m, day)[2] if r[0] == "ECB deposit rate")
        self.assertEqual(row(date(2026, 12, 18))[2:], ("set", "from 23 Dec"))
        self.assertEqual(row(date(2026, 12, 23))[2:], ("set", "today"))
        self.assertEqual(row(date(2026, 12, 28))[2:], ("unchanged", "since 23 Dec"))


class TitleGate(unittest.TestCase):
    """2026-11-30: a named subject and what happened, 31 to 58 characters, cut at a word; the claim when it fits."""

    def test_the_gate(self):
        self.assertEqual(SH.title_problems("Thailand bans chemical exports to Myanmar mines"), [])
        self.assertTrue(SH.title_problems("29 seats go unopposed in the state election"))  # a number alone names no one
        self.assertTrue(SH.title_problems("Nvidia stock CRASHES after the chip ban news"))  # shouting
        self.assertEqual(SH.title_problems("TSMC lifts its forecast on AI chip demand"), [])
        self.assertTrue(SH.title_problems("Oil falls"))  # too short
        self.assertTrue(SH.title_problems("Thailand bans chemical exports to Myanmar and"))  # cut mid-phrase
        self.assertTrue(SH.title_problems("Thailand bans chemical exports to Myanmar mines…"))
        self.assertTrue(SH.title_problems("x" * 70))

    def test_a_long_headline_gives_its_card_headline_or_itself_never_a_stump(self):
        long = "US Senate rejects bid to block Trump's nuclear deal with Saudi Arabia"
        cover = "US Senate rejects bid to block Saudi nuclear deal"
        self.assertEqual(SH.title(post(headlines=[long], cover=cover)), cover)
        self.assertEqual(SH.title(post(headlines=[long], cover="")), long)  # "US Senate rejects bid" stopped the Shorts of 9 Dec 2026
        states = "AI attacks hit at least 17 states' unemployment systems, US official says"
        self.assertEqual(SH.title(post(headlines=[states], cover="")), states)
        for p in (post(headlines=[long], cover=""), post(headlines=[states], cover="")):
            self.assertTrue(SH.short_title(p))

    def test_a_short_whole_headline_is_a_title_and_a_cut_never_ends_on_a_span(self):
        self.assertEqual(SH.short_title(post(headlines=["Audi plans to cut 12,500 jobs"])), "Audi plans to cut 12,500 jobs")
        h = "South Korea approves abortion pill seven years after court struck down ban"
        self.assertEqual(SH.title(post(headlines=[h], cover="")), h)

    def test_a_card_headline_that_names_someone_else_is_not_the_title(self):
        h = "Judd Trump beats Wu Yize 10-6 to win a third UK Championship title in York"
        self.assertNotEqual(SH.title(post(headlines=[h], cover="Trump beats Wu Yize 10-6 for third UK title")), "Trump beats Wu Yize 10-6 for third UK title")

    def test_the_title_repeats_the_claim_when_it_passes(self):
        p = post(headlines=["Spain holds snap election, its fifth general vote in over a decade, after budget defeat"])
        self.assertEqual(SH.short_title(p, "Spain holds its fifth general vote in a decade"), "Spain holds its fifth general vote in a decade")
        self.assertLessEqual(len(SH.title(p)), 50)
        self.assertEqual(SH.short_title(p, "Spain votes"), SH.title(p))  # a claim that fails the gate gives way


class Original(unittest.TestCase):
    """Every Short carries something of our own; tech, AI and policy stories with a business consequence go first."""

    def test_a_figure_against_its_baseline_or_two_figures_or_enrich_facts(self):
        self.assertTrue(SH.original(post(dek="Inflation slowed to 2.9% from 3.4% in October.", body="")))
        self.assertTrue(SH.original(post(dek="Revenue rose to $4 billion and profit to $1 billion.", body="")))
        self.assertTrue(SH.original(post(dek="Nothing numeric.", body="", context=[{"text": "x"}])))
        self.assertFalse(SH.original(post(headlines=["Spain holds snap election"], dek="Sánchez called the vote.", body="He wants support.")))

    def test_a_short_needs_what_it_means(self):
        # E063: the checked so_what line, unless the switch is off
        self.assertTrue(SH.has_consequence(post(consequence="Customers pay more for bottled water.")))
        self.assertFalse(SH.has_consequence(post(so_what="")))

    def test_recognisable_leads_and_money_effects_rank_up(self):
        self.assertEqual(SH.recognised(post(headlines=["Nvidia lifts forecast on AI demand"], person="")), 2)
        self.assertEqual(SH.recognised(post(headlines=["Trump says tariffs will rise"], person="Donald Trump")), 2)
        self.assertEqual(SH.recognised(post(headlines=["Small lender raises capital"], person="")), 0)
        self.assertTrue(SH.EFFECT.search("Customers pay more for bottled water."))
        self.assertTrue(SH.PERSONNEL.search("Acme appoints new chief executive"))

    def test_the_lane_weighting(self):
        self.assertTrue(SH.favoured(post(topic="AI", headlines=["OpenAI cuts prices for its API"], dek="")))
        self.assertFalse(SH.favoured(post(topic="Politics", headlines=["Spain holds snap election"], dek="")))
        # 13 Dec 2026 retention: a change of power or a breach holds viewers
        self.assertTrue(SH.favoured(post(topic="World", headlines=["Eisenkot becomes Israel's PM after 58-52 vote"], dek="")))
        self.assertTrue(SH.favoured(post(topic="Tech", headlines=["Hackers breach US Air Force's cloud"], dek="")))
        self.assertFalse(SH.favoured(post(topic="World", headlines=["Japan's cherry blossom season starts early"], dek="")))


class Choice(Tmp):
    def setUp(self):
        super().setUp()
        g = dict(desk.CONFIG.get("growth", {}), **GROWTH_ON)
        p = mock.patch.dict(desk.CONFIG, {"growth": g, "social_min_score": 8.8})
        p.start()
        self.addCleanup(p.stop)

    def good(self, pid="a", **kw):
        base = dict(post(id=pid), status="web", score=9.1, published=desk.now().isoformat())
        base.update(kw)
        return self.write_post(pid, **base)

    def test_due_only_with_the_switch_and_a_candidate(self):
        self.assertEqual(SH.due(), (False, "no candidate"))
        self.good()
        self.assertEqual(SH.due(), (True, ""))
        with mock.patch.dict(desk.CONFIG["growth"], {"shorts": False}):
            self.assertEqual(SH.due(), (False, "switch off"))

    def test_a_big_fresh_story_skips_the_window_and_the_spacing(self):
        """Owner, 11 Dec 2026: an important story goes now, not at the next window."""
        self.good()
        with mock.patch.object(SH, "in_window", return_value=False):
            with mock.patch.object(SH, "urgent", return_value=False):
                self.assertEqual(SH.due(), (False, "outside the posting windows"))
            with mock.patch.object(SH, "urgent", return_value=True):
                self.assertEqual(SH.due(), (True, ""))

    def test_a_newer_bigger_story_on_the_same_subject_replaces_the_older(self):
        from datetime import timedelta
        self.good("old", headlines=["Trump says Cuba is building more drones and missiles"], score=9.0, person="Donald Trump",
                  published=(desk.now() - timedelta(hours=3)).isoformat())
        self.assertEqual([p["id"] for p in SH.candidates()], ["old"])
        self.good("new", headlines=["Trump says US launched precision strike on military sites in Cuba"], score=10.9, photo_file="", person="Donald Trump",
                  published=(desk.now() - timedelta(hours=1)).isoformat())
        self.assertNotIn("old", [p["id"] for p in SH.candidates()])

    def test_a_title_keeps_who_said_it_and_when(self):
        whole = "Netanyahu says he ordered Iran strike before Eisenkot took office"
        self.assertEqual(SH.title({"headlines": [whole]}), whole)
        self.assertTrue(SH.drops_meaning("Nvidia hid a second affair", "Nvidia hid a second affair, NYT says"))
        self.assertFalse(SH.drops_meaning("Pentagon releases cyber strategy", "Pentagon releases cyber strategy to embed contractors"))

    def test_the_company_of_the_story_is_never_its_place(self):
        from aidaily import autoshort as AS
        with mock.patch.object(AS, "place_coords", side_effect=lambda n: (3.5, -73.0, n)):
            line = ["The court ruled against Meta over its cameras."]
            self.assertIsNone(AS.map_for({"company": "Meta", "orgs": []}, line))
            self.assertIsNone(AS.map_for({"company": "Meta Platforms", "orgs": []}, line))
            self.assertEqual(AS.map_for({"orgs": ["Iran Air"]}, ["Flights to Iran stopped."])[2], "Iran")
            self.assertEqual(AS.map_for({"company": "Acme"}, ["Soldiers entered Havana overnight."])[2], "Havana")

    def test_a_quiet_day_lowers_the_bar_and_a_recent_short_restores_it(self):
        from datetime import timedelta
        g = dict(desk.CONFIG["growth"], shorts_quiet_hours=10, shorts_quiet_floor=8.4, shorts_quiet_age_hours=18)
        with mock.patch.dict(desk.CONFIG, {"growth": g}):
            for hours, bar, age in ((36, 8.4, 18), (3, 8.8, 12)):
                st = {"attempted": {"x": {"at": (desk.now() - timedelta(hours=hours)).isoformat()}}}
                self.assertEqual((SH.score_floor(st), SH.max_age(st)), (bar, age))
            self.assertEqual(SH.score_floor({"attempted": {}}), 8.8)

    def test_a_government_strategy_is_not_personnel_news(self):
        self.assertFalse(SH.personnel({"headlines": ["Pentagon releases cyber strategy"], "topic": "Politics"}))
        self.assertTrue(SH.personnel({"headlines": ["Acme presents new strategy"], "topic": "Business"}))
        self.assertTrue(SH.personnel({"headlines": ["Minister resigns over strategy"], "topic": "Politics"}))

    def test_candidates_follow_the_social_bar_and_licence(self):
        self.good("ok")
        self.good("sa", credit="Photo: X, CC BY-SA 4.0, via Wikimedia Commons", headlines=["Other one"])
        self.good("sport", topic="Sport", headlines=["Match won"])
        self.good("low", score=7.0, headlines=["Low score"])
        self.good("old", published=(desk.now() - timedelta(hours=20)).isoformat(), headlines=["Old story"])
        self.good("queued", status="queued", headlines=["Not on the site yet"])
        self.good("nofacts", dek="", body="", headlines=["No facts"])
        self.assertEqual([p["id"] for p in SH.candidates()], ["ok"])

    def test_a_story_is_never_uploaded_twice(self):
        self.good("a")
        self.good("b", headlines=post()["headlines"])  # the same story queued again under a new id
        SH._save({"attempted": {"a": {"at": (desk.now() - timedelta(days=1)).isoformat(), "headline": post()["headlines"][0]}}})
        self.assertEqual(SH.candidates(), [])

    def test_cap_and_spacing(self):
        self.good("c", headlines=["Fresh story"])
        SH._save({"attempted": {"x": {"at": (desk.now() - timedelta(minutes=30)).isoformat(), "headline": "x"}}})
        self.assertEqual(SH.due(), (False, "spacing"))
        SH._save({"attempted": {k: {"at": desk.now().replace(hour=0, minute=1).isoformat(), "headline": k} for k in "xy"}})
        self.assertEqual(SH.due(), (False, "daily cap reached"))
        with mock.patch.dict(desk.CONFIG["growth"], {"shorts_per_day": 500}):
            self.assertEqual(SH.per_day(), SH.HARD_CAP)


class Fake:
    """Answers YouTube's token and upload calls from a script; records each one."""

    def __init__(self, put=None, token=200):
        self.calls, self.put, self.token = [], list(put or [(200, {}, b'{"id": "vid1"}')]), token

    def __call__(self, method, url, headers=None, body=None, timeout=0):
        self.calls.append((method, url, dict(headers or {}), body))
        if url == SH.TOKEN_URL:
            return (self.token, {}, b'{"access_token": "at"}' if self.token == 200 else b'{"error": "invalid_grant"}')
        if method == "POST":
            return 200, {"Location": "https://upload/session/1"}, b""
        r = self.put.pop(0)
        if isinstance(r, Exception):
            raise r
        return r


ENV = {"YT_CLIENT_ID": "id", "YT_CLIENT_SECRET": "secret-abc", "YT_REFRESH_TOKEN": "refresh-xyz"}


class Upload(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.mp4 = Path(self.tmp.name) / "s.mp4"
        self.mp4.write_bytes(b"x" * 300)

    def test_token_needs_all_three_secrets_and_never_echoes_them(self):
        with self.assertRaises(platforms.Missing):
            SH.access_token(Fake(), env={"YT_CLIENT_ID": "id"})
        f = Fake()
        self.assertEqual(SH.access_token(f, env=ENV), "at")
        self.assertIn(b"grant_type=refresh_token", f.calls[0][3])
        with self.assertRaises(SH.Rejected) as e:
            SH.access_token(Fake(token=400), env=ENV)
        self.assertNotIn("refresh-xyz", str(e.exception))
        self.assertNotIn("secret-abc", str(e.exception))
        self.assertIn("invalid_grant", str(e.exception))

    def test_resumable_session_then_bytes(self):
        f = Fake()
        self.assertEqual(SH.upload(self.mp4, {"snippet": {}}, "at", f), "vid1")
        method, url, h, body = f.calls[0]
        self.assertIn("uploadType=resumable", url)
        self.assertIn("part=snippet%2Cstatus", url)
        self.assertEqual(h["X-Upload-Content-Length"], "300")
        self.assertEqual(h["Authorization"], "Bearer at")
        self.assertEqual(f.calls[1][3], b"x" * 300)

    def test_a_broken_transfer_resumes_where_it_stopped(self):
        f = Fake(put=[OSError("reset"), (308, {"Range": "bytes=0-99"}, b""), (200, {}, b'{"id": "vid2"}')])
        self.assertEqual(SH.upload(self.mp4, {}, "at", f), "vid2")
        last = f.calls[-1]
        self.assertEqual(last[2]["Content-Range"], "bytes 100-299/300")
        self.assertEqual(len(last[3]), 200)

    def test_a_refusal_is_not_retried(self):
        f = Fake(put=[(403, {}, b'{"error": {"errors": [{"reason": "quotaExceeded"}]}}')])
        with self.assertRaises(SH.Rejected) as e:
            SH.upload(self.mp4, {}, "at", f)
        self.assertIn("quotaExceeded", str(e.exception))
        self.assertEqual(sum(1 for c in f.calls if c[0] == "PUT"), 1)


REAL_GATE = SH.qa_gate


class Run(Choice):
    def setUp(self):
        super().setUp()
        from aidaily import videogate
        gate = mock.patch.object(videogate, "check", return_value=[])  # the renders here write three bytes, not video: the gate has tests/test_videogate.py
        gate.start()
        self.addCleanup(gate.stop)
        self.enterContext(mock.patch.object(SH, "qa_gate", return_value=""))   # no frames in three bytes either: tests/test_qa.py

    def judged(self, verdicts):
        """Runs of the real path (autoshort's registry, shared file, qa_gate), the judge answering from `verdicts`. Returns (ids, builds)."""
        from aidaily import autoshort as AS, cardvideo as CV, qa
        self.good()
        builds, answers = [], iter(verdicts)

        def make(p, out, **kw):
            builds.append(p["id"])
            Path(out).write_bytes(b"mp4")
            (desk.MEDIA / "built").mkdir(parents=True, exist_ok=True)
            (desk.MEDIA / "built" / "a.mp4").write_bytes(b"mp4")
            AS.register(p["id"], "built/a.mp4", {"credit": CREDIT}, lane="short")
            return Path(out), CREDIT
        ids = []
        with mock.patch.dict("os.environ", ENV), mock.patch.object(SH, "qa_gate", REAL_GATE), \
                mock.patch.object(AS, "build", side_effect=make), \
                mock.patch.object(CV, "audit_file", return_value=[]), mock.patch.object(SH, "_check_report_clip"), \
                mock.patch.object(qa, "enabled", return_value=True), mock.patch.object(qa, "dry", return_value=False), \
                mock.patch.object(qa, "video_frames", return_value=[]), mock.patch.object(qa, "commons_categories", return_value=[]), \
                mock.patch.object(qa, "gate_files", side_effect=lambda *a, **k: next(answers)):
            for _ in verdicts:
                SH.QA_FAILS.update(n=0, errors=5)   # errors=5: a judge that is down would let any other Short go up
                ids.append(SH.run(Fake()))
        return ids, builds

    MAP = {"code": "wrong_subject", "detail": "The map labelled 'THE PLACE Meta' puts its dot in Colombia, but the court is Dutch."}

    def test_a_story_the_judge_refused_is_out_of_both_lanes_for_a_day(self):
        from datetime import timedelta
        from aidaily import autoshort as AS, trialreel as TR
        ids, builds = self.judged([{"verdict": "fail", "reasons": [self.MAP]}, {"verdict": "pass", "reasons": []}])
        self.assertEqual((ids, builds), ([None, None], ["a"]))   # no second build, though the judge would have passed it
        self.assertIsNone(AS.shared("a"))
        self.assertEqual(SH.candidates(), [])
        self.assertEqual([p["id"] for p in TR.candidates({"reels": []}, desk.now())], [])
        with mock.patch.object(desk, "now", return_value=desk.now() + timedelta(hours=25)):
            self.assertEqual(AS.refused("a"), "")

    def test_no_picture_because_the_time_ran_out_does_not_cost_the_story_its_day(self):
        from aidaily import entities as E
        self.good()

        def late(p, out, **kw):
            raise SH.PostRefused("no photo or footage of the story: no Short")
        with mock.patch.dict("os.environ", ENV), mock.patch.dict(E.CLOCK, {"spent": E.PHOTO_SECONDS}):
            self.assertIsNone(SH.run(Fake(), render=late))
        self.assertFalse(SH._state().get("refused"))
        with mock.patch.dict("os.environ", ENV):
            self.assertIsNone(SH.run(Fake(), render=late))
        self.assertIn("a", next(iter(SH._state()["refused"].values())))

    def render(self, p, out, **kw):
        Path(out).write_bytes(b"mp4")
        return Path(out), CREDIT

    def test_marked_before_upload_and_recorded_after(self):
        self.good()
        with mock.patch.dict("os.environ", ENV), mock.patch.object(CV, "audit_file", return_value=[]):
            self.assertEqual(SH.run(Fake(), render=self.render), "vid1")
        rec = SH._state()["attempted"]["a"]
        self.assertEqual(rec["url"], "https://youtube.com/shorts/vid1")
        self.assertEqual(SH.due(), (False, "spacing"))

    def test_a_video_the_gate_refuses_is_set_aside_and_never_uploaded(self):
        from aidaily import videogate
        self.good()
        with mock.patch.dict("os.environ", ENV), mock.patch.object(CV, "audit_file", return_value=[]), \
                mock.patch.object(videogate, "check", return_value=["one picture holds 20.0 s"]):
            self.assertIsNone(SH.run(Fake(), render=self.render))
        self.assertIn("a", SH._state()["refused"][f"{desk.now():%Y-%m-%d}"])     # set aside for today, the run did not stop
        self.assertNotIn("attempted", SH._state())                                # nothing was marked or uploaded

    def test_no_new_story_is_started_once_the_run_has_spent_its_time(self):
        # 14 Dec 2026: refused stories tried one after another took the step to 14 minutes and the publish job was cut before Commit
        for i, score in enumerate((12.0, 11.0)):
            self.good(f"p{i}", headlines=[f"Distinct headline number {i} about a different event"], score=score)
        built = []

        def render(p, out, **kw):
            built.append(p["id"])
            raise SH.PostRefused("no photo or footage of the story: no Short")
        clock = iter([0.0] + [SH.NEXT_TRY_WITHIN + 1.0] * 50)
        with mock.patch.dict("os.environ", ENV), mock.patch.object(CV, "audit_file", return_value=[]), \
                mock.patch.object(SH, "plain_ok", return_value=True), mock.patch.object(SH.time, "monotonic", lambda: next(clock)):
            self.assertIsNone(SH.run(Fake(), render=render))
        self.assertEqual(built, ["p0"])

    def test_failed_upload_is_never_retried(self):
        self.good()
        f = Fake(put=[(400, {}, b'{"error": {"message": "bad"}}')])
        with mock.patch.dict("os.environ", ENV), mock.patch.object(CV, "audit_file", return_value=[]):
            self.assertIsNone(SH.run(f, render=self.render))
        self.assertIn("bad", SH._state()["attempted"]["a"]["error"])
        self.assertEqual(SH.candidates(), [])

    def test_stories_without_a_fitting_photo_do_not_block_the_structure(self):
        # 30 Nov: three such refusals in the day's first 20 minutes blocked "story" until midnight; the afternoon's
        # good stories were never tried and every run logged "no candidate"
        for i, score in enumerate((12.0, 11.0, 10.0, 9.5)):
            self.good(f"p{i}", headlines=[f"Distinct headline number {i} about a different event"], score=score)
        refuse = {"p0", "p1", "p2"}
        built = []

        def render(p, out, **kw):
            if p["id"] in refuse:
                raise SH.PostRefused("no photo or footage of the story: no Short")
            built.append(p["id"])
            Path(out).write_bytes(b"mp4")
            return Path(out), CREDIT
        with mock.patch.dict("os.environ", ENV), mock.patch.object(CV, "audit_file", return_value=[]), \
                mock.patch.object(SH, "plain_ok", return_value=True):
            for _ in range(3):
                self.assertIsNone(SH.run(Fake(), render=render))
            st = SH._state()
            self.assertFalse(SH.structure_blocked(st, "story"))
            self.assertEqual(sorted(st["refused"][f"{desk.now():%Y-%m-%d}"]), ["p0", "p1", "p2"])
            self.assertEqual(st.get("failures", {}), {})
            self.assertEqual(SH.run(Fake(), render=render), "vid1")
        self.assertEqual(built, ["p3"])

    def test_no_secrets_no_attempt(self):
        self.good()
        with mock.patch.dict("os.environ", {k: "" for k in ENV}):
            self.assertIsNone(SH.run(Fake(), render=self.render))
        self.assertEqual(SH._state().get("attempted", {}), {})

    def test_a_video_off_spec_is_not_uploaded(self):
        self.good()
        f = Fake()
        with mock.patch.dict("os.environ", ENV), mock.patch.object(CV, "audit_file", return_value=["frame rate 25/1"]):
            self.assertIsNone(SH.run(f, render=self.render))
        self.assertFalse(any(c[0] == "PUT" for c in f.calls))
        failures = SH._state()["failures"][f"{desk.now():%Y-%m-%d}"]
        self.assertEqual(sum(failures.values()), len(failures))  # each structure tried once, none uploaded


HAVE_TOOLS = shutil.which("ffmpeg") and (Path(render.CHROME).exists() if render.CHROME.startswith("/") else shutil.which(render.CHROME))


class Render(Tmp):
    def test_youtube_no_short_without_a_photo_or_footage(self):
        d = desk.MEDIA / "a"
        d.mkdir(parents=True)
        (d / "photo.jpg").write_bytes(b"x")
        # The photo guard is under test, not ffmpeg: CI runners have no ffmpeg, so pretend it is there.
        with mock.patch.object(CV, "photo_fits", return_value=False), mock.patch.object(CV, "build_sequence") as bs, \
                mock.patch.object(SH.shutil, "which", return_value="/usr/bin/ffmpeg"):
            with self.assertRaisesRegex(ValueError, "no photo or footage"):
                SH.build(post(), Path(self.tmp.name) / "s.mp4", fetch=False, narrate=False)
        bs.assert_not_called()


    @unittest.skipUnless(HAVE_TOOLS, "needs ffmpeg and Chrome")
    def test_render_passes_the_vertical_spec(self):
        d = desk.MEDIA / "a"
        d.mkdir(parents=True)
        render.subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i", "testsrc2=s=1600x1200",
                               "-frames:v", "1", str(d / "photo.jpg")], check=True)
        info = {}
        with mock.patch.object(CV, "photo_fits", return_value=True):
            out, credit = SH.build(post(), Path(self.tmp.name) / "s.mp4", fetch=False, info=info, narrate=False)
        from aidaily import shortforms as SF
        self.assertGreaterEqual(info["seconds"], SF.MIN_SECONDS)
        self.assertEqual(credit, CREDIT)
        self.assertEqual(CV.audit_file(out, "reel"), [])


class Windows(unittest.TestCase):
    def test_europe_and_america_evenings(self):
        from datetime import datetime, timezone
        at = lambda h: datetime(2026, 11, 28, h, 10, tzinfo=timezone.utc)  # noqa: E731
        with mock.patch.dict(desk.CONFIG, {"growth": {}}):
            self.assertEqual([h for h in range(24) if SH.in_window(at(h))], [0, 16, 17, 18, 22, 23])

    def test_long_titles_drop_the_context_or_stay_whole(self):
        self.assertEqual(SH.title(post(headlines=["Spain heads to early election Sunday as housing and immigration dominate debate"])),
                         "Spain heads to early election Sunday")
        self.assertEqual(SH.title(post(headlines=["South Korean banks' net profit rises 2.1% to 21.5 trillion won"])),
                         "South Korean banks' net profit rises 2.1% to 21.5 trillion won")  # no clean break: the whole headline
        self.assertEqual(SH.title(post(headlines=["India finds second unsafe Bisleri water sample, this time with bacteria"])),
                         "India finds second unsafe Bisleri water sample")
        self.assertEqual(SH.title(post(headlines=["Hamas says Izzeldeen al-Hayya, son of its chief, survived Israeli strike"])),
                         "Hamas says Izzeldeen al-Hayya survived Israeli strike")


class OutletsLine(unittest.TestCase):
    def test_more_than_four_names_say_how_many_more(self):
        # ZbncuosURdw (2026-11-30): the meta line said 6 newsrooms, the source card and description named 4
        six = {"sources": ["Al Jazeera", "The Verge", "CNBC", "Bloomberg", "Reuters", "WSJ"]}
        self.assertEqual(SH.outlets_line(six), "Al Jazeera, The Verge, CNBC, Bloomberg and 2 more")
        self.assertEqual(SH.outlets_line({"sources": ["A", "B", "C", "D"]}), "A, B, C and D")
        self.assertEqual(SH.outlets_line({"sources": ["A"]}), "A")
        self.assertEqual(SH.outlets_line({}), "")


class Playlist(unittest.TestCase):
    """Owner, 12 Dec 2026: every upload field filled by the uploader, playlists too."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.p = mock.patch.object(desk, "STATE", self.tmp)
        self.p.start()

    def tearDown(self):
        self.p.stop()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_the_first_short_makes_the_playlist_the_next_reuses_it(self):
        calls = []

        def http(method, url, headers=None, body=None, timeout=0):
            calls.append(url)
            return 200, {}, json.dumps({"id": "PL1" if "playlists?" in url else "item"}).encode()
        self.assertEqual(SH.add_to_playlist("v1", "BoardRead · Markets", "t", http), "PL1")
        self.assertEqual(SH.add_to_playlist("v2", "BoardRead · Markets", "t", http), "PL1")
        self.assertEqual(sum("playlists?" in u for u in calls), 1)
        self.assertEqual(sum("playlistItems" in u for u in calls), 2)

    def test_an_upload_only_token_leaves_the_upload_standing(self):
        got = SH.add_to_playlist("v1", "BoardRead · Markets", "t", lambda *a, **k: (403, {}, b'{"error": {"message": "insufficient"}}'))
        self.assertTrue(got.startswith("not added"))

    def test_names(self):
        self.assertEqual(SH.playlist_name({"topic": "Markets", "headlines": ["Oil falls"]}, {"structure": "story"}), "BoardRead · Markets")
        self.assertEqual(SH.playlist_name(None, {"structure": "brief"}), "BoardRead · Daily brief")


class Tags(unittest.TestCase):
    def test_topic_tags_from_the_story_each_once_within_youtube_s_limits(self):
        """Owner, 12 Dec 2026: 8 to 12 topic tags, filled by the uploader."""
        post = {"person": "Narendra Modi", "company": "", "venue": "Toronto", "orgs": ["Canada", "India", "canada"],
                "topic": "Politics", "headlines": ["Modi arrives in Toronto"]}
        got = SH.tags(post)
        self.assertEqual(got[:5], ["Narendra Modi", "Toronto", "Canada", "India", "Politics"])
        self.assertTrue(8 <= len(got) <= SH.TAGS_MAX)
        self.assertEqual(len({t.lower() for t in got}), len(got))
        self.assertLessEqual(sum(len(t) + (2 if " " in t else 0) + 1 for t in got), 500)


class FootageFirst(unittest.TestCase):
    """Kerem, 13 Dec 2026: a story with footage of its own event goes ahead of a higher-ranked one without."""

    def setUp(self):
        SH._CLIPS.clear()
        p = mock.patch("aidaily.videodesk.load_picks", return_value={})
        p.start()
        self.addCleanup(p.stop)

    def test_a_desk_confirmed_story_has_an_event_clip_without_a_search(self):
        with mock.patch.dict("os.environ", {"SHORTS_FOOTAGE_FIRST": "1"}), mock.patch("aidaily.videodesk.pick", return_value={"id": "c"}), \
                mock.patch("aidaily.broll.discover") as d:
            self.assertTrue(SH.event_clip({"id": "a", "headlines": ["x"]}))
            d.assert_not_called()

    def test_a_desk_confirmed_story_without_a_photo_is_a_candidate_even_when_old(self):
        from datetime import datetime, timedelta, timezone
        now = datetime(2026, 12, 13, 19, 0, tzinfo=timezone.utc)
        post = {"id": "p1", "status": "web", "headlines": ["Canada and India agree to cut tariffs"], "score": 9, "photo_file": "", "credit": "",
                "published": (now - timedelta(hours=17)).isoformat()}
        blocked = lambda p: iter(["no visual: the cover shows no picture"])  # noqa: E731
        for picks, want in (({"p1": {"id": "c"}}, ["p1"]), ({}, [])):
            with mock.patch.object(SH.desk, "posts", return_value=[(post, None)]), mock.patch.object(SH, "_state", return_value={}), \
                    mock.patch.object(SH.desk, "now", return_value=now), mock.patch.object(SH.desk, "social_blocks", side_effect=blocked), \
                    mock.patch.object(SH, "facts", return_value=["A fact."]), mock.patch("aidaily.videodesk.load_picks", return_value=picks), \
                    mock.patch.object(SH.ownshort, "element", return_value=None), mock.patch.object(SH, "urgent", return_value=False):
                self.assertEqual([p["id"] for p in SH.candidates()], want)

    def test_only_the_matching_primary_clip_can_supply_the_missing_report(self):
        post = {"id": "p1", "headlines": ["Canada and India agree to cut tariffs"]}
        clip = {"id": "official-1", "desk": True, "age": "event", "for": post["headlines"]}
        missing = "copy check: no report under the dek"
        for reasons in ([missing], ["no visual: the cover shows no picture", missing]):
            with mock.patch.object(desk, "social_blocks", return_value=reasons):
                candidate = SH._desk_candidate(post, clip)
                self.assertNotIn("_report_clip", post)
                SH._check_report_clip(candidate, {"footage": "official-1", "footage_seconds": 3.2})
                for info in ({}, {"footage": "other", "footage_seconds": 3}, {"footage": "official-1", "footage_seconds": 0}):
                    with self.assertRaisesRegex(ValueError, "missing primary footage"):
                        SH._check_report_clip(candidate, info)
                for other in (None, dict(clip, desk=False), dict(clip, age="archive"), dict(clip, **{"for": ["Another story"]})):
                    self.assertIsNone(SH._desk_candidate(post, other))
                self.assertIsNone(SH._desk_candidate(dict(post, qa={"verdict": "fail", "final": True}), clip))
        for reasons in ([missing + "; repeated dek"], [missing, "withdrawn: removed"], ["copy check: repeated dek"]):
            with mock.patch.object(desk, "social_blocks", return_value=reasons):
                self.assertIsNone(SH._desk_candidate(post, clip))

    def test_off_outside_the_live_step(self):
        with mock.patch.dict("os.environ", {}, clear=False), mock.patch("aidaily.broll.discover") as d:
            __import__("os").environ.pop("SHORTS_FOOTAGE_FIRST", None)
            self.assertFalse(SH.event_clip({"id": "a", "headlines": ["x"]}))
            d.assert_not_called()

    def test_event_clip_counts_archive_does_not(self):
        clips = {"a": {"age": "event"}, "b": {"age": "archive"}}
        with mock.patch.dict("os.environ", {"SHORTS_FOOTAGE_FIRST": "1"}), \
                mock.patch("aidaily.broll.discover", side_effect=lambda p: clips.get(p["id"])):
            self.assertTrue(SH.event_clip({"id": "a", "headlines": ["x"]}))
            self.assertFalse(SH.event_clip({"id": "b", "headlines": ["y"]}))
            self.assertFalse(SH.event_clip({"id": "c", "headlines": ["z"]}))


class FootageAtEveryHop(unittest.TestCase):
    """15 Dec 2026: the desk found clips and matched them to stories, and on 14 Dec two Shorts still went out on photos."""

    def setUp(self):
        SH._CLIPS.clear()

    def test_footage_goes_ahead_of_a_ready_voice(self):
        # the 13:16 and 17:42 Shorts of 14 Dec: narration.ready_first put the voiced stories ahead of the desk-confirmed ones
        from aidaily import autoshort, narration
        posts = [{"id": "voiced"}, {"id": "desk"}, {"id": "plain"}]
        with mock.patch("aidaily.videodesk.load_picks", return_value={"desk": {"id": "c"}}), mock.patch.object(autoshort, "shared", return_value=None), \
                mock.patch.object(narration, "ready", side_effect=lambda p: p["id"] == "voiced"):
            self.assertEqual([p["id"] for p in narration.ready_first(posts)], ["desk", "voiced", "plain"])

    def test_a_built_video_without_footage_is_not_reused_once_the_story_has_a_clip(self):
        from aidaily import autoshort
        with tempfile.TemporaryDirectory() as tmp:
            media, state = Path(tmp) / "media", Path(tmp) / "state"
            (media / "x").mkdir(parents=True)
            (media / "x" / "reel.mp4").write_bytes(b"v")
            with mock.patch.object(desk, "MEDIA", media), mock.patch.object(desk, "STATE", state):
                state.mkdir()
                autoshort.register("p1", "x/reel.mp4", {"beats": [[0.0, 4.0, 0]], "beat_keys": ["photo:pic0.jpg"]})
                with mock.patch("aidaily.videodesk.load_picks", return_value={}):
                    self.assertIsNotNone(autoshort.shared("p1"))
                with mock.patch("aidaily.videodesk.load_picks", return_value={"p1": {"id": "c"}}):
                    self.assertIsNone(autoshort.shared("p1"))
                autoshort.register("p1", "x/reel.mp4", {"beats": [[0.0, 4.0, 0]], "beat_keys": [autoshort.CLIP_KEY]})
                with mock.patch("aidaily.videodesk.load_picks", return_value={"p1": {"id": "c"}}):
                    self.assertIsNotNone(autoshort.shared("p1"))

    def test_footage_seconds_from_the_beat_plan(self):
        from aidaily import autoshort
        info = {"beats": [[0.0, 4.6, 0], [4.6, 7.0, 3], [7.0, 10.0, 0]], "beat_keys": [autoshort.CLIP_KEY, "card:x", autoshort.CLIP_KEY]}
        self.assertAlmostEqual(autoshort.footage_seconds(info), 7.6)
        self.assertEqual(autoshort.footage_seconds({"footage_seconds": 3.0, **info}), 3.0)

    def test_due_asks_the_desk_nothing_when_no_short_is_due(self):
        # every 10-minute tick spent about four minutes scanning the desk before it said "spacing" (until 15 Dec 2026)
        with mock.patch("aidaily.videodesk.load_picks", side_effect=AssertionError("scanned")), mock.patch.object(SH.desk, "growth", return_value=True), \
                mock.patch.object(SH.desk, "paused", return_value=False), mock.patch.object(SH, "_state", return_value={}), \
                mock.patch.object(SH.desk, "posts", return_value=[]), mock.patch.object(SH, "in_window", return_value=False):
            self.assertEqual(SH.due(), (False, "outside the posting windows"))

    def test_a_dropped_desk_story_says_why(self):
        from datetime import datetime, timezone
        now = datetime(2026, 12, 14, 17, 0, tzinfo=timezone.utc)
        post = {"id": "p1", "status": "web", "headlines": ["EU ministers approve sanctions"], "score": 9, "published": now.isoformat()}
        with mock.patch.object(SH.desk, "posts", return_value=[(post, None)]), mock.patch.object(SH, "_state", return_value={"refused": {"2026-12-14": {"p1": "no picture"}}}), \
                mock.patch.object(SH.desk, "now", return_value=now), mock.patch.object(SH.desk, "video_allowed", return_value=True), \
                mock.patch("aidaily.videodesk.load_picks", return_value={"p1": {"id": "c"}}), mock.patch("builtins.print") as out:
            self.assertEqual(SH.candidates(), [])
        self.assertIn("p1 has its own clip but is no candidate: set aside today: no picture", " ".join(str(c.args[0]) for c in out.call_args_list))


    def test_footage_lowers_the_score_floor_by_the_margin(self):
        from datetime import datetime, timezone
        now = datetime(2026, 12, 15, 10, 0, tzinfo=timezone.utc)
        post = {"id": "p1", "status": "web", "headlines": ["Carney hosts G20 talks"], "score": 8.06, "published": now.isoformat(), "photo_file": "", "credit": ""}
        for picks, want in (({"p1": {"id": "c"}}, ["p1"]), ({}, [])):
            with mock.patch.object(SH.desk, "posts", return_value=[(post, None)]), mock.patch.object(SH, "_state", return_value={}), \
                    mock.patch.object(SH.desk, "now", return_value=now), mock.patch.object(SH.desk, "video_allowed", return_value=True), \
                    mock.patch.dict(SH.desk.CONFIG, {"social_min_score": 8.8}), mock.patch.object(SH, "facts", return_value=["A fact."]), \
                    mock.patch("aidaily.videodesk.load_picks", return_value=picks), mock.patch.object(SH.ownshort, "element", return_value=None), \
                    mock.patch.object(SH, "urgent", return_value=False), mock.patch.object(SH.desk, "visual_of", return_value=True):
                self.assertEqual([p["id"] for p in SH.candidates()], want)


class DeskCache(unittest.TestCase):
    def test_a_second_process_of_the_job_reads_the_first_ones_picks(self):
        from aidaily import videodesk as VD
        with tempfile.TemporaryDirectory() as tmp:
            cache = str(Path(tmp) / "picks.json")
            env = {"SHORTS_FOOTAGE_FIRST": "1", "VIDEODESK_CACHE": cache}
            for first in (True, False):
                VD._PICKS.clear()
                VD._LOADED[0] = False
                scan = mock.Mock(return_value=[{"id": "v", "queue": "p1", "file": "f", "seconds": 30, "source": "ecav", "creator": "EC",
                                                "licence": "l", "page": "pg", "title": "t", "desc": "", "date": desk.now()}])
                with mock.patch.dict("os.environ", env), mock.patch.object(VD, "scan", scan), mock.patch.object(VD, "choose_segment", return_value=(3.0, 24.0)), \
                        mock.patch.object(VD, "broadcast_overlay", return_value=(False, "clean")), mock.patch.object(VD, "log_orphans"), \
                        mock.patch.object(desk, "posts", return_value=[({"id": "p1", "status": "web", "headlines": ["h"]}, None)]):
                    self.assertIn("p1", VD.load_picks())
                self.assertEqual(scan.called, first)
            VD._PICKS.clear()
            VD._LOADED[0] = False

    def test_a_clip_heard_and_found_not_to_be_the_story_is_not_offered_again(self):
        """22 Dec 2026: the EU's Ukraine recording was heard for the Meta story in the Reel's run and again in the Short's."""
        from aidaily import autoshort as AS
        from aidaily import clipshort as C
        from aidaily import videodesk as VD

        def wrong(*a, **k):
            raise C.NotTheStory("the recording covers something else")
        with tempfile.TemporaryDirectory() as tmp:
            cache = Path(tmp) / "picks.json"
            found = {"id": "I-1", "queue": "p1", "file": "f", "seconds": 30, "source": "ecav", "creator": "EC", "licence": "l", "page": "pg",
                     "title": "t", "desc": "", "date": desk.now()}

            def picks(job_cache):
                VD._PICKS.clear()
                VD._LOADED[0] = False
                with mock.patch.dict("os.environ", {"SHORTS_FOOTAGE_FIRST": "1", "VIDEODESK_CACHE": job_cache}), \
                        mock.patch.object(VD, "scan", return_value=[found]), mock.patch.object(VD, "choose_segment", return_value=(3.0, 24.0)), \
                        mock.patch.object(VD, "broadcast_overlay", return_value=(False, "clean")), mock.patch.object(VD, "log_orphans"), \
                        mock.patch.object(desk, "posts", return_value=[({"id": p, "status": "web", "headlines": ["h"]}, None) for p in ("p1", "p2")]):
                    return dict(VD.load_picks())
            with mock.patch.object(desk, "STATE", Path(tmp)):
                clip = picks(str(cache))["p1"]
                with mock.patch.object(AS, "footage_of", return_value=clip):
                    self.assertEqual(AS.clip_with_sound({"id": "p1"}, "o.mp4", build_fn=wrong), (None, None))
                self.assertEqual(picks(str(cache)), {})   # the next step of the same job
                self.assertEqual(picks(""), {})           # the next job
                found["queue"] = "p2"
                self.assertIn("p2", picks(""))            # another story may still have it
        VD._PICKS.clear()
        VD._LOADED[0] = False


if __name__ == "__main__":
    unittest.main()
