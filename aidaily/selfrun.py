"""What the desk did for itself, and what it could not: the event log and the weekly digest. Standard library only.

The zero-touch plan (AUTONOMY-PLAN.md, "Ops") has the desk renew its own tokens (tokens.py) and restart its own clock
(scripts/watchdog_step.py). Both leave a line here, in state/selfrun.json, as one of two kinds:
  healed  an action the desk took and that worked (a token renewed, a stuck run cancelled, publish started again)
  failed  an action that did not work, or a stall that no action cured
The digest (`python3 -m aidaily selfrun digest`, run by weekly.yml) turns the last seven days of those lines, the token
dates and the problems still open into state/selfrun-digest.json. The status page shows it. Nothing is sent to anyone: the digest
is a file, and the open problems in it are the same ones the health issue already carries.

No token value is ever written here: every text goes through desk._save, which scrubs the secret values and token shapes.
"""
import json
import re
from datetime import datetime, timedelta, timezone

from . import desk

EVENTS = "selfrun.json"
DIGEST = "selfrun-digest.json"   # not digest.json: that is the Telegram digest's own record (desk.py), and one overwrote the other until 10 Dec 2026
TOKENS = "tokens.json"
KEEP = 400            # events kept; a week of the busiest case (a watchdog every 10 minutes that always acts) is about 1000
KINDS = ("healed", "failed")
DIGEST_DAYS = 7


def _t(text):
    try:
        return datetime.fromisoformat(str(text).replace("Z", "+00:00"))
    except ValueError:
        return None


def events():
    got = desk._load(desk.STATE / EVENTS, {})
    return got.get("events", []) if isinstance(got, dict) else []


def event(kind, source, what, t=None):
    """Append one line. `source` is the part that acted ("token:threads", "watchdog", "tick")."""
    if kind not in KINDS:
        raise ValueError(f"selfrun event kind {kind!r}: one of {KINDS}")
    t = t or desk.now()
    rows = events() + [{"at": t.isoformat(timespec="seconds"), "kind": kind, "source": source, "what": str(what)[:300]}]
    desk._save(desk.STATE / EVENTS, {"events": rows[-KEEP:]})


def add_json(blob, t=None):
    """Append the events a step printed as JSON ([{"kind", "source", "what"}]); anything malformed is skipped."""
    try:
        rows = json.loads(blob or "[]")
    except ValueError:
        return 0
    n = 0
    for r in rows if isinstance(rows, list) else []:
        if isinstance(r, dict) and r.get("kind") in KINDS and r.get("source") and r.get("what"):
            event(r["kind"], str(r["source"])[:40], r["what"], t)
            n += 1
    return n


# ---------------------------------------------------------------- token state (written by tokens.py)

def token_state():
    got = desk._load(desk.STATE / TOKENS, {})
    return got if isinstance(got, dict) else {}


def token_note(name, ok, error="", ends=None, how="", dead=False, t=None):
    """One refresh attempt of one token: when it was tried, when it last worked, how many tries in a row failed."""
    t = t or desk.now()
    cur = token_state()
    rec = dict(cur.get(name) or {})
    rec["try"] = t.isoformat(timespec="seconds")
    if ok:
        rec.update({"ok": rec["try"], "fails": 0, "error": "", "dead": False})
    else:
        rec["fails"] = int(rec.get("fails") or 0) + 1
        rec["error"] = str(error)[:200]
        rec["dead"] = bool(dead)   # only a person can mend it (a refresh token Google refused): the alarm does not wait for a second day
    if ends:
        rec["ends"] = ends
    if how:
        rec["how"] = how
    cur[name] = rec
    desk._save(desk.STATE / TOKENS, cur)
    return rec


# ---------------------------------------------------------------- the alarm lines (liveness.problems adds these)

REFRESH_ALARM_FAILS = 2     # daily tries in a row that failed before the health issue says so (a night's Meta blip stays quiet)


def problems(t=None):
    """[(key, message)]: a token that has failed to renew REFRESH_ALARM_FAILS times in a row, and the watchdog when it
    started publish and the clock still did not come back (two failed events within three hours)."""
    t = t or desk.now()
    out = []
    for name, rec in sorted(token_state().items()):
        fails = int(rec.get("fails") or 0)
        if fails >= REFRESH_ALARM_FAILS or (fails and rec.get("dead")):
            out.append((f"token-refresh-{name}", f"The {name} token could not be renewed ({fails} failed {'day' if fails == 1 else 'days'} in a row; "
                        f"last try {rec.get('try', '?')}): {rec.get('error') or 'no reason recorded'}). The desk tries again every day; "
                        f"it ends {rec.get('ends') or 'on a date it has not recorded'}."))
    stalls = [e for e in events() if e.get("source") == "watchdog" and e.get("kind") == "failed"
              and (_t(e.get("at")) or t - timedelta(days=9)) > t - timedelta(hours=3)]
    if len(stalls) >= 2:
        out.append(("watchdog-stalled", f"The watchdog found publish stopped {len(stalls)} times in 3 hours and could not get it "
                    f"running: {stalls[-1].get('what')}"))
    return out


# ---------------------------------------------------------------- the weekly digest

def _token_rows(t):
    rows = []
    state = token_state()
    for name, day in sorted((desk.CONFIG.get("token_expiry") or {}).items()):
        rec = state.get(name) or {}
        left = None
        if re.fullmatch(r"\d{4}-\d{2}-\d{2}", str(day)):
            left = (datetime.fromisoformat(day).date() - t.date()).days
        rows.append({"token": name, "ends": day, "days_left": left, "renewed": rec.get("how") or "no", "last_ok": rec.get("ok"),
                     "failed_in_a_row": int(rec.get("fails") or 0)})
    return rows


def digest(t=None, open_problems=None):
    """state/selfrun-digest.json for the week to `t`. `open_problems` is liveness.problems() as [(key, message)], read here when not given."""
    t = t or desk.now()
    cut = t - timedelta(days=DIGEST_DAYS)
    week = [e for e in events() if (_t(e.get("at")) or cut) > cut]
    if open_problems is None:
        try:
            from . import liveness
            open_problems = liveness.problems(t)
        except Exception as e:  # noqa: BLE001  a digest without the open list is still the digest
            open_problems = [("digest", f"the open problems could not be read: {str(e)[:120]}")]
    step = desk._load(desk.STATE / desk.STEP_FAILURES, {}).get("steps") or {}
    stepfail = [{"step": n, "count": r.get("count"), "last": r.get("at"), "open": bool(desk._open(r))}
                for n, r in sorted(step.items()) if isinstance(r, dict) and (_t(r.get("at")) or cut) > cut]
    out = {
        "generated": t.isoformat(timespec="seconds"),
        "week_to": f"{t:%Y-%m-%d}",
        "self_healed": [e for e in week if e["kind"] == "healed"],
        "failed": [e for e in week if e["kind"] == "failed"] + [
            {"at": s["last"], "kind": "failed", "source": "step", "what": f"{s['step']}: {s['count']} run(s) in a row"
             + ("" if s["open"] else ", clean again since")} for s in stepfail],
        "open_now": [{"key": k, "message": m} for k, m in open_problems],
        "tokens": _token_rows(t),
    }
    desk._save(desk.STATE / DIGEST, out)
    return out


def render(d):
    """The digest as the status page's section (HTML, text escaped by the caller's E)."""
    from html import escape as E
    if not d or "week_to" not in d:
        return ""
    heal = "".join(f"<li>{E(e['at'][:16].replace('T', ' '))} UTC, {E(e['source'])}: {E(e['what'])}</li>" for e in d.get("self_healed", [])[-12:])
    fail = "".join(f"<li>{E(str(e.get('at') or '')[:16].replace('T', ' '))} UTC, {E(e['source'])}: {E(e['what'])}</li>" for e in d.get("failed", [])[-12:])
    toks = "".join(f"<tr><td>{E(r['token'])}</td><td>{E(str(r['ends']))}</td><td>{'' if r['days_left'] is None else r['days_left']}</td>"
                   f"<td>{E(str(r['renewed']))}</td></tr>" for r in d.get("tokens", []))
    return (f'<h2>Week to {E(d["week_to"])}</h2>'
            f'<p class="meta">The desk wrote this about itself ({E(d["generated"][:16].replace("T", " "))} UTC). Nothing is sent.</p>'
            f'<h3>Mended without anyone</h3>{"<ul>" + heal + "</ul>" if heal else "<p>Nothing needed mending.</p>"}'
            f'<h3>Failed</h3>{"<ul>" + fail + "</ul>" if fail else "<p>Nothing failed.</p>"}'
            f'<h3>Token ends</h3><div class="wrap"><table><thead><tr><th>Token</th><th>Ends</th><th>Days left</th><th>Renewed by</th></tr></thead>'
            f'<tbody>{toks}</tbody></table></div>')
