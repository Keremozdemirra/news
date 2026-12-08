"""Cover hooks and covers (samples until Kerem approves): true, plain, from the headline's own words; faithful when
read alone; covers inside the Reels safe area with no empty band."""
import shutil
import subprocess
import unittest
from pathlib import Path

from aidaily import covers as CO
from aidaily import hooks as HK
from aidaily import render

PUB = "Sarawak's GPS wins a record 29 state seats unopposed on nomination day GPS needs 13 of the 53 remaining seats."
HAVE = shutil.which("ffmpeg") and (Path(render.CHROME).exists() if render.CHROME.startswith("/") else shutil.which(render.CHROME))


class Gate(unittest.TestCase):
    """E067: frame 0 states what happened in one sentence of 30 to 95 characters, from the headline's own words."""

    def test_a_true_full_sentence_claim_passes(self):
        self.assertEqual(HK.gate("Sarawak's GPS wins a record 29 seats unopposed", "29", PUB), [])

    def test_hype_new_words_numbers_length_and_key_fail(self):
        for claim, key, why in (("Shocking win for GPS in Sarawak seats", "", "hype"),
                                ("Sarawak's GPS wins a record 30 seats unopposed", "", "number"),
                                ("Sarawak's GPS wins a landslide victory today", "", "not in the published"),
                                ("GPS wins", "", "characters"),
                                ("Does Sarawak's GPS win 29 seats unopposed?", "", "question"),
                                ("Sarawak's GPS wins a record 29 seats unopposed", "Malaysia", "highlighted")):
            self.assertTrue(any(why in p for p in HK.gate(claim, key, PUB)), claim)

    def test_a_claim_that_misleads_read_alone_is_rewritten_or_refused(self):
        calls = []

        def ask(prompt):
            calls.append(prompt)
            if prompt.startswith("A news cover"):
                return "MISLEADING"
            return '{"claim": "Sarawak\'s GPS wins a record 29 seats unopposed", "key": "29"}'
        claim, key, probs = HK.write({"headlines": ["Sarawak's GPS wins a record 29 state seats unopposed on nomination day"],
                                      "dek": "GPS needs 13 of the 53 remaining seats."}, ask)
        self.assertTrue(probs)  # refused after three tries
        self.assertIn("read alone", probs[0])
        self.assertFalse([c for c in calls if "noun phrase" in c])  # a claim states what happened, never a label


class Covers(unittest.TestCase):
    def test_chips_are_who_sector_event(self):
        self.assertEqual(CO.chips({"headline": "Hackers breach Air Force cloud", "company": "Air Force", "topic": "Tech"}),
                         ["Air Force", "Tech", "Cybersecurity"])

    def test_cover_credit_reads_as_on_every_other_frame(self):
        # ZbncuosURdw (2026-11-30): frame 0 had the bare credit, every card after it the archive label and "Edited"
        self.assertEqual(CO.credit_line("Photo: Anders Eidesvik, CC BY 4.0, via Wikimedia Commons"),
                         "Archive photo from before this event. Photo: Anders Eidesvik, CC BY 4.0, via Wikimedia Commons. Edited")
        self.assertEqual(CO.credit_line("Photo: X, CC BY 4.0, via Wikimedia Commons. Edited"),
                         "Archive photo from before this event. Photo: X, CC BY 4.0, via Wikimedia Commons. Edited")
        self.assertEqual(CO.credit_line("Photo: NASA, public domain"), "Archive photo from before this event. Photo: NASA, public domain")
        self.assertEqual(CO.credit_line(""), "")

    def test_a_long_credit_cover_passes_the_gate(self):
        if not HAVE:
            self.skipTest("needs ffmpeg and Chrome")
        import tempfile
        from aidaily import gate as G
        s = {"headline": "Nvidia creates three compliance roles ahead of Huang's congressional hearings", "topic": "Business",
             "company": "Nvidia"}
        with tempfile.TemporaryDirectory() as tmp:
            photo = Path(tmp) / "p.jpg"  # a cover without a photo is never shipped (covers.cover) and leaves the picture zone empty
            subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i", "testsrc2=s=1600x1200", "-frames:v", "1", str(photo)], check=True)
            html = CO.cover(s, "Banned countries face tighter Nvidia checks on its most advanced AI chips", "", photo.as_uri(), kind="reel",
                            credit=CO.credit_line("Photo: Anders Eidesvik, CC BY 4.0, via Wikimedia Commons"), key="Nvidia",
                            series="The story")
            png = Path(tmp) / "c.png"
            render.shoot(html, png, 1080, 1920)
            self.assertEqual(G.check(html, "reel", png=png), [])

    @unittest.skipUnless(HAVE, "needs ffmpeg and Chrome")
    def test_type_cover_and_today_card_pass_the_gate(self):
        # a typical hook and line; a very short line leaves an empty band and the gate refuses that cover (the Reel then
        # keeps its usual first frame)
        import tempfile
        from aidaily import gate as G
        s = {"headline": "Sarawak's GPS wins a record 29 state seats unopposed", "topic": "Politics"}
        # the cover without a photo (never shipped: make_cover has no cover then) is the claim on a near-black field; it is
        # not measured, since a short line leaves the picture zone empty by design
        self.assertIn("29 SEATS UNOPPOSED", CO.cover(s, "29 SEATS UNOPPOSED", "GPS needs 13 of the 53 remaining contested seats.", kind="short"))
        with tempfile.TemporaryDirectory() as tmp:
            html = CO.today_card(["Allstate outage hits its website", "US aircraft fire on ship Pacific Archer over Iran blockade",
                                  "Sarawak's GPS wins a record 29 state seats unopposed",
                                  "India finds second unsafe Bisleri water sample"], "Saturday 28 November", "feed")
            png = Path(tmp) / "feed.png"
            render.shoot(html, png, 1080, 1350)
            self.assertEqual(G.check(html, "feed", png=png), [], "feed")


class CoverOrder(unittest.TestCase):
    """A photo of the subject first, then the key number, type alone last (Kerem, 2026-11-28)."""

    CLAIM = "India finds a second unsafe Bisleri water sample"

    def make(self, fits=False, found=None, hook=None, head="India finds second unsafe Bisleri water sample, with bacteria"):
        import json
        from unittest import mock
        from aidaily import covers as CO
        hook = hook or self.CLAIM
        post = {"headlines": [head], "dek": "A second sample contained bacteria.",
                "published": "2026-11-28T08:41:47+00:00", "topic": "Business", "company": "Bisleri"}
        ask = lambda p: "FAITHFUL" if "FAITHFUL or MISLEADING" in p else json.dumps({"claim": hook, "key": "Bisleri"})  # noqa: E731
        with mock.patch("aidaily.cardvideo.photo_fits", return_value=fits), \
                mock.patch("aidaily.cardvideo.reel_focus", return_value=(0.5, 0.4, None, None)), \
                mock.patch("aidaily.covers.cover_photo", return_value=found), \
                mock.patch("aidaily.render.shoot"), mock.patch("aidaily.gate.check", return_value=[]):
            html = CO.make_cover(post, {"headline": post["headlines"][0]}, "/tmp/x.jpg" if fits else None, ask=ask)
        return html, CO.LAST_KIND[0]

    def test_the_card_photo_when_it_shows_the_subject(self):
        html, kind = self.make(fits=True)
        self.assertEqual(kind, "photo-claim")
        self.assertIn("data-key", html)  # the highlighted word (E070)

    def test_another_photo_of_the_subject_when_the_card_photo_is_a_stand_in(self):
        from pathlib import Path
        html, kind = self.make(found=(Path("/tmp/b.jpg"), "Photo: someone, CC BY 4.0", "Someone.jpg", "person"))
        self.assertEqual(kind, "photo-claim")
        self.assertIn("Archive photo from before this event. Photo: someone, CC BY 4.0, edited", html)

    def test_frame_0_is_never_a_number_or_type_card(self):
        # 2026-11-30: every video's first frame is a licensed photo; with none there is no cover
        self.assertEqual(self.make(), (None, ""))

    def test_the_claim_is_kept_for_the_title(self):
        from aidaily import covers as CO
        self.make(fits=True)
        self.assertEqual(CO.CLAIM, [self.CLAIM, "Bisleri"])

    def test_a_refused_claim_falls_back_to_a_headline_of_30_to_95_characters(self):
        import json
        from unittest import mock
        from aidaily import covers as CO
        def ask(p):
            return "MISLEADING" if p.startswith("A news cover") else json.dumps({"claim": "Sample fails", "key": ""})
        with mock.patch("aidaily.cardvideo.photo_fits", return_value=True), \
                mock.patch("aidaily.cardvideo.reel_focus", return_value=(0.5, 0.4, None, None)), \
                mock.patch("aidaily.render.shoot"), mock.patch("aidaily.gate.check", return_value=[]):
            got = CO.make_cover({"headlines": ["Bisleri sample fails India water test"], "dek": "D."}, {"headline": "x"}, "/tmp/x.jpg", ask=ask)
            self.assertEqual(CO.LAST_KIND[0], "photo-headline")
            self.assertIn("Bisleri sample fails India water test", got)
            self.assertIsNone(CO.make_cover({"headlines": ["Bisleri fails"], "dek": "D."}, {"headline": "x"}, "/tmp/x.jpg", ask=ask))


if __name__ == "__main__":
    unittest.main()
