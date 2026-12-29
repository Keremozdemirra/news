"""The front page of 28 Dec 2026: the oil price after the US strike on Cuba led while the strike stood below it, "Latest" started four
hours back, and no story showed how they belonged together."""
import os
import re
import unittest
from datetime import datetime, timedelta, timezone

os.environ.setdefault("DESK_SITE_OFFLINE", "1")
from aidaily import site, views

T = datetime(2026, 12, 28, 17, 0, tzinfo=timezone.utc)


def story(pid, headline, hours, topic="World", n=2, score=8.0, dek="", **kw):
    d = dict(id=pid, headlines=[headline], dek=dek, topic=topic, sources=[f"Room {i}" for i in range(n)], score=score,
             published=(T - timedelta(hours=hours)).isoformat(), _thumb=False)
    d.update(kw)
    return d


def day():
    return [
        story("oil", "Oil futures settle after brief surge following US strike on Cuba", 0.2, "Markets", 3, 9.3),
        story("ties", "Cuba cuts diplomatic ties with the US after airstrike on Havana", 2, "World", 2, 8.1),
        story("hamilton", "Hamilton cancels China and Hong Kong tour dates after approvals fall through", 4, "Culture", 2, 8.1),
        story("senators", "Thailand's Supreme Court suspends 25 senators", 6, "Politics", 2, 9.6),
        story("strike", "Trump says US launched precision strike on military sites in Cuba", 9.3, "World", 4, 10.9),
        # more stories than the panel holds, so the page has its rail
        *[story(f"f{i}", f"Small note {i} from the desk", 10 + i / 4, "Business", 1, 2) for i in range(12)],
    ]


def ids(html):
    return re.findall(r'href="[^"]*/s/([^/"]+)/"', html)


class Lead(unittest.TestCase):
    def test_the_event_leads_and_its_stories_sit_under_it(self):
        h = views.front(day(), {}, None)
        lead = re.search(r'<div class="leadrow[^"]*">.*?(?=<div class="tier">)', h, re.S).group(0)
        self.assertEqual(ids(lead), ["strike", "oil", "ties"])  # the event, then its stories, newest first
        self.assertIn('class="withlead"', lead)
        panel = h[:h.index('<aside class="frail')]
        for pid in ("strike", "oil", "ties"):
            self.assertEqual(ids(panel).count(pid), 1, pid)

    def test_the_brief_and_feed_rank_has_the_same_lead(self):
        self.assertEqual(views.front_rank(day())[0]["id"], "strike")

    def test_a_finished_event_gives_way_to_a_bigger_one(self):
        rows = [story("quake", "Powerful earthquake strikes Japan coast", 0.1, "World", 6, 12),
                story("strike", "Trump says US launched precision strike on military sites in Cuba", 22, "World", 3, 9),
                story("oil", "Oil settles after US strike on Cuba", 21, "Markets", 2, 8)]
        self.assertEqual(views.front_rank(rows)[0]["id"], "quake")

    def test_a_shared_country_or_a_shared_acronym_alone_is_no_event(self):
        a = story("a", "Japan's factory output edges up in November", 1, "Economy")
        b = story("b", "Japan's education minister resigns", 2, "Politics")
        self.assertFalse(views.same_event(a, b))
        a = story("c", "SEC says IPO proceeds rose", 1, "Markets")
        b = story("d", "OpenAI posts job ahead of expected IPO", 2, "Markets")
        self.assertFalse(views.same_event(a, b))


class Latest(unittest.TestCase):
    def test_latest_is_the_newest_of_what_the_top_does_not_show_and_nothing_is_twice(self):
        h = views.front(day(), {}, None)
        cut = h.index('<aside class="frail latest"')
        panel, rail = ids(h[:cut]), ids(h[cut:h.index("</aside>", cut)])
        self.assertEqual(rail[:2], ["f0", "f1"])  # the second place under the lead takes two newsrooms, so Hamilton has it, not f0
        self.assertEqual(set(panel) & set(rail), set())
        self.assertEqual(len(panel), len(set(panel)))
        self.assertLessEqual({"oil", "ties", "strike", "senators", "hamilton"}, set(panel))


class Pictures(unittest.TestCase):
    def test_a_picture_further_down_comes_up_to_the_first_screen(self):
        rows = [story(f"r{i}", f"Story number {i} of the day", i, "Economy", 3, 9) for i in range(30)]
        rows[4].update(_thumb=True, photo_kind="place", photo_file="Bank of Japan.jpg")
        h = views.front(rows, {}, None)
        tier = re.search(r'<div class="tier">.*?(?=<ol>)', h, re.S).group(0)
        self.assertIn("r4", ids(tier))
        self.assertIn('class="pic"', tier)
        self.assertIn('class="pcap"', tier)  # a picture always says what kind it is
        panel = h[:h.index('<aside class="frail')]
        self.assertEqual(len(re.findall(r'class="(?:row|story-link)', panel)), views.TOP_N)  # as many places as before: none twice and none lost

    def test_a_lead_without_a_photo_is_set_as_a_type_lead(self):
        self.assertIn('<div class="leadrow type">', views.front(day(), {}, None))


if __name__ == "__main__":
    unittest.main()
