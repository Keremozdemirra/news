"""The cross-check log (crosscheck.py) and the Checked Short built from it (replay.py): the log says only what the
sources' own text says, a currency is never a disagreement, the replay is behind its switch, picks the story with the
most confirmations, stops on a disagreement, and the pages stay inside the Reels safe area."""
import re
import shutil
import unittest
from datetime import timedelta
from pathlib import Path
from unittest import mock

from aidaily import crosscheck as CC
from aidaily import desk, render
from aidaily import replay as RP
from aidaily import shorts as SH
from test_desk import Tmp

HEAD = "Clariant agrees to buy Ashland for $4.7 billion"
STORY = {"title": HEAD, "summary": "Swiss chemical maker Clariant will pay $4.7 billion in cash for Ashland.", "source": "Reuters",
         "url": "https://www.reuters.com/a",
         "reports": [{"outlet": "Bloomberg", "title": "Clariant to buy Ashland", "summary": "The $4.7 billion deal creates a specialty "
                      "chemicals group.", "url": "https://www.bloomberg.com/x"},
                     {"outlet": "CNBC", "title": "Clariant buys Ashland", "summary": "Clariant will pay $4.7bn for Ashland in cash.",
                      "url": "https://www.cnbc.com/y"},
                     {"outlet": "FT", "title": "Clariant eyes Ashland", "summary": "Talks continue.", "url": "https://www.ft.com/z"}]}
HAVE = shutil.which("ffmpeg") and (Path(render.CHROME).exists() if render.CHROME.startswith("/") else shutil.which(render.CHROME))
CREDIT = "Photo: Jane Roe, CC BY 4.0, via Wikimedia Commons"


def story(**kw):
    return dict(STORY, **kw)


def setUpModule():
    gate = mock.patch.dict(desk.CONFIG["growth"], {"qa_gate": False})   # no post here carries a verdict; the gate has tests/test_qa.py
    gate.start()
    unittest.addModuleCleanup(gate.stop)


class Log(unittest.TestCase):
    def test_the_figure_is_the_headlines_money_or_share(self):
        self.assertEqual(CC.figure_of(HEAD), "$4.7 billion")
        self.assertEqual(CC.figure_of("UK inflation rises to 3.8% in October"), "3.8%")
        self.assertEqual(CC.figure_of("Amazon plans $75M round"), "$75M")
        self.assertEqual(CC.figure_of("Seven people die in crash"), "")

    def test_each_source_is_judged_by_its_own_text(self):
        log = CC.build(STORY, HEAD, [])
        verdicts = {r["outlet"]: r["verdict"] for r in log["rows"]}
        self.assertEqual(verdicts, {"Reuters": "agree", "Bloomberg": "agree", "CNBC": "agree", "FT": "silent"})
        self.assertEqual((log["verdict"], log["agree"], log["differ"]), ("agree", 3, 0))
        self.assertEqual(log["figure"], "$4.7 billion")

    def test_a_span_is_a_short_extract_of_the_sources_own_words(self):
        long = ("Swiss chemical maker Clariant, which has been in talks with several suitors since the spring, "
                "will pay $4.7 billion in cash for Ashland after a long process.")
        s = story(summary=long)
        log = CC.build(s, HEAD, [])
        text = {"Reuters": s["title"] + " " + long, **{r["outlet"]: r["title"] + " " + r["summary"] for r in s["reports"]}}
        words = lambda t: re.findall(r"[a-z0-9$]+(?:[.,]\d+)?", t.lower())  # noqa: E731
        spans = [r for r in log["rows"] if r["span"]]
        self.assertTrue(spans)
        for r in spans:
            self.assertLessEqual(len(r["span"].split()), CC.SPAN_WORDS)
            self.assertIn(" ".join(words(r["span"])), " ".join(words(text[r["outlet"]])), r["span"])  # word for word
            self.assertIn("4.7", r["span"])

    def test_a_different_figure_for_the_same_deal_is_a_disagreement(self):
        s = story(reports=[STORY["reports"][0], {"outlet": "CNBC", "title": "Clariant buys Ashland",
                                                   "summary": "Clariant said it will acquire Ashland for $4.9 billion in cash."}])
        log = CC.build(s, HEAD, ["https://www.cnbc.com/y"])
        self.assertEqual(log["verdict"], "differ")
        bad = next(r for r in log["rows"] if r["verdict"] == "differ")
        self.assertEqual((bad["outlet"], bad["figure"], bad["url"]), ("CNBC", "$4.9 billion", "https://www.cnbc.com/y"))

    def test_another_currency_or_another_measure_is_not_a_disagreement(self):
        # Daiichi Life and Challenger, 30 Nov 2026: A$5.5 billion in one outlet, US$4.7 billion in another
        head = "Daiichi Life raises bid to value Challenger at $5.5 billion"
        v, _, _ = CC.judge("Japan's Daiichi Life raises bid to value Challenger at $4.7 billion. Offered A$12.40 a share.", head, "$5.5 billion")
        self.assertEqual(v, "silent")
        v, _, _ = CC.judge("Clariant, with revenue of $2 billion, is expanding.", HEAD, "$4.7 billion")
        self.assertEqual(v, "silent")  # a figure of something else
        v, _, _ = CC.judge("Clariant will pay £3.4 billion for Ashland.", HEAD, "$4.7 billion")
        self.assertEqual(v, "silent")  # another symbol

    def test_one_article_or_one_outlet_counts_once(self):
        s = story(reports=[dict(STORY["reports"][0], outlet="Bloomberg Markets"), dict(STORY["reports"][0], outlet="Bloomberg")])
        log = CC.build(s, HEAD, [])
        self.assertEqual(len(log["rows"]), 2)  # Reuters and the one Bloomberg article

    def test_nothing_to_check_is_an_empty_log(self):
        self.assertEqual(CC.build(story(reports=[]), HEAD, []), {})          # one source
        self.assertEqual(CC.build(STORY, "Clariant agrees to buy Ashland", []), {})  # no figure

    def test_the_primary_source_closes_the_check(self):
        facts = [{"text": "Ashland's filing shows the $4.7 billion price in cash.", "label": "U.S. SEC (EDGAR)",
                  "url": "https://www.sec.gov/x"}]
        log = CC.build(STORY, HEAD, [], facts)
        self.assertEqual(log["primary"]["label"], "U.S. SEC (EDGAR)")
        self.assertEqual((log["agree"], log["primary"]["verdict"]), (4, "agree"))

    def test_score_counts_confirmations(self):
        self.assertGreater(CC.score(CC.build(STORY, HEAD, [])), CC.score({"verdict": "agree", "agree": 2}))
        self.assertEqual(CC.score({"verdict": "thin", "agree": 5}), 0)


def log_of(n_agree=3, differ=False, primary=None):
    rows = [{"outlet": o, "url": f"https://{o.lower()}.example/a", "span": f"{o} says Clariant will pay $4.7 billion for Ashland",
             "figure": "$4.7 billion", "verdict": "agree"} for o in ("Reuters", "Bloomberg", "CNBC", "FT")[:n_agree]]
    if differ:
        rows.append({"outlet": "WSJ", "url": "https://wsj.example/a", "span": "Clariant will pay $4.9 billion for Ashland",
                     "figure": "$4.9 billion", "verdict": "differ"})
    return {"claim": HEAD, "figure": "$4.7 billion", "rows": rows, "primary": primary,
            "verdict": "differ" if differ else "agree", "agree": n_agree + int(bool(primary)), "differ": int(differ)}


def post(**kw):
    # a dek that adds to the headline and a report under it: a post without them stays on the site (postcheck.py)
    p = {"id": "a", "headlines": [HEAD], "dek": "The deal creates a specialty chemicals group, the companies said.",
         "body": "Clariant will pay in cash.",
         "sources": ["Reuters", "Bloomberg", "CNBC"], "topic": "Business", "photo_file": "Roe.jpg", "credit": CREDIT,
         "crosscheck": log_of()}
    p.update(kw)
    return p


class Items(unittest.TestCase):
    def test_walks_the_agreeing_sources_then_the_primary_source(self):
        prim = {"label": "U.S. SEC (EDGAR)", "url": "https://www.sec.gov/x", "span": "the $4.7 billion price", "figure": "$4.7 billion",
                "verdict": "agree"}
        items = RP.items_of(log_of(3, primary=prim))
        self.assertEqual([i["outlet"] for i in items], ["Reuters", "Bloomberg", "CNBC", "U.S. SEC (EDGAR)"])
        self.assertEqual(items[-1]["kind"], "primary")

    def test_stops_on_the_first_disagreement(self):
        items = RP.items_of(log_of(3, differ=True))
        self.assertEqual(items[-1]["verdict"], "differ")
        self.assertEqual([i["verdict"] for i in items], ["agree", "agree", "agree", "differ"])

    def test_never_more_than_five_rows(self):
        self.assertLessEqual(len(RP.items_of(log_of(4, differ=True))), RP.MAX_ITEMS)
        self.assertEqual(RP.items_of(log_of(4, differ=True))[-1]["verdict"], "differ")

    def test_eligibility(self):
        self.assertTrue(RP.eligible(post()))
        self.assertFalse(RP.eligible(post(crosscheck=log_of(2))))         # 2 confirmations: not 3
        self.assertTrue(RP.eligible(post(crosscheck=log_of(2, differ=True))))
        self.assertFalse(RP.eligible(post(headlines=["Clariant buys Ashland"], crosscheck=dict(log_of(), claim="Clariant buys Ashland"))))  # under 30 characters
        self.assertFalse(RP.eligible(post(crosscheck={})))


class Timeline(unittest.TestCase):
    def pages(self, log):
        story_ = SH.story_from(post(crosscheck=log), "photo.jpg", CREDIT)
        return RP.timeline(log, story_)

    def test_runs_30_to_40_seconds_with_three_to_five_sources(self):
        for n in (3, 4):
            _, total = self.pages(log_of(n))
            self.assertGreaterEqual(total, 30)
            self.assertLessEqual(total, 40)
        _, total = self.pages(log_of(4, differ=True))
        self.assertLessEqual(total, 40)

    def test_frame_zero_is_the_claim_and_each_source_ticks_once(self):
        pages, total = self.pages(log_of(3))
        kinds = [k for *_, k in pages]
        self.assertEqual(pages[1][1], 0.0)                     # the claim is on screen in the first frame
        self.assertIn("Clariant agrees to buy Ashland for ", pages[1][0].replace("</span>", "").replace("<span", "<span"))
        ticks = [p for p in pages if p[1] > 0 and "polyline" in p[0] and "States" in p[0]]
        self.assertEqual(len(ticks), 3)
        self.assertEqual(kinds[0], "base")
        self.assertEqual(kinds[-1], "end")
        self.assertLess(pages[-1][1], total)

    def test_a_disagreement_ends_on_the_ink_block(self):
        pages, _ = self.pages(log_of(3, differ=True))
        block = [p for p in pages if "Sources<br>differ" in p[0]]
        self.assertEqual(len(block), 1)
        self.assertIn("$4.9 billion", block[0][0])
        self.assertIn("$4.7 billion", block[0][0])
        self.assertEqual(block[0][3], "text")  # on the field under the photo window, then the end frame follows

    def test_too_few_sources_is_refused(self):
        with self.assertRaises(ValueError):
            self.pages(dict(log_of(1)))


class Choice(Tmp):
    def setUp(self):
        super().setUp()
        g = dict(desk.CONFIG.get("growth", {}), shorts=True, replay=True, shorts_per_day=3, shorts_spacing_minutes=0,
                 shorts_windows=[[0, 24]])
        p = mock.patch.dict(desk.CONFIG, {"growth": g, "social_min_score": 0})
        p.start()
        self.addCleanup(p.stop)

    def put(self, pid, **kw):
        base = dict(post(id=pid), status="web", score=9, published=desk.now().isoformat())
        base.update(kw)
        return self.write_post(pid, **base)

    def test_off_by_default_in_the_shipped_config(self):
        import json
        cfg = json.loads((Path(desk.__file__).resolve().parent.parent / "desk.json").read_text())["growth"]
        self.assertFalse(cfg["replay"])
        self.assertTrue(cfg["crosscheck_log"])

    def test_the_switch_gates_the_plan(self):
        self.put("a")
        self.assertEqual(RP.plan({})["key"], "replay-a")
        with mock.patch.dict(desk.CONFIG["growth"], {"replay": False}):
            self.assertIsNone(RP.plan({}))

    def test_picks_the_story_with_the_most_confirmations(self):
        self.put("two", headlines=["Clariant agrees to buy Ashland for a $4.7 billion price"], crosscheck=dict(log_of(3), agree=3))
        self.put("four", headlines=["Targa agrees to buy Kinetik for $13.3 billion in cash and stock"],
                 crosscheck=dict(log_of(4), claim="Targa agrees to buy Kinetik for $13.3 billion in cash and stock", figure="$13.3 billion"),
                 dek="The deal values the pipeline operator at a premium of 20%.")
        self.assertEqual(RP.plan({})["post"]["id"], "four")

    def test_one_a_day_and_never_a_story_already_told(self):
        self.put("a")
        self.assertIsNone(RP.plan({"replay_day": f"{desk.now():%Y-%m-%d}"}))
        SH._save({"attempted": {"a": {"at": desk.now().isoformat(), "headline": HEAD}}})
        self.assertIsNone(RP.plan(SH._state()))

    def test_old_unlicensed_or_unchecked_posts_are_skipped(self):
        self.put("old", published=(desk.now() - timedelta(hours=40)).isoformat())
        self.put("sa", credit="Photo: X, CC BY-SA 4.0, via Wikimedia Commons", headlines=["Other deal for $4.7 billion in cash"])
        self.put("none", crosscheck={}, headlines=["A third deal for $4.7 billion in cash"])
        self.assertEqual(RP.pool(), [])

    def test_plan_jobs_puts_the_replay_first_and_run_marks_the_day(self):
        self.put("a")
        self.assertEqual(SH.plan_jobs({})[0]["structure"], "replay")
        with mock.patch.dict(desk.CONFIG["growth"], {"replay": False}):
            self.assertFalse([j for j in SH.plan_jobs({}) if j["structure"] == "replay"])

    def test_the_resource_names_every_source_and_the_ai_line(self):
        job = {"structure": "replay", "post": post()}
        with mock.patch.dict(desk.CONFIG, {"site_url": "https://boardread.news"}):
            m = SH.metadata_job(job, CREDIT)
        d = m["snippet"]["description"]
        for o in ("Reuters", "Bloomberg", "CNBC"):
            self.assertIn(f"- {o}: https://{o.lower()}.example/a", d)
        self.assertTrue(d.rstrip().endswith(SH.AI_LINE))
        self.assertIn("BoardRead · Checked", d)
        self.assertEqual(m["snippet"]["title"], HEAD)
        self.assertTrue(m["status"]["containsSyntheticMedia"] if "containsSyntheticMedia" in m["status"] else True)
        self.assertLessEqual(len(d.encode()), SH.DESCRIPTION_MAX)

    def test_a_disagreement_is_said_in_the_description(self):
        job = {"structure": "replay", "post": post(crosscheck=log_of(3, differ=True))}
        with mock.patch.dict(desk.CONFIG, {"site_url": "https://boardread.news"}):
            d = SH.metadata_job(job, CREDIT)["snippet"]["description"]
        self.assertIn("Sources differ: WSJ says $4.9 billion", d)


@unittest.skipUnless(HAVE, "needs ffmpeg and Chrome")
class Render(unittest.TestCase):
    def test_the_pages_pass_the_reel_gate(self):
        from aidaily import cardvideo as CV
        for log in (log_of(3), log_of(4, differ=True)):
            pages, _ = RP.timeline(log, SH.story_from(post(crosscheck=log), "photo.jpg", CREDIT))
            CV.gate_pages(pages)  # raises GateFail on text outside the safe area, clipping or a crowded frame


class Stored(Tmp):
    def test_the_post_carries_the_log_behind_its_switch(self):
        import inspect
        src = inspect.getsource(desk.queue)
        self.assertIn('growth("crosscheck_log")', src)
        self.assertIn('"crosscheck": check', src)



class V3Contract(unittest.TestCase):
    def test_a_disagreement_is_an_ink_block_with_its_word_and_no_red(self):
        log = log_of(2, differ=True)
        items = RP.items_of(log)
        html, kind = RP.result_page(log, items)
        self.assertIn("Sources", html)
        self.assertIn(RP.INK, html)
        for page in (html, RP.claim_page(log, items), RP.beat_page(log, items, 0), RP.tick_page(log, items, 0)):
            for bad in ("rgba(", "border-radius", "linear-gradient", "#fff;", '"#fff"', "#c8102e", "#9aa0a8", "#3a3a3a"):
                self.assertNotIn(bad, page)


class TheStorysOwnPhoto(unittest.TestCase):
    """28 Dec 2026: this render went round the check every other video passes (autoshort.checked_pictures)."""

    def test_a_photo_of_somebody_else_stops_the_render(self):
        p = post(person="Paul Martin", photo_file="Mark Carney 2025.jpg", photo_kind="person")
        with mock.patch.object(SH, "source_photo", return_value=("p.jpg", CREDIT)), mock.patch("aidaily.entities._commons_info", return_value={}), \
                mock.patch("aidaily.entities._entity", return_value=("", {})), mock.patch("aidaily.entities._depicted_humans", return_value=[]), \
                mock.patch("aidaily.cardvideo.build_sequence") as render:
            with self.assertRaisesRegex(ValueError, "own subject"):
                RP.build({"post": p}, "/tmp/never.mp4")
            render.assert_not_called()

if __name__ == "__main__":
    unittest.main()
