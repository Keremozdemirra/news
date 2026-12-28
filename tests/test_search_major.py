"""A big world event reaches search without a business angle (28 Dec 2026: the US strike on Cuba was noindex); the rest of E005 stands."""
import os
import unittest

os.environ.setdefault("DESK_SITE_OFFLINE", "1")
from aidaily import site

WORDS = " ".join(["word"] * site.MIN_WORDS)


def story(rooms, **kw):
    d = dict(id="x", headlines=["Trump says US launched precision strike on military sites in Cuba"], dek="The strike hit a shipyard.",
             body=WORDS, topic="World", score=9.0, sources=[f"Room {i}" for i in range(rooms)],
             urls=[f"https://site{i}.example/a" for i in range(rooms)])
    d.update(kw)
    return d


class Major(unittest.TestCase):
    def test_four_newsrooms_need_no_business_angle(self):
        self.assertFalse(site.business_angle(story(4)))
        self.assertTrue(site.indexable(story(4)))
        self.assertEqual(site.index_blockers(story(4)), [])

    def test_three_newsrooms_keep_the_old_rule(self):
        self.assertFalse(site.indexable(story(3)))
        self.assertEqual(site.index_blockers(story(3)), ["business angle"])

    def test_the_big_story_mark_counts(self):
        coverage = [[f"Room {i}", f"2026-12-29T10:0{i}:00+00:00"] for i in range(4)]
        big = story(3, score=10.6, coverage=coverage, created="2026-12-29T11:00:00+00:00")
        self.assertTrue(site.bigstory.is_big(big))
        self.assertTrue(site.indexable(big))

    def test_the_other_conditions_stand(self):
        for p in (story(4, body="Too short."), story(4, short=True), story(4, urls=["https://one.example/a"])):
            self.assertFalse(site.indexable(p))


if __name__ == "__main__":
    unittest.main()
