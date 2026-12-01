"""The unattended fixer's deterministic half (.github/workflows/fixer.yml). The owner decided on 1 Dec 2026 that an
agent may diagnose a desk failure and push the fix to main itself; everything that decides whether it runs, what it
may change, whether its change ships and whether it is taken back again lives here, in code the agent cannot edit
(FROZEN), and runs from a checkout the agent never touched.

  python3 -m aidaily.fixer detect OUTDIR     problems now -> OUTDIR/problems.txt, logs.txt; prints run=true|false
  python3 -m aidaily.fixer filter PATCH      exit 1 and the reasons when the patch breaks a rule
  python3 -m aidaily.fixer cap               exit 1 when today's fixer pushes reached DAILY_CAP
  python3 -m aidaily.fixer settle ...        the run's outcome: the action, the one issue, the line in state/fixer.json

A problem the desk cannot fix in code (a credential, a token date, an editorial call) never starts the model.
"""
import argparse
import json
import os
import re
import subprocess
import sys
from datetime import timedelta
from pathlib import Path

from . import desk, github

PREFIX = "fixer: "
DAILY_CAP = 2
MAX_LINES = 200
LOG_CHARS = 12000          # per failing run: the tail is where the traceback is
WINDOW_HOURS = 3
# the workflows whose failed runs count as a problem; the games post runs inside publish (there is no games workflow)
WATCHED = ("daily", "publish", "site", "newsletter")
ISSUE_TITLE = "Fixer: needs a human"
LOG = desk.STATE / "fixer.json"
ALLOWED_DIRS = ("aidaily/", "tests/", "assets-site/")
ALLOWED_FILES = ("desk.json",)
# the guardrails themselves: a fix that loosens its own filter would pass that filter
FROZEN = ("aidaily/fixer.py", "tests/test_fixer.py", "tests/test_workflow_policy.py", "aidaily/redact.py",
          "aidaily/github.py")
# the legal pages are rendered from aidaily/site.py, so a path rule cannot protect them: any changed line or hunk that
# names them, the corrections file or a credential is refused
FORBIDDEN_TEXT = re.compile(r"impressum|privacy|LEGAL\b|corrections\.json|secrets\.|_TOKEN\b|api[_-]?key|password"
                            r"|\"fixer\"", re.I)
# problems that need the owner, not code: a credential, a token date, a takedown, a source that changed, model drift,
# the tick chain, a dependency advisory
HUMAN_ONLY = re.compile(r"^(auth-|token-|withdrawn-|source-changed$|quality-drift$|clock$|wf-audit$)")
ACTIONS = ("none", "fixed", "issue", "reverted")
QUIET_HOURS = 12           # a problem already handed to a person is not handed to the model again inside this



def now():
    return desk.now()


# ---- the diff filter ------------------------------------------------------------------------------------------------

def parse_patch(text):
    """[{"paths": {a, b}, "added": [...], "removed": [...], "headers": [...], "binary": bool, "mode": str}] per file."""
    files, cur = [], None
    for line in text.split("\n"):
        m = re.match(r"^diff --git a/(\S+) b/(\S+)$", line)
        if m:
            cur = {"paths": {m.group(1), m.group(2)}, "added": [], "removed": [], "headers": [], "binary": False, "mode": ""}
            files.append(cur)
            continue
        if cur is None:
            continue
        if line.startswith(("GIT binary patch", "Binary files ")):
            cur["binary"] = True
        elif re.match(r"^(new file mode|new mode|old mode|deleted file mode) ", line):
            cur["mode"] = line.split()[-1]
        elif m := re.match(r"^rename (?:from|to) (.+)$", line):
            cur["paths"].add(m.group(1))
        elif line.startswith("@@"):
            cur["headers"].append(line)
        elif line.startswith("+++ ") or line.startswith("--- "):
            continue
        elif line.startswith("+"):
            cur["added"].append(line[1:])
        elif line.startswith("-"):
            cur["removed"].append(line[1:])
    return files


def allowed_path(path):
    if path in FROZEN or ".." in path.split("/") or path.startswith("/"):
        return False
    return path in ALLOWED_FILES or path.startswith(ALLOWED_DIRS)


def check_patch(text):
    """[] when the patch may ship, else the reasons it may not. The rules the prompt states, enforced: paths inside
    the allowlist, at most MAX_LINES changed lines, no binary or symlink, nothing naming the legal pages, corrections
    or credentials, no test removed, and at least one new test (the regression test)."""
    files = parse_patch(text)
    if not files:
        return ["empty patch"]
    out, lines, new_tests = [], 0, 0
    for f in files:
        for p in sorted(f["paths"]):
            if not allowed_path(p):
                out.append(f"path outside the allowlist: {p}")
        if f["binary"]:
            out.append(f"binary change: {sorted(f['paths'])[0]}")
        if f["mode"] and f["mode"] not in ("100644",):
            out.append(f"file mode {f['mode']}: {sorted(f['paths'])[0]}")
        lines += len(f["added"]) + len(f["removed"])
        for line in f["added"] + f["removed"] + f["headers"]:
            if FORBIDDEN_TEXT.search(line):
                out.append(f"touches a protected subject in {sorted(f['paths'])[0]}: {line.strip()[:80]}")
                break
        if any(p.startswith("tests/") for p in f["paths"]):
            gone = [r for r in f["removed"] if re.match(r"^\s*def test_", r)]
            if gone:
                out.append(f"removes a test: {gone[0].strip()[:80]}")
            new_tests += sum(1 for a in f["added"] if re.match(r"^\s*def test_", a))
    if lines > MAX_LINES:
        out.append(f"{lines} changed lines, more than {MAX_LINES}")
    if not new_tests:
        out.append("no new regression test (def test_...) in tests/")
    return out


# ---- the daily cap --------------------------------------------------------------------------------------------------

def pushes_today(subjects):
    return sum(1 for s in subjects if s.startswith(PREFIX))


def cap_reached(subjects, cap=DAILY_CAP):
    return pushes_today(subjects) >= cap


def subjects_today(ref="origin/main", t=None, run=subprocess.run):
    """Subjects of the commits on ref since 00:00 UTC (committer date): the fixer's own pushes carry PREFIX."""
    t = t or now()
    since = t.strftime("%Y-%m-%dT00:00:00Z")
    r = run(["git", "log", ref, f"--since={since}", "--format=%s"], capture_output=True, text=True, check=True)
    return [s for s in r.stdout.split("\n") if s]


# ---- the revert decision --------------------------------------------------------------------------------------------

def after_ci(pushed, ci_result):
    """What follows the ci run on the pushed SHA: "keep" only on a green run. A failed, cancelled or skipped ci on a
    commit that reached main is a fix nobody verified, so it is taken back."""
    if not pushed:
        return "none"
    return "keep" if ci_result == "success" else "revert"


def outcome(ran, pushed, ci_result, dry_run):
    """The action recorded for the run: none, fixed, issue or reverted."""
    if not ran or dry_run:
        return "none"
    if pushed:
        return "fixed" if after_ci(pushed, ci_result) == "keep" else "reverted"
    return "issue"


# ---- detection ------------------------------------------------------------------------------------------------------

def recent_failures(runs, t, hours=WINDOW_HOURS):
    """The failed runs in the last `hours`, newest first, from `gh run list --json` rows."""
    cut = t - timedelta(hours=hours)
    out = []
    for r in runs:
        at = desk._stamp(r.get("createdAt") or "")
        if at and at >= cut and r.get("conclusion") in ("failure", "timed_out", "startup_failure"):
            out.append(r)
    return sorted(out, key=lambda r: r["createdAt"], reverse=True)


def code_problems(found):
    """The problems a code change could fix; the rest need the owner and never start the model."""
    return [(k, m) for k, m in found if not HUMAN_ONLY.match(k)]


def handed_over(rows, t, hours=QUIET_HOURS):
    """The problem keys an issue or a revert already reported in the last `hours` (state/fixer.json rows)."""
    cut = t - timedelta(hours=hours)
    return {k for r in rows if r.get("action") in ("issue", "reverted") and (desk._stamp(r.get("at") or "") or cut) > cut
            for k in r.get("keys", [])}


def plan(switch_on, problems, subjects, dry_run=False, fake="", seen=()):
    """{"run": bool, "reason": str}: whether the model is called at all. No problem, the switch off, the cap reached
    or only problems a person already has (seen) all stop here, before any model call. A dry run ignores the switch
    (it cannot push) but not the rest."""
    if fake and not dry_run:
        return {"run": False, "reason": "a fake problem is only allowed in a dry run"}
    if not switch_on and not dry_run:
        return {"run": False, "reason": "off (desk.json growth.fixer)"}
    if not problems:
        return {"run": False, "reason": "no problem"}
    if cap_reached(subjects) and not dry_run:
        return {"run": False, "reason": f"daily cap of {DAILY_CAP} fixer pushes reached"}
    if not fake and {k for k, _ in problems} <= set(seen):
        return {"run": False, "reason": f"already with a person (issue in the last {QUIET_HOURS} h)"}
    return {"run": True, "reason": f"{len(problems)} problem(s)"}


def _gh(args, run=subprocess.run):
    r = run(["gh", *args], capture_output=True, text=True, timeout=120)
    if r.returncode != 0:
        raise RuntimeError(f"gh {' '.join(args[:3])}: {r.stderr[-200:]}")
    return r.stdout


def failed_runs(t, run=subprocess.run):
    """[(key, message, run row)] for the watched workflows' failed runs in the window."""
    out = []
    for name in WATCHED:
        try:
            rows = json.loads(_gh(["run", "list", "--workflow", f"{name}.yml", "--limit", "30", "--json",
                                   "databaseId,conclusion,createdAt,url,event,headBranch"], run))
        except Exception as e:  # noqa: BLE001  an unreadable run list is not a problem to fix
            print(f"runs of {name}: {str(e)[:160]}")
            continue
        bad = recent_failures(rows, t)
        if bad:
            out.append((f"wf-{name}", f"The {name} workflow failed {len(bad)} time(s) in the last {WINDOW_HOURS} h "
                        f"(latest {bad[0]['url']}).", bad[0]))
    return out


def run_log(run_id, run=subprocess.run):
    try:
        text = _gh(["run", "view", str(run_id), "--log-failed"], run)
    except Exception as e:  # noqa: BLE001
        return f"(log not readable: {str(e)[:160]})"
    return text[-LOG_CHARS:]


def detect(outdir, dry_run=False, fake="", run=subprocess.run):
    """Writes problems.txt and logs.txt into outdir and returns the plan. Reads only: no model, no state written."""
    from . import status
    outdir = Path(outdir)
    outdir.mkdir(parents=True, exist_ok=True)
    t = now()
    if fake:
        found, runs = [("fake", fake)], []
    else:
        try:
            found = status.problems(status.snapshot(status.fetch_runs()), status.live_status())
        except Exception as e:  # noqa: BLE001  the health check crashing is itself something to look at
            found = [("health-crash", f"The health check crashed: {str(e)[:200]}")]
        runs = failed_runs(t, run)
        keys = {k for k, _ in found}
        found += [(k, m) for k, m, _ in runs if k not in keys]
    problems = code_problems(found)
    seen = handed_over(desk._load(LOG, []), t)
    p = plan(desk.growth("fixer"), problems, subjects_today(run=run), dry_run, fake, seen)
    (outdir / "problems.txt").write_text("".join(f"- [{k}] {m}\n" for k, m in problems))
    logs = []
    for k, _, row in runs[:3]:
        logs.append(f"===== {k}: run {row['databaseId']} ({row['createdAt']}) =====\n{run_log(row['databaseId'], run)}")
    if any(k == "wf-ci" for k, _ in problems) and not fake:
        try:
            rows = json.loads(_gh(["run", "list", "--workflow", "ci.yml", "--branch", "main", "--limit", "5", "--json",
                                   "databaseId,conclusion,createdAt,url"], run))
            red = [r for r in rows if r.get("conclusion") == "failure"][:1]
            logs += [f"===== wf-ci: run {r['databaseId']} =====\n{run_log(r['databaseId'], run)}" for r in red]
        except Exception as e:  # noqa: BLE001
            print(f"ci runs: {str(e)[:160]}")
    (outdir / "logs.txt").write_text("\n\n".join(logs) or "(no failing run log)")
    (outdir / "plan.json").write_text(json.dumps(p))
    for k, m in found:
        print(("  " if (k, m) in problems else "  (owner) ") + f"[{k}] {m}")
    print(f"fixer: {p['reason']}")
    return p


# ---- settle: the issue and the log ----------------------------------------------------------------------------------

def record(path, action, problem, sha, t=None, keys=()):
    """Appends one entry to state/fixer.json (a list, one entry per line so a diff shows one line per run)."""
    assert action in ACTIONS, action
    t = t or now()
    path = Path(path)
    rows = json.loads(path.read_text()) if path.exists() else []
    rows.append({"at": t.isoformat(timespec="seconds"), "problem": (problem or "")[:300], "action": action,
                 "sha": sha or "", "keys": sorted(keys)})
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("[\n" + ",\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + "\n]\n")
    return rows[-1]


def needs_human(body, gh=github):
    """Opens the one "Fixer: needs a human" issue, or comments on it when it is already open."""
    rows = gh._call("GET", "issues?state=open&per_page=100")
    mine = [i for i in rows if i.get("title") == ISSUE_TITLE and (i.get("user") or {}).get("login") == "github-actions[bot]"
            and "pull_request" not in i]
    if mine:
        gh.comment(mine[0]["number"], body)
        return mine[0]["number"]
    return gh.open_issue(ISSUE_TITLE, body)


def issue_body(problems, why, diagnosis, run_url):
    return "\n".join([
        "The fixer looked at a desk problem and did not ship a fix. A person has to decide.", "",
        "**Problems**", problems.strip() or "(none recorded)", "",
        f"**Why nothing shipped:** {why}", "",
        "**The agent's diagnosis** (model output; verify before acting on it)", "",
        "```", (diagnosis or "(none)").strip()[:6000].replace("```", "'''"), "```", "",
        f"Run: {run_url}"])


def main(argv=None):
    ap = argparse.ArgumentParser(prog="python3 -m aidaily.fixer")
    sub = ap.add_subparsers(dest="cmd", required=True)
    d = sub.add_parser("detect")
    d.add_argument("outdir")
    f = sub.add_parser("filter")
    f.add_argument("patch")
    sub.add_parser("cap")
    s = sub.add_parser("settle")
    s.add_argument("--log", required=True, help="the state/fixer.json to append to")
    s.add_argument("--ran", default="false")
    s.add_argument("--pushed-sha", default="")
    s.add_argument("--ci", default="")
    s.add_argument("--problems", default="", help="problems.txt")
    s.add_argument("--why", default="")
    s.add_argument("--diagnosis", default="", help="the agent's final text")
    s.add_argument("--dry-run", default="false")
    a = ap.parse_args(argv)
    if a.cmd == "detect":
        p = detect(a.outdir, os.environ.get("DRY_RUN") == "true", os.environ.get("FAKE_PROBLEM", "").strip())
        _output("run", "true" if p["run"] else "false")
        _output("reason", p["reason"])
        return 0
    if a.cmd == "filter":
        reasons = check_patch(Path(a.patch).read_text(errors="replace"))
        for r in reasons:
            print(f"filter: {r}")
        _output("filter", "fail" if reasons else "pass")
        _output("why", "; ".join(reasons)[:500])
        return 1 if reasons else 0
    if a.cmd == "cap":
        n = pushes_today(subjects_today())
        print(f"fixer pushes today: {n} of {DAILY_CAP}")
        return 1 if n >= DAILY_CAP else 0
    if a.cmd == "settle":
        ran, dry = a.ran == "true", a.dry_run == "true"
        problems = Path(a.problems).read_text() if a.problems and Path(a.problems).exists() else ""
        diagnosis = Path(a.diagnosis).read_text(errors="replace") if a.diagnosis and Path(a.diagnosis).exists() else ""
        action = outcome(ran, bool(a.pushed_sha), a.ci, dry)
        first = next((ln[2:] for ln in problems.split("\n") if ln.startswith("- ")), "")
        print(f"fixer: action={action} sha={a.pushed_sha or '-'} ci={a.ci or '-'}")
        if dry:
            print("dry run: no issue, no log line")
            return 0
        url = f"{os.environ.get('GITHUB_SERVER_URL', '')}/{os.environ.get('GITHUB_REPOSITORY', '')}/actions/runs/{os.environ.get('GITHUB_RUN_ID', '')}"
        if action in ("issue", "reverted") and github.enabled():
            why = a.why or "the agent was not confident"
            if action == "reverted":
                why = f"the fix {a.pushed_sha[:12]} failed ci ({a.ci}) and was reverted"
            try:
                print(f"issue #{needs_human(issue_body(problems, why, diagnosis, url))}")
            except Exception as e:  # noqa: BLE001  the log line still goes in: without it the next run hands the same
                # problem to the model again inside QUIET_HOURS, and the red run says the issue is missing
                print(f"::error::fixer: the issue could not be opened: {str(e)[:200]}", file=sys.stderr)
                keys = re.findall(r"^- \[([^\]]+)\]", problems, re.M)
                record(a.log, action, first, a.pushed_sha, keys=keys)
                return 1
        keys = re.findall(r"^- \[([^\]]+)\]", problems, re.M)
        record(a.log, action, first, a.pushed_sha, keys=keys)
        return 0
    return 2


def _output(name, value):
    path = os.environ.get("GITHUB_OUTPUT")
    value = str(value).replace("\n", " ")
    if path:
        with open(path, "a") as fh:
            fh.write(f"{name}={value}\n")
    print(f"{name}={value}")


if __name__ == "__main__":
    sys.exit(main())
