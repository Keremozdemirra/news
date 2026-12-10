"""Kerem, 29 Nov: the questions change every day in every game. Thirty days are dealt one after another, each fed the
history of the days before it, as aidaily/play.py does at site build, and nothing may come back inside its window."""
import datetime as dt, importlib.util, json, random, sys, tempfile, unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from aidaily import play  # noqa: E402

START, DAYS = dt.date(2026, 12, 1), 30


def load(slug):
    sys.path.insert(0, str(ROOT / "games" / slug))          # topfloor's script imports its neighbours
    spec = importlib.util.spec_from_file_location("daily_" + slug.replace("-", "_"), ROOT / "games" / slug / "build_data.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    sys.path.pop(0)
    if slug == "face-the-figure":       # thirty days of chains: fewer tries per day find a chain as well and take a tenth of the time
        mod.chain.__defaults__ = (600, mod.MAX_RATIO)
    return mod


def run(slug, deal, keys_of):
    """Deal DAYS days; returns {day: keys}. deal(date, avoid) -> the puzzle."""
    history = {slug: {}}
    for n in range(DAYS):
        day = START + dt.timedelta(days=n)
        data = deal(day, play.avoid_of(history, slug, day.isoformat()))
        history[slug][day.isoformat()] = keys_of(data)
    return history[slug]


def gaps(days):
    """The shortest number of days between two uses of one key, and the key; (None, None) when nothing came back."""
    last, worst = {}, (None, None)
    for day in sorted(days):
        for k in days[day]:
            if k in last:
                g = (dt.date.fromisoformat(day) - dt.date.fromisoformat(last[k])).days
                if worst[0] is None or g < worst[0]:
                    worst = (g, k)
            last[k] = day
    return worst


class Daily(unittest.TestCase):
    def test_tickerflip_deals_thirty_different_words_from_one_pool(self):
        tf = load("tickerflip")
        posts = tf.load_posts(ROOT / "queue")
        self.assertGreater(len(posts), 0)
        words = ROOT / "games" / "tickerflip" / "assets" / "data" / "words.txt"

        def deal(day, avoid):
            # the hardest case: every day sees the same articles, so the same candidates
            tf.load_posts = lambda q, shown=None: [{**p, "day": day.isoformat()} for p in posts]
            return tf.build(day, ROOT / "queue", words, avoid)[0]
        days = run("tickerflip", deal, tf.keys_of)
        self.assertEqual(gaps(days), (None, None), "a word came back inside 30 days")
        self.assertEqual(len({k for v in days.values() for k in v}), DAYS)

    def test_a_used_word_is_not_stored_in_the_clear(self):
        tf = load("tickerflip")
        self.assertNotIn("market", json.dumps([tf.word_key("market")]))
        self.assertEqual(tf.word_key("Market"), tf.word_key("market"))

    def test_face_the_figure_weighs_no_pair_twice_in_thirty_days(self):
        ftf = load("face-the-figure")
        r, figs = random.Random(11), []
        for i in range(70):
            name = f"Co{i:02d}"
            base = {"qid": "Q" + name, "subject": name, "year": 2025, "headline": "", "src": {"name": "Wikidata", "url": "https://example.org/" + name, "label": "Wikidata"}}
            figs.append({**base, "kind": "usd", "value": float(r.uniform(1e8, 9e11)), "what": ftf.WHAT["usd"]})
            figs.append({**base, "kind": "people", "value": float(r.randint(200, 900000)), "what": ftf.WHAT["people"]})
            figs.append({**base, "kind": "founded", "value": float(r.randint(1850, 2022)), "year": 2000, "what": ftf.WHAT["founded"]})
        ftf.read_queue = lambda q, shown=None: []
        ftf.wikidata_pool = lambda *a, **k: figs
        reports = []

        def deal(day, avoid):
            data, report = ftf.build(day, ROOT / "queue", avoid)
            reports.extend(report)
            return data
        days = run("face-the-figure", deal, ftf.keys_of)
        self.assertEqual(gaps(days), (None, None), "a pair came back inside 30 days")
        self.assertFalse([x for x in reports if "every pair" in x], "the pool was wide enough: no day may fall back")
        self.assertTrue(all(len(v) >= ftf.CHAIN_MIN for v in days.values()))

    def test_a_company_without_an_english_name_does_not_stop_the_day(self):
        """10 Dec 2026: one Wikidata item had no "en" label, and Topfloor served the day before's puzzle until the list moved on."""
        top = load("topfloor")
        item = {"labels": {"mul": {"value": "Acme"}}, "aliases": {}, "sitelinks": {}}
        top.http = lambda url, retries=3: {"search": [{"id": "Q1", "label": "Acme"}]} if "wbsearch" in url else {"entities": {"Q1": item}}
        top.sparql = lambda q, k: [{"x": {"value": "http://www.wikidata.org/entity/Q1"}}]
        self.assertEqual(top.wd_lookup(["Acme"])["Acme"]["label"], "Acme")
        item["labels"] = {}
        self.assertEqual(top.wd_lookup(["Acme"])["Acme"]["label"], "Acme")

        def down(names):
            raise OSError("no answer")
        top.wd_lookup = down
        self.assertTrue(top.build(START, ROOT / "queue", {})[0]["prompts"])

    def test_topfloor_asks_what_a_reader_can_answer_easy_first_and_rotates_its_categories(self):
        """Kerem on his phone, 1 Dec 2026, at "Name a software company from Canada": the questions are hard and every
        answer is niche. Fame is measured (the Wikipedias that write about the eighth best known answer), the first
        three questions are the easy ones, and nothing under the floor is asked."""
        top = load("topfloor")
        top.wd_lookup = lambda names: {}            # no network: the BoardRead prompt gives way to one more list
        asked = {}
        def deal(day, avoid):
            data = top.build(day, ROOT / "queue", avoid)[0]
            asked[day.isoformat()] = data["prompts"]
            return data
        days = run("topfloor", deal, top.keys_of)
        self.assertGreaterEqual(len(top.POOL), 24, "the pool of whole categories")
        floor = dict(top.LEVELS)
        for day, keys in days.items():
            ps = asked[day]
            self.assertEqual(len(keys), 7, day)
            self.assertEqual([p["level"] for p in ps[:5]], ["easy"] * 3 + ["medium"] * 2, f"{day}: {keys}")
            self.assertTrue(all(p["level"] in ("harder", "medium") for p in ps[5:]), f"{day}: {keys}")
            for p in ps:
                rows = top.cut(top.load_list(p["id"].split(":")[0]), p["cc"]) if p.get("cc") else top.load_list(p["id"])["entries"]
                known = sorted((r[1] for r in rows), reverse=True)[:top.FAME_N]
                self.assertEqual(p["fame"], known[-1])
                self.assertGreaterEqual(known[-1], floor[p["level"]], f"{day}: {p['id']}: eight answers this well known")
            self.assertNotIn("software:CA", keys)
            self.assertLessEqual(sum(":" in k for k in keys), top.MAX_PLACES, f"{day}: {keys}")
            self.assertEqual(len({k.split(":")[0] for k in keys}), 7, f"{day}: one prompt per category a day, {keys}")
        gap, key = gaps({d: [k for k in v if ":" not in k] for d, v in days.items()})
        self.assertIsNotNone(gap)
        self.assertGreaterEqual(gap, 4, f"{key} came back after {gap} days")
        self.assertEqual(gaps({d: [k for k in v if ":" in k] for d, v in days.items()}), (None, None), "a country prompt came back inside 30 days")

    def test_fame_is_the_eighth_best_known_answer_and_the_owner_s_examples_fall_where_he_put_them(self):
        top = load("topfloor")
        self.assertEqual(top.fame([["a", n] for n in (3, 90, 40, 12, 70, 55, 8, 61, 30, 5)]), 8)
        self.assertEqual(top.fame([["a", 99]] * 7), 0, "fewer than eight answers: nobody can be sure to know one")
        self.assertEqual([top.level(f) for f in (120, 50, 49, 35, 34, 25, 24, 0)], ["easy", "easy", "medium", "medium", "harder", "harder", None, None])
        of = lambda pid, cc: top.level(top.fame(top.cut(top.load_list(pid), cc)))
        self.assertIsNone(of("software", "CA"), "software companies from Canada: not asked")
        self.assertEqual(of("carmaker", "DE"), "easy")
        self.assertIsNotNone(of("bank", "GB"))
        for pid, _, _ in top.POOL:
            self.assertIsNotNone(top.level(top.fame(top.load_list(pid)["entries"])), f"{pid}: a whole category under the floor would never be asked")

    def test_no_answer_is_shown_before_the_question_is_over(self):
        js = (ROOT / "games/topfloor/js/topfloor.js").read_text()
        shown = [ln for ln in js.splitlines() if ("p.easy" in ln or "rareLine(p)" in ln) and not ln.startswith("function ")]
        self.assertEqual(len(shown), 3, "the familiar answers once, the rare example twice")
        for ln in shown:
            self.assertRegex(ln, r'\$\("r-(rare|extra)"\)|sub\.append', "only on the result of a finished question and in the review")

    def test_a_country_prompt_has_thirty_answers_and_ranks_them_among_themselves(self):
        top = load("topfloor")
        seen = 0
        for pid, _, _ in top.POOL:
            d = top.load_list(pid)
            for cc, idx in d.get("cc", {}).items():
                self.assertGreaterEqual(len(idx), 30, f"{pid}:{cc}")
                self.assertIn(cc, d["cn"], f"{pid}:{cc}")
                rows = top.cut(d, cc)
                self.assertEqual([r[0] for r in rows], [d["entries"][i][0] for i in idx])
                if sum(r[1] >= 10 for r in rows) >= top.COUNTRY_KNOWN:
                    seen += 1
                    self.assertEqual(rows[0][2], 0, f"{pid}:{cc}: the best known answer of a country is a Lobby answer there")
        self.assertGreaterEqual(seen, 60, "country prompts on offer: one or two a day for 30 days")


class CountryOnThePage(unittest.TestCase):
    def test_the_page_hands_the_country_to_the_worker_and_the_worker_cuts_the_list(self):
        js = ROOT / "games" / "topfloor" / "js"
        self.assertIn("cc: p.cc", (js / "topfloor.js").read_text(), "without it a country prompt answers to the whole list")
        worker = (js / "lists.worker.js").read_text()
        self.assertIn("p.cc ? cut(d, p.cc, rules) : d.entries", worker)
        self.assertIn("r[2] = r[1] >= known ? cuts.filter((c) => i / n >= c).length : 4", worker, "the same ranking as build_data.py cut()")


class StoryFigures(unittest.TestCase):
    """E006, 30 Nov: a story's number met any other number of its unit (France's inflation against a profit jump).
    Two story figures meet only when they measure the same thing in the same unit, and each card says its claim."""
    def setUp(self):
        self.ftf = load("face-the-figure")

    def figures(self, head, dek=""):
        # the company is one the headline names, as a published article's is: its first capitalised word of four letters or more
        company = next(w for w in head.replace("’", "'").replace("'s", "").split() if w[:1].isupper() and len(w) >= 4 or w == "SAP")
        return self.ftf.article_figures({"id": "2026-11-30-0001", "headlines": [head], "dek": dek, "company": company, "created": "2026-11-30T08:00:00Z", "status": "published",
                                         "permalink": "https://boardread.news/s/2026-11-30-0001/"})

    def test_a_number_is_read_with_the_words_of_its_own_sentence(self):
        cases = [("Clariant agrees to buy Ashland for $4.7 billion", "", "usd", "deal"),
                 ("EU approves Deutsche Boerse's €5.3 billion Allfunds deal", "", "eur", "deal"),
                 ("Astrobase raises $75M to build reusable rockets", "", "usd", "funding"),
                 ("Forbes valued Tether at about $200 billion earlier this year", "", "usd", "valuation"),
                 ("Dangote Refinery IPO could value the company at about $47 billion", "", "usd", "valuation"),
                 ("Musinsa profit jumps", "Revenue rose 34.2 percent to 405.8 billion won ($303 million), and operating profit reached 19.6 billion won", "usd", "revenue"),
                 ("France's inflation slows to 2.9% in November as energy prices fall", "", "pct", "inflation"),
                 ("Musinsa third-quarter operating profit jumps 67% on foreign shopper spending", "", "pct", "profit-change"),
                 ("France enters recession after GDP falls 0.2% in third quarter", "", "pct", "growth"),
                 ("SAP explores at least 10,000 job cuts", "", "people", "job-cuts")]
        for head, dek, kind, noun in cases:
            got = [(f["kind"], f["noun"]) for f in self.figures(head, dek)]
            self.assertIn((kind, noun), got, head)
            for f in self.figures(head, dek):
                self.assertTrue(f["claim"] and f["what"] and f["show"] in f["claim"].replace("  ", " ") or f["kind"] == "people", f)

    def test_a_number_that_names_no_measure_has_no_partner(self):
        self.assertEqual(self.figures("OpenAI corrects GPT-6.2 billing mistake; Astra limits hit 40% faster"), [])
        self.assertEqual(self.figures("India's Modi government revives plan to expand Parliament", "Seats would rise by 50%"), [])

    def test_unlike_story_figures_never_pair(self):
        figs = (self.figures("France's inflation slows to 2.9% in November") + self.figures("Musinsa operating profit jumps 67% on foreign spending")
                + self.figures("Black Friday sales rise 5.8% this year") + self.figures("Clariant agrees to buy Ashland for $4.7 billion")
                + self.figures("Astrobase raises $75M to build reusable rockets"))
        for i, f in enumerate(figs):
            f["subject"], f["headline"] = f"Co{i}", f"h{i}"
        self.assertEqual(self.ftf.build_pairs(figs), [])

    def test_thirty_days_of_chains_hold_no_unrelated_pair(self):
        ftf = self.ftf
        posts = ftf.read_queue(ROOT / "queue")
        self.assertGreater(sum(len(ftf.article_figures(d)) for d in posts), 5, "the queue has story figures to deal")
        r, figs = random.Random(5), []
        for i in range(40):
            name = f"Co{i:02d}"
            base = {"qid": "Q" + name, "subject": name, "year": 2026, "headline": "", "src": {"name": "Wikidata", "url": "https://example.org/" + name, "label": "Wikidata"}}
            figs.append({**base, "kind": "usd", "value": float(r.uniform(1e8, 9e11)), "what": ftf.WHAT["usd"]})
            figs.append({**base, "kind": "people", "value": float(r.randint(200, 900000)), "what": ftf.WHAT["people"]})
        ftf.wikidata_pool = lambda *a, **k: figs
        dealt = []

        def deal(day, avoid):
            dealt.append(ftf.build(day, ROOT / "queue", avoid)[0])
            return dealt[-1]
        self.assertEqual(len(run("face-the-figure", deal, ftf.keys_of)), DAYS)
        story = 0
        for data in dealt:
            for rd in (data or {}).get("rounds", []):
                a, b = rd["a"], rd["b"]
                self.assertEqual(a["src"]["name"] == "BoardRead", b["src"]["name"] == "BoardRead")
                if a["src"]["name"] == "BoardRead":
                    story += 1
                    self.assertEqual(a["kind"], b["kind"])
                    self.assertTrue(a.get("noun"), a)
                    self.assertEqual(a["noun"], b["noun"], f"{a['claim']} / {b['claim']}")
                    self.assertEqual(rd["what"], a["what"])
                    self.assertTrue(a.get("claim") and b.get("claim"))
                    self.assertEqual(rd["link"], "story", "story figures share no company with reported ones: they close the run")
                    self.assertIs(rd, data["rounds"][-1])
        self.assertGreater(story, 0, "no story round was dealt, so the rule was not exercised")

    def test_a_story_about_no_named_company_gives_no_figure(self):
        d = {"id": "x", "headlines": ["France's inflation slows to 2.9% in November"], "topic": "Economy", "created": "2026-11-30T08:00:00Z",
             "permalink": "https://boardread.news/s/x/"}
        self.assertEqual(self.ftf.article_figures(d), [])

    def test_the_page_names_the_measure_and_shows_each_claim(self):
        js = (ROOT / "games" / "face-the-figure" / "js" / "ftf.js").read_text()
        self.assertIn("f.claim || f.headline || f.what", js)
        self.assertIn('sealed ? c.replace(NUMBERS, "?") : c', js, "a sealed card must not print its own figure in its claim")
        self.assertEqual(js.count("unseal();"), 2, "both reveal paths show the whole claim again")
        self.assertIn("`${r.what}: is ${r.b.subject} higher or lower than ${r.a.subject}?`", js)
        self.assertIn('(a.noun || "") !== (b.noun || "")', js, "the practice chain pairs by the same rule")


class OneStreak(unittest.TestCase):
    """E007 and E008, 30 Nov: one record of the day across the games (br:play), one streak on the hub, the front page
    and the three end screens: the days in a row on which any game was finished."""
    def test_the_streak_counts_days_with_any_finished_game(self):
        import subprocess
        js = """import { dayStreak, GAMES } from '%s';
const d = { '2026-11-27': ['topfloor'], '2026-11-28': ['tickerflip'], '2026-11-29': ['face-the-figure', 'topfloor'], '2026-11-30': ['tickerflip'], '2026-11-25': ['topfloor'] };
console.log(JSON.stringify([dayStreak(d, '2026-11-30'), dayStreak(d, '2026-11-29'), dayStreak(d, '2026-12-01'), dayStreak({ '2026-11-30': [] }, '2026-11-30'), GAMES.map((g) => g[0])]));
""" % (ROOT / "games" / "topfloor" / "js" / "again.js")
        out = subprocess.run(["node", "--input-type=module", "-e", js], capture_output=True, text=True, timeout=60)
        self.assertEqual(json.loads(out.stdout), [4, 3, 0, 0, [g[0] for g in play.GAMES]], out.stderr)

    def test_the_end_screens_and_the_site_read_one_key_the_same_way(self):
        again = (ROOT / "games" / "topfloor" / "js" / "again.js").read_text()
        site = (ROOT / "assets-site" / "play.js").read_text()
        for text in (again, site):
            self.assertIn('"br:play"', text)
            self.assertIn("864e5", text)
        self.assertNotIn("setItem", site, "the hub and the front page only read")
        for slug in play.WINDOW:
            page = (ROOT / "games" / slug / "index.html").read_text()
            for needle in ('id="e-streak"', 'id="e-next"', 'id="e-own"'):
                self.assertIn(needle, page, slug)
            js = "".join(f.read_text() for f in (ROOT / "games" / slug / "js").glob("*.js"))
            self.assertIn(f'comeBack({{ slug: "{slug}", own: {{ label: "', js, slug)
        self.assertEqual(again.count('"Day streak"'), 1, "the one streak has one label; a game's own streak has another")

    def test_the_hub_and_the_front_page_carry_the_marks_the_script_fills(self):
        from aidaily import views
        for html in (play.hub_body(), views.puzzles_block("inrow")):
            for slug in play.WINDOW:
                self.assertIn(f'data-game="{slug}"', html)
            self.assertIn("data-play-line hidden", html)
            self.assertIn("data-state", html)
            self.assertIn("/assets/play.js?v=", html)

    def test_the_privacy_page_lists_the_key_its_purpose_and_its_lifetime(self):
        from aidaily import site
        import inspect
        text = inspect.getsource(site)
        i = text.index("<li><b>br:play</b>")
        entry = text[i:text.index("</li>", i)]
        for needle in ("finished", "day streak", "60 days", "TDDDG", "strictly necessary"):
            self.assertIn(needle, entry)
        self.assertIn("boardread:hc", text)


class History(unittest.TestCase):
    def test_the_window_decides_what_a_new_deal_must_avoid(self):
        h = {"tickerflip": {"2026-08-30": ["old"], "2026-11-01": ["a"], "2026-11-28": ["b", "a"], "2026-11-29": ["today"]}}
        self.assertEqual(play.avoid_of(h, "tickerflip", "2026-11-29"), {"a": "2026-11-28", "b": "2026-11-28"})
        self.assertEqual(play.avoid_of({}, "topfloor", "2026-11-29"), {})

    def test_a_published_puzzle_is_written_under_its_own_date(self):
        h = {}
        for slug in ("topfloor", "tickerflip", "face-the-figure"):
            f = ROOT / "games" / slug / "assets" / "data" / "today.json"
            play.record(h, slug, f)
            self.assertEqual(list(h[slug]), [json.loads(f.read_text())["date"]], slug)
            self.assertTrue(h[slug][json.loads(f.read_text())["date"]], slug)

    def test_every_game_has_a_window(self):
        self.assertEqual(play.WINDOW, {"topfloor": 30, "tickerflip": 90, "face-the-figure": 60})
        self.assertEqual({g[0] for g in play.GAMES}, set(play.WINDOW))


class DayLine(unittest.TestCase):
    """E114, 30 Nov: after the second game, one line for the day, built on the device from br:play."""
    def test_the_line_names_each_finished_game_its_score_and_the_streak(self):
        import subprocess
        js = """import { dayLine } from '%s';
const p = { days: { '2026-11-29': ['topfloor'], '2026-11-30': ['tickerflip', 'face-the-figure', 'topfloor'] },
            scores: { '2026-11-30': { tickerflip: '3/6', 'face-the-figure': '7/10', topfloor: 'floor 62' } } };
const two = { days: { '2026-11-30': ['tickerflip', 'topfloor'] }, scores: { '2026-11-30': { tickerflip: 'X/6', topfloor: 'floor 9' } } };
const one = { days: { '2026-11-30': ['tickerflip'] }, scores: { '2026-11-30': { tickerflip: '3/6' } } };
console.log(JSON.stringify([dayLine(p, '2026-11-30'), dayLine(two, '2026-11-30'), dayLine(one, '2026-11-30'), dayLine({ days: {} }, '2026-11-30')]));
""" % (ROOT / "games" / "topfloor" / "js" / "again.js")
        out = subprocess.run(["node", "--input-type=module", "-e", js], capture_output=True, text=True, timeout=60)
        self.assertEqual(json.loads(out.stdout), ["BoardRead 30 Nov: Topfloor floor 62, Tickerflip 3/6, Face the Figure 7/10, day streak 2",
                                                  "BoardRead 30 Nov: Topfloor floor 9, Tickerflip X/6, day streak 1", "", ""], out.stderr)

    def test_every_end_screen_carries_the_line_a_copy_button_and_its_score(self):
        for slug, score in (("tickerflip", 'score: extraNo ? "" : `${win ? guesses.length : "X"}/${ROWS}`'), ("face-the-figure", "score: `${correct}/${rounds.length}`"),
                            ("topfloor", "score: `floor ${F}`")):
            page = (ROOT / "games" / slug / "index.html").read_text()
            for needle in ('id="e-all" hidden', 'id="e-all-text"', 'id="e-all-copy"'):
                self.assertIn(needle, page, slug)
            self.assertIn(score, "".join(f.read_text() for f in (ROOT / "games" / slug / "js").glob("*.js")), slug)
        again = (ROOT / "games" / "topfloor" / "js" / "again.js").read_text()
        self.assertIn("https://boardread.news/play/?utm_source=share", again)
        self.assertNotIn("fetch(\"http", again, "the line is built on the device and sent nowhere")


class CatchUp(unittest.TestCase):
    """E116, 30 Nov: a finished day stays playable for a week; a late play counts for a game's statistics, never a streak."""
    def test_a_late_play_never_touches_a_streak_or_the_shared_day_record(self):
        again = (ROOT / "games" / "topfloor" / "js" / "again.js").read_text()
        self.assertIn("const rec = late ? readPlay() : mark(", again)
        self.assertIn("assets/data/days/${want}.json", again)
        self.assertIn('want < new Date().toISOString().slice(0, 10)', again, "only a day that is over")
        for slug, guard in (("topfloor", "if (!LATE) {"), ("face-the-figure", "if (!LATE) {"), ("tickerflip", "if (LATE) {")):
            js = "".join(f.read_text() for f in (ROOT / "games" / slug / "js").glob("*.js") if f.name != "again.js")
            self.assertIn(guard, js, slug)
            self.assertIn("puzzleOfDay()", js, slug)
            self.assertIn("late: LATE", js, slug)
            self.assertIn("!d.late", js, f"{slug}: a late day is not handed over as a played day")
            self.assertIn("if (LATE || document.hidden", js, f"{slug}: a catch-up page must not reload itself for the new day")
            self.assertIn("if (GONE) $(\"intro-fine\").textContent = \"That day's puzzle is no longer on file", js, f"{slug}: a day that is gone is said to be gone")

    def test_the_build_keeps_a_week_of_finished_puzzles_and_lists_them(self):
        import os
        was, live = os.environ.get("DESK_SITE_OFFLINE"), dict(play.LIVE)
        os.environ["DESK_SITE_OFFLINE"] = "1"
        try:
            play.LIVE.clear()
            for slug in play.WINDOW:
                play.LIVE[slug] = json.loads((ROOT / "games" / slug / "assets" / "data" / "today.json").read_text())
            day = play.LIVE["tickerflip"]["date"]
            nxt = (dt.date.fromisoformat(day) + dt.timedelta(days=1)).isoformat()
            with tempfile.TemporaryDirectory() as tmp:
                out = Path(tmp)
                (out / "play").mkdir()
                kept = play.keep_days(out, nxt)
                self.assertEqual(kept, {slug: [day] for slug in play.WINDOW})
                for slug in play.WINDOW:
                    self.assertEqual(json.loads((out / "play" / slug / "assets" / "data" / "days" / f"{day}.json").read_text())["date"], day)
                html = play.catch_up_body(kept)
                for slug in play.WINDOW:
                    self.assertIn(f'/play/{slug}/?day={day}', html)
                self.assertIn("adds nothing to a streak", html)
                self.assertEqual(play.keep_days(out, day), {slug: [] for slug in play.WINDOW}, "today's puzzle is not a catch-up day")
                late = (dt.date.fromisoformat(day) + dt.timedelta(days=play.CATCH_UP + 1)).isoformat()
                self.assertEqual(play.keep_days(out, late), {slug: [] for slug in play.WINDOW}, "older than a week is gone")
        finally:
            play.LIVE.clear(); play.LIVE.update(live)
            os.environ.pop("DESK_SITE_OFFLINE") if was is None else os.environ.__setitem__("DESK_SITE_OFFLINE", was)
        self.assertIn("/play/catch-up/", play.hub_body())


class Polish(unittest.TestCase):
    """Defects closed on 30 Nov after the two-phone pass."""
    def test_play_says_it_is_loading_while_the_answer_lists_are_on_their_way(self):
        js = (ROOT / "games" / "topfloor" / "js" / "topfloor.js").read_text()
        self.assertIn('btn.textContent = "Loading the answer lists…"', js)
        self.assertIn('btn.setAttribute("aria-busy", "true")', js)
        self.assertEqual(js.count("back();"), 2, "the button is put back on success and on failure")

    def test_a_real_answer_from_another_country_is_told_apart_from_an_unknown_one(self):
        js = ROOT / "games" / "topfloor" / "js"
        self.assertIn("s.whole(m.raw) !== null", (js / "lists.worker.js").read_text())
        page = (js / "topfloor.js").read_text()
        self.assertIn("`A real one, but not from ${p.where}. Try another.`", page)
        self.assertLess(page.index("if (!hit && away)"), page.index("missed(raw); nope("), "such an answer is not logged as missing from the lists")
        top = load("topfloor")
        top.wd_lookup = lambda names: {}
        places = [p for n in range(6) for p in top.build(START + dt.timedelta(days=n), ROOT / "queue", {})[0]["prompts"] if p.get("cc")]
        self.assertTrue(places)
        for p in places:
            self.assertTrue(p["where"] and p["text"].endswith(p["where"]), p["text"])

    def test_the_familiar_answers_come_from_the_categorys_own_class_when_they_are_on_file(self):
        top = load("topfloor")
        rows = [["Leica Camera", 60, 0, ["leicacamera"], []], ["SAP", 50, 0, ["sap"], []], ["Software AG", 30, 0, ["softwareag"], []], ["Hidden", 20, 0, ["hidden"], []]]
        with mock.patch.dict(top.EXAMPLES, {"software": {"DE": ["SAP", "Software AG", "Not On The List"], "": ["SAP"]}}, clear=True), \
                mock.patch.dict(top.EXTRAS, {"software": {"noexample": ["Hidden"]}}):
            self.assertEqual(top.pick_easy(rows, "software", cc="DE"), ["SAP", "Software AG"])
            self.assertEqual(top.pick_easy(rows, "software"), ["SAP", "Leica Camera"], "one on file, the list's own best known fills the rest")
            self.assertEqual(top.pick_easy(rows, "software", cc="FR"), ["Leica Camera", "SAP"], "no examples for that country: the list's order")

    def test_a_story_figure_belongs_to_the_company_its_headline_names(self):
        ftf = load("face-the-figure")
        base = {"id": "x", "created": "2026-11-30T08:00:00Z", "permalink": "https://boardread.news/s/x/"}
        self.assertEqual(ftf.article_figures({**base, "headlines": ["Black Friday sales rise 5.8% this year, with gains online and in stores"], "company": "Mastercard"}), [])
        got = ftf.article_figures({**base, "headlines": ["Poland signs $300 million Palantir deal to use AI in defense"], "company": "Palantir Technologies"})
        self.assertEqual([(f["noun"], f["show"]) for f in got], [("deal", "$300 million")])


class Archive(unittest.TestCase):
    """E041, 30 Nov: a finished day keeps a page: the answers and where they came from, as text a crawler can read."""
    def setUp(self):
        self.live = dict(play.LIVE)
        play.LIVE.clear()
        for slug in play.WINDOW:
            play.LIVE[slug] = json.loads((ROOT / "games" / slug / "assets" / "data" / "today.json").read_text())
        self.day = play.LIVE["tickerflip"]["date"]

    def tearDown(self):
        play.LIVE.clear(); play.LIVE.update(self.live)

    def test_a_day_is_filed_only_once_it_is_over(self):
        self.assertEqual(play.file_past_days({}, self.day)["days"], {}, "today's answers never go in")
        days = play.file_past_days({}, "2099-01-01")["days"]
        self.assertEqual(set(days[self.day]), set(play.WINDOW))
        kept = {"days": {self.day: {"tickerflip": {"no": 1, "word": "FIRST", "articles": []}}}}
        self.assertEqual(play.file_past_days(kept, "2099-01-01")["days"][self.day]["tickerflip"]["word"], "FIRST", "what was filed stays as filed")

    def test_the_day_page_gives_every_answer_and_its_source_as_text(self):
        import base64, re
        games = play.file_past_days({}, "2099-01-01")["days"][self.day]
        html = play.archive_day_body(self.day, games)
        word = base64.b64decode(play.LIVE["tickerflip"]["a"]).decode()[::-1].upper()
        self.assertIn(f"The word was <b>{word}</b>", html)
        for a in play.LIVE["tickerflip"]["articles"]:
            self.assertIn(a["url"], html)
        for p in play.LIVE["topfloor"]["prompts"]:
            self.assertIn(play.S.E(p["text"]), html)
        for r in play.LIVE["face-the-figure"]["rounds"]:
            self.assertIn(r["a"]["src"]["url"].replace("&", "&amp;"), html)
            self.assertIn(play.S.E(r["b"]["subject"]) + " was " + r["answer"], html)
        self.assertNotIn("<script", html, "a text page")
        self.assertGreater(len(re.sub(r"<[^>]+>", " ", html).split()), 150)

    def test_the_build_writes_the_index_a_page_per_day_and_the_sitemap_rows(self):
        import os
        was = os.environ.get("DESK_SITE_OFFLINE")
        os.environ["DESK_SITE_OFFLINE"] = "1"
        try:
            with tempfile.TemporaryDirectory() as tmp:
                out, sm = Path(tmp), []
                (out / "play").mkdir()
                self.assertEqual(play.build_archive(out, sm, "2099-01-01"), 1)
                index = (out / "play" / "archive" / "index.html").read_text()
                page = (out / "play" / "archive" / self.day / "index.html").read_text()
                self.assertIn(f"/play/archive/{self.day}/", index)
                self.assertIn("<h1", page)
                self.assertIn(f'rel="canonical" href="{play.S.SITE}/play/archive/{self.day}/"', page)
                self.assertIn((f"{play.S.SITE}/play/archive/{self.day}/", f"{self.day}T23:59:59Z"), sm)
                self.assertEqual(list(json.loads((out / "play" / "archive.json").read_text())["days"]), [self.day])
                sm2 = []
                play.build_archive(out, sm2, self.day)           # on the day itself nothing of it is published
                self.assertEqual(json.loads((out / "play" / "archive.json").read_text())["days"], {})
        finally:
            os.environ.pop("DESK_SITE_OFFLINE") if was is None else os.environ.__setitem__("DESK_SITE_OFFLINE", was)
        self.assertIn("/play/archive/", play.hub_body())


class NeverStale(unittest.TestCase):
    """1 Dec 2026: Face the Figure served 27 November's puzzle for days. Its script asked Wikidata about every name in
    a queue that grows daily (998 searches one after another, then ten class queries of 7 to 80 s), ran over the site
    build's 240 s, and the build put the committed puzzle up with one log line. Three things hold since: the upstream
    work is bounded and remembered, a day without a puzzle is an error in the build log, and the page says so."""
    def setUp(self):
        self.ftf, self.day = load("face-the-figure"), dt.date(2026, 12, 1)

    def test_a_thousand_names_and_a_slow_wikidata_stay_inside_the_time_given(self):
        import time
        names = {f"name{i}": (f"Name{i}", {}) for i in range(1000)}
        asked = []

        def slow(key, name):
            asked.append(key)
            time.sleep(0.02)
            return "Q" + key[4:] if int(key[4:]) % 2 else ""
        known, report, t = {}, [], time.monotonic()
        got = self.ftf.looked_up(names, known, self.day, report, seconds=0.3, find=slow)
        self.assertLess(time.monotonic() - t, 2, "the searches stop when their time is up, however many names there are")
        self.assertTrue(0 < len(asked) < 1000 and len(known) == len(asked), report)
        self.assertEqual(asked[:2], ["name0", "name1"], "the names are asked in the order given: newest stories first")
        self.assertIn("left for the next build", report[-1])
        self.assertEqual(got, {k: v[0] for k, v in known.items() if v[0]})
        before = len(asked)
        self.ftf.looked_up(names, known, self.day, [], seconds=0.3, find=slow)
        self.assertFalse(set(asked[before:]) & set(asked[:before]), "a name an earlier build asked about is not asked again")

    def test_what_a_build_learned_is_trusted_for_a_while_and_then_asked_again(self):
        names = {"nvidia": ("Nvidia", {}), "zzz": ("Zzz", {}), "old": ("Old", {}), "oldmiss": ("Old Miss", {})}
        ago = lambda n: (self.day - dt.timedelta(days=n)).isoformat()
        known = {"nvidia": ["Q182477", ago(3)], "zzz": ["", ago(3)], "old": ["Q1", ago(self.ftf.LOOKUP_KEEP + 1)],
                 "oldmiss": ["", ago(self.ftf.LOOKUP_MISS + 1)], "gone": ["Q9", ago(1)]}
        asked = []
        got = self.ftf.looked_up(names, known, self.day, [], find=lambda k, n: asked.append(k) or "Q2")
        self.assertEqual(sorted(asked), ["old", "oldmiss"])
        self.assertEqual(got, {"nvidia": "Q182477", "old": "Q2", "oldmiss": "Q2"})
        self.assertNotIn("gone", known, "a name no story carries any more is dropped from the file")

        def down(k, n):
            raise OSError("429")
        known = {"old": ["Q1", ago(self.ftf.LOOKUP_KEEP + 1)]}
        self.assertEqual(self.ftf.looked_up({"old": ("Old", {}), "new": ("New", {})}, known, self.day, [], find=down), {"old": "Q1"},
                         "Wikidata not answering costs the new names of one build, never the build")

    def test_a_business_is_told_from_its_classes_and_the_classes_are_remembered(self):
        calls = []
        inst = lambda ids: calls.append(("i", tuple(ids))) or {x: {"Q1": ["C1"], "Q2": ["C2"], "Q3": ["C1", "C3"], "Q4": []}[x] for x in ids}
        kind = lambda cs: calls.append(("k", tuple(cs))) or {c: {"C1": "b", "C2": "-", "C3": "bx"}[c] for c in cs}
        items, kinds, report = {}, {}, []
        got = self.ftf.businesses(["Q1", "Q2", "Q3", "Q4"], items, kinds, self.day, report, instance=inst, kind=kind)
        self.assertEqual(got, {"Q1"}, "a kind of business, and nothing a business is not (a central bank is a bank too)")
        self.assertEqual(len(calls), 2)
        self.assertEqual(self.ftf.businesses(["Q1", "Q2"], items, kinds, self.day, [], instance=inst, kind=kind), {"Q1"})
        self.assertEqual(len(calls), 2, "nothing is asked twice")
        self.assertNotIn("Q3", items)

        def down(_):
            raise OSError("timed out")
        report = []
        self.assertEqual(self.ftf.businesses(["Q1", "Q7"], items, kinds, self.day, report, instance=down, kind=down), {"Q1"},
                         "an item Wikidata does not class in time sits this build out")
        self.assertIn("1 left for the next build", report[-1])

    def test_the_site_build_hands_the_lookups_from_one_build_to_the_next(self):
        src = (ROOT / "aidaily" / "play.py").read_text()
        self.assertIn("face-the-figure", play.CARRY)
        self.assertIn('more = ["--lookups", str(carry)]', src)
        self.assertIn("read_state(f\"{slug}/assets/data/{CARRY[slug]}\")", src, "read back from the live site: CI keeps no cache")
        seed = json.loads((ROOT / "games" / "face-the-figure" / "assets" / "data" / play.CARRY["face-the-figure"]).read_text())
        self.assertGreater(len(seed["names"]), 100, "the committed file is the start when the site has none yet")
        lookups = {}
        with mock.patch.object(self.ftf, "search", lambda k, n: "Q1"), mock.patch.object(self.ftf, "classes_of", lambda ids: {x: ["C1"] for x in ids}), \
                mock.patch.object(self.ftf, "kinds_of", lambda cs: {c: "b" for c in cs}):
            self.assertEqual(self.ftf.wd_companies({"acme": ("Acme", {})}, lookups, self.day, []), {"acme": "Q1"})
        self.assertEqual((lookups["names"]["acme"][0], lookups["items"]["Q1"][0], lookups["kinds"]["C1"][0]), ("Q1", ["C1"], "b"))

    def test_only_recent_stories_send_names_to_wikidata(self):
        posts = [{"created": "2026-10-01T08:00:00+00:00", "n": "old"}, {"created": "2026-11-29T08:00:00+00:00", "n": "b"},
                 {"created": "2026-12-01T08:00:00+00:00", "n": "a"}, {"n": "undated"}]
        self.assertEqual([d["n"] for d in self.ftf.recent(posts, self.day)], ["a", "undated", "b"])

    def test_a_day_without_a_puzzle_is_an_error_in_the_log_and_keeps_the_last_published_one(self):
        import contextlib, io
        committed = (ROOT / "games" / "tickerflip" / "assets" / "data" / "today.json").read_text()
        last = {**json.loads(committed), "date": "2026-11-30", "no": 4}
        was, behind = dict(play.LIVE), dict(play.BEHIND)
        try:
            with tempfile.TemporaryDirectory() as tmp:
                f = Path(tmp) / "today.json"
                f.write_text(committed)
                play.LIVE["tickerflip"] = last
                said = io.StringIO()
                with contextlib.redirect_stdout(said):
                    play.stale_puzzle("tickerflip", f, committed, "2026-12-01", "the puzzle script ran over 240 s")
                self.assertEqual(json.loads(f.read_text())["date"], "2026-11-30", "yesterday's, not the one committed weeks ago")
                self.assertEqual(play.BEHIND["tickerflip"], "2026-11-30")
                self.assertTrue(said.getvalue().startswith("::error "), "an annotation on the run, not a line nobody reads")
                self.assertIn("2026-12-01", said.getvalue())
                self.assertEqual(play.todo("tickerflip"), "Today's is not out yet")
                self.assertIn("Today's is not out yet", play.hub_body())
                play.LIVE["tickerflip"] = {"v": 0, "date": "2026-11-30"}        # another format: not put back up
                f.write_text(committed)
                with contextlib.redirect_stdout(io.StringIO()):
                    play.stale_puzzle("tickerflip", f, committed, "2026-12-01", "x")
                self.assertEqual(f.read_text(), committed)
        finally:
            play.LIVE.clear(); play.LIVE.update(was); play.BEHIND.clear(); play.BEHIND.update(behind)
        self.assertEqual(play.todo("tickerflip"), "Play today")
        src = (ROOT / "aidaily" / "play.py").read_text()
        self.assertNotIn("serving the committed one", src, "the quiet fallback is gone")
        self.assertIn("stale_puzzle(slug, today_json, committed, today, why)", src)

    def test_a_page_showing_an_older_puzzle_says_whose_day_it_is(self):
        import subprocess
        js = """import { behind } from '%s';
const now = new Date().toISOString().slice(0, 10);
console.log(JSON.stringify([behind('2026-11-27', ''), behind(now, ''), behind('2026-11-27', '2026-11-27')]));
""" % (ROOT / "games" / "topfloor" / "js" / "again.js")
        out = subprocess.run(["node", "--input-type=module", "-e", js], capture_output=True, text=True, timeout=60)
        self.assertEqual(json.loads(out.stdout), ["Today's puzzle is not out yet. This is the one from 27 November.", "", ""], out.stderr)
        again = (ROOT / "games" / "topfloor" / "js" / "again.js").read_text()
        self.assertIn('if (old) nx.prepend(old + " ");', again, "the end screen says it too: a returning player lands there")
        for slug, main in (("topfloor", "topfloor.js"), ("tickerflip", "tickerflip.js"), ("face-the-figure", "ftf.js")):
            js = (ROOT / "games" / slug / "js" / main).read_text()
            self.assertIn('if (behind(data.date, LATE)) $("intro-fine").textContent = behind(data.date, LATE);', js, slug)
            self.assertEqual((ROOT / "games" / slug / "js" / "again.js").read_text(), again, f"{slug}: one again.js")


    def test_a_page_never_runs_the_scripts_of_two_builds(self):
        import shutil
        for slug in play.WINDOW:
            with tempfile.TemporaryDirectory() as tmp:
                dest = Path(tmp) / slug
                shutil.copytree(ROOT / "games" / slug, dest, ignore=play.SKIP)
                v = play.stamp(dest)
                page = (dest / "index.html").read_text()
                self.assertEqual(page.count(f'.js?v={v}"'), 1, slug)
                self.assertEqual(page.count(f'.css?v={v}"'), 1, slug)
                self.assertIn('src="/assets/theme.js"', page, "the site's own script keeps its address")
                for f in dest.glob("js/*.js"):
                    js = f.read_text()
                    self.assertNotRegex(js, r'"\./[\w.-]+\.js"', f"{slug}/{f.name}: a module or worker named without the version")
                self.assertIn(f'"./again.js?v={v}"', next(dest.glob("js/*.js")).read_text() + "".join(f.read_text() for f in dest.glob("js/*.js")))
                (dest / "js" / "again.js").write_text((ROOT / "games" / slug / "js" / "again.js").read_text() + "\n// changed\n")
                shutil.copy(ROOT / "games" / slug / "index.html", dest / "index.html")
                for f in (ROOT / "games" / slug / "js").glob("*.js"):
                    if f.name != "again.js":
                        shutil.copy(f, dest / "js" / f.name)
                self.assertNotEqual(play.stamp(dest), v, "another build, another address")


class OnlyArticlesWithAPage(unittest.TestCase):
    """Site audit, 1 Dec 2026: Tickerflip's extra words cited article 2026-11-30-1028-1, published by the desk and held
    back from the site for an empty body, so the link was a 404. A game uses only what a reader can open, and a puzzle
    already out loses the article too. Same day: the owner's spelling is BoardRead, on the tab and in every credit."""

    def setUp(self):
        self.shown = dict(play.SHOWN)
        self.addCleanup(lambda: (play.SHOWN.clear(), play.SHOWN.update(self.shown)))

    def queue(self, tmp, posts):
        for d in posts:
            (Path(tmp) / d["id"]).mkdir()
            (Path(tmp) / d["id"] / "post.json").write_text(json.dumps(d))
        return Path(tmp)

    def post(self, pid, head, company):
        return {"id": pid, "status": "published", "created": "2026-12-01T08:00:00+00:00", "headlines": [head], "company": company,
                "dek": f"{company} said revenue rose to $4.7 billion.", "body": "Text.", "sources": ["Reuters"], "source_urls": ["https://example.com/a"]}

    def test_no_builder_uses_an_article_without_a_page(self):
        day = dt.date(2026, 12, 1)
        with tempfile.TemporaryDirectory() as tmp:
            q = self.queue(tmp, [self.post("2026-12-01-0800-1", "Siemens lifts its outlook after record orders", "Siemens"),
                                 self.post("2026-12-01-0900-1", "Zalando plans a buyback as profit climbs", "Zalando")])
            shown = {"2026-12-01-0800-1"}
            flip = load("tickerflip")
            self.assertEqual({x["id"] for x in flip.load_posts(q, shown)}, shown)
            self.assertEqual(len(flip.load_posts(q)), 2, "no list given: the script alone still reads the queue")
            data, _, _ = flip.build(day, q, ROOT / "games/tickerflip/assets/data/words.txt", shown=shown)
            self.assertNotIn("0900-1", json.dumps(data))
            self.assertNotIn("zalando", data["extra"])
            self.assertEqual({d["id"] for d in load("face-the-figure").read_queue(q, shown)}, shown)
            self.assertEqual([n for n, _ in load("topfloor").boardread_names(q, day, shown).values()], ["Siemens"])
            for slug in play.WINDOW:
                src = (ROOT / "games" / slug / "build_data.py").read_text()
                self.assertIn('"--shown"', src, slug)
                self.assertIn("load_shown(a.shown)", src, slug)

    def test_the_site_build_hands_every_script_the_list(self):
        seen = {}

        def fake(cmd, **kw):
            if "--shown" in cmd:
                seen[Path(cmd[1]).parent.name] = json.loads(Path(cmd[cmd.index("--shown") + 1]).read_text())
            return mock.Mock(returncode=1, stdout="", stderr="stopped by the test")
        play.SHOWN.clear()
        play.SHOWN.update(ids={"2026-12-01-0800-1"}, heads={"A"})
        with tempfile.TemporaryDirectory() as tmp, mock.patch.dict("os.environ", {"DESK_SITE_OFFLINE": "0"}), \
                mock.patch.object(play, "published_today", return_value=None), mock.patch.object(play, "read_state", return_value={}), \
                mock.patch.object(play, "teaser"), mock.patch.object(play.subprocess, "run", side_effect=fake), mock.patch("builtins.print"):
            play.copy_games(Path(tmp))
            self.assertEqual(seen, {slug: ["2026-12-01-0800-1"] for slug in play.WINDOW})
            self.assertEqual(list(Path(tmp).rglob("shown.json")), [], "the list is the build's, it is not published")

    def test_a_puzzle_already_out_loses_the_article(self):
        play.SHOWN.clear()
        play.SHOWN.update(ids={"2026-11-30-0227-2"}, heads={"On the site"})
        art = lambda i: {"id": i, "h": "H", "src": "Reuters", "url": f"https://boardread.news/s/{i}/"}
        flip = {"date": "2026-12-01", "articles": [art("2026-11-30-0227-2")], "credit": "every word in Boardread's articles.",
                "more": [{"a": "x", "articles": [art("2026-11-30-1028-1"), art("2026-11-30-0227-2")]}, {"a": "y", "articles": [art("2026-11-30-1028-1")]}]}
        out = play.tidy("tickerflip", flip)
        self.assertEqual([[a["id"] for a in m["articles"]] for m in out["more"]], [["2026-11-30-0227-2"], []], "an extra word keeps its number")
        self.assertEqual(out["credit"], "every word in BoardRead's articles.")
        gone = dict(flip, articles=[art("2026-11-30-1028-1")])
        self.assertIsNone(play.tidy("tickerflip", gone), "the day's word rests on that article alone: a new deal")
        self.assertEqual(play.tidy("tickerflip", gone, past=True)["articles"], [], "a finished day is never dealt again")
        card = lambda head: {"subject": "S", "headline": head, "src": {"name": "Boardread", "url": "https://example.com/", "label": "Boardread story"}}
        wd = {"subject": "W", "src": {"name": "Wikidata", "url": "https://www.wikidata.org/wiki/Q1", "label": "Wikidata"}}
        ftf = {"date": "2026-12-01", "rounds": [{"a": card("On the site"), "b": wd}], "pool": [card("On the site"), card("Withdrawn"), wd]}
        kept = play.tidy("face-the-figure", ftf)
        self.assertEqual([f.get("headline") for f in kept["pool"]], ["On the site", None])
        self.assertEqual(kept["rounds"][0]["a"]["src"], {"name": "BoardRead", "url": "https://example.com/", "label": "BoardRead story"})
        self.assertIsNone(play.tidy("face-the-figure", dict(ftf, rounds=[{"a": card("Withdrawn"), "b": wd}])))
        top = {"date": "2026-12-01", "prompts": [{"id": "boardread", "src": "boardread", "text": "Name a company in today’s Boardread", "n": 2, "rare": ["B"], "easy": ["A", "B"],
                                                   "entries": [["A", 9, 0, ["a"], [], "On the site"], ["B", 3, 1, ["b"], [], "Withdrawn"]]}]}
        q = play.tidy("topfloor", top)["prompts"][0]
        self.assertEqual((q["text"], q["n"], q["rare"], q["easy"], [e[0] for e in q["entries"]]), ("Name a company in today’s BoardRead", 1, [], ["A"], ["A"]))
        play.SHOWN.clear()
        self.assertEqual(play.tidy("tickerflip", gone)["articles"][0]["id"], "2026-11-30-1028-1", "a build that does not know the site's articles removes nothing")

    def test_the_kept_puzzle_of_the_day_is_tidied_or_dealt_again(self):
        art = lambda i: {"id": i, "h": "H", "src": "", "url": f"https://boardread.news/s/{i}/"}
        committed = json.loads((ROOT / "games/tickerflip/assets/data/today.json").read_text())
        live = dict(committed, date="2026-12-01", credit="Boardread's articles", articles=[art("gone-1")], more=[])
        ran = []

        def fake(cmd, **kw):
            ran.append(Path(cmd[1]).parent.name)
            return mock.Mock(returncode=1, stdout="", stderr="stopped by the test")
        for ids, dealt in (({"gone-1"}, False), ({"other"}, True)):
            ran.clear(); play.SHOWN.clear(); play.SHOWN.update(ids=ids, heads=set())
            with tempfile.TemporaryDirectory() as tmp, mock.patch.dict("os.environ", {"DESK_SITE_OFFLINE": "0"}), \
                    mock.patch.object(play, "GAMES", [g for g in play.GAMES if g[0] == "tickerflip"]), mock.patch.object(play, "read_state", return_value={}), \
                    mock.patch.object(play, "published_today", return_value=json.dumps(live)), mock.patch.object(play, "record"), \
                    mock.patch.object(play, "teaser"), mock.patch.object(play.subprocess, "run", side_effect=fake), mock.patch("builtins.print"):
                play.copy_games(Path(tmp))
                served = json.loads((Path(tmp) / "play/tickerflip/assets/data/today.json").read_text())
            self.assertEqual("tickerflip" in ran, dealt)
            if not dealt:
                self.assertEqual((served["credit"], served["date"]), ("BoardRead's articles", "2026-12-01"))

    def test_the_archive_does_not_link_an_article_taken_off_the_site(self):
        play.SHOWN.clear()
        play.SHOWN.update(ids={"here-1"}, heads=set())
        day = {"tickerflip": {"no": 4, "word": "RALLY", "clue": "a word from a headline", "articles": [
            {"h": "Here", "src": "", "url": "https://boardread.news/s/here-1/"}, {"h": "Gone", "src": "", "url": "https://boardread.news/s/gone-1/"}]},
            "topfloor": {"no": 4, "prompts": [{"text": "Name a company in today’s Boardread", "n": 7, "easy": [], "rare": [], "src": "boardread"}]}}
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(play, "read_state", return_value={"v": 1, "days": {"2026-11-30": day}}), \
                mock.patch.object(play.S, "put") as put, mock.patch.dict(play.LIVE, {}, clear=True):
            (Path(tmp) / "play").mkdir()
            play.build_archive(Path(tmp), [], "2026-12-01")
            text = (Path(tmp) / "play/archive.json").read_text() + "".join(str(c.args[2]) for c in put.call_args_list)
        self.assertNotIn("gone-1", text)
        self.assertIn("here-1", text)
        self.assertNotIn("Boardread", text)

    def test_a_sport_article_has_a_page_too(self):
        news, sport = {"id": "n-1", "headlines": ["News"], "published": "2026-12-01T08:00:00+00:00"}, {"id": "s-1", "headlines": ["Sport"], "published": "2026-12-01T09:00:00+00:00"}
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(play, "copy_games", return_value=[]), mock.patch.object(play, "hub_card"), \
                mock.patch.object(play, "build_archive"), mock.patch.object(play, "keep_days", return_value={}), mock.patch.object(play.S, "put"), \
                mock.patch.object(play.S, "page"), mock.patch.object(play, "hub_body"), mock.patch.object(play, "catch_up_body"):
            (Path(tmp) / "play").mkdir()
            play.build(Path(tmp), [news], [], pages=[sport, news])
        self.assertEqual((play.SHOWN["ids"], play.SHOWN["heads"]), ({"n-1", "s-1"}, {"News", "Sport"}))
        self.assertIn("play.build(out, shown, sm, pages=everything)", (ROOT / "aidaily/sitepages.py").read_text())

    def test_the_name_is_BoardRead_everywhere_a_game_writes_it(self):
        for slug in play.WINDOW:
            page = (ROOT / "games" / slug / "index.html").read_text()
            self.assertRegex(page, r"<title>[^<|]+ · BoardRead</title>", f"{slug}: the tab reads like every other page of the site")
            for f in [ROOT / "games" / slug / "build_data.py", ROOT / "games" / slug / "index.html", *(ROOT / "games" / slug / "js").glob("*.js")]:
                said = [ln for ln in f.read_text().splitlines() if "Boardread" in ln and "User-Agent" not in ln]
                self.assertEqual(said, [], f"{f.name}: the name is BoardRead")

    def test_a_phone_key_is_as_wide_as_ten_in_a_row_allow(self):
        css = (ROOT / "games/tickerflip/css/tickerflip.css").read_text()
        phone = css[css.index("@media (max-width: 520px)"):]
        phone = phone[:phone.index("\n}\n")]
        self.assertIn(".krow { gap: 2px; }", phone)
        self.assertIn(".kb { padding-left: 2px; padding-right: 2px; }", phone)
        self.assertIn(".key::before", phone, "taps in the gaps count for the nearest key")
        self.assertGreaterEqual((390 - 4 - 9 * 2) / 10, 36.5, "the visible key at 390 px")


class TeaserLayout(unittest.TestCase):
    """Topfloor teaser, 1 Dec 2026: the ladder ran through the line under it and the card was white. Since design v3 the card
    stands on the field (templates.FIELD), a light grey, so "clear" means the ground and nothing else."""
    def draw(self, text, tiers=5):
        import tempfile
        from pathlib import Path
        try:
            from PIL import Image
        except ImportError:
            self.skipTest("no Pillow")
        with tempfile.TemporaryDirectory() as d:
            dest = Path(d)
            (dest / "assets" / "data").mkdir(parents=True)
            (dest / "assets" / "data" / "today.json").write_text(json.dumps({
                "date": "2026-12-01", "no": 6, "prompts": [{"text": text}] * 7,
                "tiers": [{"name": n} for n in ("Lobby", "Mezzanine", "Corner office", "Penthouse", "Helipad")[:tiers]]}))
            self.assertTrue(play.teaser("topfloor", dest))
            return Image.open(dest / "assets" / "teaser.jpg").convert("L")

    def test_the_field_and_nothing_between_the_ladder_and_the_footer_rule(self):
        for text in ("Name a software company from Canada", "Name a software company from Canada that was founded before the year two thousand "
                     "and has more than ten thousand employees worldwide and sells to banks", "Name one"):
            im = self.draw(text)
            from aidaily import templates as T
            ground = round(sum(int(T.FIELD[i:i + 2], 16) for i in (1, 3, 5)) / 3)
            self.assertAlmostEqual(im.getpixel((5, 5)), ground, delta=3)                     # the field, not white and not ink
            band = im.crop((0, play.TEASER - 190 - 22, play.TEASER, play.TEASER - 190 - 3))   # just above the footer rule
            self.assertAlmostEqual(min(band.getdata()), ground, delta=3, msg=text)            # no ladder rung or text darker than it
            self.assertAlmostEqual(max(band.getdata()), ground, delta=3, msg=text)


if __name__ == "__main__":
    unittest.main()
