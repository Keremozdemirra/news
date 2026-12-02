"""The scrubber covers every secret any workflow declares (WP9 / scorecard 9g, multi-account step M1).

2026-12-02: SECRET_ENV was a hand list; ELEVENLABS_API_KEY, BUTTONDOWN_API_KEY and the YT_* credentials were declared in
workflows and reached the desk's environment, but their values passed through scrub() untouched."""
import re
import tempfile
import unittest
from pathlib import Path

from aidaily import redact

ROOT = Path(__file__).resolve().parent.parent
FLOWS = ROOT / ".github" / "workflows"
LONG = "Zq9" + "x7Kp2Lm4Nv8Rt"  # 16 chars, not token-shaped, so only the known-value pass can remove it


def raw_secret_names():
    out = set()
    for f in FLOWS.glob("*.yml"):
        for line in f.read_text().splitlines():
            if not line.lstrip().startswith("#"):
                out.update(re.findall(r"\bsecrets\.([A-Za-z_][A-Za-z0-9_]*)", line))
    return out


class Declared(unittest.TestCase):
    def test_the_names_the_files_declare_are_all_found(self):
        got = redact.declared()
        self.assertTrue(raw_secret_names() <= got)
        for n in ("ELEVENLABS_API_KEY", "BUTTONDOWN_API_KEY", "YT_API_KEY", "YT_CLIENT_SECRET", "YT_REFRESH_TOKEN", "IG_APP_SECRET",
                  "REPLY_STATE_KEY", "CMC_API_KEY", "ANTHROPIC_API_KEY"):
            self.assertIn(n, got)

    def test_every_declared_credential_is_scrubbed_from_a_log_line_and_a_saved_file(self):
        names = raw_secret_names()
        self.assertGreater(len(names), 15)
        env = {n: f"{LONG}{i:02d}" for i, n in enumerate(sorted(names))}
        for n, v in env.items():
            if redact.IDENTIFIER_NAME.search(n):
                self.assertEqual(redact.scrub(f"x {v} y", env), f"x {v} y", n)
                continue
            self.assertNotIn(v, redact.scrub(f"failed with {v} here", env), n)
            self.assertNotIn(v, redact.scrub(f'{{"error": "{v}"}}', env, patterns=False), n)

    def test_parsed_yaml_agrees_with_the_scan(self):
        try:
            import yaml
        except ImportError:
            self.skipTest("PyYAML is not installed")
        found = set()

        def walk(x):
            if isinstance(x, dict):
                for v in x.values():
                    walk(v)
            elif isinstance(x, list):
                for v in x:
                    walk(v)
            elif isinstance(x, str):
                found.update(re.findall(r"\bsecrets\.([A-Za-z_][A-Za-z0-9_]*)", x))
        for f in FLOWS.glob("*.yml"):
            walk(yaml.safe_load(f.read_text()))
        self.assertTrue(found <= redact.declared(), found - redact.declared())

    def test_an_env_name_that_differs_from_its_secret_is_covered_and_comments_are_not_secrets(self):
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "a.yml").write_text(
                "jobs:\n  j:\n    steps:\n      - env:\n          RENAMED_VAR: ${{ secrets.UNDERLYING_NAME }}\n"
                "          PLAIN: ${{ vars.NOT_A_SECRET }}\n        # FAKE_ONE: ${{ secrets.COMMENTED_OUT }}\n"
                "        run: echo   # no secrets.TRAILING here\n")
            got = redact.declared(d)
            self.assertEqual(got, {"RENAMED_VAR", "UNDERLYING_NAME"})
            env = {"RENAMED_VAR": LONG + "aa"}
            self.assertEqual(redact.values(env, d), [LONG + "aa"])

    def test_a_missing_or_empty_workflows_directory_leaves_the_floor(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(redact.declared(d), set())
            self.assertEqual(redact.secret_names({}, d), set(redact.SECRET_ENV))
        self.assertEqual(redact.declared(Path(d) / "gone"), set())

    def test_identifiers_and_short_values_are_left_alone(self):
        env = {"FB_PAGE_ID": "123456789012345", "THREADS_USER_ID": "me", "TG_CHANNEL": "@boardread_news", "IG_TOKEN": "short"}
        self.assertEqual(redact.scrub("page 123456789012345 me @boardread_news short", env), "page 123456789012345 me @boardread_news short")

    def test_a_variable_named_like_a_credential_is_scrubbed_even_if_no_workflow_declares_it(self):
        env = {"NEW_VENDOR_API_KEY": LONG + "bb", "SOME_SERVICE_PASSWORD": LONG + "cc", "ACTIONS_ID_TOKEN_REQUEST_URL": "https://example.invalid/token-request",
               "HOME": "/Users/someone-long-name", "WORKSPACE_PATH": "/work/space/path-token"}
        out = redact.scrub(f"a {LONG}bb b {LONG}cc c https://example.invalid/token-request /Users/someone-long-name /work/space/path-token", env,
                           patterns=False)
        self.assertNotIn(LONG, out)
        self.assertIn("https://example.invalid/token-request", out)
        self.assertIn("/Users/someone-long-name", out)
        self.assertIn("/work/space/path-token", out)

    def test_the_url_encoded_form_of_a_new_secret_is_scrubbed_too(self):
        env = {"ELEVENLABS_API_KEY": "sk_abc/def+ghi=jkl123"}
        self.assertNotIn("sk_abc", redact.scrub("q=sk_abc%2Fdef%2Bghi%3Djkl123&x=1", env, patterns=False))


if __name__ == "__main__":
    unittest.main()
