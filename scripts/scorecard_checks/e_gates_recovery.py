"""Scorecard checks of WP2 (send-time gate parity): 1c, 4a, 5b. Read-only and deterministic; network only when ctx.live is set.

1c: no post reached a platform with an empty body or dek, and the send path asks the site's content gate first.
4a: every page a platform post points to is one the site publishes (the local gate), and, live, answers 200 with og tags.
5b: every hold reason names the check that failed, and a post held for its page was never drawn.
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


CHECKS = {"1c": check_1c, "4a": check_4a, "5b": check_5b}
