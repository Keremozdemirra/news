import unittest


class CorrectionReplies(unittest.TestCase):
    """2 Dec 2026: a wrong correction ("former Nvidia CEO") went out as replies on four platforms."""
    def test_every_reply_is_deleted_and_recorded(self):
        import tempfile, json, pathlib
        from unittest import mock
        from aidaily import withdraw, desk
        with tempfile.TemporaryDirectory() as d:
            q = pathlib.Path(d)
            (q / "p1").mkdir()
            post = {"id": "p1", "corrections": {"abc": {"telegram": {"id": "93"}, "threads": {"id": "18"}, "instagram": {"id": "17"},
                                                        "bluesky": {"skipped": "no copy"}}}}
            (q / "p1" / "post.json").write_text(json.dumps(post))
            calls = []

            class C:
                env = {"TG_CHANNEL": "@x"}

                def call(self, *a):
                    calls.append(a)
                    return {}

                def delete(self, rid):
                    calls.append(("ig", rid))
                    return True
            with mock.patch.object(desk, "QUEUE", q):
                self.assertEqual([r[0] for r in withdraw.correction("p1", "abc")], ["telegram", "threads", "instagram"])
                self.assertEqual(calls, [])
                rows = withdraw.correction("p1", "abc", delete=True, factories={"telegram": C, "threads": C, "instagram": C})
            self.assertEqual([r[3] for r in rows], ["deleted"] * 3)
            self.assertIn(("ig", "17"), calls)
            saved = json.loads((q / "p1" / "post.json").read_text())["corrections"]["abc"]
            self.assertTrue(all(saved[ch].get("removed") for ch in ("telegram", "threads", "instagram")))


class OnlySomeCopies(unittest.TestCase):
    """9 Dec 2026: the owner wanted Telegram 159 gone and its Threads and Bluesky copies kept."""
    def test_only_the_named_platform_is_touched(self):
        import tempfile, json, pathlib
        from unittest import mock
        from aidaily import withdraw, desk
        with tempfile.TemporaryDirectory() as d:
            q = pathlib.Path(d)
            (q / "p1").mkdir()
            post = {"id": "p1", "platforms": {"telegram": {"id": "159", "url": "https://t.me/x/159"},
                                              "threads": {"id": "18", "url": "https://www.threads.com/@x/post/A"}}}
            (q / "p1" / "post.json").write_text(json.dumps(post))
            with mock.patch.object(desk, "QUEUE", q), mock.patch.object(withdraw, "short_of", return_value=""):
                rows = withdraw.run("p1", only={"telegram"})
            self.assertEqual([r[0] for r in rows], ["telegram"])
