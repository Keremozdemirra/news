"""Silence alarms: what went quiet, found from what the queue and state files say was sent, not from run results.

A run can be green and send nothing (a platform skipping every post, a story slot that never fires, a Short that
never gets built). 2026-11-27: stories stopped for hours and Facebook went silent for hours, and nobody knew until
the owner looked. status.problems() calls problems() here; a problem that lasts HOLD_MINUTES reaches the one
"Desk health" issue, with no new channel and no new secret.

All times are UTC. The desk only expects posts inside the DAY window: the night starts no alarm, but a stall found by
the window's end stays named through the night (30 Nov 2026 22:42 the issue closed while Instagram was still silent).
"""
import re
from datetime import datetime, timedelta, timezone

from . import bigstory, desk, selfrun

DAY = (8, 22)               # hours of the UTC day when every feed platform is expected to send
STORY_FROM = 9              # stories are expected from this hour (the first slot is 06:15, then 08:30, 09:30)
STORY_GRACE_MINUTES = 45    # a planned story slot is missed when this long past its time (with its jitter) and nothing went out
SHORT_BY_HOUR = 14          # a Short is due by now when growth.shorts is on
# longest quiet stretch inside the day window before an alarm; measured on 2026-11-26/27: Instagram's and Threads'
# widest gap was 1.5 h, Telegram's 3 h, Bluesky's 2.2 h; Facebook sends two to four a day from 10:00
# Since 30 Nov Threads, Bluesky and Telegram post on fixed UTC slots up to 4 hours apart (desk.json platform_slots_utc),
# so their limit is the widest gap plus half an hour (1 Dec: Bluesky 08:00 -> 12:00 by design alarmed at 11:00)
SILENCE_HOURS = {"instagram": 3, "threads": 4.5, "bluesky": 4.5, "telegram": 4.5}
# A platform with fixed slots is quiet by design between them: since 24 Dec 2026 (fewer posts, the weight on YouTube) the slots are few, so
# its limit is the widest planned stretch of day-window hours plus this long, whenever that is more (slot_silence)
SLOT_LATE_HOURS = 1.5
# Facebook follows its plan instead of a gap (facebook_plan): facebook_daily_min posts from facebook_floor_hours, each due this many
# hours later. Since 1 Dec the Page sends both by early afternoon and then only news scoring 12+, so a gap limit alarmed nightly
FACEBOOK_DUE_HOURS = 4
NEWSLETTER_PENDING_MIN = 60  # a created email not read back as sent after this long is named
NEWSLETTER_BY = (18, 30)    # newsletter.yml sends at 17:30 on weekdays; a weekday without it is named from here
DUP_HOURS = 48
# an Instagram feed slot (platform_slots_utc) is missed when this long past its hour with no feed post: slot jitter is 10
# minutes and daily runs come about 35 minutes apart. The gap limit could not see it: on 2 Dec the 07:00 slot stayed
# empty and the day window, which opens at 08:00, would have named it only at 11:00
FEED_SLOT_GRACE_MINUTES = 75
EXPIRY_WARN_DAYS = 14   # tokens.EXPIRY_WARN says the same; a token the desk renews itself only gets near this when renewal is failing
FEED_KINDS = (None, "", "news", "data")


def _cfg():
    return desk.CONFIG.get("liveness") or {}


def _t(text):
    return desk._stamp(text or "")


def last_sends(rows):
    """{channel: newest send time} from the posts: each platform slot with an id, Instagram feed posts, stories."""
    out = {}

    def see(name, stamp):
        t = _t(stamp)
        if t and (name not in out or t > out[name]):
            out[name] = t
    for p in rows:
        for name, slot in (p.get("platforms") or {}).items():
            if slot.get("id"):
                see(name, slot.get("at"))
        if p.get("kind") == "story":
            # the two apps apart: one "stories" channel hid a stall on one while the other kept posting
            if p.get("status") == "published":
                see("ig-stories", p.get("published"))
            fb = p.get("fb_story") or {}
            if fb.get("id"):
                see("fb-stories", fb.get("at"))
        elif p.get("status") == "published" and p.get("media_id", True) and p.get("published"):
            see("instagram", p["published"])
    return out


def _day_quiet(since, t):
    """The part of since..t that falls inside the DAY windows, across days. A stall that began yesterday afternoon
    carries its afternoon hours into this morning, while the night between adds nothing (1 Dec: a 22-hour Instagram
    stall restarted at 08:00 and looked like one hour, so it was not reported until 11:00)."""
    total, day = timedelta(0), since.replace(hour=0, minute=0, second=0, microsecond=0)
    while day <= t:
        lo, hi = max(since, day + timedelta(hours=DAY[0])), min(t, day + timedelta(hours=DAY[1]))
        if hi > lo:
            total += hi - lo
        day += timedelta(days=1)
    return total


def _cooling(name):
    if name == "instagram":
        return desk.cooldown_until()
    return desk.platform_cooldown(name)


def slot_silence(name):
    """The widest stretch of day-window hours between two of the platform's slots (desk.json platform_slots_utc), the last one to the
    next day's first included, plus SLOT_LATE_HOURS; 0 for a platform without slots."""
    hours = sorted((desk.CONFIG.get("platform_slots_utc") or {}).get(name) or [])
    if not hours:
        return 0
    day = datetime(2026, 1, 1, tzinfo=timezone.utc)
    at = [day + timedelta(hours=h) for h in hours + [hours[0] + 24]]
    return max(_day_quiet(a, b) for a, b in zip(at, at[1:])).total_seconds() / 3600 + SLOT_LATE_HOURS


def silent_platforms(rows, t):
    """[(key, message)] for every enabled channel that has not sent for longer than its limit, counting day-window hours
    only: the night adds nothing, so it starts no alarm, and one found by 22:00 is still named at 03:00."""
    last, out = last_sends(rows), []
    limits = {**SILENCE_HOURS, **(_cfg().get("silence_hours") or {})}
    names = ["instagram"] + [n for n, on in (desk.CONFIG.get("platforms") or {}).items() if on]
    out += facebook_plan(rows, t) if "facebook" in names else []
    for name in names:
        limit = limits.get(name) and max(limits[name], slot_silence(name))
        # a channel with no send for a week is dead or off, not quiet: the credential and error alarms own that case
        if not limit or name not in last or t - last[name] > timedelta(days=7):
            continue
        # a quiet night is not silence, but a stall that spans the night is: count only the day-window hours
        quiet = _day_quiet(last[name], t)
        if quiet <= timedelta(hours=limit):
            continue
        cooling = _cooling(name)
        if cooling and quiet <= timedelta(hours=2 * limit):
            continue  # a known cooldown explains it; twice the limit does not
        ago = f"{quiet.total_seconds() / 3600:.0f} hours"
        what = f"last at {last[name]:%d %b %H:%M} UTC"
        out.append((f"silent-{name}", f"{name.capitalize()} has sent nothing for {ago} ({what})"
                    + (f"; cooling down until {cooling:%H:%M} UTC" if cooling else "") + "."))
    return out


def facebook_plan(rows, t):
    """The Page under its daily minimum (facebook_daily_min, counted from midnight UTC) FACEBOOK_DUE_HOURS after
    each of facebook_floor_hours, until the day ends; a known cooldown explains it."""
    # one post per floor hour, each FACEBOOK_DUE_HOURS after its hour (facebook_floor_hours [12, 17]: one by 16:00, two by 21:00)
    due_hours = [h + FACEBOOK_DUE_HOURS for h in desk.facebook_floor_hours()][:desk.CONFIG.get("facebook_daily_min", 0)]
    want = sum(1 for h in due_hours if t.hour >= h)
    if not want or _cooling("facebook"):
        return []
    due = due_hours[want - 1]
    if "facebook" not in last_sends(rows) or t - last_sends(rows)["facebook"] > timedelta(days=7):
        return []  # dead or off, not behind plan: the credential and error alarms own that case
    midnight = t.replace(hour=0, minute=0, second=0, microsecond=0)
    n = sum(1 for p in rows for name, slot in (p.get("platforms") or {}).items()
            if name == "facebook" and slot.get("id") and (_t(slot.get("at")) or midnight) > midnight)
    if n >= want:
        return []
    return [("silent-facebook", f"Facebook has sent {n} of its {want} posts today (due by {due:02d}:00 UTC).")]


def _planned_slots(t, fb=False):
    """Today's planned story times (UTC, with the day's jitter), the way desk.scheduled_stories computes them. Slots
    that share a group build one story a day (a quiz, a feature), so a group counts once, at its latest time."""
    day, out, groups = f"{t:%Y-%m-%d}", [], {}
    for slot, (weekdays, _) in desk.STORY_SLOTS.items():
        at = desk.CONFIG["story_hours"].get(slot)
        if not at or t.weekday() not in weekdays or (slot in desk.FB_ONLY_SLOTS and not fb):
            continue
        start = t.replace(hour=int(at[:2]), minute=int(at[3:]), second=0, microsecond=0)
        start += timedelta(minutes=desk.jitter(f"{day}-{slot}", desk.CONFIG.get("story_jitter_minutes", 0)))
        group = desk.QUIZ_SLOTS if slot in desk.QUIZ_SLOTS else desk.FEATURE_SLOTS if slot in desk.FEATURE_SLOTS else None
        if group:
            groups[group] = max(start, groups.get(group, start))
        else:
            out.append(start)
    return out + list(groups.values())


def silent_stories(rows, t):
    """A planned story slot is past its time plus a grace period and no story has gone out since it, for Instagram and
    for the Page apart. The timetable differs by weekday (the follow story is Saturday only), so a fixed gap cannot tell
    a planned 4 h pause from a loss. At night the day just ended is judged as at its close, so a miss stays named."""
    if STORY_FROM <= t.hour < DAY[1] + 1:
        ref = t
    else:  # before 09:00 the day that ended is yesterday's; from 23:00 it is today's
        day = t if t.hour >= DAY[1] + 1 else t - timedelta(days=1)
        ref = day.replace(hour=DAY[1] + 1, minute=0, second=0, microsecond=0)
    sends = last_sends(rows)
    grace = timedelta(minutes=_cfg().get("story_grace_minutes", STORY_GRACE_MINUTES))
    cooling = desk.cooldown_until()
    out = []
    for key, fb, app in (("ig-stories", False, "Instagram"), ("fb-stories", True, "the Page")):
        if fb and not desk.fb_stories_on():
            continue
        last = sends.get(key)
        if last is None or t - last > timedelta(days=7):
            continue  # a desk that never made a story, or stopped on purpose a week ago, has not just lost one
        if key == "ig-stories" and cooling:
            continue  # Instagram cooling down: its stories expire by design, and the cooldown is reported
        if not any(last < start and start + grace <= ref for start in _planned_slots(ref, fb)):
            continue
        gap = t - last
        out.append((f"silent-{key}", f"No story went out on {app} for {gap.total_seconds() / 3600:.0f} hours (last "
                    + f"{last:%d %b %H:%M} UTC)."))
    return out


def silent_shorts(t, state=None):
    """growth.shorts is on and it is past SHORT_BY_HOUR with no Short attempted today."""
    if not desk.growth("shorts") or t.hour < _cfg().get("short_by_hour", SHORT_BY_HOUR):
        return []
    st = state if state is not None else desk._load(desk.STATE / "shorts.json", {})
    day = f"{t:%Y-%m-%d}"
    at = [v.get("at") or "" for v in (st.get("attempted") or {}).values()]
    if any(a.startswith(day) for a in at):
        return []
    if not any((_t(a) or t - timedelta(days=99)) > t - timedelta(days=7) for a in at):
        return []  # nothing uploaded this week: switched off or never connected, not a day that went quiet
    why = st.get("build_error") if st.get("build_date") == day else ""
    return [("silent-shorts", f"No YouTube Short has been uploaded today (it is {t:%H:%M} UTC)"
             + (f"; last build error: {re.sub(r'[^ -~]', '', str(why))[:120]}" if why else "") + ".")]


def newsletter_missed(t):
    """A weekday's email not sent by NEWSLETTER_BY (state/newsletter.json carries the date it went for), named until
    08:00 the next day. newsletter.yml ran on a cron GitHub almost never fires for this repository."""
    if not desk.growth("newsletter"):
        return []
    day = t if (t.hour, t.minute) >= NEWSLETTER_BY else t - timedelta(days=1) if t.hour < DAY[0] else None
    if day is None or day.weekday() > 4:
        return []
    got = desk._load(desk.STATE / "newsletter.json", {})
    mine = got.get("date") == f"{day:%Y-%m-%d}"
    if mine and got.get("quiet"):
        return []  # a quiet day with fewer stories than an email needs (newsletter.MIN_STORIES)
    if mine and got.get("id") and not got.get("error"):
        st = got.get("status") or ""
        if st in ("sent", "imported"):
            return []
        # created but not read back as sent: Buttondown says "within a few minutes", so an hour of pending is a problem
        at = _t(got.get("at")) or t
        if st in ("about_to_send", "scheduled", "in_flight", "throttled", "resending", "") and t - at < timedelta(minutes=NEWSLETTER_PENDING_MIN):
            return []
        return [("newsletter-unconfirmed", f"The newsletter for {day:%a %d %b} was created at {at:%H:%M} UTC but Buttondown does not report it sent "
                                           f"(status {st or 'unknown'}): check the archive and state/newsletter.json.")]
    why = f"; last error: {str(got['error'])[:120]}" if mine and got.get("error") else ""
    if mine and got.get("attempted") and not why:
        # the state is written before the call: a run killed mid-call may have sent it, and a resend is the worse mistake
        why = f"; a send was attempted at {got['attempted'][11:16]} UTC and no answer was recorded: check Buttondown before sending"
    return [("newsletter-missed", f"The newsletter for {day:%a %d %b} was not sent by {NEWSLETTER_BY[0]}:{NEWSLETTER_BY[1]:02d} UTC{why}.")]


def norm(headline):
    return re.sub(r"[^a-z0-9]+", " ", (headline or "").lower()).strip()


def duplicates(rows, t):
    """[(key, message)] for one headline sent twice to one platform inside DUP_HOURS: the duplicate check let it by."""
    cut = t - timedelta(hours=DUP_HOURS)
    seen, out = {}, []
    for p in rows:
        if p.get("kind") not in FEED_KINDS or p.get("kind") == "data" or not p.get("headlines"):
            continue
        head = norm(p["headlines"][0])
        if not head:
            continue
        sent = {n: s.get("at") for n, s in (p.get("platforms") or {}).items() if s.get("id")}
        if p.get("status") == "published" and p.get("media_id", True):
            sent["instagram"] = p.get("published")
        for name, at in sent.items():
            when = _t(at)
            if not when or when < cut:
                continue
            key = (name, head)
            if key in seen and seen[key] != p["id"]:
                out.append((f"dup-{name}", f"{name.capitalize()} got the same headline twice ({seen[key]} and {p['id']}): "
                            f"{p['headlines'][0][:70]!r}."))
            seen[key] = p["id"]
    return list({k: (k, m) for k, m in out}.values())


def token_dates(today=None):
    """[(key, message)] for a recorded token expiry (desk.json token_expiry) inside EXPIRY_WARN_DAYS, expired included."""
    today = today or desk.now().date()
    out = []
    for name, day in (desk.CONFIG.get("token_expiry") or {}).items():
        if day == "never":  # Meta's debug_token reported no end (tokens.instagram)
            continue
        if day == "unknown":  # tokens.instagram: Meta would not say (the token cannot inspect itself)
            out.append((f"token-{name}", f"The {name} token's end is unknown: Meta's debug_token needs an app token for it. "
                        "Store IG_APP_ID and IG_APP_SECRET as secrets (token-refresh.yml then records the date), or put the "
                        f"date in desk.json token_expiry.{name} by hand."))
            continue
        try:
            left = (desk.datetime.fromisoformat(day).date() - today).days
        except ValueError:
            out.append((f"token-{name}", f"The {name} token expiry date {day!r} in desk.json is not a date."))
            continue
        if left <= EXPIRY_WARN_DAYS:
            out.append((f"token-{name}", f"The {name} token {'expired ' + day if left < 0 else 'expires ' + day + f' ({left} days)'}. "
                        f"The daily token-refresh run did not renew it, or cannot. Make a new long-lived token, store it with `gh secret set`, and update token_expiry in desk.json."))
    return out


def meta_blocked(t):
    """[(key, message)] while the Meta app block pause runs (aidaily/metaguard.py): every Meta call is stopped, so Instagram,
    Facebook and Threads are silent by design, and the line says why instead of leaving the silence alarms to guess."""
    from . import metaguard
    until = metaguard.blocked_until()
    if not until:
        return []
    got = desk._load(desk.STATE / metaguard.BLOCK_FILE, {})
    return [("meta-blocked", f"Meta blocked the app (API access blocked, subcode {got.get('subcode', 5258005)}) at {got.get('set', '?')}: "
             f"no Instagram, Facebook or Threads call is made until {until:%d %b %H:%M} UTC ({got.get('blocks', 1)} block(s) so far). "
             "Open the app's Dashboard alerts and Account Status; send the fbtrace_id of a failed call to Meta developer support.")]


def withdrawn_live(rows, shorts=None):
    """[(key, message)] for a withdrawn article that is still up somewhere. Two kinds: a correction that withdraws it
    (corrections.json: "retracted", every platform) and a social takedown (`aidaily withdraw`: "withdrawn", the site
    article stays, Instagram is archived by the owner in the app). A copy is cleared by "removed" on its slot."""
    out = []
    shorts = (shorts or {}).get("attempted") or {}
    for p in rows:
        if not (p.get("retracted") or p.get("withdrawn")):
            continue
        where = [n for n, s in (p.get("platforms") or {}).items() if s.get("id") and not s.get("removed")]
        if p.get("retracted") and p.get("status_was") == "published" and p.get("media_id") and not p.get("removed"):
            where.append("instagram")
        short = shorts.get(p["id"]) or {}
        if short.get("video_id") and not short.get("removed"):
            where.append("youtube")
        if where:
            out.append((f"withdrawn-{p['id']}", f"Withdrawn article {p['id']} is still up on {', '.join(where)}: take it down there "
                        "(`aidaily withdraw` does the mirrored platforms, YouTube Studio the Short, the app Instagram), "
                        "then set \"removed\" on its slot."))
    return out


def _story_waited(rows, start):
    """True when a story at or above the Instagram floor was unsent and allowed on social in the 12 hours before the slot. The floor
    (instagram_min_score) is hard: a slot with nothing at it is empty by design, not missed."""
    cut = start - timedelta(hours=desk.CONFIG.get("max_publish_age_hours", 12))
    floor = desk.ig_floor()
    for p in rows:
        if p.get("kind") or (p.get("score") or 0) < floor or p.get("status") not in ("web", "queued", "held") or not p.get("headlines"):
            continue
        born = desk._stamp(p.get("created", ""))
        if born and cut <= born <= start and desk.social_allowed(p):
            return True
    return False


def missed_feed_slots(rows, t):
    """[(key, message)] when one of today's Instagram feed slots passed its grace with no feed post in it. Not named while
    the desk is paused or cooling down, or once the day's instagram_feed_daily_max is used."""
    hours = sorted((desk.CONFIG.get("platform_slots_utc") or {}).get("instagram") or [])
    if not hours or desk.paused() or desk.cooldown_until():
        return []
    day = t.replace(hour=0, minute=0, second=0, microsecond=0)
    feed = [at for p in rows if p.get("kind") in (None, "", "data") and p.get("status") == "published"
            and p.get("media_id", True) for at in [desk._stamp(p.get("published", ""))] if at]
    # no feed post for a week: Instagram is off or dead, which the credential and error alarms own (as silent_platforms)
    if not any(at > t - timedelta(days=7) for at in feed):
        return []
    sent = [at for at in feed if at >= day]
    if len(sent) >= desk.CONFIG.get("instagram_feed_daily_max", 99):
        return []
    missed = []
    for i, h in enumerate(hours):
        start = day + timedelta(hours=h)
        if t < start + timedelta(minutes=FEED_SLOT_GRACE_MINUTES):
            break
        end = day + timedelta(hours=hours[i + 1]) if i + 1 < len(hours) else day + timedelta(days=1)
        if not any(start <= at < end for at in sent) and _story_waited(rows, start):
            missed.append(f"{h:02d}:00")
    if not missed:
        return []
    return [("missed-instagram-slot", f"Instagram feed slot{'s' if len(missed) > 1 else ''} {', '.join(missed)} UTC "
             f"passed with no feed post.")]


BIG_DROP_HOURS = 6  # a dropped big story is named for this long after its last drop, unless its event is out by then


def big_story_dropped(rows, t):
    """[(key, message)] for the big stories the pick dropped (desk._note_big_drops) whose event no post of ours carries.
    A post on the same event (published, queued or on the site) clears it: the tributes, or the story under another
    headline. Section is not compared: the same event is filed under Business by one newsroom and Markets by another."""
    got = desk._load(desk.STATE / "big-drops.json", {})
    cut = (t - timedelta(hours=BIG_DROP_HOURS)).isoformat()
    since = (t - timedelta(hours=36)).isoformat()
    ours = [desk.event_entities({"headline": p["headlines"][0]}, p) for p in rows
            if p.get("status") in ("published", "queued", "web") and not p.get("kind") and p.get("headlines")
            and (p.get("created") or "") > since]
    missed = []
    for r in sorted(got.values(), key=lambda r: (-(r.get("newsrooms") or 0), -(r.get("score") or 0))):
        if r.get("at", "") < cut or not r.get("headline"):
            continue
        mine = desk.event_entities({"headline": r["headline"]}, r)
        if any(len((mine & e) - desk.MEGA_ENTITIES) >= 1 or len(mine & e & desk.MEGA_ENTITIES) >= 2 for e in ours):
            continue
        if any(len((mine & desk.event_entities({"headline": h}, {})) - desk.MEGA_ENTITIES) >= 1 for h, _ in missed):
            continue  # one line per event: thirteen runs dropped thirteen headlines of one death
        missed.append((r["headline"], f"{r.get('newsrooms') or 0} newsrooms, dropped as: {r.get('why')}"))
    if not missed:
        return []
    return [("big-story-dropped", "Big story dropped and nothing on it is out: "
             + "; ".join(f"{h[:90]} ({why})" for h, why in missed[:3]) + (f"; and {len(missed) - 3} more" if len(missed) > 3 else "") + ".")]


def instagram_insights_refused(t):
    """[(key, message)], one line, while Instagram insights stay refused: state/insights/checkpoints.json keeps "refused"
    from the first Meta permission answer (#10) until a read succeeds, so the line stands until the token is re-issued.
    Before this the refusal was 11-40 error lines a day in the tables and no alarm: 0 of 92 posts had an Instagram
    reach number on 2 Dec 2026 and nobody was told the channel with the most followers was unmeasured. The key starts
    with "token-" so the fixer (fixer.HUMAN_ONLY) never sends a permission to grant to the model."""
    if not desk.CONFIG.get("instagram_insights_alarm", False):
        return []  # owner, 8 Dec 2026: Instagram insights are not needed; the refusal stays in checkpoints.json, no line in the health check
    got = (desk._load(desk.STATE / "insights" / "checkpoints.json", {}).get("refused") or {})
    since = desk._stamp(got.get("at", ""))
    if not got:
        return []
    from .instagram import HOST
    scope = "instagram_manage_insights" if "graph.facebook.com" in HOST else "instagram_business_manage_insights"
    when = f" since {since:%-d %b %H:%M} UTC" if since else ""
    return [("token-instagram-insights", f"Instagram insights are refused{when} (a Meta permission error): IG_TOKEN needs {scope} on a professional "
             "account. Until it is re-issued the desk records no Instagram reach, saves or shares, and no format decision has Instagram data.")]


BIG_WEB_MINUTES = 30  # two publish runs and a spacing gap


def big_web_only(rows, t):
    """[(key, message)] for a big story (bigstory.is_big) that is on the website and on no channel after BIG_WEB_MINUTES."""
    cut, since = (t - timedelta(minutes=BIG_WEB_MINUTES)).isoformat(), (t - timedelta(hours=24)).isoformat()

    def sent(p):
        return bool(p.get("media_id") or any((s or {}).get("id") for s in (p.get("platforms") or {}).values()))

    out = [p for p in rows if p.get("status") == "web" and p.get("headlines") and since < (p.get("created") or "") < cut
           and bigstory.is_big(p) and not sent(p)]
    gone = [p for p in rows if sent(p) and not p.get("kind") and p.get("headlines")]
    out = [p for p in out if not any(set(p.get("urls") or []) & set(q.get("urls") or []) for q in gone)]
    if not out:
        return []
    return [("big-story-web-only", "A big story is on the website and on no channel: "
             + "; ".join(f"{p['id']} ({p.get('score'):.1f}) {p['headlines'][0][:70]!r}: "
                         f"{'; '.join(desk.social_blocks(p)) or p.get('web_reason') or 'no send yet'}"[:220] for p in out[:3]) + ".")]


HELD_STRONG_MINUTES = 70  # two daily runs (they start at :06 and :36)


def strong_held(rows, t):
    """[(key, message)] for a strong story (desk.strong_post: a score of 9 or more, or three newsrooms) that has stayed held for more than two runs with no post on the
    same story out. A story this big is the site's lead: the Tesla/SpaceX merger (10.5), the Nidal Hasan execution ruling (11.9) and
    the Tata Sons listing plan (9.6) sat held for 30 to 40 hours on 2 Dec 2026 and nothing said so. The hold's own reasons are in
    the message, so the person reading it knows whether a gate or a text is at fault."""
    cut, since = (t - timedelta(minutes=HELD_STRONG_MINUTES)).isoformat(), (t - timedelta(hours=48)).isoformat()
    out = [p for p in rows if p.get("status") == "held" and not p.get("kind") and p.get("headlines")
           and desk.strong_post(p) and since < (p.get("created") or "") < cut]
    live = [p for p in rows if p.get("status") in ("queued", "published", "web") and not p.get("kind") and p.get("headlines")]

    def carried(p):
        me = {"url": (p.get("urls") or [""])[0], "links": p.get("urls") or [], "headline": p["headlines"][0], "created": p.get("created")}
        return any(set(p.get("urls") or []) & set(q.get("urls") or [])
                   or desk.same_story(me, {"url": (q.get("urls") or [""])[0], "links": q.get("urls") or [], "headline": q["headlines"][0],
                                           "created": q.get("created")}) for q in live)
    out = sorted((p for p in out if not carried(p)), key=lambda p: -(p.get("score") or 0))
    if not out:
        return []
    return [("strong-story-held", f"{len(out)} strong stor{'y is' if len(out) == 1 else 'ies are'} held and nothing on the story is out: "
             + "; ".join(f"{p['id']} ({p.get('score'):.1f}) {p['headlines'][0][:70]!r}: {'; '.join(str(x) for x in p.get('held') or [])[:140]}" for p in out[:3])
             + (f"; and {len(out) - 3} more" if len(out) > 3 else "") + ".")]


def step_failures(t):
    """A publish-path step that raised and has not run clean since (desk.step / desk.record_failure write
    state/step-failures.json). One alarm per step, named, so a failed slot fill or recovery is no longer only a line in a
    run log (2 Dec 2026, 18 handlers printed and went on). It lapses STEP_ALARM_HOURS after the last failure."""
    try:
        got = desk._load(desk.STATE / desk.STEP_FAILURES, {})
    except (OSError, ValueError):
        return []
    steps = got.get("steps") if isinstance(got, dict) else None
    out = []
    for name, rec in sorted((steps or {}).items()):
        if not isinstance(rec, dict):
            continue
        at = _t(rec.get("at"))
        if not at or not desk._open(rec) or t - at > timedelta(hours=desk.STEP_ALARM_HOURS):
            continue
        n = rec.get("count") or 1
        out.append((f"step-{re.sub(r'[^a-z0-9]+', '-', name.lower()).strip('-')}",
                    f"The step '{name}' failed in {n} run{'s' if n != 1 else ''} in a row, last at {at:%Y-%m-%d %H:%M} UTC: "
                    f"{rec.get('error_class') or 'error'}: {(rec.get('message') or '')[:160]}. Trace: state/step-failures.json."))
    return out


def live_verify(rows, t):
    """What the post-publish live check found (liveverify.py): a copy on a platform that is not what the desk rendered. Never raises."""
    try:
        from . import liveverify
        return liveverify.alarms(rows, t)
    except Exception as e:  # noqa: BLE001  an alarm source that breaks must not silence the others
        return [("live-verify-broken", f"The live check's alarm read failed: {type(e).__name__}: {str(e)[:120]}")]


def photo_eye_alarms(t):
    """The picture check that cannot see (photoeye.alarms). Never raises."""
    try:
        from . import photoeye
        return photoeye.alarms(t)
    except Exception as e:  # noqa: BLE001
        print(f"photo eye alarms not read: {str(e)[:120]}")
        return []


def qa_alarms(rows, t):
    """The QA gate's two alarms (qa.alarms): posts it kept off social, and a judge that cannot run. Never raises."""
    try:
        from . import qa
        return qa.alarms(rows, t)
    except Exception:  # noqa: BLE001  an extra alarm never costs the others
        return []


def problems(t=None, rows=None):
    """Every silence alarm now: [(key, message)]."""
    t = t or desk.now()
    rows = rows if rows is not None else [p for p, _ in desk.posts()]
    return (silent_platforms(rows, t) + missed_feed_slots(rows, t) + big_story_dropped(rows, t) + strong_held(rows, t) + big_web_only(rows, t) + silent_stories(rows, t) + silent_shorts(t) + newsletter_missed(t) + instagram_insights_refused(t) + duplicates(rows, t) + token_dates(t.date()) + selfrun.problems(t) + meta_blocked(t)
            + withdrawn_live(rows, desk._load(desk.STATE / "shorts.json", {})) + step_failures(t) + live_verify(rows, t) + qa_alarms(rows, t) + photo_eye_alarms(t))
