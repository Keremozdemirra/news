"""Least privilege in .github/workflows, kept true by test: nothing unattended gets more than it needs."""
import re
import unittest
from pathlib import Path

FLOWS = sorted((Path(__file__).resolve().parent.parent / ".github" / "workflows").glob("*.yml"))
# the jobs that never push, so their checkout keeps no token in .git/config
READ_ONLY = {"ci", "ping", "starter", "enrich-check", "webcheck", "site", "audit", "tts-samples", "voiced-brief", "yt-benchmark", "tick"}


def jobs(text):
    """{job name: its lines} from the jobs: block (two-space job keys)."""
    body = text.split("\njobs:\n", 1)[1].split("\n")
    out, name = {}, None
    for line in body:
        m = re.match(r"^  ([A-Za-z0-9_-]+):\s*$", line)
        if m:
            name = m.group(1)
            out[name] = []
        elif name and (line.startswith("    ") or not line.strip() or line.lstrip().startswith("#")):
            out[name].append(line)
    return out


class Policy(unittest.TestCase):
    def test_no_plain_run_line_holds_a_colon_space(self):
        # 1 Dec 2026: 'run: scripts/commit.sh "desk: feeds ..."' is invalid YAML; GitHub rejected feeds and benchmark
        for f in FLOWS:
            for n, line in enumerate(f.read_text().split("\n"), 1):
                m = re.match(r"^\s+(?:- )?(?:run|if|name): (?![\'\"|>])(.*)$", line)
                if m:
                    self.assertNotRegex(m.group(1).split(" #")[0], r":(\s|$)", f"{f.name}:{n}")

    def test_no_workflow_grants_anything_by_default(self):
        for f in FLOWS:
            self.assertRegex(f.read_text(), r"(?m)^permissions: \{\}", f.name)

    def test_every_job_states_its_permissions(self):
        for f in FLOWS:
            for name, lines in jobs(f.read_text()).items():
                self.assertIn("    permissions:", lines, f"{f.name}: job {name}")

    def test_every_action_is_pinned_to_a_full_commit(self):
        for f in FLOWS:
            for ref in re.findall(r"uses:\s*([^\s#]+)", f.read_text()):
                if re.fullmatch(r"\./\.github/workflows/[\w-]+\.yml", ref):
                    continue  # a reusable workflow in this repository runs at the caller's own commit
                self.assertRegex(ref, r"^[\w.-]+/[\w./-]+@[0-9a-f]{40}$", f"{f.name}: {ref}")

    def test_no_trigger_runs_untrusted_code_with_secrets(self):
        for f in FLOWS:
            text = f.read_text()
            self.assertNotIn("pull_request_target", text, f.name)
            self.assertNotRegex(text, r"(?m)^\s+pull_request:", f.name)  # no fork code at all

    def test_secrets_reach_steps_only(self):
        """A secret in a workflow- or job-level env would sit in every step's environment, including third-party ones."""
        for f in FLOWS:
            lines = f.read_text().split("\n")
            level = None
            for line in lines:
                m = re.match(r"^(\s*)env:\s*$", line)
                if m:
                    level = len(m.group(1))
                    continue
                if level is not None and line.strip() and len(line) - len(line.lstrip()) <= level:
                    level = None
                if level is not None and level < 8 and "secrets." in line:
                    self.fail(f"{f.name}: secret in a workflow or job env: {line.strip()[:40]}")

    def test_read_only_jobs_drop_the_checkout_token(self):
        for f in FLOWS:
            if f.stem in READ_ONLY:
                text = f.read_text()
                self.assertEqual(text.count("actions/checkout@"), text.count("persist-credentials: false"), f.name)


if __name__ == "__main__":
    unittest.main()
