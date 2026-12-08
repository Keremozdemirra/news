"""Scorecard section F (pipeline reliability): criteria 6a, 6b, 6c, 6d, 6f.

CHECKS = {criterion id: fn(ctx) -> (met, evidence)}. ctx has posts, root (repository path), live (network reads allowed only
when True) and now (aware UTC datetime). Read-only and deterministic; nothing here prints a secret or writes a file.
A criterion that can only be proven live or over time returns (False, what is still missing) when it cannot be proven now.
"""
import importlib.util
import json
import re
import subprocess
from collections import Counter
from datetime import datetime, timedelta, timezone

GRACE = timedelta(minutes=15)   # 6c: a slot counts as filled when a feed post went out within 15 minutes of its hour
DAYS = 7
DESK_JOB_MINUTES = 10           # 6d
TOOLS_STEP_SECONDS = 60         # 6d
REPO = "Keremozdemirra/news"


def _gh(*args):
    """Parsed JSON of one read-only gh call; raises RuntimeError when gh is missing or the call fails."""
    try:
        r = subprocess.run(["gh", *args], capture_output=True, text=True, timeout=60)
    except (OSError, subprocess.TimeoutExpired) as e:
        raise RuntimeError(f"gh unavailable: {e}")
    if r.returncode:
        raise RuntimeError((r.stderr or r.stdout).strip()[:160])
    return json.loads(r.stdout or "null")


def _flows(ctx):
    return sorted((ctx.root / ".github" / "workflows").glob("*.yml"))


def _tick_module(ctx):
    path = ctx.root / "scripts" / "tick_step.py"
    if not path.exists():
        return None
    spec = importlib.util.spec_from_file_location("scorecard_tick_step", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _replay(mod, start, days):
    """The tick's passes (every five minutes) over `days` days against an in-memory GitHub where every dispatched run finishes
    at once. Returns Counter of (date, workflow) -> starts."""
    runs, started = {}, Counter()
    t = start

    def call(*a):
        if a[:2] == ("run", "list"):
            if "--workflow" in a:
                name = a[a.index("--workflow") + 1][:-4]
                return json.dumps(sorted(runs.get(name, []), key=lambda r: r["createdAt"], reverse=True)[:10])
            return "[]"
        if a[:2] == ("workflow", "run"):
            name = a[2][:-4]
            runs.setdefault(name, []).append({"createdAt": mod.stamp(t), "status": "completed", "conclusion": "success"})
            started[(t.date().isoformat(), name)] += 1
            return ""
        raise AssertionError(a)

    while t < start + timedelta(days=days):
        mod.Tick(t, call=call, say=lambda *_: None).step()
        t += timedelta(minutes=5)
    return started


def _monday(now):
    d = now.replace(hour=0, minute=0, second=0, microsecond=0)
    return d - timedelta(days=d.weekday())


def _iso(s):
    try:
        t = datetime.fromisoformat(s)
    except (TypeError, ValueError):
        return None
    return t if t.tzinfo else t.replace(tzinfo=timezone.utc)


# ---------------------------------------------------------------------------------------------------------------- 6a
def check_6a(ctx):
    if not ctx.live:
        return False, "not measurable offline: needs `gh run list -w ci` (10 consecutive green runs on main)"
    try:
        runs = _gh("run", "list", "-w", "ci", "--branch", "main", "--event", "push", "-L", "30",
                   "--json", "conclusion,status,headSha,databaseId,createdAt")
    except RuntimeError as e:
        return False, f"not measurable: {e}"
    # a run superseded by a newer push is cancelled, neither red nor green: it is left out of the ten
    done = [r for r in runs if r.get("status") == "completed" and r.get("conclusion") != "cancelled"][:10]
    if len(done) < 10:
        return False, f"only {len(done)} finished CI runs on main in the last 30 to judge"
    bad = [r for r in done if r.get("conclusion") != "success"]
    head = done[0]
    if bad:
        return False, (f"{len(bad)} of the last 10 finished main CI runs are not green ({', '.join(str(r['databaseId']) for r in bad[:4])}); "
                       f"head {head['headSha'][:8]} is {head['conclusion']}")
    return True, f"the last 10 finished CI runs on main are all success (head {head['headSha'][:8]}, run {head['databaseId']})"


# ---------------------------------------------------------------------------------------------------------------- 6b
def check_6b(ctx):
    # not started by the tick on purpose: the tick itself, the watchdog that watches it, and liveverify (a read-back every ten
    # minutes that publishes nothing: a skipped cron costs one later look, and a tick start would queue it in the desk group)
    own_cron = ("tick", "watchdog", "liveverify")
    scheduled = [f.stem for f in _flows(ctx) if re.search(r"(?m)^  schedule:", f.read_text()) and f.stem not in own_cron]
    mod = _tick_module(ctx)
    if mod is None:
        return False, "scripts/tick_step.py is missing: the tick has no dispatch rules to measure"
    monday = _monday(ctx.now)
    started = {name for (_, name) in _replay(mod, monday, 7)}
    missing = [s for s in scheduled if s not in started]
    static = f"{len(scheduled)} workflows with a cron, {len(scheduled) - len(missing)} dispatched by the tick" + (f"; not dispatched: {', '.join(missing)}" if missing else "")
    # the four that had only a cron must also have none left that could fire a second run of a once-a-period job
    if missing:
        return False, static
    if not ctx.live:
        return False, static + "; missing: the 7-day schedule-run counts (needs live)"
    since = (ctx.now - timedelta(days=DAYS)).strftime("%Y-%m-%dT%H:%M:%SZ")
    expected = {"feeds": 6, "sourcewatch": 6, "corrections": 120}
    got = {}
    try:
        for name in expected:
            rows = _gh("run", "list", "--workflow", f"{name}.yml", "-L", "300", "--json", "createdAt,conclusion")
            got[name] = sum(1 for r in rows if r["createdAt"] >= since and r.get("conclusion") != "cancelled")
        rows = _gh("run", "list", "--workflow", "weekly.yml", "-L", "30", "--json", "createdAt,conclusion")
        got["weekly"] = sum(1 for r in rows if r["createdAt"] >= since)
        mondays = [ctx.now - timedelta(days=k) for k in range(DAYS + 1) if (ctx.now - timedelta(days=k)).isoweekday() == 1]
        # a Monday inside the window whose 06:30 is already past (the tick starts weekly from 06:00)
        expected["weekly"] = sum(1 for m in mondays if since <= m.strftime("%Y-%m-%dT06:30:00Z") <= ctx.now.strftime("%Y-%m-%dT%H:%M:%SZ"))
    except RuntimeError as e:
        return False, static + f"; not measurable live: {e}"
    short = {k: f"{got[k]} of {v}" for k, v in expected.items() if got[k] < v}
    detail = ", ".join(f"{k} {got[k]}" for k in sorted(got))
    if short:
        return False, static + f"; runs in the last 7 days: {detail} (too few: {short})"
    return True, static + f"; runs in the last 7 days: {detail}"


# ---------------------------------------------------------------------------------------------------------------- 6c
def check_6c(ctx):
    try:
        hours = sorted(json.loads((ctx.root / "desk.json").read_text()).get("platform_slots_utc", {}).get("instagram") or [])
    except (OSError, ValueError):
        hours = []
    if not hours:
        return False, "desk.json has no platform_slots_utc.instagram"
    feed = [t for p in ctx.posts if p.get("kind") in (None, "", "data") and p.get("media_id") for t in [_iso(p.get("published", ""))] if t]
    day0 = (ctx.now - timedelta(days=DAYS)).replace(hour=0, minute=0, second=0, microsecond=0)
    total, filled, missed = 0, 0, []
    d = day0
    while d <= ctx.now:
        for h in hours:
            start = d + timedelta(hours=h)
            if start < ctx.now - timedelta(days=DAYS) or start + GRACE > ctx.now:
                continue   # outside the 7 days, or the grace is not over yet
            total += 1
            if any(start <= t <= start + GRACE for t in feed):
                filled += 1
            else:
                missed.append(start.strftime("%m-%d %H:00"))
        d += timedelta(days=1)
    if not total:
        return False, "no slot is old enough to judge"
    late = f"; not filled within 15 min: {', '.join(missed[:8])}" + (f" and {len(missed) - 8} more" if len(missed) > 8 else "") if missed else ""
    return filled == total, f"{filled} of {total} Instagram feed slots in the last 7 days filled within 15 minutes of their hour{late}"


# ---------------------------------------------------------------------------------------------------------------- 6d
def check_6d(ctx):
    text = {f.stem: f.read_text() for f in _flows(ctx)}
    desk = {n: t for n, t in text.items() if re.search(r"(?m)^  group: desk$", t)}
    caps = {n: int(m.group(1)) for n, t in desk.items() for m in [re.search(r"(?m)^    timeout-minutes: (\d+)", t)] if m}
    over = sorted(n for n, c in caps.items() if c > 15)
    tools = (ctx.root / "scripts" / "ensure-tools.sh").read_text() if (ctx.root / "scripts" / "ensure-tools.sh").exists() else ""
    saves = "release_archives" in tools and "chown -R" in tools
    static = (f"desk-group job timeouts max {max(caps.values()) if caps else '?'} min ({len(desk)} workflows"
              + (f"; above 15: {', '.join(over)}" if over else "") + f"); tools cache hand-over {'present' if saves else 'MISSING'}")
    if over or not saves:
        return False, static
    if not ctx.live:
        return False, static + "; missing: measured job durations, the Tools step times and the saved cache (needs live)"
    try:
        caches = _gh("api", f"repos/{REPO}/actions/caches?per_page=100")
        keys = [c["key"] for c in (caches or {}).get("actions_caches", []) if c["key"].startswith("tools-")]
        slow, tools_slow, seen = [], [], 0
        for wf in ("daily", "publish", "engage"):
            runs = _gh("run", "list", "--workflow", f"{wf}.yml", "-L", "12", "--json", "databaseId,conclusion")
            for r in [r for r in runs if r.get("conclusion") in ("success", "failure")][:10]:
                jobs = _gh("api", f"repos/{REPO}/actions/runs/{r['databaseId']}/jobs")["jobs"]
                for j in jobs:
                    a, b = _iso(j.get("started_at")), _iso(j.get("completed_at"))
                    if not a or not b:
                        continue
                    seen += 1
                    if (b - a).total_seconds() > DESK_JOB_MINUTES * 60:
                        slow.append(f"{wf} {r['databaseId']} {(b - a).total_seconds() / 60:.1f} min")
                    for s in j.get("steps", []):
                        if s.get("name") == "Tools" and s.get("started_at") and s.get("completed_at"):
                            sec = (_iso(s["completed_at"]) - _iso(s["started_at"])).total_seconds()
                            if sec > TOOLS_STEP_SECONDS:
                                tools_slow.append(f"{wf} {r['databaseId']} {sec:.0f} s")
    except (RuntimeError, KeyError, TypeError) as e:
        return False, static + f"; not measurable live: {e}"
    problems = []
    if not keys:
        problems.append("no tools-* cache exists yet")
    if slow:
        problems.append(f"{len(slow)} of {seen} desk jobs over {DESK_JOB_MINUTES} min (e.g. {slow[0]})")
    if tools_slow:
        problems.append(f"{len(tools_slow)} Tools steps over {TOOLS_STEP_SECONDS} s (e.g. {tools_slow[0]})")
    if problems:
        return False, static + "; " + "; ".join(problems)
    return True, static + f"; {seen} recent desk jobs all under {DESK_JOB_MINUTES} min, Tools steps under {TOOLS_STEP_SECONDS} s, {len(keys)} tools cache(s) saved"


# ---------------------------------------------------------------------------------------------------------------- 6f
def check_6f(ctx):
    mod = _tick_module(ctx)
    tick = (ctx.root / ".github" / "workflows" / "tick.yml").read_text() if (ctx.root / ".github" / "workflows" / "tick.yml").exists() else ""
    if mod is None:
        return False, "scripts/tick_step.py is missing: tick logic is frozen in tick.yml for up to 340 minutes"
    loop_ok = ("fresh ||" in tick and 'python3 "$step"' in tick and "sleep $(( 300 -" in tick
               and tick.index("fresh ||") < tick.index('python3 "$step"'))
    if not loop_ok:
        return False, "tick.yml does not fetch scripts/tick_step.py from main before each five-minute pass"
    start = _monday(ctx.now)
    total = _replay(mod, start, 3)
    once = ("weekly", "benchmark", "feeds", "sourcewatch", "quality-eval", "audit", "token-refresh")
    mon = start.date().isoformat()
    bad = [f"{n} x{total[(mon, n)]}" for n in once if total[(mon, n)] != 1]
    nxt = [(d, n) for d in sorted({d for d, _ in total}) if d != mon for n in ("weekly", "benchmark") if total[(d, n)]]
    static = (f"the tick re-fetches its rules every 5 minutes (a change applies within 10); replay of {mon} (a Monday): "
              + ("every once-a-period job starts exactly once" if not bad else "wrong counts: " + ", ".join(bad)) + (f"; weekly/benchmark again on other days: {nxt}" if nxt else ""))
    if bad or nxt:
        return False, static
    if not ctx.live:
        return False, static + "; missing: the real weekly run count and 'Weekly health' issue count of a Monday since the change (needs live)"
    try:
        last = _monday(ctx.now - timedelta(minutes=1)) if ctx.now.isoweekday() != 1 or ctx.now.hour >= 12 else _monday(ctx.now) - timedelta(days=7)
        day = last.strftime("%Y-%m-%d")
        runs = _gh("run", "list", "--workflow", "weekly.yml", "-L", "30", "--json", "createdAt")
        n = sum(1 for r in runs if r["createdAt"].startswith(day))
        issues = _gh("issue", "list", "--state", "all", "--search", "Weekly health in:title", "-L", "30", "--json", "title,createdAt")
        week = last.strftime("%G-W%V")
        m = sum(1 for i in issues if week in i["title"] and i["createdAt"].startswith(day))
    except (RuntimeError, KeyError, TypeError) as e:
        return False, static + f"; not measurable live: {e}"
    ok = n == 1 and m == 1
    return ok, static + f"; real Monday {day}: {n} weekly run(s), {m} 'Weekly health {week}' issue(s)"


CHECKS = {"6a": check_6a, "6b": check_6b, "6c": check_6c, "6d": check_6d, "6f": check_6f}
