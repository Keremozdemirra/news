"""One memory for every story the desk has sent, so a story about the same thing is never sent twice.

2 Dec to 7 Dec 2026: "Who is this?" asked about Jensen Huang on 30 Nov (2026-11-30-whois) and again on 3 Dec
(2026-12-03-whois), built on two different posts. Nothing in the story builders looked at earlier stories: the quiz
picker took the best-scored portrait of the week, the "number" and "fill" pickers took the best figure, and the list
frames (last 12 hours, top 5, so far today) re-showed a post a spotlight story had just carried. Every check that
existed was per slot and per day (`today(slot)`, `_story_posts(slot, 1)`, `_photos_today`).

A story is a spotlight when it is about one post, one person or one company. Before one is built, and again before one is
queued, it is compared with the stories already queued, sent or deleted:

  same ref      a post a spotlight already showed is never a spotlight again; a post a list or spotlight carried in
                the last story_ref_hours (24) is not one either
  same subject  a person who had a "Who is this?" or a person story in the last story_subject_days (14) is not asked
                about again, nor is a company that had a company file or a "Guess the company"
  same event    a post that tells the same event as a spotlight's post of the last story_event_days (7): the same
                link, or a headline that shares half its words about the same person or company

A story that was deleted in the app still counts: it went out, and it was deleted because it was a repeat or a miss.
Held, expired, skipped and failed-before-send stories never reached a reader and do not count.
"""
from datetime import timedelta

# story id (after the date) -> which subject the format spotlights; None: the format has no named subject
SPOTLIGHT = {"whois": "person", "person": "person", "quiz": "company", "company": "company",
             "number": None, "fill": None, "complete": None, "bigger": None}
# formats built on one post: a post a list or another spotlight carried within the day is not theirs
ONE_POST = ("whois", "person", "quiz", "number", "fill", "complete", "bigger")

SUBJECT_DAYS, EVENT_DAYS, REF_HOURS = 14, 7, 24


def spotlight_kind(story_id):
    """"whois" for 2026-11-30-whois and its answer frame 2026-11-30-whois-a; None for a list or a data story
    ("last12", "top5", "number-sofar", "markets"...)."""
    tail = (story_id or "")[11:]
    if tail.endswith("-sofar"):
        return None
    tail = tail[:-2] if tail.endswith("-a") and tail[:-2] in SPOTLIGHT else tail
    return tail if tail in SPOTLIGHT else None


def _sent(story):
    """True for a story that is queued, went out, or went out and was deleted (or was marked attempted before a send that
    failed: nobody can tell whether it reached the reader)."""
    st = story.get("status")
    return st in ("queued", "published") or (st == "deleted" and bool(story.get("media_id") or story.get("attempted"))) \
        or (st == "failed" and bool(story.get("attempted")))


def _keys(post, role):
    from . import desk
    name = (post.get(role) or "").strip()
    return {desk.COMPANY_SUFFIX.sub("", name).lower()} if name else set()


def index(rows):
    """[{id, kind, at, refs, persons, companies, posts}] for every story-kind record that went out or will, plus the
    lookup of posts by id. `rows` is desk.posts()."""
    from . import desk
    by_id = {p.get("id"): p for p, _ in rows}
    out = []
    for p, _ in rows:
        if p.get("kind") != "story" or not _sent(p):
            continue
        refs = list(p.get("refs") or [])
        posts = [by_id[r] for r in refs if r in by_id]
        persons = set().union(*(_keys(q, "person") for q in posts), {p["person"].lower()} if p.get("person") else set())
        companies = set().union(*(_keys(q, "company") for q in posts), {p["company"].lower()} if p.get("company") else set())
        out.append({"id": p["id"], "kind": spotlight_kind(p["id"]), "after": p.get("after"), "at": desk._stamp(p.get("created") or ""),
                    "refs": set(refs), "persons": persons, "companies": companies, "posts": posts})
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
    role = "person" if _keys(a, "person") and _keys(b, "person") else "company"
    return bool(_keys(a, role)) and desk._same_subject(_keys(a, role), _keys(b, role)) and desk.same_story(ka, kb)


def _cfg(name, default):
    from . import desk
    return desk.CONFIG.get(name, default)


def repeat_of(idx, kind, posts, pid="", person="", company="", after="", at=None):
    """Why a `kind` story about these posts repeats an earlier one: "<story id>: <reason>", or "" when it is new.
    `pid` and `after` name the story itself and the question frame it answers, which are the same story."""
    from . import desk
    if kind not in SPOTLIGHT:
        return ""
    at = at or desk.now()
    ids = {p["id"] for p in posts}
    role = SPOTLIGHT[kind]
    mine = {"person": set().union(set(), *(_keys(p, "person") for p in posts), {person.lower()} if person else set()),
            "company": set().union(set(), *(_keys(p, "company") for p in posts), {company.lower()} if company else set())}
    ref_hours, subject_days, event_days = _cfg("story_ref_hours", REF_HOURS), _cfg("story_subject_days", SUBJECT_DAYS), \
        _cfg("story_event_days", EVENT_DAYS)
    for q in idx:
        if q["id"] == pid or q["id"] == after or q.get("after") == pid:
            continue
        age = (at - q["at"]).total_seconds() / 3600 if q["at"] else 0
        shared = sorted(ids & q["refs"])
        if shared and kind != "company":
            if q["kind"] in ONE_POST:
                return f"{q['id']}: it already showed {shared[0]}"
            if age < ref_hours:
                return f"{q['id']}: it showed {shared[0]} in the last {ref_hours} hours"
        if q["kind"] not in ONE_POST and q["kind"] != "company":
            continue
        if role and SPOTLIGHT[q["kind"]] == role and age < 24 * subject_days and mine[role] \
                and desk._same_subject(mine[role], q["persons" if role == "person" else "companies"]):
            return f"{q['id']}: same {role} ({sorted(mine[role])[0]})"
        if kind != "company" and q["kind"] in ONE_POST and age < 24 * event_days \
                and any(same_event(p, o) for p in posts for o in q["posts"] if o["id"] not in ids):
            return f"{q['id']}: same event"
    return ""


def carried(idx, hours=None):
    """Post ids a one-post story carried in the last `hours`: what a list frame leaves out, so a post a spotlight just
    showed is not shown again in the next frame."""
    from . import desk
    cut = desk.now() - timedelta(hours=hours or _cfg("story_ref_hours", REF_HOURS))
    return {r for q in idx if q["at"] and q["at"] > cut and q["kind"] in ONE_POST for r in q["refs"]}
