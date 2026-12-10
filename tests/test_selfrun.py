"""The zero-touch pieces (AUTONOMY-PLAN.md, "Ops"): the renewal of the Instagram, Facebook, YouTube and GitHub tokens,
the event log and weekly digest (aidaily/selfrun.py), and the watchdog (scripts/watchdog_step.py). No call leaves the machine:
every HTTP answer is a fake keyed by URL, and no test lets a token value reach any output or file."""
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
import urllib.parse
from contextlib import redirect_stderr, redirect_stdout
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

from aidaily import desk, liveness, redact, selfrun, tokens

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import tick_step  # noqa: E402
import watchdog_step as W  # noqa: E402

T = datetime(2026, 12, 8, 7, 30, tzinfo=timezone.utc)
SECRET = {"ig": "IGAAold" + "a" * 40, "ig_new": "IGAAnew" + "b" * 40, "fb": "EAAold" + "c" * 40, "page": "EAApage" + "d" * 40,
          "pat": "github_pat_" + "e" * 60, "yt": "1//refresh" + "f" * 30, "app": "appsecret" + "g" * 24}


def j(obj):
    return json.dumps(obj).encode()


class Fake:
    """An http(method, url, headers, body) that answers by the first rule whose text is in the URL."""
    def __init__(self, *rules):
        self.rules, self.calls = list(rules), []

    def __call__(self, method, url, headers=None, body=None, timeout=30):
        self.calls.append((method, url))
        for key, answer in self.rules:
            if key in url:
                return answer(url) if callable(answer) else answer
        return 404, {}, b"{}"


class Runner:
    def __init__(self, code=0):
        self.calls, self.code = [], code

    def __call__(self, argv, **kw):
        self.calls.append((argv, kw))
        return subprocess.CompletedProcess(argv, self.code, "", "denied" if self.code else "")


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp)
        self.desk_json = self.tmp / "desk.json"
        shutil.copy(ROOT / "desk.json", self.desk_json)
        text = self.desk_json.read_text()
        import re
        self.desk_json.write_text(re.sub(r'"token_expiry": \{[^}]*\}', '"token_expiry": {\n    "threads": "2027-01-30",\n    "facebook": "2027-03-01"\n  }', text, count=1))
        env = {"GITHUB_REPOSITORY": "owner/news", "SECRETS_PAT": SECRET["pat"], "IG_TOKEN": SECRET["ig"], "FB_PAGE_TOKEN": SECRET["fb"],
               "FB_PAGE_ID": "111", "IG_APP_ID": "123", "IG_APP_SECRET": SECRET["app"],
               "YT_CLIENT_ID": "yid", "YT_CLIENT_SECRET": "ysecret" + "h" * 20, "YT_REFRESH_TOKEN": SECRET["yt"]}
        cfg = {**desk.CONFIG, "token_expiry": {"threads": "2027-01-30", "facebook": "2027-03-01"}}
        for p in (mock.patch.object(desk, "STATE", self.tmp / "state"), mock.patch.object(desk, "CONFIG", cfg),
                  mock.patch.object(desk, "HERE", self.tmp), mock.patch.dict(os.environ, env), mock.patch.object(redact, "_DERIVED", set())):
            p.start()
            self.addCleanup(p.stop)

    def quiet(self, fn, *a, **k):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = fn(*a, **k)
        text = out.getvalue() + err.getvalue()
        for name, v in SECRET.items():
            self.assertNotIn(v, text, f"{name} reached the output")
        return code, text

    def no_secret_on_disk(self):
        for f in list(self.tmp.rglob("*")):
            if f.is_file():
                for name, v in SECRET.items():
                    self.assertNotIn(v, f.read_text(errors="ignore"), f"{name} in {f.name}")

    def dates(self):
        return json.loads(self.desk_json.read_text())["token_expiry"]


class IG:
    def __init__(self, exp):
        self.exp = exp

    def token_expiry(self, app_token=None):
        return {"expires": self.exp, "data_access": None}


class InstagramRefresh(Base):
    def go(self, exp, http, runner=None):
        with mock.patch.object(tokens, "_http", http):
            return self.quiet(tokens.instagram, IG(exp), self.desk_json, T, None, runner or Runner())

    def test_a_token_over_a_week_old_is_renewed_into_its_secret_and_the_new_end_recorded(self):
        http = Fake(("graph.instagram.com/refresh_access_token", (200, {}, j({"access_token": SECRET["ig_new"], "token_type": "bearer", "expires_in": 5183944}))))
        runner = Runner()
        code, _ = self.go(T + timedelta(days=40), http, runner)
        self.assertEqual(code, 0)
        self.assertIn("grant_type=ig_refresh_token", http.calls[0][1])
        [(argv, kw)] = runner.calls
        self.assertEqual((argv[:4], kw["input"], kw["env"]["GH_TOKEN"]), (["gh", "secret", "set", "IG_TOKEN"], SECRET["ig_new"], SECRET["pat"]))
        self.assertEqual(self.dates()["instagram"], f"{(T + timedelta(seconds=5183944)).date()}")
        self.assertEqual(selfrun.token_state()["instagram"]["fails"], 0)
        self.assertEqual(selfrun.events()[-1]["kind"], "healed")
        self.no_secret_on_disk()

    def test_a_young_token_is_left_alone(self):
        http = Fake()
        code, out = self.go(T + timedelta(days=57), http)
        self.assertEqual((code, http.calls), (0, []))
        self.assertIn("nothing to do", out)

    def test_the_unified_login_token_is_refused_by_the_endpoint_once_and_is_not_a_failure(self):
        http = Fake(("refresh_access_token", (400, {}, j({"error": {"message": "Cannot parse access token", "code": 190}}))))
        code, _ = self.go(T + timedelta(days=40), http)
        self.assertEqual(code, 0)
        rec = selfrun.token_state()["instagram"]
        self.assertEqual((rec["how"], rec["fails"]), ("manual", 0))
        self.assertEqual(self.dates()["instagram"], f"{(T + timedelta(days=40)).date()}")
        self.go(T + timedelta(days=40), http)   # the next day: no second "failed" line
        self.assertEqual(sum(1 for e in selfrun.events() if e["source"] == "token:instagram"), 1)
        self.assertEqual(selfrun.problems(T), [])

    def test_a_server_error_is_a_failure_counted_and_red_only_near_the_end(self):
        http = Fake(("refresh_access_token", (500, {}, j({"error": {"message": "try later", "code": 2}}))))
        self.assertEqual(self.go(T + timedelta(days=40), http)[0], 0)    # far from the end: yellow
        self.assertEqual(self.go(T + timedelta(days=12), http)[0], 1)    # inside the 14 days: red
        self.assertEqual(selfrun.token_state()["instagram"]["fails"], 2)
        self.assertEqual([k for k, _ in selfrun.problems(T)], ["token-refresh-instagram"])

    def test_the_meta_block_is_not_counted_against_the_token(self):
        from aidaily import metaguard
        with mock.patch.object(metaguard, "blocked_until", lambda: T + timedelta(hours=3)), \
                mock.patch.object(metaguard, "is_meta", lambda u: True):
            code, out = self.quiet(tokens.instagram, IG(T + timedelta(days=40)), self.desk_json, T, None, Runner())
        self.assertEqual(code, 0)
        self.assertEqual(selfrun.token_state(), {})
        self.assertIn("paused until", out)

    def test_a_token_that_never_ends_is_not_refreshed(self):
        http = Fake()
        self.assertEqual(self.go(None, http)[0], 0)
        self.assertEqual((http.calls, self.dates()["instagram"]), ([], "never"))


def debug(kind, expires=0, data=None, valid=True):
    return (200, {}, j({"data": {"type": kind, "expires_at": expires, "data_access_expires_at": data or 0, "is_valid": valid}}))


class Facebook(Base):
    def test_a_user_token_is_swapped_for_the_page_token_that_does_not_expire(self):
        data = int((T + timedelta(days=80)).timestamp())

        def debug_by_token(url):
            q = urllib.parse.parse_qs(urllib.parse.urlparse(url).query)
            return debug("USER", int((T + timedelta(days=50)).timestamp()), data) if q["input_token"][0] == SECRET["fb"] else debug("PAGE", 0, data)
        http = Fake(("debug_token", debug_by_token),
                    ("/me/accounts", (200, {}, j({"data": [{"id": "111", "name": "BoardRead", "access_token": SECRET["page"]}]}))))
        runner = Runner()
        code, out = self.quiet(tokens.facebook, T, http, runner, self.desk_json)
        self.assertEqual(code, 0)
        [(argv, kw)] = runner.calls
        self.assertEqual((argv[:4], kw["input"]), (["gh", "secret", "set", "FB_PAGE_TOKEN"], SECRET["page"]))
        self.assertEqual(self.dates()["facebook"], f"{(T + timedelta(days=80)).date()}")   # the data-access window is the end that is left
        self.assertEqual(selfrun.token_state()["facebook"]["how"].split(" ")[0], "swapped")
        self.no_secret_on_disk()

    def test_a_page_token_is_only_read(self):
        http = Fake(("debug_token", debug("PAGE", 0, int((T + timedelta(days=70)).timestamp()))))
        runner = Runner()
        self.assertEqual(self.quiet(tokens.facebook, T, http, runner, self.desk_json)[0], 0)
        self.assertEqual(runner.calls, [])
        self.assertEqual(self.dates()["facebook"], f"{(T + timedelta(days=70)).date()}")

    def test_a_page_token_that_still_expires_after_the_exchange_is_not_stored(self):
        soon = int((T + timedelta(days=2)).timestamp())
        http = Fake(("debug_token", lambda url: debug("USER" if SECRET["fb"] in url else "PAGE", soon)),
                    ("/me/accounts", (200, {}, j({"data": [{"id": "111", "name": "BoardRead", "access_token": SECRET["page"]}]}))),
                    ("fb_exchange_token", (200, {}, j({"access_token": SECRET["ig_new"], "expires_in": 5000000}))))
        runner = Runner()
        code, out = self.quiet(tokens.facebook, T, http, runner, self.desk_json)
        self.assertEqual(code, 1)
        self.assertEqual(runner.calls, [])
        self.assertEqual(selfrun.token_state()["facebook"]["fails"], 1)

    def test_a_token_meta_calls_invalid_is_a_red_failure_that_needs_a_person(self):
        http = Fake(("debug_token", debug("PAGE", 0, valid=False)))
        self.assertEqual(self.quiet(tokens.facebook, T, http, Runner(), self.desk_json)[0], 1)
        self.assertIn("no longer valid", selfrun.token_state()["facebook"]["error"])


class YouTube(Base):
    def run_with(self, status, body):
        from aidaily import shorts
        http = lambda method, url, headers=None, data=None, timeout=120: (status, {}, j(body))  # noqa: E731
        return self.quiet(tokens.youtube, T, http)

    def test_a_working_refresh_token_is_recorded_and_nothing_is_stored(self):
        code, out = self.run_with(200, {"access_token": "ya29.zzz", "expires_in": 3599})
        self.assertEqual(code, 0)
        self.assertEqual(selfrun.token_state()["youtube"]["fails"], 0)

    def test_invalid_grant_names_the_testing_mode_rule_and_alarms_at_once(self):
        code, out = self.run_with(400, {"error": "invalid_grant"})
        self.assertEqual(code, 1)
        self.assertIn("Testing", out)
        self.assertIn("In production", out)
        self.assertEqual([k for k, _ in selfrun.problems(T)], ["token-refresh-youtube"])   # one day is enough for a token only a person can mend
        self.no_secret_on_disk()

    def test_a_success_clears_the_alarm(self):
        self.run_with(400, {"error": "invalid_grant"})
        self.run_with(200, {"access_token": "ya29.zzz", "expires_in": 3599})
        self.assertEqual(selfrun.problems(T), [])


class GithubPat(Base):
    def test_the_expiry_github_states_is_recorded_for_the_warning(self):
        http = Fake(("/actions/secrets/public-key", (200, {"github-authentication-token-expiration": "2027-12-01 00:00:00 UTC"}, j({"key_id": "1", "key": "k"}))),
                    ("/user/repos", (200, {}, j([{"full_name": "owner/news"}]))))
        code, out = self.quiet(tokens.github_pat, T, http)
        self.assertEqual(code, 0)
        self.assertEqual(self.dates()["secrets_pat"], "2027-12-01")
        self.assertNotIn(SECRET["pat"], json.dumps(http.calls))   # it goes in a header, never in a URL

    def test_a_token_that_reaches_more_than_this_repository_is_logged_as_failed(self):
        http = Fake(("public-key", (200, {"github-authentication-token-expiration": "2027-12-01 00:00:00 UTC"}, j({}))),
                    ("/user/repos", (200, {}, j([{"full_name": "owner/news"}, {"full_name": "owner/other"}]))))
        self.assertEqual(self.quiet(tokens.github_pat, T, http)[0], 0)
        self.assertIn("2 repositories", selfrun.events()[-1]["what"])

    def test_a_classic_token_is_wider_than_decided(self):
        http = Fake(("public-key", (200, {"x-oauth-scopes": "repo, workflow"}, j({}))))
        self.quiet(tokens.github_pat, T, http)
        self.assertIn("classic token", selfrun.events()[-1]["what"])

    def test_a_token_that_cannot_reach_the_secrets_is_a_failure(self):
        http = Fake(("public-key", (403, {}, j({"message": "Resource not accessible by personal access token"}))))
        self.assertEqual(self.quiet(tokens.github_pat, T, http)[0], 1)

    def test_the_14_day_warning_covers_it(self):
        with mock.patch.dict(desk.CONFIG, {"token_expiry": {"secrets_pat": f"{(T + timedelta(days=13)).date()}"}}):
            self.assertEqual([k for k, _ in liveness.token_dates(T.date())], ["token-secrets_pat"])


class Threads(Base):
    def test_a_token_renewed_five_days_ago_waits_and_one_eight_days_old_is_renewed(self):
        self.assertFalse(tokens.threads_wanted(f"{(T + tokens.LIFETIME - timedelta(days=5)).date()}", T)[0])
        self.assertTrue(tokens.threads_wanted(f"{(T + tokens.LIFETIME - timedelta(days=8)).date()}", T)[0])
        self.assertTrue(tokens.threads_wanted(None, T)[0])

    def test_a_failure_is_tried_again_tomorrow_and_alarms_on_the_second_day(self):
        env = {"THREADS_TOKEN": "THAAx" + "t" * 40}
        import urllib.error

        def bad(req, timeout=None, context=None):
            raise urllib.error.HTTPError("u", 500, "x", {}, io.BytesIO(b'{"error":{"message":"down"}}'))
        with mock.patch.dict(os.environ, env), mock.patch.dict(desk.CONFIG, {"token_expiry": {"threads": "2027-01-10"}}):
            self.assertEqual(self.quiet(tokens.threads, T, bad, Runner(), self.desk_json)[0], 1)
            self.assertEqual(selfrun.problems(T), [])
            self.assertEqual(self.quiet(tokens.threads, T + timedelta(days=1), bad, Runner(), self.desk_json)[0], 1)
        self.assertEqual([k for k, _ in selfrun.problems(T)], ["token-refresh-threads"])
        self.assertEqual(selfrun.token_state()["threads"]["fails"], 2)


class Events(Base):
    def test_events_are_capped_and_a_bad_kind_is_refused(self):
        with self.assertRaises(ValueError):
            selfrun.event("fine", "x", "y")
        for i in range(selfrun.KEEP + 20):
            selfrun.event("healed", "watchdog", f"n{i}", T)
        rows = selfrun.events()
        self.assertEqual((len(rows), rows[-1]["what"]), (selfrun.KEEP, f"n{selfrun.KEEP + 19}"))

    def test_add_json_takes_only_well_formed_lines(self):
        blob = json.dumps([{"kind": "healed", "source": "watchdog", "what": "ok"}, {"kind": "weird", "source": "x", "what": "y"}, "junk", {"kind": "failed"}])
        self.assertEqual(selfrun.add_json(blob, T), 1)
        self.assertEqual(selfrun.add_json("not json"), 0)

    def test_a_secret_in_a_line_never_reaches_the_file(self):
        with mock.patch.dict(os.environ, {"THREADS_TOKEN": "THAAsecret" + "s" * 30}):
            selfrun.event("failed", "token:x", "bad THAAsecret" + "s" * 30, T)
        self.assertNotIn("THAAsecret", (desk.STATE / selfrun.EVENTS).read_text())

    def test_two_watchdog_stalls_in_three_hours_are_one_health_line(self):
        selfrun.event("failed", "watchdog", "publish has not completed for 60 min", T - timedelta(hours=2))
        self.assertEqual(selfrun.problems(T), [])
        selfrun.event("failed", "watchdog", "publish has not completed for 120 min", T - timedelta(minutes=5))
        self.assertEqual([k for k, _ in selfrun.problems(T)], ["watchdog-stalled"])

    def test_the_liveness_check_carries_these_lines(self):
        selfrun.token_note("youtube", False, "invalid_grant", dead=True, t=T)
        self.assertIn("token-refresh-youtube", [k for k, _ in liveness.problems(T, [])])

    def test_the_two_warning_windows_agree(self):
        self.assertEqual(tokens.EXPIRY_WARN, liveness.EXPIRY_WARN_DAYS)


class Digest(Base):
    def test_the_week_lists_what_mended_what_failed_and_what_is_open(self):
        selfrun.event("healed", "watchdog", "publish had not completed (31 min ago); started it", T - timedelta(days=2))
        selfrun.event("failed", "token:threads", "not renewed (1 in a row): HTTP 500", T - timedelta(days=1))
        selfrun.event("healed", "watchdog", "an old one", T - timedelta(days=9))
        desk._save(desk.STATE / desk.STEP_FAILURES, {"steps": {"slot fill": {"count": 3, "at": (T - timedelta(hours=5)).isoformat(), "error_class": "X", "message": "m"}}})
        d = selfrun.digest(T, open_problems=[("token-threads", "The threads token expires")])
        self.assertEqual([e["what"][:7] for e in d["self_healed"]], ["publish"])
        self.assertEqual(sorted(e["source"] for e in d["failed"]), ["step", "token:threads"])
        self.assertEqual(d["open_now"][0]["key"], "token-threads")
        self.assertEqual({r["token"] for r in d["tokens"]}, {"threads", "facebook"})
        self.assertEqual(json.loads((desk.STATE / selfrun.DIGEST).read_text())["week_to"], "2026-12-08")

    def test_the_status_page_shows_it_and_says_nothing_is_sent(self):
        d = selfrun.digest(T, open_problems=[])
        html = selfrun.render(d)
        self.assertIn("Nothing needed mending.", html)
        self.assertIn("Nothing is sent", html)
        self.assertEqual(selfrun.render({}), "")

    def test_it_has_a_file_of_its_own(self):
        """Until 10 Dec 2026 it shared digest.json with the Telegram digest: the status page was missing from the site for a day."""
        telegram = {"date": "2026-12-08", "posts": ["a"], "id": "172"}
        desk._save(desk.STATE / "digest.json", telegram)
        selfrun.digest(T, open_problems=[])
        self.assertEqual(desk._load(desk.STATE / "digest.json", {}), telegram)
        self.assertEqual(selfrun.render(telegram), "")


# ------------------------------------------------------------------ the watchdog

def run(name, status="completed", conclusion="success", created="2026-12-08T07:00:00Z", updated=None, i=[1000]):
    i[0] += 1
    return {"databaseId": i[0], "workflowName": name, "status": status, "conclusion": conclusion, "createdAt": created, "updatedAt": updated or created}


def at(minutes_ago):
    return (T - timedelta(minutes=minutes_ago)).strftime(tick_step.FMT)


class Dog:
    def __init__(self, runs, fail=()):
        self.runs, self.fail, self.calls = runs, set(fail), []

    def __call__(self, *args):
        self.calls.append(args)
        if args[:2] == ("run", "list"):
            return json.dumps(self.runs)
        if args[0] in self.fail or args[:2] in self.fail:
            raise tick_step.GhError("HTTP 500")
        return ""


class Watchdog(unittest.TestCase):
    def go(self, runs, fail=()):
        d = Dog(runs, fail)
        said = []
        events = W.step(T, d, said.append)
        return events, d.calls[1:], said

    def test_a_publish_that_completed_ten_minutes_ago_is_left_alone(self):
        events, calls, _ = self.go([run("publish", created=at(12), updated=at(10))])
        self.assertEqual((events, calls), ([], []))

    def test_no_publish_for_over_twenty_minutes_starts_one_and_logs_it(self):
        events, calls, _ = self.go([run("publish", created=at(34), updated=at(31)), run("daily", created=at(25), updated=at(20))])
        self.assertEqual(calls, [("workflow", "run", "publish.yml", "--ref", "main")])
        self.assertEqual([(e["kind"], e["source"]) for e in events], [("healed", "watchdog")])

    def test_a_cancelled_or_startup_failure_publish_does_not_count_as_completed(self):
        runs = [run("publish", conclusion="cancelled", created=at(5), updated=at(4)), run("publish", conclusion="startup_failure", created=at(6), updated=at(6)),
                run("publish", created=at(50), updated=at(46))]
        events, calls, _ = self.go(runs)
        self.assertEqual(len(calls), 1)

    def test_a_publish_that_is_running_or_waiting_young_is_waited_for(self):
        for r in (run("publish", status="in_progress", conclusion=None, created=at(3)), run("publish", status="queued", conclusion=None, created=at(10))):
            events, calls, said = self.go([r, run("publish", created=at(60), updated=at(58))])
            self.assertEqual((events, calls), ([], []))

    def test_another_desk_run_holding_the_group_is_not_pushed_into(self):
        """The group keeps one running and one pending run; a newer pending run replaces the older (a delete or withdraw could be lost)."""
        events, calls, said = self.go([run("daily", status="in_progress", conclusion=None, created=at(8)), run("publish", created=at(60), updated=at(58))])
        self.assertEqual(calls, [])
        events, calls, _ = self.go([run("delete", status="queued", conclusion=None, created=at(4)), run("publish", created=at(60), updated=at(58))])
        self.assertEqual(calls, [])

    def test_ghost_runs_are_cancelled_with_the_ticks_own_call_and_then_publish_starts(self):
        """7 Dec 2026: four desk-group runs sat queued for 22 hours. They are cancelled, are not "waiting", and the clock restarts."""
        ghosts = [run("publish", status="queued", conclusion=None, created=at(300)), run("site", status="queued", conclusion=None, created=at(300)),
                  run("fixer", status="queued", conclusion=None, created=at(100))]
        events, calls, said = self.go(ghosts + [run("publish", created=at(400), updated=at(399))])
        self.assertEqual([c for c in calls if c[:2] == ("run", "cancel")], [("run", "cancel", str(r["databaseId"])) for r in ghosts])
        self.assertIn(("workflow", "run", "publish.yml", "--ref", "main"), calls)
        self.assertEqual([e["kind"] for e in events], ["healed"] * 4)
        self.assertEqual(sum("ghost" in e["what"] for e in events), 3)

    def test_a_ghost_that_cannot_be_cancelled_is_a_failed_line(self):
        g = run("engage", status="queued", conclusion=None, created=at(90))
        events, calls, _ = self.go([g, run("publish", created=at(5), updated=at(4))], fail={("run", "cancel"), "api"})
        self.assertEqual([(e["kind"], "not cancelled" in e["what"]) for e in events], [("failed", True)])
        self.assertEqual(W.assess([g], T)["ghosts"], [g])

    def test_a_ghost_that_has_already_completed_is_not_a_failure(self):
        class Done(Dog):
            def __call__(self, *a):
                if a[:2] == ("run", "cancel"):
                    raise tick_step.GhError("run 1 cannot be cancelled: it is already completed")
                return super().__call__(*a)
        g = run("engage", status="queued", conclusion=None, created=at(90))
        events = W.step(T, Done([g, run("publish", created=at(5), updated=at(4))]), lambda m: None)
        self.assertEqual([e["kind"] for e in events], ["healed"])

    def test_the_dispatch_failing_is_a_failed_line_not_a_crash(self):
        events, _, said = self.go([run("publish", created=at(60), updated=at(58))], fail={"workflow"})
        self.assertEqual([e["kind"] for e in events], ["failed"])
        self.assertIn("could not be started", events[0]["what"])

    def test_a_stall_of_an_hour_is_logged_failed_once_in_that_hour(self):
        runs = [run("publish", created=at(66), updated=at(64)), run("daily", status="in_progress", conclusion=None, created=at(10))]
        events, _, _ = self.go(runs)
        self.assertEqual([e["kind"] for e in events], ["failed"])
        events, _, _ = self.go([run("publish", created=at(86), updated=at(84)), run("daily", status="in_progress", conclusion=None, created=at(10))])
        self.assertEqual(events, [])

    def test_an_unreadable_run_list_does_nothing(self):
        class Down(Dog):
            def __call__(self, *a):
                raise tick_step.GhError("HTTP 502")
        said = []
        self.assertEqual(W.step(T, Down([]), said.append), [])
        self.assertIn("nothing done", said[0])

    def test_the_events_reach_the_next_step_as_one_json_line(self):
        out = Path(tempfile.mkdtemp()) / "out"
        self.addCleanup(shutil.rmtree, out.parent)
        W.emit([{"kind": "healed", "source": "watchdog", "what": "x"}], str(out))
        line = out.read_text().strip()
        self.assertTrue(line.startswith("events=["))
        self.assertEqual(json.loads(line[len("events="):])[0]["what"], "x")

    def test_it_uses_the_ticks_ghost_rules_not_a_copy(self):
        self.assertIs(W.T, tick_step)
        src = (ROOT / "scripts" / "watchdog_step.py").read_text()
        self.assertNotIn("timedelta(minutes=30)", src)
        self.assertNotIn("timedelta(minutes=25)", src)


class WatchdogWorkflow(unittest.TestCase):
    text = (ROOT / ".github" / "workflows" / "watchdog.yml").read_text()

    def test_triggers_do_not_depend_on_the_tick(self):
        self.assertIn("schedule:", self.text)
        self.assertIn("workflows: [site, tick-restart, webcheck, ci]", self.text)
        self.assertIn("workflow_dispatch:", self.text)

    def test_permissions_are_the_two_it_needs_and_the_events_do_not_pass_through_the_shell(self):
        self.assertIn("permissions: {}", self.text)
        self.assertEqual(self.text.count("actions: write"), 1)
        self.assertEqual(self.text.count("contents: write"), 1)
        self.assertNotIn("secrets.", self.text)
        self.assertIn('--events "$EVENTS"', self.text)
        self.assertNotIn("${{ steps.dog.outputs.events }}\"", self.text.replace("EVENTS: ${{ steps.dog.outputs.events }}", ""))

    def test_the_workflow_parses_and_pins_its_actions(self):
        import re
        for line in self.text.splitlines():
            if "uses:" in line:
                self.assertRegex(line, r"@[0-9a-f]{40}")
        self.assertRegex(self.text, r"timeout-minutes: \d")


class TokenWorkflow(unittest.TestCase):
    text = (ROOT / ".github" / "workflows" / "token-refresh.yml").read_text()

    def test_one_step_per_token_each_with_its_own_secrets_and_a_final_red_step(self):
        for which in ("instagram", "threads", "facebook", "youtube", "pat"):
            self.assertIn(f"python3 -m aidaily tokens {which}", self.text)
        self.assertIn("Fail the run when a renewal failed", self.text)
        yt = self.text.split("- name: YouTube refresh token")[1].split("- name:")[0]
        self.assertNotIn("SECRETS_PAT", yt)
        self.assertNotIn("IG_TOKEN", yt)

    def test_daily_and_the_cron_is_a_spare(self):
        self.assertIn('cron: "23 7 * * *"', self.text)


if __name__ == "__main__":
    unittest.main()
