"""The render baseline (scripts/render_baseline.py): the portable group matches the recorded manifest, the clock is the
frozen one, a changed file is named, and drawing the cards leaves the desk's settings as they were.

The full check runs in a subprocess so nothing it patches (desk.CONFIG, os.environ, datetime) can reach another test of a
shard that shares this process."""
import datetime
import importlib.util
import json
import os
import subprocess
import sys
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "scripts" / "render_baseline.py"
MANIFEST = ROOT / "tests" / "fixtures" / "render_baseline" / "manifest.json"


def load():
    spec = importlib.util.spec_from_file_location("render_baseline_under_test", SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def run(*args, env=None):
    return subprocess.run([sys.executable, str(SCRIPT), *args], cwd=ROOT, capture_output=True, text=True, timeout=120,
                          env={**os.environ, **(env or {})})


class Manifest(unittest.TestCase):
    def test_the_recorded_manifest_covers_every_layout_family(self):
        keys = list(json.loads(MANIFEST.read_text())["portable"])
        cards = [k for k in keys if k.startswith("cards/")]
        self.assertGreaterEqual(len(cards), 20)
        for stem in ("feed-photo", "feed-number", "feed-type", "feed-split", "feed-place", "feed-brief", "card-figure", "data-chart", "data-close",
                     "story-list", "story-number", "story-quiz", "cover-reel", "reel-cover", "og-article-photo", "og-article-no-photo", "slide-detail"):
            self.assertTrue(any(k.startswith(f"cards/{stem}") for k in keys), stem)
        site = [k for k in keys if k.startswith("site/")]
        for page in ("site/index.html", "site/feed.xml", "site/sitemap.xml", "site/sw.js", "site/impressum/index.html", "site/corrections/index.html"):
            self.assertIn(page, site)
        self.assertTrue(any(k.startswith("site/s/") for k in site))

    def test_every_hash_is_a_sha256(self):
        man = json.loads(MANIFEST.read_text())
        groups = [man["portable"]] + list(man["pixels"].values())
        for g in groups:
            for k, v in g.items():
                self.assertRegex(v, r"^[0-9a-f]{64}$", k)


class Check(unittest.TestCase):
    def test_the_portable_group_matches(self):
        r = run("--check", "--no-pixels", "--if-same-tools")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        if "not compared" in r.stdout:
            self.skipTest("baseline recorded with other tool versions than this machine's: " + r.stdout.strip())
        self.assertIn("render_baseline: OK", r.stdout)


    def test_settings_a_shell_may_carry_do_not_move_the_pages(self):
        r = run("--check", "--no-pixels", "--if-same-tools", env={"DESK_CONTACT_URL": "https://other.example", "DESK_MEDIA_REF": "abc", "DESK_SEC_CONTACT": "x"})
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertNotIn("differ", r.stdout)

    def test_a_site_url_override_is_refused_not_baked_in(self):
        r = run("--check", "--no-pixels", env={"DESK_SITE_URL": "https://other.example"})
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("DESK_SITE_URL is set", r.stdout + r.stderr)


class Helpers(unittest.TestCase):
    def setUp(self):
        self.rb = load()

    def test_diff_names_changed_missing_and_new_files(self):
        lines = self.rb.diff({"a": "1", "b": "2", "c": "3"}, {"a": "1", "b": "X", "d": "4"}, "portable")
        self.assertEqual(lines, ["  portable changed:      b", "  portable missing now:  c", "  portable new:          d"])
        self.assertEqual(self.rb.diff({"a": "1"}, {"a": "1"}, "portable"), [])

    def test_frozen_clock_restores_datetime_time_and_module_bindings(self):
        real_dt, real_time = datetime.datetime, time.time
        from aidaily import desk, site
        before = (desk.datetime, site.datetime)
        with self.rb.frozen_clock():
            self.assertEqual(desk.now(), self.rb.FROZEN)
            self.assertEqual(site.datetime.now(datetime.timezone.utc), self.rb.FROZEN)
            self.assertEqual(datetime.datetime.now(datetime.timezone.utc), self.rb.FROZEN)
            self.assertEqual(time.time(), self.rb.FROZEN.timestamp())
            self.assertTrue(isinstance(datetime.datetime.fromisoformat("2026-01-01T00:00:00+00:00"), real_dt))
        self.assertIs(datetime.datetime, real_dt)
        self.assertIs(time.time, real_time)
        self.assertEqual((desk.datetime, site.datetime), before)

    def test_no_aidaily_module_keeps_the_real_clock_class(self):
        """A module that bound `from datetime import datetime` before the freeze would read the wall clock and make the
        pages move with the minute: all of them, loaded or imported lazily, see the frozen class."""
        import pkgutil
        import aidaily
        import importlib
        for m in pkgutil.walk_packages(aidaily.__path__, "aidaily."):
            if m.name.endswith(("__main__", ".server")):
                continue
            importlib.import_module(m.name)
        real = datetime.datetime
        with self.rb.frozen_clock():
            stale = sorted(n for n, mod in sys.modules.items() if n.startswith("aidaily") and any(v is real for v in vars(mod).values()))
        self.assertEqual(stale, [])

    def test_the_frozen_clock_is_restored_after_an_exception(self):
        real_dt = datetime.datetime
        with self.assertRaises(RuntimeError), self.rb.frozen_clock():
            raise RuntimeError("boom")
        self.assertIs(datetime.datetime, real_dt)

    def test_google_fonts_links_become_local_font_faces(self):
        page = ('<link href="https://fonts.googleapis.com/css2?family=Libre+Franklin:wght@400;500;700;800&display=swap" rel="stylesheet">'
                '<link href="https://fonts.googleapis.com/css2?family=Newsreader:opsz,wght@6..72,400..700&display=swap" rel="stylesheet">')
        out = self.rb.localise(page)
        self.assertNotIn("googleapis", out)
        self.assertIn("LibreFranklin-800.woff2", out)
        self.assertIn("Newsreader-var.woff2", out)

    def test_a_missing_tool_is_a_stated_skip_unless_required(self):
        """Without Chrome the pixel group is skipped and says so; --require turns that into a failure."""
        rb = self.rb
        t = {"chrome": None, "ffmpeg": "x", "pillow": "1"}
        from unittest import mock
        out = []
        with mock.patch.object(rb, "tools", return_value=t), mock.patch.object(rb, "compute", return_value=({"portable": {}, "pixels": {}}, [])), \
                mock.patch("builtins.print", side_effect=lambda *a, **k: out.append(" ".join(map(str, a)))):
            self.assertEqual(rb.main(["--list"]), 0)
            self.assertEqual(rb.main(["--list", "--require"]), 1)
        self.assertTrue(any("Chrome not found" in line and "SKIPPED" in line for line in out), out)


class Isolation(unittest.TestCase):
    def test_drawing_the_cards_leaves_the_desk_as_it_was(self):
        """No desk.CONFIG key, environment variable, working directory or module binding survives a run (the CI shards
        share one process: a leak here would turn a later test red for the wrong reason)."""
        rb = load()
        from aidaily import desk, photometa, templates
        cfg, env, cwd = json.dumps(desk.CONFIG, sort_keys=True), dict(os.environ), os.getcwd()
        paths = (desk.QUEUE, desk.STATE, desk.HERE, desk.MEDIA, photometa.DESK, templates.NOW, datetime.datetime, time.time)
        tools = rb.tools()
        res, _notes = rb.compute(False, {"chrome": None, "ffmpeg": tools["ffmpeg"], "pillow": tools["pillow"]})
        self.assertTrue(res["portable"])
        man = json.loads(MANIFEST.read_text())
        if man["portable_tools"] == {"ffmpeg": tools["ffmpeg"], "pillow": tools["pillow"]}:
            self.assertEqual(rb.diff(man["portable"], res["portable"], "portable"), [])  # the same answer in-process as in the subprocess
        self.assertEqual(json.dumps(desk.CONFIG, sort_keys=True), cfg)
        self.assertEqual(dict(os.environ), env)
        self.assertEqual(os.getcwd(), cwd)
        self.assertEqual((desk.QUEUE, desk.STATE, desk.HERE, desk.MEDIA, photometa.DESK, templates.NOW, datetime.datetime, time.time), paths)

    def test_every_desk_json_reader_follows_the_fixture_not_the_checkout(self):
        """Review 2026-12-02: copy, photopool and relevance read desk.json (growth switches, labels) through a HERE of
        their own, so the baseline would have followed the checkout's live flags. Inside desk_env they read the work dir."""
        import tempfile
        rb = load()
        from aidaily import copy as copy_mod, photometa, photopool, relevance
        with tempfile.TemporaryDirectory() as t, rb.desk_env(Path(t)):
            (Path(t) / "desk.json").write_text(json.dumps({"growth": {"photo_pool": True, "photo_relevance": True, "so_what": True}}))
            self.assertTrue(photopool.enabled())
            self.assertTrue(relevance.enabled())
            self.assertTrue(copy_mod.switch("so_what"))
            self.assertTrue(photometa.DESK.is_relative_to(Path(t)))
            (Path(t) / "desk.json").write_text(json.dumps({"growth": {}}))
            self.assertFalse(photopool.enabled() or relevance.enabled() or copy_mod.switch("so_what"))


if __name__ == "__main__":
    unittest.main()
