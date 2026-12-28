"""Live audit, 28 Dec 2026: a Short built before the strike on Cuba went out two hours after it; "So far today" left the strike out; a map
of China stood in a Fed story; cards began in the middle of a sentence; a failed Reel container was never tried again."""
import unittest
from unittest import mock

from aidaily import autoshort, desk, shorts, trialreel as TR
from aidaily.instagram import IGError
from test_platforms import post


def row(id, headline, score, hours, **kw):
    when = (desk.now() - desk.timedelta(hours=hours)).isoformat()
    return post(id=id, headlines=[headline], score=score, published=when, created=when, **{"status": "web", "person": "", **kw})


class Overtaken(unittest.TestCase):
    OLD = row("old", "US holds exercises near Cuba", 9, 3)

    def newer(self, *rows):
        with mock.patch.object(desk, "posts", return_value=[(p, None) for p in rows]):
            return (shorts.overtaken(self.OLD) or {}).get("id")

    def test_an_attack_at_the_same_place_or_a_second_shared_sign_overtakes(self):
        self.assertEqual(self.newer(row("strike", "US launches strike on Cuba", 10.9, 1)), "strike")
        self.assertEqual(self.newer(row("same", "Cuba calls the exercises near its coast a threat", 9.5, 1)), "same")

    def test_older_weaker_held_elsewhere_or_the_place_alone_does_not(self):
        self.assertIsNone(self.newer(row("a", "Cuba attack", 10, 5), row("b", "Cuba attack", 8, 1), row("c", "Cuba attack", 11, 1, status="held"),
                                     row("d", "US tariffs on Japan", 11, 1), row("e", "Cuba opens a new airport", 11, 1)))


class Sentences(unittest.TestCase):
    def test_no_card_starts_after_a_comma(self):
        line = "The bank expects rates to fall next year and lending to recover slowly, and is also expected to help drive those gains"
        cards = autoshort.card_candidates(["Japan has a plan.", line], {"dek": ""})
        self.assertFalse([c for c in cards if c[2].startswith("Is also")], cards)

    def test_the_map_takes_its_place_from_the_headline_only(self):
        with mock.patch.object(autoshort, "place_coords", side_effect=lambda nm: (0, 0, nm)):
            self.assertIsNone(autoshort.map_for({"headlines": ["Fed holds rates"]}, ["The Fed said China grows faster."]))
            self.assertEqual(autoshort.map_for({"headlines": ["Floods hit China"]}, ["Heavy floods hit China on Monday."])[2], "China")


class Container(unittest.TestCase):
    def test_a_failed_container_is_tried_once_more_and_no_other_error_is(self):
        client = mock.Mock()
        client.reel.side_effect = [IGError("container 1: ERROR"), ("m", "l")]
        self.assertEqual(TR._reel(client, "u", "c"), ("m", "l"))
        for why, calls in (("container 1: ERROR", 2), ("POST x -> 400", 1)):
            client = mock.Mock()
            client.reel.side_effect = IGError(why)
            with self.assertRaises(IGError):
                TR._reel(client, "u", "c")
            self.assertEqual(client.reel.call_count, calls)


class SoFar(unittest.TestCase):
    def test_a_story_of_ten_is_listed_without_a_photo(self):
        rows = [row(i, f"Story {i}", s, 0, status="published") for i, s in (("a", 9), ("b", 8.9), ("c", 8.8))]
        strike = row("strike", "US launches strike on Cuba", 10.9, 0, layout="type", photo_file="", tier="web")
        with mock.patch.object(desk, "posts", return_value=[(p, None) for p in rows + [strike]]), \
                mock.patch.object(desk, "_published", return_value=rows), mock.patch.object(desk, "_led", side_effect=lambda t: (t, {})), \
                mock.patch.object(desk, "_sofar_recent", return_value=False), \
                mock.patch.object(desk, "_queue_story", side_effect=lambda *a, **kw: kw["refs"]), \
                mock.patch.object(desk.R.T, "story_list", return_value="<html>"):
            self.assertEqual(desk._s_sofar(f"{desk.now():%Y-%m-%d}", "s", "x")[0][0], "strike")



class BigFirst(unittest.TestCase):
    def test_a_big_story_is_made_before_the_checked_short(self):
        top = row("strike", "US launches strike on Cuba", 10.9, 0)
        with mock.patch.object(shorts, "candidates", return_value=[top]), mock.patch("aidaily.narration.ready_first", side_effect=list), \
                mock.patch("aidaily.shortforms.post_structures", return_value=[]), mock.patch.object(shorts, "facts", return_value=[]), \
                mock.patch.object(shorts, "cfg", return_value=False), mock.patch.object(shorts, "rank", return_value=()), \
                mock.patch("aidaily.replay.plan", return_value={"structure": "replay", "key": "r"}), \
                mock.patch.object(desk, "growth", return_value=False):
            for big, first in ((True, "story"), (False, "replay")):
                with mock.patch("aidaily.bigstory.has_place", return_value=big):
                    self.assertEqual(shorts.plan_jobs({})[0]["structure"], first)


if __name__ == "__main__":
    unittest.main()
