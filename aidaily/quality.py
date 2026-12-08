"""The golden set: the real writer on 100 frozen inputs, so a prompt or model change is measured before it lands (E022).

tests/fixtures/golden/ holds 12 stories as the feeds gave them (title, the summary we already store, source,
category), a mix of topics. `python3 -m aidaily quality-eval` runs the writer's real prompt on them in batches, checks
the output with the same gate the desk uses (copy.apply, then copy.thin: the checks a story passes to be posted), and
records the pass rate, the reasons for each failure and the report lengths in state/quality-eval.json. It is the one
place a model is called outside the daily run, so it is manual (quality-eval.yml) and weekly through the tick.

  python3 -m aidaily quality-eval                       the pinned model; the first run becomes the baseline
  python3 -m aidaily quality-eval --model ID            another model, for comparison: recorded, never the baseline
  python3 -m aidaily quality-eval --set-baseline        the pinned model's result replaces the baseline

Changing the pinned model: run it for the new ID, read the two reports side by side, change copy.MODEL, then run
with --set-baseline. A pass rate below the baseline for the pinned model is a `quality-drift` problem (problems()).
"""
import copy as _copy
import hashlib
import json
import re
import statistics
from datetime import timedelta
from pathlib import Path

from . import copy, desk
from .drift import CATEGORIES, classes

GOLDEN = desk.HERE / "tests" / "fixtures" / "golden"
# the same inputs with the feeds' whole text: on this Mac only, never committed (the repo is public and holds extracts
# of EXTRACT words); `quality-eval --full` replays them before a prompt or model change (scripts/freeze_golden.py)
FULL = Path.home() / "agents" / "projects" / "loopbrief-desk-fixtures" / "golden"
BATCH = 4          # stories per call: the daily run sends a handful at a time, not all twelve at once
KEEP_RUNS = 20
STALE_DAYS = 10    # the weekly run is overdue after this many days


def load_golden(folder=None):
    """[(id, topic, story)] from the frozen files, in id order: g*.json are inputs as the feeds gave them, k*.json the
    known failures (E022), each with an "expect" the story carries as "_expect" (the writer never sees it)."""
    rows = []
    folder = Path(folder or GOLDEN)
    # the known failures are written for the set and live only in the repo, whichever folder the inputs come from
    for f in sorted(folder.glob("g*.json")) + sorted(GOLDEN.glob("k*.json")):
        d = json.loads(f.read_text())
        story = dict(d["story"], _expect=d["expect"]) if d.get("expect") else d["story"]
        rows.append((d["id"], d.get("topic", ""), story))
    return rows


FIELDS = {"headline": lambda s: s.get("headline") or "", "dek": lambda s: s.get("dek") or "",
          "body": lambda s: copy.body_of(s.get("linkedin_post") or ""), "context": lambda s: " ".join(s.get("context") or [])}


def known_problems(story, expect):
    """What a known failure's expectation finds in the writer's copy: a pattern that must not come back, in the field
    where it once appeared ("Japan's Senate" in a headline, the Latvia drone in a Zelenskyy report)."""
    out = []
    # "when": the failure was a mismatch (a Zelenskyy headline over a Latvia report), so the pattern counts only while
    # the headline is still the one it once sat under; a coherent article about the other event is not the failure
    for field, pat in (expect.get("when") or {}).items():
        if not re.search(pat, FIELDS[field](story), re.I):
            return out
    for field, pats in (expect.get("absent") or {}).items():
        fields = FIELDS if field == "any" else {field: FIELDS[field]}
        for name, get in fields.items():
            for pat in pats:
                if re.search(pat, get(story), re.I):
                    out.append(f"known failure back: {name} matches {pat!r}")
    return out


def judge(story):
    """(passed, reasons) for one story after copy.apply: the checks it needs to be posted, as the desk makes them
    (copy.thin, then desk.headline_claims, which the audit holds a new post on). A known failure passes when the copy
    is held, or posted without the pattern that once went out."""
    expect = story.get("_expect") or {}
    status = str(story.get("copy_status") or "missing")
    if status != "ok":
        # a call that failed says nothing about the writer: never a pass, not even for a known failure
        return (True, []) if expect and not status.startswith("call failed") else (False, [f"copy {status}"])
    why = [w for w in [copy.thin(story)] if w] + desk.headline_claims(story.get("headline") or "", story.get("dek"),
                                                                       FIELDS["body"](story))
    outlets = [story.get("source")] + [r.get("outlet") for r in story.get("reports") or []]
    risk = copy.risk_hold(story.get("headline"), story.get("dek"), outlets, story.get("primary", ""),
                          story.get("second_pass") if copy.switch("second_pass") else "yes")
    why += [risk] if risk else []
    why += [f"{f} has a newsroom announce the news: {said!r}" for f, get in FIELDS.items()
            if (said := copy.newsroom_announces(get(story), outlets))]
    if expect:
        # the desk's own gates holding it is the failure caught; only copy that would go out is read for the pattern
        back = [] if why else known_problems(story, expect)
        return (not back), back
    return (not why), why


def prompt_hash(model=None):
    """What the golden set measures, as one short hash: the writer's prompt for both lanes, as the switches set it, and
    the model. A change to either is a change the set must be run for (E022)."""
    text = "\n".join([copy.prompt("{stories}"), copy.prompt("{stories}", lane="sport"), copy.CONTEXT_FIELD,
                      model or copy.MODEL])
    return hashlib.sha256(text.encode()).hexdigest()[:12]


def measured(path=None):
    """True when the pinned model's latest good run was made with the prompt and model in the code now."""
    store = desk._load(Path(path or desk.STATE / "quality-eval.json"), {})
    latest = next((r for r in reversed(store.get("runs") or []) if not r.get("comparison") and not r.get("errored")), None)
    return bool(latest) and latest.get("prompt_hash") == prompt_hash()


def evaluate(golden, model=None, ask=copy.ask_claude, batch=BATCH):
    """The report for one run. `ask(prompt, model=...)` returns the writer's rows; tests pass a fake."""
    model = model or copy.MODEL
    results, served = [], set()
    for start in range(0, len(golden), batch):
        part = golden[start:start + batch]
        stories = [_copy.deepcopy(s) for _, _, s in part]
        try:
            rows = ask(copy.request(stories), model=model)
            rejected = dict(copy.apply(stories, rows))
            if copy.switch("second_pass"):  # E021: the set measures the gate the desk runs
                rejected.update(copy.second_pass(stories, ask=ask)[0])
        except Exception as e:  # noqa: BLE001  a failed call fails its batch: it is a result, not a crash
            rows, rejected = [], {}
            for s in stories:
                s["copy_status"] = f"call failed ({str(e)[:100]})"
        for (gid, topic, _), s in zip(part, stories):
            ok, reasons = judge(s)
            problems = rejected.get(s["title"]) or reasons
            report = copy.body_of(s.get("linkedin_post") or "") if s.get("copy_status") == "ok" else ""
            if s.get("copy_model"):
                served.add(s["copy_model"])
            # a known failure's copy is kept whole, so a verdict on it can be read and checked
            seen = {k: get(s) for k, get in FIELDS.items()} if gid.startswith("k") and s.get("copy_status") == "ok" else None
            results.append({"id": gid, "topic": topic, "passed": ok, "status": s.get("copy_status"), **({"copy": seen} if seen else {}),
                            "reasons": sorted(set().union(*(classes(x) for x in problems))) if not ok else [],
                            "problems": [str(x)[:140] for x in problems][:3] if not ok else [],
                            "report_words": len(report.split()), "dek_words": len((s.get("dek") or "").split()),
                            "headline_chars": len(s.get("headline") or "")})
    errors = sum(1 for r in results if str(r["status"]).startswith("call failed"))
    passed = [r for r in results if r["passed"]]
    lengths = [r["report_words"] for r in passed]
    holds = {c: sum(1 for r in results if c in r["reasons"]) for c in CATEGORIES}
    # a failure no category names (the relevance check, a call that failed) still shows
    holds["other"] = sum(1 for r in results if not r["passed"] and not r["reasons"])
    known = [r for r in results if r["id"].startswith("k")]
    return {"at": desk.now().isoformat(timespec="seconds"), "model": model, "served": sorted(served), "cli": copy.CLI_VERSION,
            "prompt_hash": prompt_hash(model), "known_failures_back": [r["id"] for r in known if not r["passed"]],
            "total": len(results), "passed": len(passed), "call_errors": errors,
            "pass_rate": round(len(passed) / len(results), 4) if results else None,
            "holds": holds, "median_report_words": statistics.median(lengths) if lengths else None,
            "report_words": lengths, "stories": results}


def run(model=None, set_baseline=False, ask=copy.ask_claude, path=None, golden=None):
    """Evaluates, stores the run in state/quality-eval.json and returns the report. The baseline is the pinned
    model's first run, or whichever run is told to replace it; a run for another model is a comparison only."""
    path = Path(path or desk.STATE / "quality-eval.json")
    report = evaluate(golden if golden is not None else load_golden(), model, ask)
    store = desk._load(path, {"baseline": None, "runs": []})
    pinned = report["model"] == copy.MODEL
    report["comparison"] = not pinned
    # a run where the model could not be called says nothing about the writer: it is kept for the record, is never the
    # baseline and never counts as a fall (the CLI exits 1 so the workflow shows red)
    report["errored"] = bool(report["call_errors"])
    if pinned and not report["errored"] and (set_baseline or not store.get("baseline")):
        store["baseline"] = {k: report[k] for k in ("at", "model", "served", "cli", "total", "passed", "pass_rate",
                                                    "median_report_words")}
    store["runs"] = (store.get("runs") or [])[-(KEEP_RUNS - 1):] + [report]
    desk._save(path, store)
    return report


def problems(t=None, path=None):
    """Messages (for drift.problems) when the pinned model's latest golden run is below the baseline, or the weekly
    run has stopped. A comparison run for another model is never an alarm."""
    t = t or desk.now()
    store = desk._load(Path(path or desk.STATE / "quality-eval.json"), {})
    base = store.get("baseline")
    if not base:
        return []
    out = []
    latest = next((r for r in reversed(store.get("runs") or []) if not r.get("comparison") and not r.get("errored")), None)
    if base["model"] != copy.MODEL:
        out.append(f"golden-set baseline is for {base['model']} but the pinned model is {copy.MODEL}: run quality-eval "
                   "with set_baseline once the new model is accepted")
    elif latest:
        if latest["pass_rate"] < base["pass_rate"]:
            out.append(f"golden-set pass rate {latest['passed']}/{latest['total']} ({latest['pass_rate']:.0%}) on "
                       f"{latest['at'][:10]} is below the baseline {base['passed']}/{base['total']} ({base['pass_rate']:.0%}, "
                       f"set {base['at'][:10]}); one run can be noise, run quality-eval again to confirm")
        if t - desk._stamp(latest["at"]) > timedelta(days=STALE_DAYS):
            out.append(f"the golden-set eval has not run since {latest['at'][:10]}")
        if latest.get("known_failures_back"):
            out.append(f"known failures came back in the golden set on {latest['at'][:10]}: {', '.join(latest['known_failures_back'])}")
        # A changed prompt is no alarm: the quality-eval workflow runs itself on every push that touches copy.py (--if-changed,
        # measured() above), so the line only stood in the minutes between the push and the run's own commit (20:14 to 20:34 on
        # 8 Dec 2026, and the release's push is the same case). A run that never happens shows as "has not run since" above.
    return out
