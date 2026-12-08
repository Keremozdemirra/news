#!/usr/bin/env python3
"""The watchdog: starts publish again when it has not completed for 20 minutes, and clears the ghost runs that hold the desk.

watchdog.yml runs this. Its triggers do not depend on the tick: its own cron, and the completion of site, tick-restart, webcheck
and ci (workflow_run). The tick is the thing it watches; a trigger that only the tick can pull would die with it. On 7 Dec 2026 a
`startup_failure` left four desk-group runs "queued" for 22 hours and the clock started nothing for 10 hours; the tick now
cancels such runs itself (scripts/tick_step.py cancel_ghosts, GHOST_AFTER, CANCEL_AFTER), and this file reuses those exact
rules and that cancel call instead of keeping a copy, so the two cannot disagree on what a ghost is.

One pass:
  1. a desk or site or fixer run that has waited longer than CANCEL_AFTER is cancelled (a run that waited longer than GHOST_AFTER
     no longer counts as "a desk run is waiting");
  2. publish counts as running while a publish run exists that is in progress, or waiting for less than GHOST_AFTER;
  3. otherwise, when the last publish run that completed (success or failure, not cancelled or a startup failure) ended more than
     STALE ago, and no other desk run is waiting or in progress (the group holds one running and one pending run, and a newer
     pending run replaces an older one, so a dispatch into a busy group could throw away a waiting delete), publish is dispatched.

It never goes red: a red run is an e-mail and the clock's own alarm is the `alive` job in site.yml. What it did is printed, and
written as JSON lines to $GITHUB_OUTPUT (`events`), which watchdog.yml hands to `python3 -m aidaily selfrun log` so the weekly
digest lists it. A stall that lasts (an hour, then every hour) is logged as failed, and two of those in 3 hours open the
`watchdog-stalled` line of the health issue (aidaily/selfrun.py problems).

Exit code: always 0, except 70 when this file itself crashed (the workflow prints that as a warning).
"""
import json
import os
import sys
import traceback
from datetime import datetime, timedelta, timezone

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import tick_step as T  # noqa: E402  the ghost rules and the cancel call live there

STALE = timedelta(minutes=20)       # publish has not completed for this long
BUSY_MAX = timedelta(minutes=40)    # a desk run in progress for longer is not "busy", it is stuck (its own timeout ends it)
STUCK_LOG_EVERY = 60                # minutes between the "still stopped" lines once publish has been stale for an hour
FIELDS = "databaseId,workflowName,status,conclusion,createdAt,updatedAt"


def parse(text):
    try:
        return datetime.strptime(text or "", T.FMT).replace(tzinfo=timezone.utc)
    except ValueError:
        return None


def read_runs(call=T.gh):
    return json.loads(call("run", "list", "--limit", "100", "--json", FIELDS) or "[]")


def assess(runs, now):
    """What the run list says, without acting: ghosts to cancel, whether publish is coming, how long it has been stale."""
    age = lambda r: now - (parse(r.get("createdAt")) or now)   # noqa: E731  an unreadable date counts as brand new
    waiting = [r for r in runs if r.get("workflowName") in T.GHOST_WORKFLOWS and r.get("status") in T.WAITING]
    ghosts = [r for r in waiting if age(r) > T.CANCEL_AFTER]
    young = [r for r in waiting if r not in ghosts and age(r) <= T.GHOST_AFTER]
    busy = [r for r in runs if r.get("workflowName") in T.DESK and r.get("status") == "in_progress" and age(r) <= BUSY_MAX]
    publish_live = [r for r in busy + young if r.get("workflowName") == "publish"]
    done = [parse(r.get("updatedAt")) for r in runs if r.get("workflowName") == "publish" and r.get("status") == "completed"
            and r.get("conclusion") in ("success", "failure")]
    done = [d for d in done if d]
    last = max(done, default=None)
    return {"ghosts": ghosts, "group_busy": bool([r for r in young + busy if r.get("workflowName") in T.DESK]),
            "publish_live": bool(publish_live), "last_done": last, "stale_for": (now - last) if last else None}


def step(now, call=T.gh, say=print):
    """One pass. Returns the events, [{"kind", "source", "what"}]; every action is also said."""
    events = []
    try:
        runs = read_runs(call)
    except (T.GhError, ValueError) as e:
        say(f"watchdog: could not read the run list ({e}); nothing done")
        return events
    a = assess(runs, now)
    tick = T.Tick(now, call=call, say=lambda m: None)
    for r in a["ghosts"]:
        lines = []
        tick.say = lines.append
        tick.cancel_ghosts([r])
        said = " ".join(lines)
        what = f"{r.get('workflowName')} run {r.get('databaseId')} had been {r.get('status')} for {int(tick.age(r).total_seconds() // 60)} min"
        failed = "could not be cancelled" in said
        say(f"watchdog: ghost run: {what}; " + ("cancel failed" if failed else "cancelled"))
        events.append({"kind": "failed" if failed else "healed", "source": "watchdog", "what": ("ghost not cancelled: " if failed else "ghost run cancelled: ") + what})
    stale = a["stale_for"]
    if stale is not None and stale <= STALE:
        say(f"watchdog: publish completed {int(stale.total_seconds() // 60)} min ago; fine")
        return events
    minutes = "over 100 runs ago" if stale is None else f"{int(stale.total_seconds() // 60)} min ago"
    if a["publish_live"]:
        say(f"watchdog: last publish completed {minutes}, but one is running or about to; waiting")
    elif a["group_busy"]:
        say(f"watchdog: last publish completed {minutes}; another desk run holds the group, not starting publish into it")
    else:
        try:
            call("workflow", "run", "publish.yml", "--ref", "main")
            say(f"watchdog: last publish completed {minutes}; started publish.yml")
            events.append({"kind": "healed", "source": "watchdog", "what": f"publish had not completed ({minutes}); started it"})
        except T.GhError as e:
            say(f"watchdog: publish.yml not started ({e})")
            events.append({"kind": "failed", "source": "watchdog", "what": f"publish had not completed ({minutes}) and could not be started: {str(e)[:120]}"})
    mins = None if stale is None else int(stale.total_seconds() // 60)
    if mins is not None and mins >= 60 and mins % 60 < STUCK_LOG_EVERY // 6:   # about once an hour on a 10-minute cron
        events.append({"kind": "failed", "source": "watchdog", "what": f"publish has not completed for {mins} min"})
    return events


def emit(events, path=None):
    """The events as one JSON line for the next step; never anything but the three fields."""
    path = path or os.environ.get("GITHUB_OUTPUT")
    line = json.dumps(events, separators=(",", ":"))
    if path:
        with open(path, "a") as f:
            f.write(f"events={line}\n")
    return line


def main():
    try:
        emit(step(datetime.now(timezone.utc)))
        return 0
    except Exception:  # noqa: BLE001
        traceback.print_exc()
        return 70


if __name__ == "__main__":
    sys.exit(main())
