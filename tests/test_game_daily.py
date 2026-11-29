"""Kerem, 29 Nov: the questions change every day in every game. Thirty days are dealt one after another, each fed the
history of the days before it, as aidaily/play.py does at site build, and nothing may come back inside its window."""
import datetime as dt, importlib.util, json, random, sys, tempfile, unittest
from pathlib import Path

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
            tf.load_posts = lambda q: [{**p, "day": day.isoformat()} for p in posts]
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
        ftf.read_queue = lambda q: []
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

    def test_topfloor_categories_come_back_as_late_as_the_pool_allows(self):
        top = load("topfloor")
        top.wd_lookup = lambda names: {}            # no network: the Boardread prompt gives way to a seventh list
        days = run("topfloor", lambda day, avoid: top.build(day, ROOT / "queue", avoid)[0], top.keys_of)
        pool = len(top.POOL)
        want = min(play.WINDOW["topfloor"], pool // 7)       # P categories, seven a day at most: none sooner than P // 7 days
        gap, key = gaps(days)
        self.assertGreaterEqual(want, 1)
        if gap is not None:
            self.assertGreaterEqual(gap, want, f"{key} came back after {gap} days; a pool of {pool} allows {want}")
        order = sorted(days)
        for a, b in zip(order, order[1:]):
            self.assertNotEqual(days[a], days[b], "two days in a row with the same categories in the same order")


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


if __name__ == "__main__":
    unittest.main()
