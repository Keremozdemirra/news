"""Token self-refresh (tokens.py, token-refresh.yml): the refresh decision by age, no token value in any output or
file, a missing SECRETS_PAT is a clean skip, and the Instagram token's end is recorded as Meta reports it."""
import io
import json
import re
import os
import shutil
import subprocess
import tempfile
import unittest
import urllib.error
from contextlib import redirect_stderr, redirect_stdout
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

from aidaily import desk, redact, tokens

ROOT = Path(__file__).resolve().parent.parent
T = datetime(2026, 12, 7, 7, 30, tzinfo=timezone.utc)
OLD = "THAAold" + "x" * 40
NEW = "THAAnew" + "y" * 40
PAT = "github_pat_" + "z" * 60


class Resp(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def answer(body=None, error=None):
    seen = []

    def opener(req, timeout=None, context=None):
        seen.append(req.full_url)
        if error:
            raise error
        return Resp(json.dumps(body if body is not None else {"access_token": NEW, "token_type": "bearer", "expires_in": 5184000}).encode())
    opener.seen = seen
    return opener


class Runner:
    def __init__(self, code=0, err=""):
        self.calls, self.code, self.err = [], code, err

    def __call__(self, argv, **kw):
        self.calls.append((argv, kw))
        return subprocess.CompletedProcess(argv, self.code, "", self.err)


class Due(unittest.TestCase):
    def test_refreshed_once_a_day_old_and_while_alive(self):
        made = T - timedelta(days=10)
        self.assertEqual(tokens.threads_due(f"{(made + tokens.LIFETIME).date()}", T)[0], True)
        self.assertEqual(tokens.threads_due(f"{(T + tokens.LIFETIME).date()}", T)[0], False)   # made today: under 24 h
        self.assertEqual(tokens.threads_due(f"{(T - timedelta(days=1)).date()}", T)[0], False)  # expired: by hand
        self.assertIn("by hand", tokens.threads_due(f"{(T - timedelta(days=1)).date()}", T)[1])
        self.assertEqual(tokens.threads_due("2027-02-03", T)[0], True)   # 2 days old by its recorded end
        self.assertEqual(tokens.threads_due(None, T)[0], True)           # no date: try, Meta answers if it is too young
        self.assertEqual(tokens.threads_due("soon", T)[0], True)


class Threads(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp)
        self.desk_json = self.tmp / "desk.json"
        # a fixed token_expiry block: the live desk.json changes every time token-refresh runs on main
        import re as _re
        self.desk_json.write_text(_re.sub(r'"token_expiry": \{[^}]*\}',
                                          '"token_expiry": {\n    "threads": "2027-01-25",\n    "facebook": "2027-03-01"\n  }',
                                          (ROOT / "desk.json").read_text(), count=1))
        self.before = self.desk_json.read_text()
        cfg = {**desk.CONFIG, "token_expiry": {"threads": "2027-01-25", "facebook": "2027-01-25"}}
        env = {"THREADS_TOKEN": OLD, "SECRETS_PAT": PAT, "GITHUB_REPOSITORY": "owner/news"}
        # state/ is a temporary folder (the renewals write state/tokens.json and selfrun.json), and no call leaves the machine:
        # a call to anything but the Threads opener below is Meta refusing it
        refuse = lambda *a, **k: (400, {}, b'{"error": {"message": "refused by the test", "code": 190}}')  # noqa: E731
        for p in (mock.patch.object(desk, "CONFIG", cfg), mock.patch.dict(os.environ, env), mock.patch.object(redact, "_DERIVED", set()),
                  mock.patch.object(desk, "STATE", self.tmp / "state"), mock.patch.object(tokens, "_http", refuse)):
            p.start()
            self.addCleanup(p.stop)

    def go(self, opener=None, runner=None):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = tokens.threads(T, opener or answer(), runner or Runner(), self.desk_json)
        return code, out.getvalue() + err.getvalue()

    def test_refresh_stores_the_secret_on_stdin_and_records_the_new_date(self):
        runner, opener = Runner(), answer()
        code, out = self.go(opener, runner)
        self.assertEqual(code, 0)
        self.assertTrue(opener.seen[0].startswith("https://graph.threads.net/refresh_access_token?grant_type=th_refresh_token&access_token="))
        [(argv, kw)] = runner.calls
        self.assertEqual(argv, ["gh", "secret", "set", "THREADS_TOKEN", "--repo", "owner/news"])
        self.assertEqual((kw["input"], kw["env"]["GH_TOKEN"]), (NEW, PAT))
        want = f"{(T + timedelta(seconds=5184000)).date()}"
        self.assertIn(f'"threads": "{want}"', self.desk_json.read_text())
        self.assertEqual(json.loads(self.desk_json.read_text())["token_expiry"], {"threads": want, "facebook": "2027-03-01"})
        # only the token_expiry block changed
        before, after = self.before.splitlines(), self.desk_json.read_text().splitlines()
        self.assertEqual([i for i, (a, b) in enumerate(zip(before, after)) if a != b], [before.index('    "threads": "2027-01-25",')])
        self.assertIn("refreshed and stored", out)

    def test_no_token_value_appears_in_any_output(self):
        for opener, runner in ((answer(), Runner()),
                               (answer(error=urllib.error.HTTPError("u", 400, "bad", {}, io.BytesIO(f"bad token {OLD}".encode()))), Runner()),
                               (answer(), Runner(code=1, err=f"HTTP 403 for {NEW} with {PAT}")),
                               (answer({"error": OLD}), Runner())):
            desk.CONFIG["token_expiry"] = {"threads": "2027-01-25"}  # each case starts from a token due for refresh
            code, out = self.go(opener, runner)
            self.assertTrue(opener.seen)
            for secret in (OLD, NEW, PAT):
                self.assertNotIn(secret, out)
                self.assertNotIn(secret, self.desk_json.read_text())
                self.assertFalse(any(secret in " ".join(a) for a, _ in runner.calls))  # never on the command line
        self.assertEqual(code, 1)  # the last case: an answer with no token

    def test_a_failed_store_keeps_the_old_date_and_turns_the_run_red(self):
        code, out = self.go(answer(), Runner(code=1, err="HTTP 403"))
        self.assertEqual(code, 1)
        self.assertIn('"threads": "2027-01-25"', self.desk_json.read_text())
        self.assertIn("::error::", out)

    def test_a_missing_pat_is_a_clean_skip(self):
        opener, runner = answer(), Runner()
        with mock.patch.dict(os.environ, {"SECRETS_PAT": ""}):
            code, out = self.go(opener, runner)
        self.assertEqual(code, 0)
        self.assertEqual(out.strip().count("\n"), 0)
        self.assertIn("SECRETS_PAT is not set", out)
        self.assertEqual((opener.seen, runner.calls), ([], []))
        self.assertEqual(self.desk_json.read_text(), self.before)

    def test_a_token_too_young_or_expired_is_not_sent_to_meta(self):
        opener = answer()
        with mock.patch.dict(desk.CONFIG, {"token_expiry": {"threads": f"{(T + tokens.LIFETIME).date()}"}}):
            self.assertEqual(self.go(opener)[0], 0)
        with mock.patch.dict(desk.CONFIG, {"token_expiry": {"threads": "2026-12-01"}}):
            self.assertEqual(self.go(opener)[0], 0)
        self.assertEqual(opener.seen, [])

    def test_instagram_end_is_recorded_or_left_out(self):
        class IG:
            def __init__(self, exp):
                self.exp = exp

            def token_expiry(self):
                return {"expires": self.exp, "data_access": None}
        with redirect_stdout(io.StringIO()) as out:
            self.assertEqual(tokens.instagram(IG(datetime(2027, 1, 30, tzinfo=timezone.utc)), self.desk_json), 0)
        self.assertEqual(json.loads(self.desk_json.read_text())["token_expiry"]["instagram"], "2027-01-30")
        with redirect_stdout(io.StringIO()) as out:
            self.assertEqual(tokens.instagram(IG(None), self.desk_json), 0)
        self.assertEqual(json.loads(self.desk_json.read_text())["token_expiry"]["instagram"], "never")
        self.assertIn("has no expiry", out.getvalue())

    def test_a_hand_written_one_line_block_is_updated_in_place_and_a_missing_one_is_an_error(self):
        import re as _re
        self.desk_json.write_text(_re.sub(r'"token_expiry": \{[^}]*\}', '"token_expiry": {"facebook": "2027-03-01", "threads": "2027-01-25"}',
                                          self.before, count=1))
        tokens.set_expiry("threads", "2027-03-20", self.desk_json)
        text = self.desk_json.read_text()
        self.assertEqual(text.count('"token_expiry"'), 1)
        self.assertEqual(json.loads(text)["token_expiry"], {"facebook": "2027-03-01", "threads": "2027-03-20"})
        bare = _re.sub(r'\n  "token_expiry": \{[^}]*\},', "", self.before, count=1).replace('"weekly_reminders"', '"weekly_reminders_x"')
        self.desk_json.write_text(bare)
        with self.assertRaises(tokens.TokenError):
            tokens.set_expiry("threads", "2027-03-20", self.desk_json)
        self.assertEqual(self.desk_json.read_text(), bare)

    def test_instagram_unreadable_is_a_warning_without_the_token(self):
        class Bad:
            def token_expiry(self):
                raise RuntimeError(f"GET debug_token: HTTP 400 {OLD}")
        with mock.patch.dict(os.environ, {"IG_TOKEN": OLD}), redirect_stdout(io.StringIO()) as out:
            self.assertEqual(tokens.instagram(Bad(), self.desk_json), 1)
        self.assertNotIn(OLD, out.getvalue())

    def test_instagram_unreadable_with_no_record_is_recorded_unknown_but_a_real_date_is_kept(self):
        """8 Dec 2026: no token_expiry.instagram existed, so no warning could ever fire; the 7 Dec read was refused by Meta."""
        class Bad:
            def token_expiry(self):
                raise RuntimeError("GET debug_token: HTTP 400: API access blocked, error_subcode 5258005")
        self.assertNotIn("instagram", json.loads(self.desk_json.read_text())["token_expiry"])
        with redirect_stdout(io.StringIO()):
            self.assertEqual(tokens.instagram(Bad(), self.desk_json), 1)
        self.assertEqual(json.loads(self.desk_json.read_text())["token_expiry"]["instagram"], "unknown")
        tokens.set_expiry("instagram", "2027-01-30", self.desk_json)
        with redirect_stdout(io.StringIO()):
            tokens.instagram(Bad(), self.desk_json)
        self.assertEqual(json.loads(self.desk_json.read_text())["token_expiry"]["instagram"], "2027-01-30")

    def test_instagram_needing_an_app_token_uses_one_or_records_the_end_as_unknown(self):
        """1 Dec 2026 13:43 (ping): "(#100) You must provide an app access token, or a user access token that is an owner
        or developer of the app". The token cannot read its own end, so nothing was recorded and nothing could warn."""
        seen = []

        class IG:
            def token_expiry(self, app_token=None):
                seen.append(app_token)
                if not app_token:
                    raise RuntimeError('GET debug_token: HTTP 400: {"error":{"message":"(#100) You must provide an app access '
                                       'token, or a user access token that is an owner or developer of the app"}}')
                return {"expires": datetime(2027, 1, 30, tzinfo=timezone.utc), "data_access": None}
        with mock.patch.dict(os.environ, {"IG_APP_ID": "", "IG_APP_SECRET": ""}), redirect_stdout(io.StringIO()) as out:
            self.assertEqual(tokens.instagram(IG(), self.desk_json), 1)
        self.assertEqual(json.loads(self.desk_json.read_text())["token_expiry"]["instagram"], "unknown")
        self.assertIn("IG_APP_ID", out.getvalue())
        with mock.patch.dict(os.environ, {"IG_APP_ID": "123", "IG_APP_SECRET": "app-secret-value"}), redirect_stdout(io.StringIO()) as out:
            self.assertEqual(tokens.instagram(IG(), self.desk_json), 0)
        self.assertEqual(seen[-1], "123|app-secret-value")
        self.assertEqual(json.loads(self.desk_json.read_text())["token_expiry"]["instagram"], "2027-01-30")
        self.assertNotIn("app-secret-value", out.getvalue())

    def test_an_unknown_end_is_named_with_what_to_do(self):
        from aidaily import liveness
        with mock.patch.dict(desk.CONFIG, {"token_expiry": {"instagram": "unknown"}}):
            got = dict(liveness.token_dates(T.date()))
        self.assertIn("IG_APP_SECRET", got["token-instagram"])
        self.assertNotIn("not a date", got["token-instagram"])

    def test_the_facebook_date_is_metas_data_access_end(self):
        """ping 1 Dec 2026 13:43: "facebook token: never expires; data access until 2027-03-01". The live desk.json is read
        for its shape only: the owner moves the date when Meta renews data access, and a pinned value would turn the suite
        red that day."""
        day = json.loads((ROOT / "desk.json").read_text())["token_expiry"]["facebook"]
        self.assertRegex(day, r"^\d{4}-\d{2}-\d{2}$")
        datetime.fromisoformat(day)


class Workflow(unittest.TestCase):
    def test_the_pat_reaches_only_the_step_that_writes(self):
        text = (ROOT / ".github" / "workflows" / "token-refresh.yml").read_text()
        steps = text.split("\n      - ")
        with_pat = [s for s in steps if "secrets.SECRETS_PAT" in s]
        # the steps that store a secret, and the one that reads the key's own expiry; the YouTube step and the commit never see it
        self.assertEqual(sorted(re.search(r"aidaily tokens (\w+)", s).group(1) for s in with_pat),
                         ["facebook", "instagram", "pat", "threads"])
        self.assertEqual([s for s in steps if "YT_REFRESH_TOKEN" in s and "SECRETS_PAT" in s], [])
        self.assertIn("workflow_dispatch:", text)
        self.assertIn("token-refresh", (ROOT / "scripts" / "tick_step.py").read_text())  # the tick's rules moved from tick.yml (2 Dec 2026)


if __name__ == "__main__":
    unittest.main()
