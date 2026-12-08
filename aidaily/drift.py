"""Writer quality drift: a floating model alias or a model update can change the copy without a commit saying so.

The pinned model ID (copy.MODEL) stops the silent switch; this module notices a change in what the writer
produces anyway. Each day it counts, from the queue, the story posts written, the share held for each reason, and
the median report length, and from state/metrics.json the writer's own rejections (apply() in copy.py, counted in
finish). The latest day with enough posts is compared with the seven days before it. A move past a threshold is a
`quality-drift` problem in status.problems(), which health() writes to state/health.json with the numbers and, once
it lasts, to the one "Desk health" issue. Nothing here calls a model.

Numbers per day: state/metrics.json -> "writer" -> {day: {...}}. "attempted", "rejected" and the rest of the writer's
counters are added to by finish() during the day; record() adds the queue-derived fields once the day is complete.
All times are UTC.
"""
import re
import statistics
from collections import Counter
from datetime import date, timedelta

from . import copy, desk

# why a post is held, in the words the desk already uses (desk.audit, copy.verify, copy.thin, copy.headline_gap)
CATEGORIES = ("thin", "no_dek", "voice_tells", "gaps", "fact_mismatch", "copied_run", "headline_copy")
LABELS = {"thin": "thin report", "no_dek": "no dek", "voice_tells": "voice tells", "gaps": "gaps",
          "fact_mismatch": "fact mismatch", "copied_run": "copied run", "headline_copy": "headline copy"}

PATTERNS = (
    ("headline_copy", re.compile(r"copies a source headline", re.I)),
    ("copied_run", re.compile(r"\bcopied\b|word for word|verbatim", re.I)),
    ("no_dek", re.compile(r"^\s*no dek\s*$", re.I)),
    ("thin", re.compile(r"report too thin", re.I)),
    ("fact_mismatch", re.compile(r"numbers not in source|states numbers the article does not|^period:|"
                                 r"do(?:es)? not (?:support|match) the headline|is about another company|"
                                 r"are another story|about the source or another story|is about the source article|"
                                 r"no \S+ quote", re.I)),
    ("gaps", re.compile(r"word is missing|leaning on a sentence that is not there", re.I)),
    ("voice_tells", re.compile(r"^voice:|stock phrase|hype|not X but Y|em or en dash|stock verb|stock opener|drama word|"
                               r"faces \+ hedge|role cliche|quotable closer|throat-clearing|staged opener|stacked hedges|"
                               r"exclamation mark|row of fragments|title case headline|advice or speculation|contrast frame|each \.\.\. each|points back", re.I)),
)

BASE_DAYS = 7
MIN_BASE_POSTS = 20     # fewer story posts in the baseline window and nothing is compared: a rate of 3 posts is noise
MIN_DAY_POSTS = 8       # the day needs this many story posts before its shares mean anything
MIN_ATTEMPTS = 10       # writer outputs in the day, and 30 in the baseline, before the rejection rate is compared
MIN_BASE_ATTEMPTS = 30
# (relative factor, smallest absolute move in share, fewest posts that hold the reason). The relative factor and the
# absolute move must both be met: a reason that goes from 1% to 2% is a doubling and not yet a finding.
RULES = {"thin": (1.5, 0.05, 3), "fact_mismatch": (2.0, 0.03, 2)}
DEFAULT_RULE = (2.0, 0.05, 3)
REJECTION_RULE = (1.5, 0.10, 3)       # the writer's own checks rejecting its output (any reason)
VOICE_REJECTION_RULE = (2.0, 0.05, 3)  # of those, the voice gate (the tells list)
LENGTH_DROP = 0.30                    # median report words down by this much or more


def classes(reason):
    """The categories one reason string belongs to. A string may carry several ("...; rewritten, still ...")."""
    return {name for name, rx in PATTERNS if rx.search(str(reason or ""))}


def _words(post):
    return len(copy.body_of(post.get("body") or "").split())


def _day(post):
    return str(post.get("created") or "")[:10]


def story_posts(rows, days):
    """The queue's news posts created on any of `days` (YYYY-MM-DD). Data carousels, stories and recaps are not
    writer output and are left out; the sport lane's posts are the writer's and stay in."""
    return [p for p in rows if not p.get("kind") and _day(p) in days]


def numbers(posts):
    """The day's (or window's) figures from a list of story posts."""
    n = len(posts)
    holds = Counter()
    held = 0
    for p in posts:
        reasons = p.get("held") or []
        if reasons:
            held += 1
        for c in set().union(*(classes(r) for r in reasons)) if reasons else ():
            holds[c] += 1
    words = [_words(p) for p in posts]
    return {"posts": n, "held": held,
            "holds": {c: holds[c] for c in CATEGORIES},
            "shares": {c: round(holds[c] / n, 4) if n else None for c in CATEGORIES},
            "median_report_words": statistics.median(words) if words else None,
            "models": dict(Counter(p.get("copy_model") or "unrecorded" for p in posts))}


def writer_numbers(days, metrics=None):
    """The writer's own counters summed over `days`, from state/metrics.json."""
    metrics = metrics if metrics is not None else desk._load(desk.STATE / "metrics.json", {})
    out = {"attempted": 0, "rejected": 0, "voice_rejected": 0, "copied_cut": 0}
    for d in days:
        row = (metrics.get("writer") or {}).get(d) or {}
        for k in out:
            out[k] += int(row.get(k) or 0)
    out["rejection_rate"] = round(out["rejected"] / out["attempted"], 4) if out["attempted"] else None
    out["voice_rejection_rate"] = round(out["voice_rejected"] / out["attempted"], 4) if out["attempted"] else None
    return out


def window(day):
    """The BASE_DAYS days before `day`, as YYYY-MM-DD strings."""
    d = date.fromisoformat(day)
    return [(d - timedelta(days=i)).isoformat() for i in range(1, BASE_DAYS + 1)]


def alarms(today, base, w_today, w_base):
    """Messages for every number that moved past its threshold; [] when it all holds or the history is too short."""
    out = []
    if base["posts"] < MIN_BASE_POSTS:
        return out
    if today["posts"] >= MIN_DAY_POSTS:
        for c in CATEGORIES:
            factor, step, fewest = RULES.get(c, DEFAULT_RULE)
            t, b, count = today["shares"][c], base["shares"][c], today["holds"][c]
            if t is None or b is None or count < fewest:
                continue
            if round(t - b, 4) >= step and t >= round(b * factor, 4):
                out.append(f"{LABELS[c]} holds {t:.0%} ({count} of {today['posts']} posts) against {b:.0%} over the "
                           f"previous {BASE_DAYS} days ({base['holds'][c]} of {base['posts']})")
        m_t, m_b = today["median_report_words"], base["median_report_words"]
        if m_t is not None and m_b and m_t <= round(m_b * (1 - LENGTH_DROP), 4):
            out.append(f"median report length {m_t:g} words against {m_b:g} over the previous {BASE_DAYS} days "
                       f"(down {1 - m_t / m_b:.0%})")
    if w_today["attempted"] >= MIN_ATTEMPTS and w_base["attempted"] >= MIN_BASE_ATTEMPTS:
        for key, rule, label in (("rejection_rate", REJECTION_RULE, "the writer's checks reject"),
                                 ("voice_rejection_rate", VOICE_REJECTION_RULE, "the voice gate rejects")):
            factor, step, fewest = rule
            t, b = w_today[key], w_base[key]
            count = w_today["rejected" if key == "rejection_rate" else "voice_rejected"]
            if t is not None and b is not None and count >= fewest and round(t - b, 4) >= step and t >= round(b * factor, 4):
                out.append(f"{label} {t:.0%} of the writer's output ({count} of {w_today['attempted']}) against {b:.0%} "
                           f"over the previous {BASE_DAYS} days")
    return out


def evaluate(rows, day, metrics=None):
    """(today's numbers, baseline numbers, alarm messages) for one UTC day against the BASE_DAYS before it."""
    metrics = metrics if metrics is not None else desk._load(desk.STATE / "metrics.json", {})
    days = window(day)
    today, base = numbers(story_posts(rows, {day})), numbers(story_posts(rows, set(days)))
    w_today, w_base = writer_numbers([day], metrics), writer_numbers(days, metrics)
    return {**today, "writer": w_today}, {**base, "writer": w_base}, alarms(today, base, w_today, w_base)


def judged_day(rows, t):
    """The day to judge: today when it already has MIN_DAY_POSTS story posts, else the last complete day."""
    today = t.date().isoformat()
    if len(story_posts(rows, {today})) >= MIN_DAY_POSTS:
        return today
    return (t.date() - timedelta(days=1)).isoformat()


def problems(t=None, rows=None):
    """[("quality-drift", message)] when the writer's output moved, plus the golden set's alarms (quality.py)."""
    t = t or desk.now()
    rows = rows if rows is not None else [p for p, _ in desk.posts()]
    found = []
    try:
        day = judged_day(rows, t)
        _, _, msgs = evaluate(rows, day)
        if msgs:
            models = Counter(p.get("copy_model") or "unrecorded" for p in story_posts(rows, {day}))
            found.append(f"on {day}: " + "; ".join(msgs) + f". Writers that day: {dict(models)}")
    except Exception as e:  # noqa: BLE001  a broken monitor must not take the health check with it; the log says so
        print(f"drift: check failed: {str(e)[:200]}")
    try:
        from . import quality
        found += quality.problems(t)
    except Exception as e:  # noqa: BLE001
        print(f"drift: golden-set check failed: {str(e)[:200]}")
    return [("quality-drift", "Writer quality drift " + " | ".join(found))] if found else []


def record_writer(chosen, rejected, day=None):
    """Adds one writer call's outcome to the day's counters in state/metrics.json (finish() calls it after apply()).
    A story the model's output made twice in a run, or that repeats a recent headline, is not a quality verdict and
    is not counted."""
    day = day or f"{desk.now():%Y-%m-%d}"
    quality_rejects = [(t, p) for t, p in rejected if not (len(p) == 1 and p[0].startswith(("same event", "repeats recent")))]
    attempted = sum(1 for s in chosen if s.get("copy_status") in ("ok", "fallback"))
    path = desk.STATE / "metrics.json"
    data = desk._load(path, {"days": {}})
    row = (data.setdefault("writer", {})).setdefault(day, {})
    for k, v in (("attempted", attempted), ("rejected", len(quality_rejects)),
                 ("voice_rejected", sum(1 for _, p in quality_rejects if any("voice_tells" in classes(x) for x in p))),
                 ("copied_cut", sum(1 for s in chosen if s.get("copied_cut")))):
        row[k] = int(row.get(k) or 0) + v
    by = Counter(row.get("rejected_by") or {})
    for _, probs in quality_rejects:
        by.update(set().union(*(classes(x) for x in probs)) or {"other"})
    row["rejected_by"] = dict(by)
    models = Counter(row.get("models") or {})
    models.update(s.get("copy_model") or "unrecorded" for s in chosen if s.get("copy_status") in ("ok", "fallback"))
    row["models"] = dict(models)
    data["writer"] = dict(sorted(data["writer"].items())[-90:])
    desk._save(path, data)
    return row


def record(t=None, rows=None):
    """Once a day, for the last complete day: its queue-derived numbers join the writer counters in
    state/metrics.json. Idempotent; run by the health check, which never fails its run."""
    t = t or desk.now()
    rows = rows if rows is not None else [p for p, _ in desk.posts()]
    day = (t.date() - timedelta(days=1)).isoformat()
    path = desk.STATE / "metrics.json"
    data = desk._load(path, {"days": {}})
    row = (data.get("writer") or {}).get(day) or {}
    if "posts" in row or not story_posts(rows, {day}):
        return None
    today, base, msgs = evaluate(rows, day, data)
    row.update({k: today[k] for k in ("posts", "held", "holds", "shares", "median_report_words")},
               baseline={"posts": base["posts"], "shares": base["shares"], "median_report_words": base["median_report_words"]},
               alarms=msgs)
    data.setdefault("writer", {})[day] = row
    data["writer"] = dict(sorted(data["writer"].items())[-90:])
    desk._save(path, data)
    return row
