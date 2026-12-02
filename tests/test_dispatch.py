"""What the tick starts, since GitHub almost never fires this repository's cron schedules (in the last 1000 runs to
1 Dec 2026: two scheduled runs each for daily, publish and engage, one for the hourly corrections). A workflow that only
has a cron does not run."""
import re
import unittest
from pathlib import Path

FLOWS = Path(__file__).resolve().parent.parent / ".github" / "workflows"


def flow(name):
    return (FLOWS / name).read_text()


class Dispatch(unittest.TestCase):
    def test_the_tick_starts_the_weekday_newsletter_once_after_its_hour(self):
        # the rules live in scripts/tick_step.py since 2 Dec 2026 (tests/test_tick_step.py runs them pass by pass)
        src = (FLOWS.parent.parent / "scripts" / "tick_step.py").read_text()
        block = src[src.index("weekdays from 17:30 UTC"):src.index("07:00-21:59 UTC")]
        self.assertIn("dow <= 5", block)  # Monday to Friday
        self.assertRegex(block, r"1730")  # from 17:30 UTC
        self.assertIn("17:25:00Z", block)  # once: a run since 17:25 today counts
        self.assertIn('self.start("newsletter")', block)

    def test_the_newsletter_waits_in_its_own_queue(self):
        """In the desk group a newer desk run replaces a pending one, and the tick queues a desk run every five minutes."""
        self.assertRegex(flow("newsletter.yml"), r"(?m)^  group: newsletter$")

    def test_the_health_check_also_runs_when_a_tick_ends(self):
        """Health ran only inside publish, which the tick starts: with the clock down nothing could say so."""
        text = flow("tick-restart.yml")
        self.assertIn("python3 -m aidaily health", text)
        self.assertRegex(text, r"issues: write")


if __name__ == "__main__":
    unittest.main()
