"""Self-healing: a fixed recovery for an alarm, run at the start of every publish run. Plain code, no model.

liveness.problems() says what went quiet; status.py turns a lasting problem into the "Desk health" issue for the owner.
Some of those have a known, safe fix the desk can make itself, so the next publish run tries it first:

  silent-instagram    the feed slot is filled from the site with any photo kind, not only a photo of the story's own
                      subject (desk.fill_feed_slot strict_subject=False); the photo, social_allowed, score, repeat and
                      audit gates (credit and licence included) still hold, and the publish audit checks it again
  silent-<platform>   a cooldown file whose time is over is cleared, so its old error stops showing as the platform's state
  stale game          a game whose live puzzle is not today's (play.py serves the last one when the puzzle script fails)
                      gets a site rebuild: the logged line changes state/recoveries.json, which is part of the site
                      build's input fingerprint (site.yml), so the next ten-minute site check rebuilds and retries it
  telegram upload     Telegram could not fetch a photo URL: the photo goes up as a file (platforms.Telegram.post_stills,
                      cff7b32b), and the fallback is logged here

Each recovery writes one line to state/recoveries.json: {"time", "alarm", "action", "result"}. The same alarm and
action is tried at most once per REPEAT_MINUTES, so a fix that does not take is logged once an hour, not every run.
Alarms with no safe automatic fix stay with the owner: a duplicate headline (taking a post down is not undoable), a
withdrawn article still up (the takedown deletes posts), a token date (token-refresh.yml), silent stories and Shorts.
"""
import json
import urllib.request
from datetime import timedelta

from . import desk, liveness

LOG = "recoveries.json"
KEEP = 1000
REPEAT_MINUTES = 60
GAMES_FROM_HOUR = 1  # the first build after midnight makes the day's puzzles; before this a game is not yet late


def _path(path=None):
    return path or desk.STATE / LOG


def log(alarm, action, result, t=None, path=None):
    """Append one audit line to state/recoveries.json (the newest KEEP lines are kept)."""
    rows = desk._load(_path(path), [])
    row = {"time": (t or desk.now()).isoformat(timespec="seconds"), "alarm": alarm, "action": action, "result": str(result)[:300]}
    rows.append(row)
    desk._save(_path(path), rows[-KEEP:])
    print(f"recovery: {alarm} -> {action}: {row['result']}")
    return row


def _recent(alarm, action, t, path=None):
    cut = t - timedelta(minutes=REPEAT_MINUTES)
    return any(r.get("alarm") == alarm and r.get("action") == action and (desk._stamp(r.get("time", "")) or cut) > cut
               for r in desk._load(_path(path), []))


def instagram(t, path=None):
    alarm, action = "silent-instagram", "fill_feed_slot without the subject-photo rule"
    # the alarm stays named overnight (liveness), but the relaxed pick only runs inside the day window
    if not liveness.DAY[0] <= t.hour < liveness.DAY[1] or _recent(alarm, action, t, path):
        return None
    got = desk.fill_feed_slot(strict_subject=False)
    return log(alarm, action, f"queued {got}" if got else "no candidate passed the photo, licence and audit gates", t, path)


def cooldown_file(name):
    return desk.STATE / ("cooldown.json" if name == "instagram" else f"cooldown-{name}.json")


def stale_cooldown(name, t, path=None):
    """A silent platform whose cooldown file says a time that is over: the file is cleared, the old record kept in it."""
    f = cooldown_file(name)
    got = desk._load(f, {})
    until = desk._stamp(got.get("until") or "")
    if not until or until > t:
        return None
    desk._save(f, {"cleared": t.isoformat(timespec="seconds"), "was": got})
    return log(f"silent-{name}", "clear the expired cooldown", f"cleared (was until {got['until']})", t, path)


def _live_date(slug, opener=urllib.request.urlopen):
    from .site import SITE
    req = urllib.request.Request(f"{SITE}/play/{slug}/assets/data/today.json",
                                 headers={"User-Agent": "BoardreadDesk/1", "Cache-Control": "no-cache"})
    with opener(req, timeout=20) as r:
        return json.loads(r.read().decode("utf-8")).get("date")


def stale_games(t, live_date=_live_date, path=None):
    """Each live game whose page serves a puzzle that is not today's gets one rebuild request an hour."""
    if t.hour < GAMES_FROM_HOUR:
        return []
    from . import play
    today, out = f"{t:%Y-%m-%d}", []
    for slug, *_ in play.live():
        try:
            served = live_date(slug)
        except Exception as e:  # noqa: BLE001  an unreadable page is the browser checks' alarm, not a stale day
            print(f"recovery: {slug} live puzzle not read ({type(e).__name__})")
            continue
        alarm, action = f"stale-game-{slug}", "rebuild the site"
        if served == today or _recent(alarm, action, t, path):
            continue
        out.append(log(alarm, action, f"serves {served}, today is {today}: requested through the site fingerprint", t, path))
    return out


def run(t=None, rows=None, live_date=_live_date, path=None):
    """Try the fix for every current alarm that has one. Returns the lines written."""
    t = t or desk.now()
    done = []
    for k, _ in liveness.problems(t, rows):
        if not k.startswith("silent-"):
            continue
        name = k[len("silent-"):]
        if name in ("ig-stories", "fb-stories", "shorts"):
            continue
        got = stale_cooldown(name, t, path)
        if got:
            done.append(got)
        if name == "instagram":
            got = instagram(t, path)
            if got:
                done.append(got)
    done += stale_games(t, live_date, path)
    return done
