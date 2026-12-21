"""When a format goes out, and the queue step that puts it there. The only hook into the desk is run(), called at the
end of `aidaily daily`; a failure there changes nothing.

Switches (desk.json growth, all off): format_ranking, format_quote, format_numbers, format_explainer, format_guide.

Weekly plan (UTC; Instagram's feed slots are 07, 10, 12, 14, 17 and 20, the data carousel holds 16:30). At most one
format a day, six a week, each only inside its window (start to start + FORMAT_GRACE_HOURS):

  Mon 14:00  ranking, private AI valuations      Fri 14:00  ranking, the 30-day moves in the markets
  Tue 17:00  quote card                          Thu 17:00  numbers card
  Wed 12:00  explainer                           Sat 10:00  guide

desk.json "format_plan" may replace it: {"mon": ["ranking", "14:00"], ...}.

Breaking news is never displaced. A format is queued only when the same guards as the data carousel hold: the 24-hour cap
leaves the news at least two places (desk.daily_cap), the current feed slot is free (desk.feed_room: a queued news post
holds it), Instagram is not cooling down, the schedule has room, and no queued post is at or above breaking_score. A
format that finds no room waits for the rest of its window, then the week goes without it. A card whose source check
fails is not rendered and nothing replaces it.
"""
import hashlib
import json
from datetime import timedelta

from .. import desk, markets
from . import lesson, numbers, quote, ranking, sourcetext
from . import render as FR
from . import sourcing as S

FORMAT_GRACE_HOURS = 3
UA = "Mozilla/5.0 (compatible; BoardReadDesk/1.0; +https://boardread.news)"
SWITCH = {"ranking": "format_ranking", "quote": "format_quote", "numbers": "format_numbers", "explainer": "format_explainer",
          "guide": "format_guide"}
PLAN = {0: ("ranking", "14:00"), 1: ("quote", "17:00"), 2: ("explainer", "12:00"), 3: ("numbers", "17:00"),
        4: ("ranking", "14:00"), 5: ("guide", "10:00")}
DAYS = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]
MAX_STORY_AGE_HOURS = 30
STORY_TRIES = 8
VALUATIONS_MAX_AGE_DAYS = 14   # the valuations file is read by hand; a stale one is not posted (the same list went out on 14 and 21 Dec 2026)


def state_path():
    return desk.STATE / "formats.json"


def plan(t):
    """(format, 'HH:MM') planned for the weekday of t, or None."""
    custom = desk.CONFIG.get("format_plan") or {}
    key = DAYS[t.weekday()]
    if custom:
        return tuple(custom[key]) if key in custom else None
    return PLAN.get(t.weekday())


def pid(t, name):
    return f"{t:%Y-%m-%d}-format-{name}"


def due(t=None):
    """(format name, why-not) for now: the planned format when its switch is on, it is inside its window and not yet
    queued today; else (None, reason)."""
    t = t or desk.now()
    got = plan(t)
    if not got:
        return None, "no format planned today"
    name, at = got
    if not desk.growth(SWITCH[name]):
        return None, f"{name}: switch off"
    start = t.replace(hour=int(at[:2]), minute=int(at[3:]), second=0, microsecond=0)
    if not start <= t < start + timedelta(hours=FORMAT_GRACE_HOURS):
        return None, f"{name}: outside its window ({at} UTC + {FORMAT_GRACE_HOURS} h)"
    if (desk.QUEUE / pid(t, name) / "post.json").exists():
        return None, f"{name}: already queued today"
    return name, ""


def room(t, post_id):
    """(when, '') the format may be published, else (None, why not): the guards that keep breaking news first."""
    if desk.paused():
        return None, "paused"
    if desk.cooldown_until():
        return None, "Instagram is cooling down"
    queued = [p for p, _ in desk.posts() if p.get("status") == "queued"]
    if any((p.get("score") or 0) >= desk.CONFIG["breaking_score"] for p in queued):
        return None, "breaking news is queued"
    pending = sum(1 for p in queued if p.get("kind") != "story")
    if desk.daily_cap() - desk.published_last_24h() - pending < 2:
        return None, "the 24-hour cap leaves the news fewer than two places"
    if desk.feed_room() < 1:
        return None, "no feed slot is open"
    last = desk._last_slot()
    when = max(t, last + timedelta(minutes=desk.CONFIG["spacing_minutes"] + desk.extra_minutes(post_id))) if last else t
    if when > t + timedelta(hours=desk.CONFIG["max_hours_ahead"]):
        return None, f"the schedule is full until {when:%H:%M} UTC"
    return when, ""


def _state():
    return desk._load(state_path(), {"used": {}})


def _stories(t, name):
    """Feed stories of the last day, best first, that this format has not used."""
    used = set(_state().get("used", {}).get(name, []))
    cut = (t - timedelta(hours=MAX_STORY_AGE_HOURS)).isoformat()
    rows = [p for p, _ in desk.posts() if p.get("status") in ("published", "web", "queued") and not p.get("kind")
            and p.get("id") not in used and (p.get("created") or "") >= cut and p.get("urls") and desk.social_allowed(p)]
    return sorted(rows, key=lambda p: -(p.get("score") or 0))


def _from_story(t, name, make, fetch=None):
    fetch = fetch or (lambda u: sourcetext.fetch(u, UA))
    why = []
    for p in _stories(t, name)[:STORY_TRIES]:
        if name == "quote" and not p.get("person"):
            continue
        text = fetch(p["urls"][0])
        if not text:
            why.append(f"{p['id']}: source unreadable or reserved")
            continue
        try:
            return p, make(p, text)
        except S.Unsourced as e:
            why.append(f"{p['id']}: {e}")
    raise S.Unsourced("; ".join(why[-4:]) or "no story to take it from")


def content(name, t, fetch=None, markets_data=None):
    """(built, post ids used) for a format, or raises Unsourced."""
    if name == "ranking":
        if t.weekday() == 0:
            ds = ranking.valuations()
            if (t.date() - S.iso(ds["read"])).days > VALUATIONS_MAX_AGE_DAYS:
                raise S.Unsourced(f"the valuations file was read {ds['read']}, older than {VALUATIONS_MAX_AGE_DAYS} days")
            return ranking.build(ds, f"{t.day} {t:%b %Y}"), []
        m = markets_data if markets_data is not None else markets.load(live=False)
        return ranking.build(ranking.moves(m, t.date()), f"{t.day} {t:%b %Y}"), []
    if name in ("explainer", "guide"):
        l = lesson.pick(name, t.date())
        if not l:
            raise S.Unsourced(f"no {name} written")
        return lesson.build(l, t.date(), fetch and (lambda u: fetch(u))), []
    maker = {"quote": quote, "numbers": numbers}[name]
    p, data = _from_story(t, name, maker.make, fetch)
    return maker.build(data), [p["id"]]


def queue(name, t=None, fetch=None, markets_data=None, render=True):
    """Build, render and queue one format. Returns the post.json path, or None with the reason printed."""
    t = t or desk.now()
    post_id = pid(t, name)
    when, why = room(t, post_id)
    if when is None:
        print(f"format {name} waits: {why}")
        return None
    try:
        built, used = content(name, t, fetch, markets_data)
    except S.Unsourced as e:
        print(f"format {name} not rendered: {e}")
        return None
    files, held = FR.render(built, desk.MEDIA / post_id) if render else ([f"{n}.jpg" for n, _ in built["slides"]], [])
    post = {"id": post_id, "kind": "data", "format": name, "batch": post_id, "n": 1, "created": t.isoformat(timespec="seconds"),
            "tier": "instagram", "status": "queued", "publish_after": when.isoformat(timespec="seconds"), "cards": files,
            "caption": built["caption"], "urls": [], "headlines": [built["headline"]], "topic": built["topic"], "story": "",
            "alts": built["alts"], "format_sources": built["sources"], "refs": used}
    if held:   # no safer layout exists: the card is held and the slot goes to the news
        post.update(status="held", held=held)
        print(f"{post_id}: held by the visual gate: {'; '.join(held)[:300]}")
    desk._save(desk.QUEUE / post_id / "post.json", post)
    st = _state()
    for i in used:
        st.setdefault("used", {}).setdefault(name, []).append(i)
    st["used"] = {k: v[-60:] for k, v in st["used"].items()}
    desk._save(state_path(), st)
    print(f"queued {post_id}: {built['headline'][:80]} at {when:%H:%M} UTC")
    return desk.QUEUE / post_id / "post.json"


def run(t=None):
    """The hook: queue today's planned format when it is due. Returns the post.json path or None."""
    name, why = due(t)
    if not name:
        return None
    return queue(name, t)
