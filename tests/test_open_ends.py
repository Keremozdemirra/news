"""Three open ends, 28 Dec 2026: onrecord.yml's whisper cache, Bluesky's video fetch and limit, a report opening in lowercase."""
import unittest
from pathlib import Path
from unittest import mock

from aidaily import accuracy, platforms, postcheck

WORKFLOWS = Path(__file__).resolve().parents[1] / ".github" / "workflows"


class Whisper(unittest.TestCase):
    def test_onrecord_restores_and_saves_the_cache_publish_uses(self):
        own = "key: whisper-${{ runner.os }}-${{ hashFiles('scripts/ensure-tools.sh') }}"
        text = (WORKFLOWS / "onrecord.yml").read_text()
        self.assertEqual(text.count(own), 2)
        self.assertIn("actions/cache/restore@", text)
        self.assertIn("actions/cache/save@", text)
        self.assertIn(own, (WORKFLOWS / "publish.yml").read_text())


class BlueskyVideo(unittest.TestCase):
    URL = "https://cdn.jsdelivr.net/gh/o/r@abc123/2026-12-28-0001-1/video.mp4"

    def send(self, data):
        with mock.patch.dict("os.environ", {"BSKY_HANDLE": "h.example", "BSKY_APP_PASSWORD": "not-a-password"}):
            c = platforms.Bluesky()
        asked = []
        sess = {"accessJwt": "j", "did": "d", "didDoc": {"service": [{"id": "#atproto_pds", "serviceEndpoint": "https://pds.example"}]}}
        with mock.patch.object(c, "xrpc", return_value=sess), mock.patch.object(c, "_service_auth", return_value="t"), \
                mock.patch.object(c, "fetch", side_effect=lambda u: asked.append(u) or data), \
                mock.patch.object(c, "_open", side_effect=platforms.PlatformError("stop here")) as sent:
            with self.assertRaises(platforms.VideoFailed) as got:
                c.post_video({"id": "p"}, {"url": self.URL, "height": 1350})
        return asked, sent, str(got.exception)

    def test_the_bytes_come_from_the_media_commit_not_the_cdn(self):
        asked, _, _ = self.send(b"mp4")
        self.assertEqual(asked, ["https://raw.githubusercontent.com/o/r/abc123/2026-12-28-0001-1/video.mp4"])

    def test_a_file_over_the_limit_is_not_uploaded_and_the_card_goes(self):
        with mock.patch.object(platforms.Bluesky, "MAX_VIDEO_BYTES", 2):
            _, sent, why = self.send(b"mp4")
        sent.assert_not_called()
        self.assertIn("over the 2 limit", why)


class Lowercase(unittest.TestCase):
    def test_a_report_that_opens_in_lowercase_is_repaired(self):
        body = "the models include strong safeguards. Both models have stronger 3D skills."
        self.assertTrue(accuracy.fragments(body))
        fixed = postcheck.capitalise_starts(body)
        self.assertEqual(fixed, "T" + body[1:])
        self.assertEqual(accuracy.fragments(fixed), [])

    def test_a_sentence_without_its_subject_is_not_dressed_up(self):
        dek = "is set for March 2027 and operations for 2029."
        self.assertEqual(postcheck.capitalise_starts(dek), dek)
        self.assertTrue(accuracy.fragments(dek))

    def test_names_written_in_lowercase_stay(self):
        for text in ("iPhone sales rose.", "eBay cut jobs.", "xAI raised money.", "adidas named a chief.", "x.ai opened an office."):
            self.assertEqual(postcheck.capitalise_starts(text), text)
            self.assertEqual(accuracy.fragments(text), [], text)


if __name__ == "__main__":
    unittest.main()
