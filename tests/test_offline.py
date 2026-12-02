"""The installable app (E052): a standalone manifest with a Play shortcut, and a service worker that only the installed app
registers, caching the site's own files and the last front page."""
import json
import re
import subprocess
import unittest
from pathlib import Path

from aidaily import offline
from test_site_features import Features

ROOT = Path(__file__).resolve().parent.parent


class Manifest(unittest.TestCase):
    def test_standalone_with_play_and_icons(self):
        m = offline.manifest("", "Tag")
        self.assertEqual(m["display"], "standalone")
        self.assertEqual(m["start_url"], "/")
        self.assertIn("/play/", [s["url"] for s in m["shortcuts"]])
        self.assertEqual({i["sizes"] for i in m["icons"]}, {"192x192", "512x512"})

    def test_worker_caches_the_shell_and_only_the_front_page(self):
        js = offline.worker("", "abc12345", "f00", ["LibreFranklin-400.woff2", "Newsreader-var.woff2"])
        shell = json.loads(re.search(r"const SHELL = (\[.*?\]);", js).group(1))
        self.assertIn("/assets/site-views-reader.css?v=abc12345", shell)
        self.assertIn("/fonts/Newsreader-var.woff2?v=f00", shell)
        self.assertIn("/fonts/LibreFranklin-400.woff2", shell)
        self.assertIn('const FRONT = "/"', js)
        self.assertIn("url.pathname === FRONT", js)  # a page is kept only when it is the front page
        self.assertIn("url.origin !== location.origin", js)  # never another host
        self.assertIn('"boardread-abc12345-f00"', js)
        if subprocess.run(["node", "--version"], capture_output=True).returncode == 0:
            ok = subprocess.run(["node", "-e", "require('vm').createScript(require('fs').readFileSync(0,'utf8'))"], input=js, text=True)
            self.assertEqual(ok.returncode, 0)

    def test_site_js_registers_only_in_the_installed_app(self):
        js = (ROOT / "assets-site" / "site.js").read_text()
        block = js[js.index("display-mode: standalone"):]
        self.assertLess(block.index("if (!app"), block.index("serviceWorker.register"))


class Built(Features):
    def test_build_writes_the_worker_and_the_shell_files_exist(self):
        js = self.read("sw.js")
        for path in json.loads(re.search(r"const SHELL = (\[.*?\]);", js).group(1)):
            self.assertTrue((self.out / path.split("?")[0].lstrip("/")).exists(), path)
        self.assertEqual(json.loads(self.read("manifest.webmanifest"))["display"], "standalone")
        self.assertIn("Only if you install BoardRead as an app", self.read("privacy/index.html"))


class PlayCard(unittest.TestCase):
    def test_play_hub_has_a_dated_card_with_numbers_only(self):
        from aidaily import play
        import datetime as dt
        h = play.hub_card_html(dt.date(2026, 11, 30), {"topfloor": 3, "tickerflip": 2})
        self.assertIn("No. 3", h)
        self.assertIn("Monday 30 November 2026", h)
        self.assertNotIn("Face the Figure", h)  # a game without a puzzle today is left off


if __name__ == "__main__":
    unittest.main()
