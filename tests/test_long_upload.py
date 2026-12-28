"""The manual upload lane: it ran on any push to long-upload/*, with an unpinned action and no memory of what it had sent."""
import hashlib
import importlib.util
import json
import re
import tempfile
import unittest
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from unittest import mock

from aidaily import desk, shorts

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("long_upload", ROOT / "scripts" / "long_upload.py")
L = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(L)
FLOW = (ROOT / ".github" / "workflows" / "long-upload.yml").read_text()
SHA = hashlib.sha256(b"video").hexdigest()


class Workflow(unittest.TestCase):
    def test_dispatch_only_and_the_secrets_in_the_upload_step_alone(self):
        triggers = FLOW.split("\non:\n")[1].split("\npermissions:")[0]
        self.assertEqual(re.findall(r"(?m)^  (\w+):", triggers), ["workflow_dispatch"])
        step = FLOW.split("- name: Upload\n")[1].split("- name:")[0]
        self.assertEqual(FLOW.count("secrets."), step.count("secrets."))
        self.assertIn("default: true", triggers.split("notify:")[1])
        for block in re.findall(r"run: (\|\n(?:          .*\n)+|.*)", FLOW):
            self.assertNotIn("${{", block)  # inputs reach the shell as variables only


class Lane(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        (self.dir / "video.mp4").write_bytes(b"video")
        (self.dir / "thumbnail.jpg").write_bytes(b"jpg")
        self.title("A hand-made Short about Cuba")
        patch = mock.patch.object(desk, "STATE", self.dir)
        patch.start()
        self.addCleanup(patch.stop)
        self.sent = []

    def title(self, t):
        (self.dir / "yt_meta.json").write_text(json.dumps({"snippet": {"title": t}}))

    def http(self, method, url, headers=None, body=None, timeout=0):
        if "/feeds/" in url:
            return 404, {}, b""
        self.sent.append(url)
        if url == shorts.TOKEN_URL:
            return 200, {}, b'{"access_token": "t"}'
        if "thumbnails" in url:
            return 403, {}, b"{}"
        return (200, {"Location": "https://session"}, b"") if method == "POST" else (200, {}, b'{"id": "vid"}')

    def claim(self, sha=SHA, notify=True):
        with redirect_stdout(StringIO()):
            L.claim(self.dir, sha, "long-upload-x", notify, self.http)

    def test_another_file_than_the_one_named_is_refused(self):
        with self.assertRaises(SystemExit):
            self.claim("0" * 64)
        self.assertEqual(L._ledger()["attempted"], {})

    def test_the_same_file_and_the_same_title_are_never_sent_twice(self):
        self.claim()
        env = {"YT_CLIENT_ID": "a", "YT_CLIENT_SECRET": "b", "YT_REFRESH_TOKEN": "c"}
        with mock.patch.dict("os.environ", env), redirect_stdout(StringIO()):
            L.upload(self.dir, SHA, self.http)
            with self.assertRaises(SystemExit):
                L.upload(self.dir, SHA, self.http)
        self.assertEqual(L._ledger()["attempted"][SHA]["video_id"], "vid")  # a refused thumbnail does not lose it
        self.assertIn("notifySubscribers=true", " ".join(self.sent))
        with self.assertRaisesRegex(SystemExit, "file was already"):
            self.claim()
        (self.dir / "video.mp4").write_bytes(b"re-rendered")
        self.title("A  hand-made short about CUBA!")
        with self.assertRaisesRegex(SystemExit, "title"):
            self.claim(hashlib.sha256(b"re-rendered").hexdigest())

    def test_the_fourth_upload_of_a_day_does_not_notify(self):
        rows = {str(i): {"at": desk.now().isoformat(), "title": f"t{i}", "notify": True} for i in range(3)}
        (self.dir / "long-uploads.json").write_text(json.dumps({"attempted": rows}))
        self.claim()
        self.assertFalse(L._ledger()["attempted"][SHA]["notify"])


if __name__ == "__main__":
    unittest.main()
