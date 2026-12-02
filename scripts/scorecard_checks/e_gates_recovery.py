"""Scorecard checks of WP2 (send-time gate parity): 1c, 4a, 5b, and of WP6 (recovery and selection): 4f, 5a, 5c, 5e, 5f.
Read-only and deterministic; network only when ctx.live is set.

4f: no company or person more than twice on one platform in 24 hours outside a breaking override.
5a: no held post scoring 8.5 or more, older than 24 hours, passes the current audit.
5c: no strong story (score 9+ or three newsrooms) stays held, or dropped by the pick, with nothing on it out.
5e: no two Instagram feed posts in 24 hours share a distinctive entity, whatever section each was filed under.
5f: Instagram's applied score floor is the configured one, and no post went out under it while a story above it waited.

1c: no post reached a platform with an empty body or dek, and the send path asks the site's content gate first.
4a: every page a platform post points to is one the site publishes (the local gate), and, live, answers 200 with og tags.
5b: every hold reason names the check that failed, and a post held for its page was never drawn.

And of WP7b (no silent failure in the publish path): 6e.
6e: no publish-path handler only prints a crash; step() records a failure and the health check names it.
"""
import json
import re
import sys
import urllib.request
from datetime import timedelta
from pathlib import Path


def _desk(root):
    root = str(Path(root))
    if root not in sys.path:
        sys.path.insert(0, root)
    from aidaily import desk, site  # noqa: PLC0415  imported here: the runner may start from another directory
    return desk, site


def _withdrawn(root):
    try:
        rows = json.loads((Path(root) / "corrections.json").read_text())
    except (OSError, ValueError):
        return set()
    return {c["id"] for c in rows if isinstance(c, dict) and c.get("withdrawn") and c.get("id")} if isinstance(rows, list) else set()


def _sent(p):
    """True when a platform carries the post: published on Instagram, or any platform stored an id for it."""
    return p.get("status") == "published" or any(isinstance(v, dict) and v.get("id") for v in (p.get("platforms") or {}).values())


def _articles(ctx):
    gone = _withdrawn(ctx.root)
    return [p for p in ctx.posts if not p.get("kind") and p.get("headlines") and p.get("id") not in gone and p.get("status") != "deleted"]


def _gate_probe(desk):
    """The send gate on the audit's own cases: (ok, what failed). An empty body and a headline claim the page does not carry
    are not social_allowed; a headline figure for another year than the report's is."""
    from copy import deepcopy
    base = {"id": "probe", "created": "2026-12-01T19:15:35+00:00", "topic": "Business", "score": 9.0, "so_what": "", "status": "web",
            "headlines": ["OpenAI is on pace to burn $45 billion in cash in 2026, The Information says"],
            "dek": "OpenAI is spending aggressively to keep pace with rivals such as Anthropic.",
            "body": "The people familiar say OpenAI is on track to burn $40 billion in cash in 2027."}
    cases = [("empty body", dict(deepcopy(base), body=""), False),
             ("bankruptcy the page does not state", dict(deepcopy(base), headlines=["Bankrupt Character.AI plans to sell user data for $10M"],
                                                         dek="The company plans a sale of its records.", body="It would receive $10 million."), False),
             ("figure for another year", deepcopy(base), True)]
    bad = []
    for name, post, want in cases:
        post["supported"] = desk.copy.fingerprint(post["headlines"][0], post["dek"], post["body"])
        if desk.social_allowed(post) != want:
            bad.append(name)
    return bad


def check_1c(ctx):
    desk, site = _desk(ctx.root)
    out = [p["id"] for p in _articles(ctx) if _sent(p) and site.content_problems(p)]
    bad = _gate_probe(desk)
    if out or bad:
        return False, f"{len(out)} post(s) sent with an empty body/dek or a template leak: {', '.join(out[:6])}; gate probe failures: {bad or 'none'}"
    return True, f"no sent post fails site.content_problems; send gate holds the empty-body and unsupported-headline probes ({len(_articles(ctx))} posts read)"


def _page_url(desk, site, p):
    return f"{site.SITE}/s/{p['id']}/"


def check_4a(ctx):
    desk, site = _desk(ctx.root)
    cut = ctx.now - timedelta(hours=72)
    rows = [p for p in _articles(ctx) if _sent(p) and (site.dt(p["published"]) if p.get("published") else ctx.now) > cut]
    dead = [p["id"] for p in rows if desk.site_holds(p)]
    if dead:
        return False, f"{len(dead)} of {len(rows)} posts sent in 72 h point at a page the site holds back: {', '.join(dead[:6])}"
    if not ctx.live:
        return False, (f"local gate: all {len(rows)} posts sent in 72 h have a page the site publishes; not proven: each /s/<id>/ answering 200 "
                       "with og:title and og:image (needs live=True)")
    bad = []
    for p in rows:
        try:
            with urllib.request.urlopen(urllib.request.Request(_page_url(desk, site, p), headers={"User-Agent": "boardread-scorecard"}), timeout=15) as r:
                page = r.read(400000).decode("utf-8", "replace")
                ok = r.status == 200 and re.search(r'property="og:title"', page) and re.search(r'property="og:image"', page)
        except Exception as e:  # noqa: BLE001  a failed fetch is a failed page
            ok, page = False, str(e)[:60]
        if not ok:
            bad.append(p["id"])
    if bad:
        return False, f"{len(bad)} of {len(rows)} pages are not 200 with og:title and og:image: {', '.join(bad[:6])}"
    return True, f"all {len(rows)} pages of posts sent in 72 h answer 200 with og:title and og:image"


def check_5b(ctx):
    desk, site = _desk(ctx.root)
    wrong, undrawn = [], []
    media = Path(ctx.root) / "media"
    for p in ctx.posts:
        held = [str(x) for x in p.get("held") or []] if p.get("status") == "held" else []
        # the topic rule's text on a post whose topic is not one of its topics names a check that did not fail
        if any("website-only topic" in x for x in held) and p.get("topic") not in desk.NO_SOCIAL_TOPICS:
            wrong.append(p["id"])
        # a post held for its page, or marked unrendered, has no drawn card
        if any(x.startswith("site page held back") for x in held) or p.get("unrendered"):
            if any((media / p["id"] / f).exists() for f in ("card.jpg", "detail.jpg", "thumb.jpg")):
                undrawn.append(p["id"])
    # the audit names the failing check for the audit's own case (Gold Fields: an empty report, a Business topic)
    gold = {"id": "probe", "created": "2026-12-02T07:50:00+00:00", "topic": "Business", "tier": "instagram", "status": "queued", "score": 9.6,
            "headlines": ["Gold Fields raises the cash part of its bid for Northern Star Resources"],
            "dek": "The miner offers more cash and less stock for the Australian gold producer.", "body": "", "so_what": ""}
    named = desk.audit(gold)
    if any("website-only topic" in x for x in named) or not any(x.startswith("copy check") for x in named):
        wrong.append("audit probe")
    if wrong or undrawn:
        return False, f"{len(wrong)} hold(s) name the wrong check: {', '.join(wrong[:6])}; {len(undrawn)} held-for-page post(s) with drawn cards: {', '.join(undrawn[:6])}"
    return True, f"no held post carries a topic reason for a non-topic cause; the audit names {named[:2]} for an empty report"


PLATFORMS = ("instagram", "threads", "bluesky", "telegram", "facebook")
WINDOW_HOURS = 72  # the measuring window of the history checks: what the desk did in the last three days


def _live(p):
    return not p.get("kind") and p.get("headlines") and p.get("status") != "deleted"


def _send_times(desk, p, name):
    """When this platform took the post: Instagram's published stamp for a feed post, else the platform slot's own stamp (a send
    with an id, or one attempted that may have gone out)."""
    if name == "instagram":
        t = desk._stamp(p.get("published") or "") if p.get("tier") == "instagram" and p.get("status") == "published" else None
        return [t] if t else []
    slot = (p.get("platforms") or {}).get(name) or {}
    t = desk._stamp(slot.get("at") or slot.get("attempted") or "") if (slot.get("id") or slot.get("attempted")) else None
    return [t] if t else []


def check_4f(ctx):
    desk, _ = _desk(ctx.root)
    cfg = desk.CONFIG.get("subject_daily_max") or {}
    missing = [n for n in PLATFORMS if not cfg.get(n) or cfg[n] > 2]
    if missing:
        return False, f"desk.json subject_daily_max does not cap {', '.join(missing)} at 2 or fewer"
    since, breaking = ctx.now - timedelta(hours=WINDOW_HOURS), desk.CONFIG.get("breaking_score", 14)
    bad = []
    for name in PLATFORMS:
        sends = []
        for p in ctx.posts:
            if _live(p) and (p.get("score") or 0) < breaking:
                for t in _send_times(desk, p, name):
                    sends.append((t, p))
        for t, p in sends:
            if t < since:
                continue
            for subject in {n.lower() for n in (p.get("company"), p.get("person")) if n}:
                same = [q["id"] for u, q in sends if t - timedelta(hours=24) < u <= t
                        and subject in {n.lower() for n in (q.get("company"), q.get("person")) if n}]
                if len(same) > 2:
                    bad.append(f"{name}: {subject} x{len(same)} by {t:%d %b %H:%M} ({', '.join(sorted(same))})")
    if bad:
        return False, f"{len(bad)} send(s) in the last {WINDOW_HOURS} h made a third post on one subject in 24 h: {'; '.join(bad[:3])}"
    return True, f"no company or person has more than two sends on any of {', '.join(PLATFORMS)} in 24 h over the last {WINDOW_HOURS} h; the cap is {cfg}"


def _page_guard_hold(desk, p):
    """A hold the re-audit keeps on purpose: the headline's figure is not on the page (reaudit_held lets a card out on the page's words)."""
    return any(x.startswith("headline number") for x in desk.headline_claims(p["headlines"][0], p.get("dek"), p.get("body")))


def check_5a(ctx):
    desk, site = _desk(ctx.root)
    old = ctx.now - timedelta(hours=24)
    stranded, guarded, errors = [], [], 0
    held = [p for p in ctx.posts if p.get("status") == "held" and _live(p) and (p.get("score") or 0) >= 8.5
            and (desk._stamp(p.get("created") or "") or ctx.now) < old]
    live_rows = [desk._story_row(q) for q in ctx.posts if q.get("status") in ("queued", "published", "web") and q.get("headlines")]
    for p in held:
        try:
            if desk.audit(p) or desk.site_holds(p):
                continue
            # reaudit_held does not release these on purpose: a story that only meant something on its own day, and one a live post already covers
            if desk.time_bound(p) or any(desk._same_coverage(desk._story_row(p), o) for o in live_rows):
                continue
            (guarded if _page_guard_hold(desk, p) else stranded).append(p)
        except Exception:  # noqa: BLE001  a record the audit cannot read is no pass
            errors += 1
    if stranded:
        ages = ", ".join(f"{p['id']} ({(ctx.now - desk._stamp(p['created'])).total_seconds() / 3600:.0f} h, {p['score']:.1f})" for p in sorted(stranded, key=lambda p: -p["score"])[:4])
        return False, (f"{len(stranded)} of {len(held)} held posts at 8.5 or more and over 24 h old pass the current audit: {ages}; "
                       f"{len(guarded)} more are held on purpose (a headline figure the page lacks); reaudit_held's window is {desk.reaudit_hours()} h")
    return True, f"none of {len(held)} held posts at 8.5 or more and over 24 h old passes the audit ({len(guarded)} held on purpose for a headline figure the page lacks, {errors} unreadable)"


def check_5c(ctx):
    desk, _ = _desk(ctx.root)
    from aidaily import liveness  # noqa: PLC0415
    rows = [p for p in ctx.posts]
    held = liveness.strong_held(rows, ctx.now)
    state = Path(ctx.root) / "state" / "big-drops.json"
    dropped = liveness.big_story_dropped(rows, ctx.now)
    strong = [p for p in rows if _live(p) and not p.get("status") == "held" and desk.strong_post(p)]
    if held or dropped:
        return False, "; ".join(m for _, m in held + dropped)[:400]
    if not state.exists():
        return False, (f"no strong story is held ({len(strong)} are out); not proven: the stories the pick dropped (state/big-drops.json is missing here, "
                       "the daily 'pick:' logs hold the rest)")
    return True, (f"no strong story (score 9+ or three newsrooms) is held for more than two runs and none the pick dropped is missing; "
                  f"{len(strong)} strong posts are out. The dropped-story record keeps four newsrooms or score 10 only")


def check_5e(ctx):
    desk, _ = _desk(ctx.root)
    since = ctx.now - timedelta(hours=WINDOW_HOURS)
    feed = sorted(((desk._stamp(p["published"]), p) for p in ctx.posts if _live(p) and p.get("tier") == "instagram" and p.get("status") == "published"
                   and desk._stamp(p.get("published") or "")), key=lambda r: r[0])
    pairs = []
    for i, (t, p) in enumerate(feed):
        if t < since:
            continue
        mine = (p.get("topic") or "", desk.event_entities({"headline": p["headlines"][0]}, p))
        for u, q in feed[:i]:
            if t - u > timedelta(hours=24):
                continue
            theirs = (q.get("topic") or "", desk.event_entities({"headline": q["headlines"][0]}, q))
            head = p["headlines"][0]
            step = (desk.OFFICIAL_STEP.search(head) and not desk.PREDICTION.search(head)) or (desk.obituary(head, p.get("dek") or "") and desk._DEATH_IN_HEAD.search(head))
            if desk.same_event(mine, theirs) and not step:
                pairs.append(f"{q['id']} + {p['id']} ({', '.join(sorted((mine[1] & theirs[1]) - desk.MEGA_ENTITIES)[:3])})")
    if pairs:
        return False, f"{len(pairs)} pair(s) of Instagram feed posts within 24 h on one event in the last {WINDOW_HOURS} h: {'; '.join(pairs[:3])}"
    return True, f"no two of the {len(feed)} Instagram feed posts in the last {WINDOW_HOURS} h share an event entity within 24 h (section labels ignored across sections)"


def check_5f(ctx):
    import inspect  # noqa: PLC0415
    desk, _ = _desk(ctx.root)
    configured = desk.CONFIG.get("instagram_min_score")
    if configured is None or desk.ig_floor() != configured:
        return False, f"desk.json has no instagram_min_score, or the applied floor {desk.ig_floor()} is another number"
    # the code that hands out a slot reads the one floor: the queue through slot_room_urls, the fill, the publish step
    src = {f.__name__: inspect.getsource(f) for f in (desk.queue, desk.slot_room_urls, desk.feed_fill_candidates, desk._publish)}
    loose = [n for n in ("slot_room_urls", "feed_fill_candidates", "_publish") if "ig_floor()" not in src[n]]
    loose += [n for n, text in src.items() if 'CONFIG["min_score"]' in text]
    if "slot_room_urls(" not in src["queue"]:
        loose.append("queue")
    if loose:
        return False, f"{', '.join(loose)} does not apply ig_floor()"
    since = ctx.now - timedelta(hours=WINDOW_HOURS)
    feed = [(desk._stamp(p["published"]), p) for p in ctx.posts if _live(p) and p.get("tier") == "instagram" and p.get("status") == "published"
            and desk._stamp(p.get("published") or "")]
    under = []
    for t, p in feed:
        if t < since or (p.get("score") or 0) >= configured:
            continue
        waiting = [q for q in ctx.posts if _live(q) and q["id"] != p["id"] and (q.get("score") or 0) >= configured and q.get("topic") != "Sport"
                   and t - timedelta(hours=12) <= (desk._stamp(q.get("created") or "") or t + timedelta(days=1)) <= t
                   and not (q.get("tier") == "instagram" and q.get("status") in ("published", "queued")) and desk.social_allowed(q)
                   and q.get("status") in ("web", "published")]
        under.append((p, len(waiting)))
    bad = [(p, n) for p, n in under if n]
    if bad:
        named = ", ".join("%s (%.2f, %d waiting)" % (p["id"], p["score"], n) for p, n in bad[:3])
        return False, (f"{len(bad)} Instagram post(s) in the last {WINDOW_HOURS} h went out under the floor {configured} while a social-allowed story above it "
                       f"waited: {named}")
    return True, (f"the applied floor is the configured {configured} (queue, slot fill and publish step read it); "
                  f"{len(feed)} Instagram feed posts in the history, {len(under)} under the floor in the last {WINDOW_HOURS} h, none with a better story waiting")


def check_6e(ctx):
    """Static: no print-only 'crashed: ' handler in desk.py, publish() runs its side steps through desk.step, and the
    health check reads the record. Dynamic: a step that raises, run against a scratch state dir, leaves a record and an
    alarm, and the record is closed by a later clean run. Over time, the live state file must hold no open failure."""
    import tempfile
    from unittest import mock
    desk, _site = _desk(ctx.root)
    from aidaily import liveness  # noqa: PLC0415
    src = (Path(ctx.root) / "aidaily" / "desk.py").read_text()
    crashed = len(re.findall(r"crashed: ", src))
    body = src[src.index("def publish(client=None, dry=False):"):src.index("def fb_stories_on")]
    bare = re.findall(r"^\s+except Exception[^\n]*\n\s+print\(", body, re.M)
    steps = len(re.findall(r"\bstep\(\"", body))
    problems = []
    if crashed:
        problems.append(f"{crashed} print-only 'crashed: ' handler(s) in desk.py")
    if bare:
        problems.append(f"{len(bare)} except+print handler(s) left in publish()")
    if steps < 15:
        problems.append(f"only {steps} step() calls in publish()")
    with tempfile.TemporaryDirectory() as tmp:
        t = ctx.now
        tick = iter(t + timedelta(seconds=i) for i in range(1000))  # the clock moves: a same-instant success never closes a failure
        with mock.patch.object(desk, "STATE", Path(tmp)), mock.patch.object(desk, "now", lambda: next(tick)), mock.patch("builtins.print"):
            def boom():
                raise RuntimeError("injected")
            desk.step("injected step", boom)
            alarm = [k for k, _ in liveness.problems(t, [])]
            desk.step("injected step", lambda: None)
            cleared = "step-injected-step" not in [k for k, _ in liveness.problems(t, [])]
    if "step-injected-step" not in alarm:
        problems.append("an injected failure raised no alarm")
    if not cleared:
        problems.append("an injected failure was not closed by a later clean run")
    with mock.patch.object(desk, "STATE", Path(ctx.root) / "state"):
        live = liveness.step_failures(ctx.now)
    if live:
        problems.append("open step failure(s) in state/step-failures.json: " + ", ".join(k for k, _ in live))
    if problems:
        return False, "; ".join(problems)
    return True, (f"no 'crashed: ' handler in desk.py, {steps} publish() steps run through desk.step, an injected failure "
                  f"leaves a record and an alarm and a clean run closes it, no open step failure in state")


# the first day a published caption is held to the lint as it stands: captions already live cannot be edited by the API, so
# they are counted and named but do not decide the criterion
LINT_FROM = "2026-12-03"


def _lint_probe(desk, CL):
    """The writer's own captions on the audit's cases pass the lint as written: an accented name, a long company name, a
    tribute to a person, a story that names nothing, a headline with the company in it. (problems per case)"""
    base = {"id": "", "topic": "Politics", "company": "", "person": "", "orgs": [], "dek": "Polls close later.", "body": "The vote is close.",
            "ticker": None, "logo_names": [], "sources": ["Reuters"]}
    cases = [("accent", dict(base, person="Pedro S\u00e1nchez", headlines=["Spain's PM Pedro S\u00e1nchez calls an election"])),
             ("long company", dict(base, topic="Tech", company="L3Harris Technologies", person="Bryan Bedford",
                                   headlines=["FAA chief says bad router installation caused ground stop"])),
             ("tribute", dict(base, topic="Business", company="Berkshire Hathaway", person="Warren Buffett", share_for="if you hold Berkshire Hathaway",
                              headlines=["Business leaders pay tribute to Warren Buffett"])),
             ("no names", dict(base, topic="Markets", headlines=["Stocks edge higher as yields ease"]))]
    bad = []
    for name, post in cases:
        s = CL.view(post)
        m = {"headline": post["headlines"][0], "source": "Reuters", "url": "https://example.com/a"}
        s["linkedin_post"] = post["body"] + "\n\nSource: Reuters"
        s["outlets"] = ["Reuters"]
        try:
            cap = desk.caption(m, s)
        except Exception as e:  # noqa: BLE001  a crash is a failed probe, named
            bad.append(f"{name}: caption() raised {type(e).__name__}")
            continue
        post = dict(post, caption=cap, status="queued")
        left = CL.problems(post)
        if left:
            bad.append(f"{name}: {left[0]}")
    return bad


def check_3b(ctx):
    """3b: one caption lint, run before every send. Measured: (1) the writer's own captions on the audit's cases pass it; (2) every
    queued caption passes it once repaired (the repair is what publish() applies) and every platform text composed for it
    passes the payload lint; (3) every caption published since LINT_FROM passes it as published. Captions published before
    LINT_FROM are counted and named, not decisive: Instagram's API cannot edit a live caption. The criterion cannot be met
    before something has been published under the lint."""
    desk, _site = _desk(ctx.root)
    from aidaily import captionlint as CL, platforms  # noqa: PLC0415
    gone = _withdrawn(ctx.root)
    problems = [f"probe: {x}" for x in _lint_probe(desk, CL)]
    feed = [p for p in ctx.posts if p.get("headlines") and not p.get("kind") and p.get("caption") and p.get("id") not in gone]
    queued = [p for p in feed if p.get("status") == "queued"]
    for p in queued:
        left = CL.problems(p, CL.repair(p)[0])
        if left:
            problems.append(f"queued {p['id']}: {left[0]}")
        try:
            bad = [f"{n}: {w[0]}" for n in platforms.NAMES if (w := platforms.payload_problems(p, n))]
        except Exception as e:  # noqa: BLE001
            bad = [f"payload raised {type(e).__name__}"]
        if bad:
            problems.append(f"queued {p['id']} platform text: {bad[0]}")
    live = [p for p in feed if p.get("status") == "published"]
    since = [p for p in live if (p.get("published") or p.get("created") or "") >= LINT_FROM]
    before = [p for p in live if p not in since]
    legacy = [p["id"] for p in before if CL.problems(p)]
    for p in since:
        left = CL.problems(p)
        if left:
            problems.append(f"published {p['id']}: {left[0]}")
    if problems:
        return False, "; ".join(problems[:6]) + (f" (+{len(problems) - 6} more)" if len(problems) > 6 else "")
    if not since:
        return False, (f"the lint, its repair and the writer's cases hold on {len(queued)} queued captions; no caption has been published "
                       f"since {LINT_FROM} to measure ({len(legacy)} of {len(before)} captions published before it fail, and stay live)")
    return True, (f"{len(since)} captions published since {LINT_FROM} and {len(queued)} queued pass; the writer's cases pass; "
                  f"{len(legacy)} of {len(before)} older published captions fail and stay live")


CHECKS = {"3b": check_3b, "6e": check_6e, "1c": check_1c, "4a": check_4a, "5b": check_5b, "4f": check_4f, "5a": check_5a, "5c": check_5c, "5e": check_5e, "5f": check_5f}
