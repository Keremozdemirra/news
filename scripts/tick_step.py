#!/usr/bin/env python3
"""One pass of the desk's clock: starts the workflow worth starting now, and the once-a-day / once-a-week jobs that are due.

tick.yml runs for up to 340 minutes and calls this every five minutes. It fetches this file from main before every
pass, so a change to the rules below takes effect within five minutes of the merge (2 Dec 2026: the tick that ran
12-01 15:25 to 21:05 had its script frozen at its start and lacked the newsletter and fixer dispatch added at 15:06 and
15:32, so those jobs waited up to 5 h 40 min). The loop in tick.yml only fetches, validates and calls this file.

Exit code: 0 a desk run was started or nothing was due, 10 a desk run was already waiting (nothing started), 1 the run list
could not be read or the desk dispatch failed (tick.yml counts these in a row), 70 this script crashed (tick.yml then
runs the last version that worked).

Two rules that cost real incidents and are kept true by tests/test_tick_step.py:
 - Every workflow of the shared `desk` concurrency group is one candidate of ONE pick per pass, and nothing is picked while
   a desk-group run waits: the group holds one pending run and a newer one replaces it, so a second dispatch would throw
   the first away (a pending delete or withdraw included).
 - "Did this job run today" asks for that workflow's own runs (`gh run list --workflow`), never the repository's last
   100 runs: those span only 1.8 to 4.7 hours, so weekly.yml fell out of the window and ran 8 times on Monday 30 Nov 2026.
"""
import json
import subprocess
import sys
import traceback
from datetime import datetime, timedelta, timezone

# every workflow whose concurrency group is `desk` (a waiting run of any of them is replaced by a newer one)
DESK = ("publish", "engage", "daily", "weekly", "feeds", "benchmark", "sourcewatch", "corrections",
        "crosspost", "story-now", "delete", "withdraw")
WAITING = ("queued", "pending", "waiting")
# GitHub reports a job that hit its timeout, or one superseded in a concurrency group, as "cancelled". They do not count
# as "ran today", except that this many of them do: a job that always times out is not restarted every five minutes.
CANCELLED_LIMIT = 3
# A run that has been waiting longer than this is not waiting for a runner, it is stuck: on 7 Dec 2026 an `engage` run ended in
# startup_failure and the four desk-group runs behind it (publish, site x2, fixer) stayed "queued" for 22 h, and the clock
# started nothing for 10 h because pick() saw them in the last 100 runs.
GHOST_AFTER = timedelta(minutes=25)    # older than this: no longer counts as "a desk run is waiting"
CANCEL_AFTER = timedelta(minutes=30)   # older than this: cancelled so it stops filling the 100-run window
GHOST_WORKFLOWS = DESK + ("site", "fixer")
FMT = "%Y-%m-%dT%H:%M:%SZ"


class GhError(Exception):
    pass


def gh(*args):
    """stdout of one gh call, GhError when it fails."""
    try:
        r = subprocess.run(["gh", *args], capture_output=True, text=True, timeout=90)
    except (OSError, subprocess.TimeoutExpired) as e:
        raise GhError(str(e))
    if r.returncode:
        raise GhError((r.stderr or r.stdout).strip()[:200])
    return r.stdout


def stamp(t):
    return t.strftime(FMT)


def settled(runs, since):
    """How many of `runs` (gh run list --json createdAt,status,conclusion) count as having run since `since` (a stamp)."""
    mine = [r for r in runs if (r.get("createdAt") or "") >= since]
    gone = [r for r in mine if r.get("status") == "completed" and r.get("conclusion") in ("cancelled", "skipped")]
    return len(mine) - len(gone) + (1 if len(gone) >= CANCELLED_LIMIT else 0)


class Tick:
    def __init__(self, now, call=gh, say=print):
        self.now, self.call, self.say = now, call, say
        self.dow = now.isoweekday()          # Monday = 1
        self.hm = now.hour * 100 + now.minute
        self.slot = int(now.timestamp()) // 300   # five-minute slots, as the loop counts them
        self.today = stamp(now.replace(hour=0, minute=0, second=0, microsecond=0))

    def log(self, msg):
        self.say(f"{self.now:%H:%M} {msg}")

    def runs(self, workflow):
        """The workflow's own latest runs, or None when the list cannot be read (the caller then starts nothing)."""
        try:
            return json.loads(self.call("run", "list", "--workflow", f"{workflow}.yml", "--limit", "10",
                                        "--json", "createdAt,status,conclusion") or "[]")
        except (GhError, ValueError) as e:
            self.log(f"{workflow}.yml: could not read its runs ({e}); not started")
            return None

    def unseen(self, workflow, since):
        """True when the workflow has no counted run since `since`; False also when its runs cannot be read."""
        runs = self.runs(workflow)
        return runs is not None and settled(runs, since) == 0

    def start(self, workflow, *fields):
        args = ["workflow", "run", f"{workflow}.yml", "--ref", "main"]
        for f in fields:
            args += ["-f", f]
        try:
            self.call(*args)
        except GhError as e:
            self.log(f"{workflow}.yml not started ({e})")
            return False
        return True

    def age(self, run):
        """How long a run has existed. A run with no readable date counts as brand new: unknown must not start a second dispatch."""
        try:
            return self.now - datetime.strptime(run.get("createdAt") or "", FMT).replace(tzinfo=timezone.utc)
        except ValueError:
            return timedelta(0)

    def cancel_ghosts(self, ghosts):
        """Log and cancel runs stuck in a waiting state. A run that is already completed cannot be cancelled: that is the
        goal reached, not an error (and `site`/`fixer` ghosts only cost the watchdog a wrong message, so they go too)."""
        for r in ghosts:
            rid, name = r.get("databaseId"), r.get("workflowName")
            mins = int(self.age(r).total_seconds() // 60)
            self.log(f"ghost run: {name} {rid} has been {r.get('status')} for {mins} min; ignored, cancelling")
            if not rid:
                continue
            try:
                self.call("run", "cancel", str(rid))
            except GhError as e:
                if "completed" in str(e).lower():
                    self.log(f"ghost run {rid} is already completed")
                    continue
                try:   # a run stuck before its first job does not always answer a plain cancel
                    self.call("api", "-X", "POST", f"repos/{{owner}}/{{repo}}/actions/runs/{rid}/force-cancel")
                except GhError as e2:
                    self.log(f"ghost run {rid} could not be cancelled ({e}; {e2})")

    # ------------------------------------------------------------------ the desk group: one pick per pass
    def pick(self):
        """(workflow or None, ok). None with ok: a desk run is waiting. ok False: the run list could not be read."""
        try:
            all_runs = json.loads(self.call("run", "list", "--limit", "100", "--json",
                                            "databaseId,workflowName,status,createdAt") or "[]")
        except (GhError, ValueError) as e:
            self.log(f"could not read the run list ({e})")
            return None, False
        waiting = [r for r in all_runs if r.get("workflowName") in GHOST_WORKFLOWS and r.get("status") in WAITING]
        self.cancel_ghosts([r for r in waiting if self.age(r) > CANCEL_AFTER])
        if any(r.get("workflowName") in DESK and self.age(r) <= GHOST_AFTER for r in waiting):
            return None, True
        h, m, dow = self.now.hour, self.now.minute, self.dow
        monday = dow == 1
        # once per period, in this order; each asks for that workflow's own runs since the start of the period
        due = [
            ("weekly", monday and h >= 6, self.today),
            ("benchmark", monday and self.hm >= 730, self.today),   # after the weekly file, as its old cron (30 7 * * 1)
            ("feeds", self.hm >= 840, self.today),                   # old cron 40 8 * * *
            ("sourcewatch", self.hm >= 217, self.today),             # old cron 17 2 * * *
            ("corrections", True, stamp(self.now - timedelta(minutes=55))),   # old hourly retry of a channel that refused
            ("daily", True, stamp(self.now - timedelta(minutes=30))),
        ]
        for name, ready, since in due:
            if ready and self.unseen(name, since):
                return name, True
        return ("publish" if self.slot % 2 == 0 else "engage"), True

    # ------------------------------------------------------------------ jobs with their own concurrency group
    def side_jobs(self):
        h, dow, hm, slot12 = self.now.hour, self.dow, self.hm, self.slot % 12
        # workflow_run from the publish runs stopped firing (2026-11-27, the site went 7 hours stale): start the site check
        # every ten minutes as well; with auto=yes it builds only when its inputs changed
        if self.slot % 2 == 1:
            self.start("site", "auto=yes")
        # the cut-outs for the covers (cutouts.yml, a macOS runner): every ten minutes, in the slot the site check leaves; publish
        # never waits for it
        if self.slot % 2 == 0:
            self.start("cutouts")
        # the next videos' narrations (narrate.yml, a macOS runner too): twice an hour; a run still speaking is not interrupted
        if slot12 in (3, 9):
            self.start("narrate")
        # what leaders said on the record (onrecord.yml): twice an hour, some twenty minutes before each hourly run reads it
        if slot12 in (2, 8):
            self.start("onrecord")
        # the live check (liveverify.yml) twice an hour: its own cron fired about twice a day (12-13 Dec 2026), and the health
        # page then reported it stale. Its own concurrency group, so a waiting desk run is never replaced
        if slot12 in (1, 7):
            self.start("liveverify")
        # once a night, in the first five-minute slot after 03:00 UTC: the browser checks on the site and the games
        # (webcheck.yml, full), which no push exercises when nothing changed
        if h == 3 and slot12 == 0:
            self.start("webcheck", "full=yes")
        # Monday after 07:00 UTC, one slot each: the golden-set eval (25 model calls) and the dependency audit (one OSV query,
        # no secrets). Each has its own concurrency group, so none replaces a waiting desk run.
        if dow == 1 and h >= 7:
            for slot, name in ((0, "quality-eval"), (1, "audit")):
                if slot12 == slot and self.unseen(name, self.today):
                    self.start(name)
        # every day after 07:00 UTC, in the third slot of the hour: the token renewal (token-refresh.yml: Threads, Instagram, the
        # Facebook Page token, the YouTube refresh token and SECRETS_PAT checked). Daily, not weekly: a renewal that failed
        # (a Meta block, a network blip) is tried again the next day instead of the next week. It has its own cron as well.
        if h >= 7 and slot12 == 2 and self.unseen("token-refresh", self.today):
            self.start("token-refresh")
        # weekdays from 17:30 UTC: the daily email, until one run exists since 17:25 today. It waits in its own group: in
        # the desk group the next desk run this loop starts would replace it while it is pending. From 18:30 to 20:00 a second
        # run reads Buttondown's status for the email back into state/newsletter.json; it never sends twice.
        if dow <= 5 and hm >= 1730:
            day = self.now.strftime("%Y-%m-%d")
            runs = self.runs("newsletter")
            if runs is not None:
                first = settled(runs, f"{day}T17:25:00Z") == 0
                again = 1830 <= hm <= 2000 and settled(runs, f"{day}T18:25:00Z") == 0
                if first or again:
                    self.start("newsletter")
        # 07:00-21:59 UTC, one run per two hours: the fixer. It exits at once without calling a model when nothing is wrong.
        if 7 <= h <= 21 and self.unseen("fixer", stamp(self.now - timedelta(hours=2))):
            self.start("fixer")

    def step(self):
        nxt, ok = self.pick()
        code = 0
        if not ok:
            code = 1
        elif nxt is None:
            self.log("a desk run is already queued")
            code = 10
        elif self.start(nxt):
            self.log(nxt + ".yml")
        else:
            code = 1
        self.side_jobs()
        return code


def main():
    try:
        return Tick(datetime.now(timezone.utc)).step()
    except Exception:  # the loop in tick.yml falls back to the last version that worked
        traceback.print_exc()
        return 70


if __name__ == "__main__":
    sys.exit(main())
