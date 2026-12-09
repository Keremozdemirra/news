"""The Short's structures: varied, 20 to 45 seconds, every line from the published copy or the publisher's series."""
import unittest
from pathlib import Path
from datetime import date, timedelta
from unittest import mock

from aidaily import desk
from aidaily import shortforms as SF
from aidaily import shorts as SH
from test_desk import Tmp
from test_shorts import GROWTH_ON, post


def series(vals, start=date(2026, 8, 1)):
    return [[(start + timedelta(days=i)).isoformat(), v] for i, v in enumerate(vals)]


class Series(unittest.TestCase):
    """E123: two named series chosen by the story's type; no rotation away from the last Short's structure."""

    def test_a_figure_story_is_the_number_whatever_came_before(self):
        for last in (None, "figure", "story"):
            self.assertEqual(SF.choose({"story", "figure", "quote"}, last), "figure")
        self.assertEqual(SF.choose({"story", "quote"}, "story"), "story")
        self.assertEqual(SF.SERIES, {"figure": "The number", "story": "The story"})

    def test_quote_and_know_only_without_either_series(self):
        self.assertEqual(SF.choose({"quote", "know"}, None), "quote")
        self.assertIsNone(SF.choose(set(), "story"))


class Material(unittest.TestCase):
    def test_a_quote_needs_six_words_and_a_speaker(self):
        self.assertEqual(SF.quote_of(post(dek="She spoke on Bloomberg's “Horizons Middle East and Africa.”", body="")), "")
        q = "“We will not cut output while demand holds up this well,” the minister said on Friday."
        self.assertEqual(SF.quote_of(post(dek="", body=q)), q)

    def test_what_we_dont_know_is_a_published_sentence(self):
        u = "The company did not disclose the size of the loss."
        self.assertEqual(SF.unknown_of(post(body="Shares fell. " + u)), u)
        self.assertEqual(SF.unknown_of(post()), "")

    def test_structures_need_their_material(self):
        p = post()
        got = SF.post_structures(p, SH._light_story(p), SH.facts(p, 3))
        self.assertIn("story", got)
        self.assertNotIn("quote", got)
        self.assertNotIn("figure", got)


class Length(unittest.TestCase):
    def test_timelines_run_20_to_45_seconds(self):
        short = SF.timeline("b", [(["h"], 5.0), (["f"], 5.0), (["s"], 4.0)], "e")
        self.assertGreaterEqual(short[1], SF.MIN_SECONDS)
        self.assertIsNone(SF.timeline("b", [(["h"], 4.0), (["s"], 2.0)], "e"))  # too thin even stretched
        long = SF.timeline("b", [([str(i)], 7.0) for i in range(10)], "e")
        self.assertLessEqual(long[1], SF.MAX_SECONDS)
        pages = long[0]
        self.assertEqual((pages[0][3], pages[-1][3]), ("base", "end"))


class Data(unittest.TestCase):
    def test_the_number_of_the_day_is_a_high_low_or_big_move_from_the_series(self):
        flat = [100 + (i % 3) * 0.1 for i in range(60)]
        m = {"series": {"brent": series(flat[:-1] + [110.0]), "wti": series(flat)}}
        key, why = SF.data_pick(m, today=date(2026, 9, 30))
        self.assertEqual((key, why[0]), ("brent", "high"))
        value, caption, title, src = SF.data_text(m, key, why)
        self.assertEqual(value, "$110.00")
        self.assertIn("up $9.", caption)
        self.assertIn("on the day", caption)
        self.assertIn("Energy Information Administration", src)
        self.assertLessEqual(len(title), 100)

    def test_used_or_stale_series_are_skipped(self):
        flat = [100 + (i % 3) * 0.1 for i in range(60)]
        m = {"series": {"brent": series(flat[:-1] + [110.0])}}
        d = m["series"]["brent"][-1][0]
        self.assertIsNone(SF.data_pick(m, used={f"brent-{d}"}, today=date(2026, 9, 30)))
        self.assertIsNone(SF.data_pick(m, today=date(2026, 12, 30)))
        self.assertIsNone(SF.data_pick({"series": {"wti": series(flat)}}, today=date(2026, 9, 30)))


class Plan(Tmp):
    def test_youtube_no_photo_less_brief_or_number_short_by_default(self):
        with mock.patch.dict(desk.CONFIG, {"growth": dict(GROWTH_ON)}):
            now = desk.now().isoformat()
            for i, topic in enumerate(("Markets", "Economy", "Business")):
                self.write_post(f"p{i}", status="published", published=now, topic=topic, score=10,
                                headlines=[f"Story number {i} about rates and prices"], photo_file="", credit="")
            self.assertFalse([j for j in SH.plan_jobs({"last_structure": "story"}) if j["structure"] in ("brief", "data")])

    def test_the_brief_runs_once_a_day_and_is_recorded(self):
        with mock.patch.dict(desk.CONFIG, {"growth": dict(GROWTH_ON, shorts_photo_less=True)}):
            now = desk.now().isoformat()
            for i, topic in enumerate(("Markets", "Economy", "Business")):
                self.write_post(f"p{i}", status="published", published=now, topic=topic, score=10,
                                headlines=[f"Story number {i} about rates and prices"], photo_file="", credit="")
            job = SH.plan_next({"last_structure": "story"})
            self.assertEqual(job["structure"], "brief")
            self.assertTrue(job["markets"])
            self.assertIsNone(SH.plan_next({"last_structure": "story", "brief_day": f"{desk.now():%Y-%m-%d}"}))

    def test_metadata_for_the_brief_names_every_story_and_link(self):
        with mock.patch.dict(desk.CONFIG, {"site_url": "https://boardread.news"}):
            posts = [post(id=f"p{i}", headlines=[f"Headline {i}"]) for i in range(3)]
            m = SH.metadata_job({"structure": "brief", "posts": posts, "markets": False})
        d = m["snippet"]["description"]
        for i in range(3):
            self.assertIn(f"Headline {i}", d)
            self.assertIn(f"https://boardread.news/s/p{i}/", d)
        self.assertTrue(m["status"]["containsSyntheticMedia"])
        self.assertFalse(m["status"]["selfDeclaredMadeForKids"])
        self.assertLessEqual(len(m["snippet"]["title"]), 100)



class V3Contract(unittest.TestCase):
    def test_the_beats_are_ink_on_a_plate_or_the_field(self):
        from aidaily import reelcard as RC
        pts = series([4 + i * 0.01 for i in range(40)])
        html = RC.page("plain", SF.label("Number") + SF.big("4.4%") + SF.chart_svg(pts) + SF.line("A sentence in the serif."))
        for bad in ("rgba(", "border-radius", "linear-gradient", "#fff;", '"#fff"', "#c8102e", "#9aa0a8", "#3a3a3a"):
            self.assertNotIn(bad, html)
        self.assertIn("serif", html)


class Refuse(unittest.TestCase):
    def test_a_structure_without_its_material_is_refused(self):
        p = post()
        story = SH._light_story(p)
        for name in ("know", "quote", "figure"):
            self.assertIsNone(SF.post_timeline(name, p, story, "lower", SH.facts(p, 3), "Bloomberg"), name)


class GateSkip(Tmp):
    def test_a_brief_failing_three_times_never_stops_the_shorts(self):
        # 28 Nov: the brief failed the gate three times at 00:00 and, counted per day, stopped every Short
        from aidaily import cardvideo as CV
        from unittest import mock as _m
        brief = {"structure": "brief", "key": "brief-x", "posts": [], "markets": True}
        story = {"structure": "story", "key": "p1", "post": post(id="p1")}
        uploads = []

        def render(p, out):
            Path(out).write_bytes(b"x")
            return Path(out), ""

        def jobs(st=None):
            st = st or SH._state()
            return [j for j in (brief, story) if not SH.structure_blocked(st, j["structure"])]
        with _m.patch.dict(desk.CONFIG, {"growth": dict(GROWTH_ON)}), _m.patch.object(SH, "due", return_value=(True, "")), \
                _m.patch.object(SH, "plan_jobs", side_effect=jobs), _m.patch.object(SH, "access_token", return_value="t"), \
                _m.patch.object(SH, "build_plain", side_effect=CV.GateFail("empty band 20%")), \
                _m.patch.object(CV, "audit_file", return_value=[]), _m.patch.object(SH, "metadata_job", return_value={"snippet": {"title": "t"}}), \
                _m.patch("aidaily.videogate.check", return_value=[]), \
                _m.patch.object(SH, "upload", side_effect=lambda *a, **k: (uploads.append(1), f"v{len(uploads)}")[1]):
            for _ in range(4):
                self.assertTrue(SH.run(object(), render=render))
                st = SH._state()
                st["attempted"] = {}  # the same story again next round: this test is about the failures, not the queue
                SH._save(st)
        self.assertEqual(len(uploads), 4)  # a Short went out every run
        st = SH._state()
        self.assertEqual(st["failures"][f"{desk.now():%Y-%m-%d}"], {"brief": 3})  # the fourth run did not try it
        self.assertTrue(SH.structure_blocked(st, "brief"))
        self.assertFalse(SH.structure_blocked(st, "story"))

    def test_big_figures_stay_inside_the_safe_width(self):
        for fig in ("$3.642", "21.5 trillion", "0.2%", "500B won"):
            px = int(SF.big(fig).split("font-size:")[1].split("px")[0])
            self.assertLessEqual(px * 0.64 * len(fig), 760 + 1, fig)


if __name__ == "__main__":
    unittest.main()
