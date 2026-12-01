"""The daily BoardRead email, sent through Buttondown (newsletter "boardread") once per UTC weekday.

The stories are the day's brief: sitepages.brief_rows over the articles the site shows (quarantine and withdrawals
applied, sport left out), the same selection and order as boardread.news/brief/<day>/. Nothing here ranks anything.
Each story is its headline linking to its article page, its dek, and the newsrooms behind it; the subject is the
lead headline. Fewer than MIN_STORIES stories, or fewer whose page the live site serves, and nothing is sent.

Switch: desk.json growth.newsletter. Without --send the email is printed and nothing else happens. The key is
BUTTONDOWN_API_KEY from the environment only. The day is written to state/newsletter.json before the call and
again after it, like the Telegram evening digest: a run that fails or is killed mid-call never sends a second time.
"""
import json
import os
import re
import urllib.error
import urllib.request

from . import desk, outlets
from .feeds import CTX

STATE = desk.STATE / "newsletter.json"
MIN_STORIES = 5
# Docs read 2026-12-01: https://docs.buttondown.com/api-emails-create (POST /v1/emails, "Authorization: Token <key>",
# subject and body; body is markdown when it opens with the plaintext editor-mode comment; status "about_to_send" is
# "queued to send out to subscribers, and will be sent automatically within a few minutes"; on API version 2026-04-01
# or later that status "requires the X-Buttondown-Live-Dangerously header on first use per API key", error
# sending_requires_confirmation). A slug already in use is refused (slug_invalid), so the dated slug is a second
# guard against sending one day twice.
API = os.environ.get("BUTTONDOWN_API_HOST", "https://api.buttondown.com") + "/v1/emails"
MODE = "<!-- buttondown-editor-mode: plaintext -->"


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
    return desk.story_url(p["id"])


def subject(rows):
    return " ".join(rows[0]["headlines"][0].split())


def body(rows, day):
    """Markdown: the date, then per story the linked headline, its dek and its newsrooms; the brief's address and the
    AI line close it. Buttondown adds the unsubscribe footer."""
    from datetime import date
    d = date.fromisoformat(day)
    out = [MODE, "", f"{d:%A} {d.day} {d:%B %Y}"]
    for p in rows:
        out += ["", f"## [{_md(p['headlines'][0])}]({link(p)})", ""]
        # a blank line between dek and sources: two adjacent markdown lines render as one paragraph
        if (p.get("dek") or "").strip():
            out += [_md(p["dek"]), ""]
        names = outlets.newsrooms(p)
        if names:
            out.append(f"Sources: {_md(', '.join(names))}")
    out += ["", "---", "", f"Today's brief on the site: {desk.CONFIG['site_url']}/brief/{day}/"]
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


def post(key, subj, text, slug, opener=urllib.request.urlopen):
    """Create the email with status about_to_send: Buttondown sends it within minutes. Returns the API's answer."""
    data = json.dumps({"subject": subj, "body": text, "status": "about_to_send", "slug": slug}).encode()
    req = urllib.request.Request(API, data=data, method="POST", headers={
        "Authorization": f"Token {key}", "Content-Type": "application/json",
        # the documented confirmation for sending (not drafting) through the API; this code is the deliberate sender
        "X-Buttondown-Live-Dangerously": "true"})
    try:
        with opener(req, timeout=60, context=CTX) as r:
            return json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as e:
        raise RuntimeError(f"buttondown: HTTP {e.code}: {e.read().decode('utf-8', 'replace')[:300]}") from None
    except urllib.error.URLError as e:
        raise RuntimeError(f"buttondown: {e.reason}") from None


def run(send=False, day=None, opener=urllib.request.urlopen):
    """Prints what it did. Returns the state written for a send, else None."""
    day = day or f"{desk.now():%Y-%m-%d}"
    if send and not desk.growth("newsletter"):
        print("newsletter: switched off (desk.json growth.newsletter), nothing sent")
        return None
    got = desk._load(STATE, {})
    if send and got.get("date") == day and not got.get("quiet"):
        print(f"newsletter: already sent for {day}, nothing sent")
        return None
    key = os.environ.get("BUTTONDOWN_API_KEY", "").strip()
    if send and not key:
        print("newsletter: BUTTONDOWN_API_KEY is not set, nothing sent")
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
        desk._save(STATE, {"date": day, "quiet": f"{len(rows)} stories, fewer than {MIN_STORIES}",
                           "checked": desk.now().isoformat(timespec="seconds")})
        return None
    if send:
        rows = live(rows, opener)  # stories the live site does not serve yet are a failure to name, not a quiet day
    if len(rows) < MIN_STORIES:
        print(f"newsletter: {len(rows)} stories for {day}, fewer than {MIN_STORIES}, nothing sent")
        return None
    subj, text = subject(rows), body(rows, day)
    if not send:
        print(f"Subject: {subj}\n\n{text}")
        print("dry run: nothing sent. With --send it goes to the Buttondown newsletter.")
        return None
    state = {"date": day, "attempted": desk.now().isoformat(timespec="seconds"), "subject": subj, "posts": [p["id"] for p in rows]}
    desk._save(STATE, state)
    try:
        got = post(key, subj, text, f"boardread-{day}", opener)
        state.update(id=got.get("id", ""), status=got.get("status", ""), at=desk.now().isoformat(timespec="seconds"))
        print(f"newsletter: sent for {day} with {len(rows)} stories ({state['status'] or 'no status'})")
    except Exception as e:  # noqa: BLE001  marked before the call: not retried today, read the error in the state
        state["error"] = str(e).replace(key, "<secret>")[:300]
        print(f"newsletter: failed, not retried today: {state['error'][:200]}")
    desk._save(STATE, state)
    return state
