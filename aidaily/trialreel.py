"""Instagram Trial Reels: one voiced Reel per tick of the day, shown to non-followers first (growth.trial_reels).

Every Short that goes to YouTube is also posted as a trial Reel, first in line and counted in the day's number. A trial Reel is the same video as the YouTube Short of its story (autoshort.py: full-bleed pictures, the voice, captions), built once and posted
to both: when the Short lane has built a story's video the trial lane posts that file, and the other way round (autoshort.shared). The lane
posts with trial_params graduation_strategy SS_PERFORMANCE while Meta accepts it (st["mode"] "trial"). Meta refused it on this account on 8 Dec 2026
("Application does not have permission for this action"; trial Reels need roughly 200 followers and the account has about 18): the lane then posts the
same videos as normal Reels (mode "normal") on the same ramp, spacing and Meta guards, logs the refusal once, says so in the health line ("trial
unavailable, posting normal Reels"), and probes trial_params again once a week (PROBE_DAYS) with one Reel; when it is accepted the lane is back in
trial mode by itself.

Limits: the daily number ramps from 2 up to growth.trial_reels_per_day (8): +1 after each clean day, back to 2 on any Meta error (ramp_level); spread
over UTC 06-23 with at least 90 minutes between two; never more than 240 in a calendar month (the figure is unconfirmed by Meta, the ramp is the brake). Counted from state, from the attempt (written before the call, like every send here).

Stages, so the workflow can push the video to the media branch between build and send (the daily reel's shape):
  due()    the switch is on, a slot is open, the month has room, the account is not marked refused
  build()  the next story's video into media/<id>/reel.mp4; a story whose build fails is set aside for 24 h and the next is tried
  send()   publish from the media branch's public URL; record it; read views and reach of the earlier ones

State: state/trial-reels.json {"reels": [{id, post, built, attempted, published, media_id, permalink, narrated, graduated: null, metrics}],
"pending", "set_aside": {post: at}, "refused", "build_failures"}.
"""
import re
import shutil
from datetime import datetime, timedelta
from pathlib import Path

from . import bigstory, desk
from . import qa, videogate

STRATEGY = "SS_PERFORMANCE"
MONTH_CAP = 240  # the monthly cap checked here (no official Meta source found for it; the ramp below is the real brake)
START_PER_DAY = 2
# UTC hours the lane posts in: 06:00 to 19:00 in New York in winter. From 06:00 UTC, the start until 28 Dec 2026, 24 of
# 62 Reels in 14 days went up before 11:00 UTC, while the US was asleep.
WINDOW = (11, 24)
MIN_GAP_MINUTES = 90
PROBE_DAYS = 7  # in normal mode, one Reel a week is tried as a trial again
MAX_BUILD_TRIES = 3  # stories tried in one tick
MAX_FAILED_TICKS = 6  # builds that failed all their tries in a day before the lane rests until tomorrow
SET_ASIDE_HOURS = 24
FRESH_HOURS = 18  # candidates were published within this long
INSIGHT_EVERY_HOURS = 6
INSIGHT_DAYS = 7
INSIGHT_PER_TICK = 4


def cfg(name, default):
    return desk.CONFIG.get("growth", {}).get(name, default)


def _state():
    st = desk._load(desk.STATE / "trial-reels.json", {})
    st.setdefault("reels", [])
    return st


def _save(st):
    desk._save(desk.STATE / "trial-reels.json", st)


def _t(s):
    return datetime.fromisoformat(s) if s else None


def ceiling():
    """growth.trial_reels_per_day: the most trial Reels a day (default 8)."""
    return max(1, min(int(cfg("trial_reels_per_day", 8)), 24))


def start_level():
    return min(int(cfg("trial_reels_start", START_PER_DAY)), ceiling())


def ramp_level(st, now):
    """Trial Reels allowed today. No official Meta source gives the limit (the account was also API-blocked 3-8 Dec 2026), so the lane starts at
    START_PER_DAY and adds one a day after each clean day (at least one trial Reel posted that day and no Meta error), up to the ceiling. Any Meta
    error (a refused trial, a failed post, an Instagram cooldown) resets it to the start. Kept in st["ramp"] = {level, day, error_days}."""
    r = st.setdefault("ramp", {"level": start_level(), "day": f"{now:%Y-%m-%d}", "error_days": []})
    today = f"{now:%Y-%m-%d}"
    d = datetime.fromisoformat(r["day"]).date()
    while d.isoformat() < today:  # the days that have ended since the level was last set
        day = d.isoformat()
        if day in r["error_days"]:
            r["level"] = start_level()
        elif any((x.get("attempted") or "").startswith(day) and not x.get("error") for x in st["reels"]):
            r["level"] = min(int(r["level"]) + 1, ceiling())
        d += timedelta(days=1)
    r["day"] = today
    r["error_days"] = [x for x in r["error_days"] if x >= f"{now - timedelta(days=10):%Y-%m-%d}"]
    # never under the start: a level stored before the start was raised (2 to 4 on 11 Dec 2026, one Reel for every Short) keeps it
    return min(max(int(r["level"]), start_level()), ceiling())


def mark_error(st, now, why=""):
    """A Meta error: today is not clean, and the level goes back to the start at once."""
    r = st.setdefault("ramp", {"level": start_level(), "day": f"{now:%Y-%m-%d}", "error_days": []})
    today = f"{now:%Y-%m-%d}"
    if today not in r["error_days"]:
        r["error_days"].append(today)
    r["level"], r["reset_at"], r["reset_why"] = start_level(), now.isoformat(timespec="seconds"), why[:160]


def per_day(st=None, now=None):
    return ramp_level(st if st is not None else _state(), now or desk.now())


def taken_ids():
    """Stories the Reel lane has posted or is posting: one story, one Instagram format, so the feed skips these."""
    st = _state()
    return {r["post"] for r in st["reels"] if r.get("attempted")} | ({st["pending"]["post"]} if st.get("pending") else set())


def on_ig_feed(p):
    """The story went to the Instagram feed, or waits in its queue: the Reel lane leaves it alone (a Short on YouTube is still fine)."""
    return (p.get("status") == "published" and bool(p.get("media_id"))) or (p.get("status") == "queued" and p.get("tier", "instagram") == "instagram")


def count_today(st, now):
    return sum(1 for r in st["reels"] if (r.get("attempted") or "").startswith(f"{now:%Y-%m-%d}"))


def count_month(st, now):
    return sum(1 for r in st["reels"] if (r.get("attempted") or "").startswith(f"{now:%Y-%m}"))


def slot_open(st, now):
    """The k-th Reel of the day is not before the k-th of per_day even slots across the window, and two are never closer than MIN_GAP_MINUTES."""
    n, k = per_day(st, now), count_today(st, now)
    if n <= 0 or k >= n:
        return False, "today's trial Reels are done"
    start = now.replace(hour=WINDOW[0], minute=0, second=0, microsecond=0)
    slot = start + timedelta(hours=(WINDOW[1] - WINDOW[0]) * k / n)
    if now < slot:
        return False, f"next slot {slot:%H:%M} UTC"
    last = max((_t(r["attempted"]) for r in st["reels"] if r.get("attempted")), default=None)
    if last and now - last < timedelta(minutes=MIN_GAP_MINUTES):
        return False, f"spacing, next after {last + timedelta(minutes=MIN_GAP_MINUTES):%H:%M} UTC"
    return True, ""


def due(now=None):
    """(True, "") when a trial Reel should be built now, else (False, why)."""
    now = now or desk.now()
    if not desk.growth("trial_reels"):
        return False, "switch off"
    if desk.paused():
        return False, "paused"
    st = _state()
    if st.get("pending") and not st["pending"].get("attempted"):
        return True, ""  # a built Reel waits for its send
    if not (WINDOW[0] <= now.hour < WINDOW[1]):
        return False, "outside the posting hours"
    if desk.cooldown_until():
        if f"{now:%Y-%m-%d}" not in (st.get("ramp") or {}).get("error_days", []):
            mark_error(st, now, "Instagram cooldown")  # an Instagram block is a Meta error: the ramp starts over
            _save(st)
        return False, "Instagram cooldown"
    from . import metaguard
    if metaguard.blocked_until():
        return False, "Meta block"
    if metaguard.ig_over_cap():
        return False, "Instagram API publish cap"
    if count_month(st, now) >= min(MONTH_CAP, int(cfg("trial_reels_per_month", MONTH_CAP))):
        return False, "month's trial Reel limit reached"
    f = st.get("failed_ticks") or {}
    if f.get("day") == f"{now:%Y-%m-%d}" and f.get("n", 0) >= MAX_FAILED_TICKS:
        return False, "builds failed repeatedly today"
    ok, why = slot_open(st, now)
    if not ok:
        return False, why
    return True, ""


def candidates(st, now):
    """Stories for the next Reel, in order. First every story whose video went to YouTube as a Short and is not yet a trial Reel (the owner's rule,
    8 Dec 2026: every Short is also a trial Reel, the same mp4; these take slots of the day's count before any new video is built). Then new
    stories: published on the feed within FRESH_HOURS, social-eligible, not Sport, best score first. None repeats a story that had its trial Reel,
    or one set aside in the last 24 h."""
    from . import autoshort, shorts, videodesk
    used = {r["post"] for r in st["reels"] if r.get("attempted")}   # one Reel a story, ever: with a 24 h rule one went out on three days (24 to 26 Dec 2026)
    aside = {p for p, at in (st.get("set_aside") or {}).items() if now - _t(at) < timedelta(hours=SET_ASIDE_HOURS)}
    by_id = {p["id"]: p for p, _ in desk.posts() if not autoshort.refused(p["id"])}
    first = [by_id[i] for i in autoshort.uploaded_shorts() if i in by_id and i not in used and i not in aside and by_id[i].get("headlines")
             and not on_ig_feed(by_id[i])]
    out = list(first)
    rest = []
    for p in by_id.values():
        # a story the video desk holds footage of needs no photo (the clip is its picture) and stays fresh as long as the clip does, as in
        # shorts.candidates (15 Dec 2026: the Reel lane left out the EU sanctions story while the desk held its EU Audiovisual Service footage)
        on_desk = bool(videodesk.pick(p))
        if p in first or p.get("status") not in ("published", "web") or p.get("kind") in desk.NO_CROSSPOST or not p.get("headlines"):
            continue
        if not desk.video_allowed(p) and not ((on_desk or bigstory.has_place(p)) and shorts._only_no_visual(p)):
            if on_desk:
                print(f"trial: {p['id']} has its own clip but is no candidate: not allowed on video: " + "; ".join(desk.social_blocks(p))[:160])
            continue
        if p.get("topic") == "Sport" or p["id"] in used or p["id"] in aside or on_ig_feed(p):
            if on_desk:
                print(f"trial: {p['id']} has its own clip but is no candidate: a Reel of it went out or was set aside, or it is Sport or on the feed")
            continue
        pub = _t(p.get("published") or "")
        if not pub or now - pub > timedelta(hours=max(FRESH_HOURS, videodesk.WINDOW_HOURS) if on_desk else FRESH_HOURS):
            if on_desk:
                print(f"trial: {p['id']} has its own clip but is no candidate: published {p.get('published')}, older than the window")
            continue
        rest.append(p)
    rest.sort(key=lambda p: (bool(autoshort.shared(p["id"])), p.get("score") or 0, p.get("published", "")), reverse=True)
    # footage first (Kerem, 13 Dec 2026): a story with footage of its own event goes ahead of the Shorts still waiting for their Reel, which
    # otherwise keep their place ahead of new stories (the owner's rule of 8 Dec 2026)
    def moving(p):
        have = autoshort.shared(p["id"])
        return autoshort.footage_known(p["id"]) or bool(have and autoshort.footage_seconds(have[1]))
    order = [p for p in out + rest if moving(p)] + [p for p in out if not moving(p)] + [p for p in rest if not moving(p)]
    return sorted(order, key=lambda p: not bigstory.has_place(p))


def caption_for(post):
    """The feed post's own caption through the desk's rules (no #news, the AI line last, the lint)."""
    from . import captionlint
    cap = post.get("caption") or post["headlines"][0]
    for line in captionlint.ask_lines(cap):  # a closing ask that is not this story's own is cut, not a reason to drop the story
        if not captionlint.ask_ok(post, line):
            cap = re.sub(r"\n*" + re.escape(line) + r"\n*", "\n\n", cap, count=1)
    cap = desk.with_ai_line(desk.drop_news_tag(cap.strip()))
    late = captionlint.problems(dict(post, caption=cap))
    if late:
        raise ValueError("caption lint: " + "; ".join(late))
    return cap


def with_credits(cap, info):
    """The caption with the credit of every picture in the video and, for a voiced one, that the voice is AI: the video draws neither."""
    line = desk.photo_line({}, info.get("credits") or [c for c in (info.get("credit") or "").split(" | ") if c])
    line = " ".join(x for x in (line, "Voice: AI." if info.get("narrated") else "") if x)
    return desk.with_ai_line(desk.with_photo_line(cap, line)) if line else cap


def build(now=None, out=None, post=None, narrate=None):
    """Build the next story's video into media/<id>/reel.mp4 (or `out`) and record it as pending. Returns the pending record or None.
    `post` (a post dict) builds that story instead of picking one: the local samples."""
    from . import autoshort, entities, narration
    now = now or desk.now()
    st = _state()
    if st.get("pending") and not st["pending"].get("attempted"):
        return st["pending"]
    if post is None:
        ok, why = due(now)
        if not ok:
            print(f"trial: not building ({why})")
            return None
    tried = [post] if post else narration.ready_first(candidates(st, now))[:MAX_BUILD_TRIES]
    if post is None:
        print("trial: next stories: " + ", ".join(f"{p['id']}{' (footage)' if autoshort.footage_known(p['id']) else ''}" for p in tried) if tried else "trial: no candidate")
    failed = False
    for p in tried:
        rid = f"{now:%Y-%m-%d-%H%M}-trial-{p['id']}"
        dest = Path(out) if out else desk.MEDIA / rid / "reel.mp4"
        try:
            cap = caption_for(p)
            have = autoshort.shared(p["id"])
            dest.parent.mkdir(parents=True, exist_ok=True)
            fresh = not have
            if have:
                shutil.copy(have[0], dest)
                info = dict(have[1])
                print(f"trial: {p['id']}: the Short's video is posted as the trial Reel")
            else:
                from . import shorts
                if post is None and shorts.time_left() < shorts.BUILD_SECONDS:
                    print(f"trial: {int(shorts.time_left())} s of the run left, no build is started; the next run makes it")
                    return None
                info = {}
                _, credit = autoshort.build(p, dest, info=info, narrate=narrate)
                info["credit"] = credit

            def rebuild(p=p, dest=dest):
                info2 = {}
                _, credit2 = autoshort.build(p, dest, info=info2, narrate=narrate)
                return dest, dict(info2, credit=credit2)
            # the file is looked at before it can be posted; a refused one is rebuilt once, then the story is set aside (the except below)
            _, checked = videogate.guard("trial", p["id"], dest, info, rebuild, record=not out and post is None)
            if checked is not info:
                info, fresh = checked, True
            # a Short's video had its look before upload; one built here has had none
            why = qa.judge_video(p, dest, cap) if fresh and post is None else ""
            if why:
                autoshort.refuse(p["id"], why)  # out of both lanes for a day
                raise ValueError(f"qa gate: {why}")
            if fresh and not out:
                autoshort.register(p["id"], f"{rid}/reel.mp4", info)
        except autoshort.NoVoice as e:
            if post is not None:
                raise
            print(f"trial: {p['id']} waits for its voice: {e}")   # not set aside: its narration is spoken within the hour
            continue
        except Exception as e:  # noqa: BLE001  one story failing never stops the lane: set aside, the next is tried
            if post is not None:
                raise
            if entities.unfinished(e):
                print(f"trial: {p['id']} waits: the picture lookups ran out of time")
                break
            failed = True
            st.setdefault("set_aside", {})[p["id"]] = now.isoformat(timespec="seconds")
            print(f"trial: {p['id']} set aside: {str(e)[-200:]}")
            continue
        cap = with_credits(cap, info)
        rec = {"id": rid, "post": p["id"], "built": now.isoformat(timespec="seconds"), "narrated": bool(info.get("narrated")), "voice": info.get("voice", ""), "voice_plan": info.get("voice_plan"), "caption": cap,
               "seconds": info.get("seconds"), "gate_info": {k: info[k] for k in videogate.INFO_KEYS if info.get(k) is not None},
               "footage": info.get("footage") or "", "footage_seconds": autoshort.footage_seconds(info)}
        if post is not None:  # a local sample leaves no state
            return rec
        st["pending"] = rec
        _save(st)
        print(f"trial: built {rid} ({'voiced' if rec['narrated'] else 'silent'})")
        return rec
    if not failed:
        # nothing to build (no candidate, or one waiting for its voice) is no failed build: counted, six empty ticks on 12 Dec
        # 2026 shut the lane for the rest of the day before any story with a picture had come in
        print(f"trial: nothing to build this tick ({len(tried)} waiting for a voice)" if tried else "trial: no candidate this tick")
        return None
    f = st.get("failed_ticks") or {}
    st["failed_ticks"] = {"day": f"{now:%Y-%m-%d}", "n": (f.get("n", 0) if f.get("day") == f"{now:%Y-%m-%d}" else 0) + 1}
    _save(st)
    print("trial: no story built this tick")
    return None


def mode(st=None):
    """"trial" while Meta accepts trial_params, "normal" after it refused them (until the weekly probe is accepted)."""
    return (st if st is not None else _state()).get("mode", "trial")


def probe_due(st, now):
    return mode(st) == "normal" and (not (st.get("trial_probe") or {}).get("next_at") or now >= _t(st["trial_probe"]["next_at"]))


def send(client=None, now=None):
    """Publish the pending Reel: as a trial Reel in trial mode, as a normal Reel in normal mode, and as a trial probe when the weekly probe is due.
    A refusal of trial_params comes at container creation, before anything is published, so the same video goes out at once as a normal Reel
    (one Reel, one count). Returns the media id or None. Only a failed container is tried once more (_reel)."""
    from .instagram import Client, TrialRefused
    now = now or desk.now()
    st = _state()
    rec = st.get("pending")
    if not desk.growth("trial_reels") or desk.paused() or not rec or rec.get("attempted"):
        print("trial: nothing to send")
        return None
    if desk.cooldown_until():
        print("trial: Instagram cooldown, not sent")
        return None
    local = desk.MEDIA / rec["id"] / "reel.mp4"
    if local.exists() and rec.get("gate_info"):  # the file as it stands now, just before it goes up
        why = videogate.check(local, rec["gate_info"])
        if why:
            print(f"videogate: trial {rec['post']}: refused at send, not posted: {'; '.join(why)[:300]}")
            st.setdefault("set_aside", {})[rec["post"]] = now.isoformat(timespec="seconds")
            st["pending"] = None
            _save(st)
            return None
    from . import shorts
    story = next((p for p, _ in desk.posts() if p.get("id") == rec.get("post")), None)
    newer = story and shorts.overtaken(story)  # the video may be hours old: a newer, bigger story can make it wrong
    if newer:
        print(f"trial: {rec['post']}: overtaken by {newer['id']}, not posted")
        st.setdefault("set_aside", {})[rec["post"]] = now.isoformat(timespec="seconds")
        st["pending"] = None
        _save(st)
        return None
    client = client or Client()
    rec["attempted"] = now.isoformat(timespec="seconds")
    st["reels"].append(rec)
    st["pending"] = None
    _save(st)  # on disk before the call: the month's count and the "never twice" both start here
    url = desk.video_url(rec["id"], "reel.mp4")
    # both voices (ElevenLabs and Curious) are synthetic, and since 2026-12-02 Meta keeps unlabeled realistic AI audio out of recommendations
    label = {"ai_generated": True} if desk.growth("meta_ai_label") and rec.get("narrated") else {}
    try:
        media = link = None
        if mode(st) == "trial" or probe_due(st, now):
            probing = mode(st) == "normal"
            try:
                media, link = _reel(client, url, rec["caption"], share_to_feed=True, trial=STRATEGY, trial_only=True, **label)
                rec.update(mode="trial", strategy=STRATEGY, graduated=None)
                if probing:
                    print("trial: Meta accepted trial_params again; the lane is back in trial mode")
                st["mode"] = "trial"
                st.pop("refused", None)
                st.pop("trial_probe", None)
            except TrialRefused as e:
                first = mode(st) != "normal"
                st["mode"] = "normal"
                st["refused"] = {"at": (st.get("refused") or {}).get("at") or now.isoformat(timespec="seconds"), "last": now.isoformat(timespec="seconds"),
                                 "why": str(e)[:300]}
                st["trial_probe"] = {"last": now.isoformat(timespec="seconds"), "next_at": (now + timedelta(days=PROBE_DAYS)).isoformat(timespec="seconds")}
                rec["trial_refused"] = str(e)[:200]
                if first:
                    print(f"trial: Meta refused trial_params ({str(e)[:160]}); trial unavailable, the lane posts normal Reels and tries trial again in {PROBE_DAYS} days")
                _save(st)
        if media is None:
            media, link = _reel(client, url, rec["caption"], share_to_feed=True, trial="", **label)
            rec["mode"] = "normal"
        refused = getattr(client, "ai_label_refused", "")
        if refused and isinstance(refused, str):
            rec["ai_label_error"] = refused
            print(f"trial: Meta refused the AI label, posted without it: {refused[:160]}")
    except Exception as e:  # noqa: BLE001
        desk.note_block(e)
        rec["error"] = str(e)[:300]
        mark_error(st, now, rec["error"])
        _save(st)
        print(f"trial: failed, not retried: {rec['error'][:200]}")
        return None
    rec.update(media_id=media, permalink=link, published=now.isoformat(timespec="seconds"))
    _save(st)
    print(f"trial: published {link} ({rec['mode']})")
    context_card(client, st, rec, now)
    refresh_insights(client, now)
    return media


CARD_HOURS = 20  # a story card lives 24 hours: one posted this recently is still up, and the Reel's card would show it twice


def _reel(client, *args, **kw):
    """client.reel, once more when Meta's video container failed: nothing was published, and the next container usually works."""
    from .instagram import IGError, VideoRejected
    try:
        return client.reel(*args, **kw)
    except IGError as e:
        if not (isinstance(e, VideoRejected) or re.match(r"container \S+: (?:ERROR|EXPIRED)", str(e))):
            raise
        print(f"trial: {str(e)[:120]}; tried once more")
        return client.reel(*args, **kw)


def context_card(client, st, rec, now):
    """After a Reel that plays the clip's own sound, the story's context card as an Instagram story (Kerem, 15 Dec 2026: the context goes
    beside the video, never over it). The card is the one the desk made for the story; it is not posted when the story's own card is still
    up, when Meta's daily count is near its stop, or when the story has none. Its own switch, growth.reel_context_card, off until Kerem turns
    it on: the desk's "stories" switch (a "New post" card after every feed post) is off by his decision of 8 Dec. Marked on disk before the
    call; a failure costs only the card."""
    if not (rec.get("gate_info") or {}).get("clip_audio") or not desk.growth("reel_context_card"):
        return None
    post = next((p for p, _ in desk.posts() if p.get("id") == rec["post"]), None)
    last = (post or {}).get("story_attempted") or ""
    why = ("the story has no card" if not post or not post.get("story")
           else "the story's own card is still up" if last and now - datetime.fromisoformat(last) < timedelta(hours=CARD_HOURS)
           else "Meta's daily count is near its stop" if desk._over_story_quota() else "")
    if why:
        rec["context_card"] = f"not posted: {why}"
        _save(st)
        print(f"trial: context card for {rec['post']} not posted: {why}")
        return None
    rec["context_card_attempted"] = now.isoformat(timespec="seconds")
    _save(st)
    try:
        rec["context_card"] = client.story(desk.media_url(post["id"], post["story"]))
        print(f"trial: context card for {rec['post']} posted as a story ({rec['context_card']})")
    except Exception as e:  # noqa: BLE001  the Reel is up; the card is extra
        desk.note_block(e)
        rec["context_card_error"] = str(e)[:300]
        print(f"trial: context card for {rec['post']} failed: {str(e)[:160]}")
    _save(st)
    return rec.get("context_card")


def refresh_insights(client, now=None, limit=INSIGHT_PER_TICK):
    """Views, reach, shares, saves, likes and comments of the lane's Reels from the Graph API, where it returns them. Meta shows a trial Reel's
    graduation only in the app, so `graduated` stays null (unknown); these numbers are what tells the working ones apart."""
    now = now or desk.now()
    st = _state()
    due_ = [r for r in st["reels"] if r.get("media_id") and now - _t(r["published"]) < timedelta(days=INSIGHT_DAYS)
            and now - _t(r["published"]) > timedelta(hours=1)
            and (not r.get("metrics_at") or now - _t(r["metrics_at"]) >= timedelta(hours=INSIGHT_EVERY_HOURS))]
    due_.sort(key=lambda r: r.get("metrics_at") or "")
    for r in due_[:limit]:
        try:
            got = client.media_insights(r["media_id"], metrics=("views", "reach", "shares", "saved", "likes", "comments"))
        except Exception as e:  # noqa: BLE001  numbers are an extra; the lane goes on
            print(f"trial: insights for {r['media_id']}: {str(e)[:120]}")
            continue
        r["metrics"] = {k: v for k, v in got.items() if k != "_errors"}
        r["metrics_at"] = now.isoformat(timespec="seconds")
    _save(st)
    return [r for r in due_[:limit]]


def health(now=None):
    """[(key, message)] for the health check: the account refusing trial Reels, Meta refusing the AI label, and the voice credits having run out (the lane then posts silent)."""
    now = now or desk.now()
    out = []
    st = _state()
    ref = st.get("refused")
    if mode(st) == "normal":
        nxt = (st.get("trial_probe") or {}).get("next_at", "")[:16]
        out.append(("trial-unavailable", f"Trial unavailable, posting normal Reels: Meta refused trial_params since {(ref or {}).get('at', '')[:16]} UTC "
                    f"({(ref or {}).get('why', '')[:100]}). Trial Reels need roughly 200 followers. The lane tries trial again on {nxt} UTC and returns to it when accepted."))
    unlabeled = [r for r in st["reels"] if r.get("ai_label_error") and r.get("attempted") and now - _t(r["attempted"]) < timedelta(hours=24)]
    if unlabeled:
        out.append(("ai-label-refused", f"Meta refused the AI label on {len(unlabeled)} voiced Reel(s) in 24 hours; they posted without it "
                    f"({unlabeled[-1]['ai_label_error'][:100]}). Unlabeled realistic AI audio is kept out of recommendations since 2026-12-02."))
    v = desk._load(desk.STATE / "voice.json", {})
    if v.get("exhausted_at") and now - _t(v["exhausted_at"]) < timedelta(hours=24):
        out.append(("voice-credits", "The ElevenLabs credits are used up or unreadable: Shorts and trial Reels are posting silent, with captions, "
                    "until the plan resets or is raised."))
    return out
