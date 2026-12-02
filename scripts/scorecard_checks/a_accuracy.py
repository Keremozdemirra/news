"""Scorecard measurements for WP3 (copy gates): 1a, 1b, 1d, 1e, 1f, 5d, 9e. CHECKS = {criterion: fn(ctx) -> (met, evidence)}.

ctx.posts (post dicts), ctx.root (repo path), ctx.live (network reads allowed; none are made here), ctx.now (aware UTC).
Read-only and deterministic. What cannot be proven offline is said in the evidence: the writer's source text is not stored on a
post, so a gate that needs it (cause, hedge, poll) is proven on the audit's own cases, and the posts written before the gate
are listed as unchecked until they leave the window."""
import sys
import unittest
from datetime import timedelta


def _modules(ctx):
    root, tests = str(ctx.root), str(ctx.root / "tests")
    for p in (root, tests):
        if p not in sys.path:
            sys.path.insert(0, p)
    from aidaily import accuracy, contribution, copy, desk
    return accuracy, contribution, copy, desk


def _recent(ctx, hours):
    """Public (published or site-only) story posts of the last `hours`."""
    cut = (ctx.now - timedelta(hours=hours)).isoformat()
    return [p for p in ctx.posts if p.get("status") in ("published", "web") and not p.get("kind") and not p.get("retracted")
            and (p.get("created") or "") >= cut and p.get("headlines")]


def _head(p):
    return (p.get("headlines") or [""])[0]


def check_1a(ctx):
    accuracy, _, copy, desk = _modules(ctx)
    import test_accuracy as T
    held = {"FAA": bool(accuracy.cause_problems(T.FAA, T.FAA_COPY)), "Lisnard": bool(accuracy.poll_problems(T.LISNARD, T.LISNARD_COPY)),
            "FAA verify": any("states a cause" in p for p in copy.verify(T.FAA, T.FAA_COPY))}
    missing = [k for k, v in held.items() if not v]
    unchecked = []
    for p in _recent(ctx, 72):
        if (p.get("created") or "") >= desk.ACCURACY_FROM:
            continue  # written after the gate: copy.verify read its sources
        seen = f"{_head(p)} {p.get('dek') or ''}"
        if accuracy.CAUSE_VERB.search(_head(p)) and not accuracy._hedged(_head(p)):
            unchecked.append(f"{p['id']} headline: {_head(p)[:60]!r}")
        if accuracy.POLL.search(seen) and not all(rx.search(seen) for rx in (accuracy._KNOWN_POLLSTER, accuracy.SCENARIO, accuracy.DATE_IN_COPY)):
            unchecked.append(f"{p['id']} poll without pollster, scenario or dates in headline and dek")
    if missing:
        return False, f"gate does not hold the audit's own cases: {missing}"
    if unchecked:
        return False, (f"gate holds FAA and Lisnard; {len(unchecked)} public post(s) of the last 72 h were written before it and their source "
                       f"text is not stored: {unchecked[:6]}")
    return True, ("gate holds FAA (suspected root causes) and Lisnard (scenario, pollster, dates); no pre-gate public headline of the last 72 h "
                  "carries an unhedged cause verb or an unqualified poll")


def check_1b(ctx):
    accuracy, _, copy, desk = _modules(ctx)
    import test_accuracy as T
    holds = accuracy.event_problems(T.BUFFETT, T.BUFFETT_COPY)
    passes = accuracy.event_problems(T.BUFFETT, dict(T.BUFFETT_COPY, headline="Warren Buffett dies at 96; business leaders pay tribute"))
    bad = []
    for p in _recent(ctx, 72):
        bad += [f"{p['id']}: {x}" for x in accuracy.event_post_problems(p)]
    if not holds or passes:
        return False, f"event gate wrong on the Buffett fixture (tribute held: {bool(holds)}, event stated passes: {not passes})"
    if bad:
        return False, f"{len(bad)} public post(s) of the last 72 h lead with an event they never state: {bad[:4]}"
    return True, ("Buffett tribute without the death is held, with it passes; no public post of the last 72 h leaves out a lead event named by "
                  "two or more source addresses")


def check_1d(ctx):
    accuracy, K, copy, desk = _modules(ctx)
    bad = []
    keep = dict(K._CACHE)
    try:
        K.reset()
        K._CACHE["a"] = list(ctx.posts)
        for p in _recent(ctx, 72):
            c = p.get("contribution")
            if not isinstance(c, dict):
                continue
            when = K._when(p)
            if c.get("label") == K.LABELS["filing"] and when and K.filing_stale({"text": c.get("text", ""), "period": c.get("period", "")}, when):
                bad.append(f"{p['id']}: stale filing ({c['text'][:60]!r})")
            if c.get("type") == "archive" and K.archive_line(c, p) != c.get("text"):
                bad.append(f"{p['id']}: archive line restated or dropped ({c['text'][:50]!r})")
    finally:
        K._CACHE.clear()
        K._CACHE.update(keep)
    if bad:
        return False, f"{len(bad)} stored line(s) of the last 72 h fail freshness, relevance or arithmetic: {bad[:5]}"
    return True, (f"every stored 'From the filing' period is within {K.FILING_MAX_DAYS} days and every 'Earlier on BoardRead' count and "
                  "reference matches the records (last 72 h)")


def check_1e(ctx):
    accuracy, _, copy, desk = _modules(ctx)
    bad = []
    for p in _recent(ctx, 168):
        bad += [f"{p['id']}: {x.split(': ', 1)[-1]}" for x in accuracy.source_problems(p)]
    if bad:
        return False, f"{len(bad)} credited source page(s) of the last 7 days share nothing with their story: {bad[:5]}"
    return True, ("every credited source page with a readable address shares a name or number with its story (last 7 days); opaque "
                  "addresses are not judged")


def check_1f(ctx):
    accuracy, _, copy, desk = _modules(ctx)
    from aidaily import postcheck
    bad = []
    for p in _recent(ctx, 48):
        for f in ("dek", "body"):
            bad += [f"{p['id']} {f}: {bit}" for bit in postcheck.lowercase_starts(p.get(f) or "")]
        bad += [f"{p['id']}: {x}" for x in accuracy.fragment_problems(p) if "lowercase start" not in x]
    if bad:
        return False, f"{len(bad)} lowercase start(s) or fragment(s) in the last 48 h: {bad[:5]}"
    return True, "no lowercase sentence start, placeholder, repeated word or open bracket in any dek or body of the last 48 h"


BUFFETT_CLUSTER = ["Warren Buffett dies at 96, Berkshire Hathaway says", "Berkshire Hathaway says Warren Buffett has died at 96",
                   "Investor Warren Buffett dies at age 96", "Business leaders pay tribute to Warren Buffett after his death at 96",
                   "Berkshire Hathaway says Buffett has died", "Warren Buffett, investing legend, dies", "Buffett dies aged 96, Berkshire says"]


def check_5d(ctx):
    _, _, copy, desk = _modules(ctx)
    news = [f"Newsroom {i}" for i in range(9)]
    out = []
    for h in BUFFETT_CLUSTER:
        why = desk.skip_topic(h, "", len(news), "Warren Buffett") or copy.risk_hold(h, "", news, "", "yes")
        if why:
            out.append(f"{h!r}: {why}")
    if out:
        return False, f"{len(out)} of {len(BUFFETT_CLUSTER)} Buffett variants still dropped at pick: {out[:3]}"
    return True, (f"all {len(BUFFETT_CLUSTER)} Buffett variants pass the skip and risk gates with 9 newsrooms; accuracy.event_problems requires "
                  "the death in headline or dek. 'Within one run' needs a live pick and is not measured offline")


def check_9e(ctx):
    _modules(ctx)
    import test_standards_enforced as S
    res = unittest.TestResult()
    unittest.defaultTestLoader.loadTestsFromTestCase(S.Standards).run(res)
    if not res.wasSuccessful():
        return False, f"the Standards map fails: {[t.id().split('.')[-1] for t, _ in res.failures + res.errors]}"
    if S.UNENFORCED:
        return False, (f"{len(S.UNENFORCED)} Standards sentence(s) no test can hold, for owner wording review: "
                       f"{[s[:60] for s in S.UNENFORCED]}")
    return True, f"{len(S.ENFORCED)} rule sentences are each held by a named, existing test; none unenforced"


CHECKS = {"1a": check_1a, "1b": check_1b, "1d": check_1d, "1e": check_1e, "1f": check_1f, "5d": check_5d, "9e": check_9e}
