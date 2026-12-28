"""corrections.yml passed no FB_PAGE_* secret, so no correction reached Facebook and every run was green (28 Dec 2026)."""
import re
import unittest
from pathlib import Path
from unittest import mock

from aidaily import __main__ as cli, corrections_push, instagram, platforms

WORKFLOW = (Path(__file__).resolve().parents[1] / ".github" / "workflows" / "corrections.yml").read_text()
STEP = WORKFLOW.split("- name: Push the corrections")[1].split("\n      - name:")[0].split("\n      # ")[0]


class Job(unittest.TestCase):
    def test_every_channel_has_its_secrets_in_the_push_step_and_nowhere_else(self):
        self.assertEqual(set(corrections_push.CHANNELS), set(platforms.CLIENTS) | {"instagram"})
        need = {k for c in platforms.CLIENTS.values() for k in c.secrets} | {"IG_TOKEN", "IG_USER_ID"}
        self.assertTrue(hasattr(instagram, "Client"))
        for name in sorted(need):
            self.assertIn(f"{name}: ${{{{ secrets.{name} }}}}", STEP)
        self.assertEqual(sorted(re.findall(r"secrets\.(\w+)", WORKFLOW)), sorted(need))

    def test_a_refused_push_fails_the_command(self):
        for results, code in (([("p", "facebook", "failed: FB_PAGE_TOKEN")], 1), ([("p", "facebook", "sent")], 0), ([], 0)):
            with mock.patch.object(corrections_push, "run", return_value=results):
                self.assertEqual(cli.main(["corrections-push"]), code)


if __name__ == "__main__":
    unittest.main()
