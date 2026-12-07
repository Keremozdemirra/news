"""One memory for every story the desk has sent, so a story about the same thing is never sent twice.

2 Dec to 7 Dec 2026: "Who is this?" asked about Jensen Huang on 30 Nov (2026-11-30-whois) and again on 3 Dec
(2026-12-03-whois), built on two different posts. Nothing in the story builders looked at earlier stories: the quiz
picker took the best-scored portrait of the week, the "number" and "fill" pickers took the best figure, and the list
frames (last 12 hours, top 5, so far today) re-showed a post a spotlight story had just carried. On 7 Dec Last 12 hours,
Today and Top 5 all led with the same Schumer post, and the person frame was a fourth Schumer frame. Every check that
existed was per slot and per day (`today(slot)`, `_story_posts(slot, 1)`, `_photos_today`).

A story is a spotlight when it is about one post, one person or one company; a list frame is last 12 hours, top 5, today,
the boards, the weekly lists and so far today. Before one is built, and again before one is queued, it is compared with
the stories already queued, sent or deleted (a story the Page took after Instagram let it expire counts as sent):

  same ref      a post a spotlight already showed is never a spotlight again, and a post that led a list frame in the last
                story_ref_hours (24) is not a spotlight that day (nor a list's lead a post a spotlight showed)
  same person   a person with a "Who is this?" or a person story in the last story_subject_days (14) is not asked about
                again; a person any story mentioned in the last 24 hours (a list row, a quiz) gets no such story; the
                names are matched as people.norm and the nickname table say (Jen-Hsun is Jensen, Chuck is Charles)
  same company  a company that had a company file or a "Guess the company" in 14 days, or any spotlight in 24 hours
  same event    a post that tells the same event as a spotlight's post of the last story_event_days (7)
  lists         no two list frames in 24 hours lead with the same post (it may be a lower row), and any two share at
                most story_list_overlap (2) rows
  answers       a quiz, a fill or a bigger refuses a post that was a row of any list in the last 24 hours, and a
                "Guess the company" a company that a list row named: the answer would be on screen (a company file
                about a company a list named gives nothing away)

  daily cap     a post is in at most story_post_cap (2) stories in 24 hours, every format and every row counted (7 Dec: Schumer in
                three, Blanche and Huang in three); the pickers leave a capped post out, the queue guard refuses a frame that has one

A story that was deleted in the app still counts: it went out, and it was deleted because it was a repeat or a miss.
Held, expired-unsent, skipped and failed-before-send stories never reached a reader and do not count. A record with no
timestamp is dated by its queue id, and an unreadable one is old: it never blocks for good.
"""
import re
import unicodedata
from datetime import datetime, timedelta, timezone

ENABLED = True  # the week replay switches it off to count what the desk built before these rules


# story id (after the date) -> which subject the format spotlights; None: the format has no named subject
SPOTLIGHT = {"whois": "person", "person": "person", "quiz": "company", "company": "company",
             "number": None, "fill": None, "complete": None, "bigger": None}
# formats built on one post: a post a list or another spotlight carried within the day is not theirs
ONE_POST = ("whois", "person", "quiz", "number", "fill", "complete", "bigger")
GUESS = ("quiz", "fill", "bigger", "complete", "number")  # formats whose answer is a name or a number a list row may already show
LISTS = ("last12", "top5", "today", "board", "week", "shared", "saved", "numbers", "sofar")
NICKNAMES = {"chuck": "charles", "bob": "robert", "bill": "william", "jim": "james", "mike": "michael", "dick": "richard",
             "tom": "thomas", "tim": "timothy", "ted": "edward", "liz": "elizabeth", "bernie": "bernard", "jen hsun": "jensen", "jenhsun": "jensen", "andy": "andrew", "dan": "daniel", "joe": "joseph"}

SUBJECT_DAYS, EVENT_DAYS, REF_HOURS, LIST_OVERLAP, POST_CAP = 14, 7, 24, 2, 2


def spotlight_kind(story_id):
    """"whois" for 2026-11-30-whois and its answer frame 2026-11-30-whois-a; None for a list or a data story
    ("last12", "top5", "number-sofar", "markets"...)."""
    tail = (story_id or "")[11:]
    if tail.endswith("-sofar"):
        return None
    tail = tail[:-2] if tail.endswith("-a") and tail[:-2] in SPOTLIGHT else tail
    return tail if tail in SPOTLIGHT else None


def list_kind(story_id):
    """"last12" for 2026-12-07-last12, "sofar" for any ...-sofar, None for everything else."""
    tail = (story_id or "")[11:]
    if tail.endswith("-sofar"):
        return "sofar"
    return tail if tail in LISTS else None


def _sent(story):
    """True for a story that is queued, went out on Instagram or on the Facebook Page (an Instagram story that expired and went to
    the Page was seen: fb_story.id), went out and was deleted, or was marked attempted before a send that failed."""
    st = story.get("status")
    if (story.get("fb_story") or {}).get("id") or any((v or {}).get("id") for v in (story.get("platforms") or {}).values() if isinstance(v, dict)):
        return True
    return st in ("queued", "published") or (st == "deleted" and bool(story.get("media_id") or story.get("attempted"))) \
        or (st == "failed" and bool(story.get("attempted")))


def _when(story):
    """When a story was made: its created stamp, else the day in its queue id (at noon), else None (old: it blocks nothing)."""
    from . import desk
    at = desk._stamp(story.get("created") or "")
    if at:
        return at
    try:
        return datetime.strptime((story.get("id") or "")[:10], "%Y-%m-%d").replace(hour=12, tzinfo=timezone.utc)
    except ValueError:
        return None


def _name(n):
    from . import people
    flat = people.norm(re.sub(r"[-\u2010-\u2015]", " ", n or ""))
    toks = flat.split()
    if toks and toks[0] in NICKNAMES:
        toks[0] = NICKNAMES[toks[0]]
    if len(toks) >= 2 and " ".join(toks[:2]) in NICKNAMES:
        toks = [NICKNAMES[" ".join(toks[:2])]] + toks[2:]
    return toks


def same_person(a, b):
    """One person under two spellings: the same last name and a first name that is the same, a nickname of it or its start
    ("Charles" and "Chuck" Schumer, "Jen-Hsun" and "Jensen" Huang, "Hernandez" with or without the accent). A bare surname
    ties to a full name; two different first names ("Alice" and "Jensen" Huang) are two people."""
    ta, tb = _name(a), _name(b)
    if not ta or not tb or ta[-1] != tb[-1]:
        return False
    if len(ta) == 1 or len(tb) == 1:
        return True
    fa, fb = ta[0], tb[0]
    return fa == fb or fa.startswith(fb) or fb.startswith(fa) or (len(fa) == 1 and fa[0] == fb[0]) or (len(fb) == 1 and fa[0] == fb[0])


def any_person(mine, theirs):
    return any(same_person(x, y) for x in mine for y in theirs)


def _keys(post, role):
    from . import desk
    name = (post.get(role) or "").strip()
    if role == "person":
        return {name} if name else set()
    return {desk.COMPANY_SUFFIX.sub("", name).lower()} if name else set()


def index(rows):
    """[{id, kind, list, at, refs, lead, persons, companies, posts}] for every story-kind record that went out or will.
    `rows` is desk.posts()."""
    by_id = {p.get("id"): p for p, _ in rows}
    out = []
    for p, _ in rows:
        if p.get("kind") != "story" or not _sent(p):
            continue
        refs = list(p.get("refs") or [])
        posts = [by_id[r] for r in refs if r in by_id]
        persons = set().union(set(), *(_keys(q, "person") for q in posts), {p["person"]} if p.get("person") else set())
        companies = set().union(set(), *(_keys(q, "company") for q in posts), {p["company"].lower()} if p.get("company") else set())
        out.append({"id": p["id"], "kind": spotlight_kind(p["id"]), "list": list_kind(p["id"]), "after": p.get("after"), "at": _when(p),
                    "refs": set(refs), "lead": refs[0] if refs else "", "persons": persons, "companies": companies, "posts": posts})
    return out


def _story_key(post):
    links = [u for u in (post.get("source_urls") or post.get("urls") or []) if u]
    return {"url": links[0] if links else f"id:{post.get('id')}", "links": links or [f"id:{post.get('id')}"],
            "headline": (post.get("headlines") or [""])[0], "created": post.get("created")}


def same_event(a, b):
    """Two posts that tell one event: a shared source link, or a headline that shares half its words (desk.same_story) on a
    person or company both name. Half the words alone is not enough: "X makes news" and "Y makes news" share two of four."""
    from . import desk
    ka, kb = _story_key(a), _story_key(b)
    if set(ka["links"]) & set(kb["links"]):
        return True
    # two named people are two subjects whatever company they share; the company decides only when a post names no person
    if _keys(a, "person") and _keys(b, "person"):
        same = any_person(_keys(a, "person"), _keys(b, "person"))
    else:
        same = bool(_keys(a, "company")) and desk._same_subject(_keys(a, "company"), _keys(b, "company"))
    return same and desk.same_story(ka, kb)


def _cfg(name, default):
    from . import desk
    return desk.CONFIG.get(name, default)


def _age(at, q):
    """Hours since the story q was made; a story with no usable date is old."""
    return (at - q["at"]).total_seconds() / 3600 if q["at"] else 1e9


def appearances(idx, at=None):
    """{post id: number of Instagram stories that showed it in the last story_ref_hours}, every format and every row counted. A question
    frame and its answer frame are one story, so an answer frame (it names the question in `after`) adds nothing."""
    from . import desk
    at = at or desk.now()
    hours = _cfg("story_ref_hours", REF_HOURS)
    n = {}
    for q in idx:
        if q.get("after") or _age(at, q) >= hours:
            continue
        for r in q["refs"]:
            n[r] = n.get(r, 0) + 1
    return n


def capped(idx, at=None):
    """Post ids already in story_post_cap stories (2) in the last 24 hours: no further story may show them."""
    cap = _cfg("story_post_cap", POST_CAP)
    return {r for r, k in appearances(idx, at).items() if k >= cap} if ENABLED else set()


def repeat_of(idx, kind, posts, pid="", person="", company="", after="", at=None):
    """Why a `kind` story about these posts repeats an earlier one: "<story id>: <reason>", or "" when it is new.
    `pid` and `after` name the story itself and the question frame it answers, which are the same story."""
    from . import desk
    if kind not in SPOTLIGHT or not ENABLED:
        return ""
    at = at or desk.now()
    ids = {p["id"] for p in posts}
    role = SPOTLIGHT[kind]
    mine_p = set().union(set(), *(_keys(p, "person") for p in posts), {person} if person else set())
    mine_c = set().union(set(), *(_keys(p, "company") for p in posts), {company.lower()} if company else set())
    ref_hours, subject_days, event_days = _cfg("story_ref_hours", REF_HOURS), _cfg("story_subject_days", SUBJECT_DAYS), \
        _cfg("story_event_days", EVENT_DAYS)
    full = capped([q for q in idx if q["id"] != pid and q["id"] != after and q.get("after") != pid], at) & ids
    if full:
        return f"{sorted(full)[0]} is already in {_cfg('story_post_cap', POST_CAP)} stories today"
    for q in idx:
        if q["id"] == pid or q["id"] == after or q.get("after") == pid:
            continue
        age = _age(at, q)
        shared = sorted(ids & q["refs"])
        if shared and kind != "company":
            if q["kind"] in ONE_POST:
                return f"{q['id']}: it already showed {shared[0]}"
            if q["list"] and q["lead"] in ids and age < ref_hours:
                return f"{q['id']}: it led with {q['lead']} in the last {ref_hours} hours"
        # a quiz whose answer a list already printed: the post as a row, or the company named in a row, in the last 24 hours
        if q["list"] and age < ref_hours:
            if kind in GUESS and shared:
                return f"{q['id']}: {shared[0]} was a row there in the last {ref_hours} hours, the answer was on screen"
            if kind == "quiz" and mine_c and desk._same_subject(mine_c, q["companies"]):
                return f"{q['id']}: {sorted(mine_c)[0]} was named there in the last {ref_hours} hours"
        # the same person, whatever the role of the earlier story: a list row or a quiz a day ago is a mention
        if kind in ("whois", "person") and age < ref_hours and any_person(mine_p, q["persons"]):
            return f"{q['id']}: same person ({sorted(mine_p)[0]}) in the last {ref_hours} hours"
        if q["kind"] in ("whois", "person") and role == "person" and age < 24 * subject_days and any_person(mine_p, q["persons"]):
            return f"{q['id']}: same person ({sorted(mine_p)[0]})"
        if q["kind"] in ONE_POST + ("company",) and role == "company" and mine_c and age < 24 * subject_days \
                and q["kind"] in ("quiz", "company") and desk._same_subject(mine_c, q["companies"]):
            return f"{q['id']}: same company ({sorted(mine_c)[0]})"
        if role == "company" and mine_c and q["kind"] in SPOTLIGHT and age < ref_hours and desk._same_subject(mine_c, q["companies"]):
            return f"{q['id']}: same company ({sorted(mine_c)[0]}) in the last {ref_hours} hours"
        if kind != "company" and q["kind"] in ONE_POST and age < 24 * event_days \
                and any(same_event(p, o) for p in posts for o in q["posts"] if o["id"] not in ids):
            return f"{q['id']}: same event"
    return ""


def list_repeat(idx, refs, pid="", at=None):
    """Why a list frame with these rows (post ids, lead first) repeats an earlier list frame of the last 24 hours, or "": the
    same lead post, or more than story_list_overlap rows in common."""
    from . import desk
    if not ENABLED or not refs:
        return ""
    at = at or desk.now()
    hours, most = _cfg("story_ref_hours", REF_HOURS), _cfg("story_list_overlap", LIST_OVERLAP)
    full = capped([q for q in idx if q["id"] != pid], at) & set(refs)
    if full:
        return f"{sorted(full)[0]} is already in {_cfg('story_post_cap', POST_CAP)} stories today"
    for q in idx:
        if q["id"] == pid or not q["list"] or _age(at, q) >= hours:
            continue
        if q["lead"] == refs[0]:
            return f"{q['id']}: it led with {refs[0]} too"
        if len(set(refs) & q["refs"]) > most:
            return f"{q['id']}: {len(set(refs) & q['refs'])} rows in common"
    return ""


def pick_list(idx, rows, n, at=None):
    """The first n of `rows` (best first) that make a list frame no earlier list frame of the day repeats. The lead is the best row
    that did not lead a list in the last 24 hours; a row that did lead one stays a candidate for a lower row, so the day's top story
    is not dropped. No earlier list may share more than the allowed rows with the result. A post a spotlight carried is left to the
    caller (carried)."""
    from . import desk
    rows = list(rows)
    if not ENABLED:
        return rows[:n]
    at = at or desk.now()
    hours, most = _cfg("story_ref_hours", REF_HOURS), _cfg("story_list_overlap", LIST_OVERLAP)
    rows = [p for p in rows if p["id"] not in capped(idx, at)]
    prior = [q for q in idx if q["list"] and _age(at, q) < hours]
    leads = {q["lead"] for q in prior}
    ok = lambda chosen, p: not any(len(({p["id"]} | {c["id"] for c in chosen}) & q["refs"]) > most for q in prior)  # noqa: E731
    lead = next((p for p in rows if p["id"] not in leads and ok([], p)), None)
    if lead is None:
        return []
    chosen = [lead]
    for p in rows:
        if len(chosen) == n:
            break
        if p is not lead and ok(chosen, p):
            chosen.append(p)
    return chosen


def carried(idx, hours=None):
    """Post ids a one-post story carried in the last `hours`: what a list frame leaves out, so a post a spotlight just
    showed is not shown again in the next frame."""
    from . import desk
    if not ENABLED:
        return set()
    cut = desk.now() - timedelta(hours=hours or _cfg("story_ref_hours", REF_HOURS))
    return {r for q in idx if q["at"] and q["at"] > cut and q["kind"] in ONE_POST for r in q["refs"]} | capped(idx)
