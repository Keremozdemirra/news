"""The daily BoardRead email, sent through Buttondown (newsletter "boardread") once per UTC weekday.

The stories are the day's brief: sitepages.brief_rows over the articles the site shows (quarantine and withdrawals
applied, sport left out), the same selection and order as boardread.news/brief/<day>/. Nothing here ranks anything.
The email is one plain intro line, a "By the numbers" block (official daily series, only those dated within two days of
the send, three at least or the block is left out), then the stories grouped Markets / Business / AI & Tech / World:
each is its cover headline linking to its article page, its dek (the one published sentence) and the newsrooms behind
it. The subject names the top two stories. Fewer than MIN_STORIES stories, or fewer whose page the live site serves,
and nothing is sent. Nothing is sent before SEND_FROM (17:25 UTC, the footer says 17:30) or on a weekend either: a
manual dispatch at 13:40 on 2026-12-01 sent the day's email four hours early.

Delivery is read back: Buttondown's status for the email is polled after the send, and a run that finds an earlier
email still pending reads its status first. state/newsletter.json then says sent or carries the error, and
liveness.newsletter_missed names a weekday with neither.

Switch: desk.json growth.newsletter. Without --send the email is printed and nothing else happens. The key is
BUTTONDOWN_API_KEY from the environment only. The day is written to state/newsletter.json before the call and
again after it, like the Telegram evening digest: a run that fails or is killed mid-call never sends a second time.
"""
import json
import os
import re
import time
import urllib.error
import urllib.request

from . import desk, outlets
from .feeds import CTX

STATE = desk.STATE / "newsletter.json"
MIN_STORIES = 5
MAX_STORIES = 8
SUBJECT_MAX = 120
POLLS = 12  # status reads after a send, 20 s apart: four minutes, inside the workflow's ten
SEND_FROM = (17, 25)  # UTC; the workflow's cron and the tick start at 17:30
# Buttondown's email statuses (docs.buttondown.com/api-emails-create, read 2026-12-02): about_to_send is queued and goes
# "within a few minutes"; in_flight, throttled and resending are being delivered; sent and imported are done. Anything
# else after a send (errored, deleted, paused, partially_sent, draft) is a failure to name.
PENDING = {"about_to_send", "scheduled", "in_flight", "throttled", "resending"}
SENT = {"sent", "imported"}
# the sections of the email, in order; each holds the site's topics it covers
SECTIONS = (("Markets", ("Markets", "Economy")), ("Business", ("Business", "Culture")),
            ("AI & Tech", ("AI", "Tech")), ("World", ("World", "Politics")))
# Docs read 2026-12-01: https://docs.buttondown.com/api-emails-create (POST /v1/emails, "Authorization: Token <key>",
# subject and body; body is markdown when it opens with the plaintext editor-mode comment; status "about_to_send" is
# "queued to send out to subscribers, and will be sent automatically within a few minutes"; on API version 2026-04-01
# or later that status "requires the X-Buttondown-Live-Dangerously header on first use per API key", error
# sending_requires_confirmation). A slug already in use is refused (slug_invalid), so the dated slug is a second
# guard against sending one day twice.
API = os.environ.get("BUTTONDOWN_API_HOST", "https://api.buttondown.com") + "/v1/emails"
SUBSCRIBERS_API = API.rsplit("/", 1)[0] + "/subscribers"
MODE = "<!-- buttondown-editor-mode: plaintext -->"
# Buttondown's referral link (docs.buttondown.com/subscriber-referrals, read 2026-12-02): the signup page with each
# subscriber's own code through the merge tag {{ subscriber.referral_code }}. The code is filled only once referrals are
# switched on under Buttondown Settings, General (an owner step); growth.newsletter_referral keeps the line out until then.
REFERRAL = "https://buttondown.com/boardread/?referral_code={{ subscriber.referral_code }}"


def stories(day):
    """The day's brief rows, as the site builds them: published, not withdrawn, past the content checks, not sport."""
    from . import site as S
    from . import sitepages
    withdrawn = {i for i, v in S.load_corrections().items() if any(c.get("withdrawn") for c in v)}
    passed, _ = S.quarantine([p for p in S.published() if p["id"] not in withdrawn])
    return sitepages.brief_rows([p for p in passed if not S.is_sport(p)], day)


def _md(text):
    """Plain text safe inside markdown: the characters that would start a link, emphasis or a tag are escaped."""
    return re.sub(r"([\\`*_\[\]<>])", r"\\\1", " ".join(str(text or "").split()))


def link(p):
    return desk.story_url(p["id"], "newsletter")


def cover(p):
    """The cover headline (6 to 9 words, checked by the desk) when the story has one, else the full headline."""
    return " ".join(str(p.get("cover") or p["headlines"][0]).split())


def sentence(p):
    """The one published sentence under a headline: the dek, as the article page prints it (never cut: "Sen." and "Dec."
    are not sentence ends)."""
    return " ".join(str(p.get("dek") or "").split())


def sources(p, n=3):
    """The newsrooms behind a story, the first n by name and a count for the rest."""
    names = outlets.newsrooms(p)
    if len(names) <= n:
        return ", ".join(names)
    return f"{', '.join(names[:n])} and {len(names) - n} more"


def subject(rows, day=None):
    """The day, then the top two stories by their cover headlines: 'BoardRead, Tue 2 Dec: A; B'. Over SUBJECT_MAX characters the
    brand goes first, then the second story."""
    from datetime import date
    one, two = cover(rows[0]), cover(rows[1]) if len(rows) > 1 else ""
    d = date.fromisoformat(day) if day else None
    when = f"{d:%a} {d.day} {d:%b}: " if d else ""
    for head in (f"BoardRead, {when}", when):
        text = head + "; ".join(x for x in (one, two) if x)
        if len(text) <= SUBJECT_MAX:
            return text
    return when + one


NUMBER_SOURCE = {"ecb": "ECB", "calc": "calculated from ECB rates", "ust": "US Treasury", "eia": "EIA"}


def numbers(day, m=None):
    """The 'By the numbers' lines: the daily series of the markets strip, each dated within two days of the send (three on
    a Monday, for Friday's close). Weekly and monthly series never appear, nor does a series from a publisher that lags
    (the EIA's spot prices run days behind). Fewer than three fresh series and there is no block."""
    from datetime import date, timedelta
    from . import markets
    if m is None:
        try:
            m = markets.load(live=False)
        except Exception as e:  # noqa: BLE001  the numbers are an extra, never a reason for no email
            print(f"newsletter: markets data unreadable ({str(e)[:100]}), no numbers block")
            return []
    today = date.fromisoformat(day)
    limit = 3 if today.weekday() == 0 else 2
    out = []
    for k in markets.IMPORTANCE:
        s = markets.stat(m, k)
        if not s or markets.SERIES[k][3] == "wb" or k == "gasoline":
            continue
        label, v, d, ch, _, _ = s
        age = (today - date.fromisoformat(d)).days
        if age < 0 or age > limit:
            continue
        unit = markets.SERIES[k][1]
        nd = markets.SERIES[k][2]
        move = ""
        if ch is not None and round(ch, nd):
            move = f", {'up' if ch > 0 else 'down'} {abs(ch):.{nd}f}{' points' if unit == '%' else ''}"
        out.append(f"{label} {markets.fmt(k, v)}{move} ({NUMBER_SOURCE[markets.SERIES[k][3]]}, {date.fromisoformat(d).day} {date.fromisoformat(d):%b})")
    return out[:5] if len(out) >= 3 else []


def sections(rows):
    """The stories grouped as SECTIONS, each group in the brief's own order; a story whose topic is none of them goes
    under Business, like the site does."""
    names = {t: name for name, ts in SECTIONS for t in ts}
    groups = {name: [] for name, _ in SECTIONS}
    for p in rows:
        groups[names.get(p.get("topic"), "Business")].append(p)
    return [(name, groups[name]) for name, _ in SECTIONS if groups[name]]


def body(rows, day, m=None):
    """Markdown: one intro line, the numbers, then the stories by section, each a linked cover headline, its sentence and
    its newsrooms; the brief's address and the AI line close it. Buttondown adds the unsubscribe footer."""
    from datetime import date
    from . import sitepages
    d = date.fromisoformat(day)
    out = [MODE, ""]
    if rows:
        rooms = {re.sub(r"^the ", "", n.lower()) for p in rows for n in outlets.newsrooms(p)}
        minutes = max(1, round(sitepages.brief_words(rows)[1] / 60))
        out.append(f"{d:%A} {d.day} {d:%B}. {len(rows)} stories from {len(rooms)} newsrooms, about a {minutes}-minute read.")
    else:
        out.append(f"{d:%A} {d.day} {d:%B}.")
    nums = numbers(day, m) if rows else []
    if nums:
        out += ["", "## By the numbers", ""] + [f"- {_md(n)}" for n in nums] + ["", "Official daily series, not live quotes."]
    for name, group in sections(rows):
        out += ["", f"## {_md(name)}"]
        for p in group:
            out += ["", f"**[{_md(cover(p))}]({link(p)})**", ""]
            # a blank line between sentence and sources: two adjacent markdown lines render as one paragraph
            if sentence(p):
                out += [_md(sentence(p)), ""]
            if sources(p):
                out.append(f"Sources: {_md(sources(p))}")
    out += ["", "---", "", f"Today's brief on the site: {desk.utm_tag(desk.CONFIG['site_url'] + '/brief/' + day + '/', 'newsletter')}"]
    if desk.growth("newsletter_referral"):
        out += ["", f"Know someone who would read this? Send them this signup link: {REFERRAL}"]
    if desk.ai_line():
        out += ["", desk.ai_line()]
    return "\n".join(out) + "\n"


def live(rows, opener=urllib.request.urlopen):
    """The rows whose article page the live site serves: the site rebuilds every ten minutes, so the newest story may
    not have its page yet, and an email link is never a 404."""
    ok = []
    for p in rows:
        try:
            req = urllib.request.Request(desk.story_url(p["id"]), method="HEAD", headers={"User-Agent": "BoardreadNewsletter/1"})
            with opener(req, timeout=20, context=CTX) as r:
                if getattr(r, "status", 200) == 200:
                    ok.append(p)
        except Exception as e:  # noqa: BLE001  not live yet: left out of today's email
            print(f"newsletter: {p['id']} left out, its page is not live ({type(e).__name__})")
    return ok


def _call(req, opener):
    try:
        with opener(req, timeout=60, context=CTX) as r:
            return json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as e:
        raise RuntimeError(f"buttondown: HTTP {e.code}: {e.read().decode('utf-8', 'replace')[:300]}") from None
    except urllib.error.URLError as e:
        raise RuntimeError(f"buttondown: {e.reason}") from None


def post(key, subj, text, slug, opener=urllib.request.urlopen):
    """Create the email with status about_to_send: Buttondown sends it within minutes. Returns the API's answer."""
    data = json.dumps({"subject": subj, "body": text, "status": "about_to_send", "slug": slug}).encode()
    req = urllib.request.Request(API, data=data, method="POST", headers={
        "Authorization": f"Token {key}", "Content-Type": "application/json",
        # the documented confirmation for sending (not drafting) through the API; this code is the deliberate sender
        "X-Buttondown-Live-Dangerously": "true"})
    return _call(req, opener)


def status_of(key, email_id, opener=urllib.request.urlopen):
    """The email's status as Buttondown reports it now (GET /v1/emails/<id>)."""
    return _call(urllib.request.Request(f"{API}/{email_id}", headers={"Authorization": f"Token {key}"}), opener).get("status", "")


def confirm(key, state, opener=urllib.request.urlopen, tries=1, wait=20, sleep=time.sleep):
    """Reads the status of the email in `state` and writes what it found into it: status always, `confirmed` once it is
    sent, `error` when it ended any other way. Polls up to `tries` times while the email is still queued or going out.
    A status that cannot be read leaves the state as it was (the next run reads it again). Returns the state."""
    for n in range(tries):
        try:
            st = status_of(key, state["id"], opener)
        except Exception as e:  # noqa: BLE001  not readable now: neither sent nor failed, the next run tries again
            print(f"newsletter: status of {state['id']} not readable ({str(e).replace(key, '<secret>')[:120]})")
            return state
        state["status"] = st
        if st in SENT:
            state["confirmed"] = desk.now().isoformat(timespec="seconds")
            state.pop("error", None)
            break
        if st not in PENDING:
            state["error"] = f"buttondown status {st or 'empty'} after the send"
            break
        if n + 1 < tries:
            sleep(wait)
    return state


def subscriber_counts(key, opener=urllib.request.urlopen):
    """{"subscribers": confirmed readers, "pending": signups that have not confirmed yet}: GET /v1/subscribers with the type
    filter, whose answer carries the total as "count" (docs.buttondown.com/api-subscribers-list, read 2026-12-02; the
    filter values regular and unactivated are listed there). Raises when the answer has no count: a missing number is
    never stored as zero."""
    out = {}
    for label, kind in (("subscribers", "regular"), ("pending", "unactivated")):
        got = _call(urllib.request.Request(f"{SUBSCRIBERS_API}?type={kind}", headers={"Authorization": f"Token {key}"}), opener)
        if not isinstance(got.get("count"), int) or isinstance(got.get("count"), bool):
            raise RuntimeError(f"buttondown: the {kind} subscribers answer has no count")
        out[label] = got["count"]
    return out


def record_subscribers(state, key, today, opener=urllib.request.urlopen):
    """state["subscribers"][today] = the list size, once a day (the first run of the day reads it), 90 days kept. The
    audience is the leading indicator of the email's revenue and was read nowhere before 2 Dec 2026. A read that fails
    leaves the state as it was; the next run of the day tries again."""
    seen = dict(state.get("subscribers") or {})
    if today in seen:
        return state
    try:
        seen[today] = subscriber_counts(key, opener)
    except Exception as e:  # noqa: BLE001
        print(f"newsletter: subscriber count not readable ({str(e).replace(key, '<secret>')[:120]})")
        return state
    return {**state, "subscribers": dict(sorted(seen.items())[-90:])}


def trigger():
    """Who started this run, from the Actions environment (names, no secrets): the tick's workflow_dispatch runs as
    github-actions[bot], a person's as their login, the cron as event "schedule". The scorecard's "unattended send" reads it."""
    return {"event": os.environ.get("GITHUB_EVENT_NAME", ""),
            "actor": os.environ.get("GITHUB_TRIGGERING_ACTOR") or os.environ.get("GITHUB_ACTOR", "")}


def remember(state, old):
    """The state with the email it replaces kept in a short history, so a day's outcome is not lost the next morning."""
    keep = [h for h in (old.get("history") or [])]
    if old.get("id"):
        keep.append({k: old.get(k, "") for k in ("date", "id", "status", "confirmed", "error", "at", "attempted", "trigger") if old.get(k)})
    state["history"] = keep[-14:]
    if old.get("subscribers"):
        state["subscribers"] = old["subscribers"]
    return state


def run(send=False, day=None, opener=urllib.request.urlopen, sleep=time.sleep, now=None):
    """Prints what it did. Returns the state written for a send, else None."""
    from datetime import date
    now = now or desk.now()
    day = day or f"{now:%Y-%m-%d}"
    if send and not desk.growth("newsletter"):
        print("newsletter: switched off (desk.json growth.newsletter), nothing sent")
        return None
    got = desk._load(STATE, {})
    key = os.environ.get("BUTTONDOWN_API_KEY", "").strip()
    if send and not key:
        print("newsletter: BUTTONDOWN_API_KEY is not set, nothing sent")
        return None
    if send:
        got = record_subscribers(got, key, f"{now:%Y-%m-%d}", opener)
        if got.get("subscribers"):
            desk._save(STATE, got)
    if send and got.get("id") and got.get("status") in PENDING | {""}:
        # an email created earlier whose delivery nobody has read back: settle it first, whatever day it was for
        got = confirm(key, dict(got), opener, tries=1, sleep=sleep)
        print(f"newsletter: {got.get('date')} email {got['id']} is {got.get('status') or 'unknown'}")
        desk._save(STATE, got)
    if send and got.get("date") == day and not got.get("quiet"):
        print(f"newsletter: already {'attempted' if got.get('error') else 'sent'} for {day}, nothing sent")
        return None
    if send and ((now.hour, now.minute) < SEND_FROM or date.fromisoformat(day).weekday() > 4):
        print(f"newsletter: not before {SEND_FROM[0]}:{SEND_FROM[1]:02d} UTC on a weekday, nothing sent")
        return None
    try:
        rows = stories(day)
    except Exception as e:  # noqa: BLE001  the site build would be blocked too; no email from a broken day
        print(f"newsletter: the day's stories could not be read ({str(e)[:200]}), nothing sent")
        return None
    if send and len(rows) < MIN_STORIES:
        # a quiet day (a holiday, an empty batch) is no email by design: recorded, so the health check does not call it
        # a missed send, and a later run the same day still sends once the day has its stories
        print(f"newsletter: {len(rows)} stories for {day}, fewer than {MIN_STORIES}, nothing sent")
        desk._save(STATE, remember({"date": day, "quiet": f"{len(rows)} stories, fewer than {MIN_STORIES}",
                                    "checked": desk.now().isoformat(timespec="seconds")}, got))
        return None
    if send:
        rows = live(rows, opener)  # stories the live site does not serve yet are a failure to name, not a quiet day
    if len(rows) < MIN_STORIES:
        print(f"newsletter: {len(rows)} stories for {day}, fewer than {MIN_STORIES}, nothing sent")
        return None
    rows = rows[:MAX_STORIES]
    subj, text = subject(rows, day), body(rows, day)
    if not send:
        print(f"Subject: {subj}\n\n{text}")
        print("dry run: nothing sent. With --send it goes to the Buttondown newsletter.")
        return None
    state = remember({"date": day, "attempted": desk.now().isoformat(timespec="seconds"), "subject": subj, "posts": [p["id"] for p in rows],
                       "trigger": trigger()}, got)
    desk._save(STATE, state)
    try:
        sent = post(key, subj, text, f"boardread-{day}", opener)
        state.update(id=sent.get("id", ""), status=sent.get("status", ""), at=desk.now().isoformat(timespec="seconds"))
        print(f"newsletter: created for {day} with {len(rows)} stories ({state['status'] or 'no status'})")
        if state["id"]:
            desk._save(STATE, state)  # the id is on disk before the wait: a run killed in it still knows what to read back
            confirm(key, state, opener, tries=POLLS, sleep=sleep)
            print(f"newsletter: Buttondown says {state.get('status') or 'nothing'}" + (f"; {state['error']}" if state.get("error") else ""))
    except Exception as e:  # noqa: BLE001  marked before the call: not retried today, read the error in the state
        state["error"] = str(e).replace(key, "<secret>")[:300]
        print(f"newsletter: failed, not retried today: {state['error'][:200]}")
    desk._save(STATE, state)
    return state
