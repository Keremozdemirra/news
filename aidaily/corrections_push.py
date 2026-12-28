"""Carry a correction to the social posts of the article it corrects (desk.json "propagate_corrections").

corrections.json is the record; this puts one fixed line where the readers of the original post are, the TEMPLATE
"This has been corrected: <article url>" and nothing else (owner's rule 2026-12-01: no free text, no model text):

  Bluesky    a reply under the original post
  Threads    a reply under the original post (the same reply call the desk's first-comment line uses)
  Facebook   the post's own text is edited: the corrected words, and a last line "Corrected on <date>: <what was wrong>"
             from corrections.json (no second post, no comment; a comment needs a right the token lacks). A video, or an
             edit Facebook refuses for want of rights, is listed once under "needs_owner" in the state file
  Telegram   a reply message under the channel message (the caption is no longer edited: that put free text in it)
  Instagram  the Graph API cannot edit a published caption (a media object accepts comment_enabled only), so the line
             goes as a comment from the account under the post, the one place the API allows

Idempotent: every channel's outcome is stored on the post (post["corrections"][key][channel]) and a done channel is never
touched again; a Bluesky reply is also looked up in the post's thread before it is sent. A refusal is stored with its reason and retried
by the next run, five times at most. Corrections from before the first run (state/corrections-push.json "since") and
withdrawals (the posts are taken down by `aidaily withdraw`) are left alone.

Draft gate (legal pass D1, then the template rule of 2026-12-01): every new correction is still saved as a draft in
state/corrections-push.json "drafts", with the exact text each channel would get. A draft whose every text equals the
TEMPLATE exactly is approved on the spot ("approved", by "template") and goes out in the same run; any other text stays a
draft and is never sent, a manual `corrections approve` included, and the sender refuses any text that is not the template.
`corrections reject <id>` keeps one from ever being sent. A correction that already reached a channel before the gate
keeps being retried where it failed, with the template.
"""
import hashlib
import re
from datetime import datetime, timezone

from . import desk
from . import platforms as P

# Every key a post can carry in post["platforms"] (platforms.NAMES) needs its channel here, or its correction never reaches
# the readers of that copy: Facebook was missing, and the Spain turnout post (2026-11-29-1741-1) kept its wrong headline
# there after the 30 Nov correction. tests/test_corrections_push.py fails when a platform has no channel.
CHANNELS = ("bluesky", "threads", "facebook", "telegram", "instagram")
MAX_TRIES = 5
NOTE = "Corrected on {date}: {wrong}"
STATE = "corrections-push.json"


def key(c):
    return hashlib.sha1(f"{c.get('id')}|{c.get('time')}".encode()).hexdigest()[:10]


TEMPLATE = "This has been corrected: {url}"
# the line before the copy sweep of 8 Dec 2026 (a thanks and an em dash); drafts saved with it stay valid and go out as the template
LEGACY_TEMPLATES = ("Thanks \u2014 this has been corrected: {url}",)


def _page(post):
    """Where the line leads: the article's own page, or the corrections page for a data card, which has no article (/s/<id>/ is a 404)."""
    return f"{desk.CONFIG['site_url']}/corrections/" if post.get("kind") == "data" else P.story_page(post)


def reply_text(post):
    """The one line a correction may put on a channel: the template with that page."""
    return TEMPLATE.format(url=_page(post))


def _accepted(post):
    url = _page(post)
    return {reply_text(post), *(t.format(url=url) for t in LEGACY_TEMPLATES)}


def drafts_text(post, c):
    """{channel: text} the correction would put on each channel the post is on: what the approver reads."""
    plat = post.get("platforms") or {}
    on = {"bluesky": (plat.get("bluesky") or {}).get("id", "").startswith("at://"),
          "threads": bool((plat.get("threads") or {}).get("id")),
          "facebook": bool((plat.get("facebook") or {}).get("id")),
          "telegram": bool((plat.get("telegram") or {}).get("id")),
          "instagram": bool(post.get("media_id") and post.get("status") == "published" and post.get("kind") != "story")}
    return {ch: reply_text(post) for ch in CHANNELS if on[ch]}


def is_template(post, channels):
    """True when every text of a draft is the fixed template for this post, character for character."""
    return bool(channels) and all(t in _accepted(post) for t in channels.values())


def _fingerprint(c):
    return hashlib.sha1(re.sub(r"\s+", " ", c.get("right", "")).strip().encode()).hexdigest()[:12]


def already_out(post, c):
    """True when this correction reached a channel before the gate: its other channels keep being retried."""
    return any(v.get("at") for v in ((post.get("corrections") or {}).get(key(c)) or {}).values() if isinstance(v, dict))


def approved(state, post, c, now=None):
    """True when this correction may go out: its draft is the template exactly (approved on the spot and recorded), or it
    was already out on a channel before the gate. A manual approval of any other text releases nothing."""
    if (state.get("rejected") or {}).get(key(c)):
        return False
    if already_out(post, c):
        return True
    d = (state.get("drafts") or {}).get(key(c)) or {}
    if not is_template(post, d.get("channels") or {}):
        return False
    a = (state.get("approved") or {}).get(key(c)) or {}
    if a.get("by") != "template" or a.get("text") != d.get("text"):
        state.setdefault("approved", {})[key(c)] = {"at": (now or desk.now()).isoformat(timespec="seconds"), "by": "template",
                                                    "text": d.get("text"), "post": post["id"]}
    return True


def _draft(state, post, c, now):
    """Save (or refresh) the draft of a correction that waits for approval. Returns True when it is new or its text changed."""
    k, drafts = key(c), state.setdefault("drafts", {})
    old = drafts.get(k) or {}
    if (state.get("rejected") or {}).get(k):
        return False
    fresh = old.get("text") != _fingerprint(c)
    drafts[k] = {"post": post["id"], "headline": (post.get("headlines") or [""])[0], "right": c.get("right", ""),
                 "text": _fingerprint(c), "channels": drafts_text(post, c),
                 "created": old.get("created") if not fresh else now.isoformat(timespec="seconds")}
    return fresh


def list_drafts(state_path=None):
    """[(id, draft)] waiting for approval, oldest first."""
    state = desk._load(state_path or desk.STATE / STATE, {})
    ok, no = state.get("approved") or {}, state.get("rejected") or {}
    # only a template approval releases a draft, so a manual approval does not take one off the list
    rows = [(k, d) for k, d in (state.get("drafts") or {}).items()
            if k not in no and not ((ok.get(k) or {}).get("by") == "template" and ok[k].get("text") == d.get("text"))]
    return sorted(rows, key=lambda r: r[1].get("created", ""))


def decide(cid, verdict, by="manager", now=None, state_path=None):
    """Record an approval or a rejection of draft `cid`. Returns the draft; raises KeyError for an unknown id."""
    sp = state_path or desk.STATE / STATE
    state = desk._load(sp, {})
    d = (state.get("drafts") or {}).get(cid)
    if not d:
        raise KeyError(cid)
    stamp = {"at": (now or desk.now()).isoformat(timespec="seconds"), "by": by, "text": d["text"], "post": d["post"]}
    if verdict == "approve":
        state.setdefault("approved", {})[cid] = stamp
        (state.get("rejected") or {}).pop(cid, None)
    else:
        state.setdefault("rejected", {})[cid] = stamp
    desk._save(sp, state)
    return d


def pending(since, path=None):
    """[(post, post_path, correction)]: corrections made after `since` for a post that is on at least one channel."""
    rows = desk._load(path or desk.HERE / "corrections.json", [])
    posts = {p.get("id"): (p, pp) for p, pp in desk.posts() if p.get("id")}
    out = []
    for c in sorted((c for c in rows if isinstance(c, dict) and c.get("id") and c.get("time")), key=lambda c: c["time"]):
        t = desk._stamp(c["time"])
        if c.get("withdrawn") or not t or t < since or c["id"] not in posts:
            continue
        post, pp = posts[c["id"]]
        # on a channel means a copy there: a story that never went out (only a skipped or refused slot) would leave a
        # draft with no channel, listed as waiting for approval for ever
        if not drafts_text(post, c):
            continue
        out.append((post, pp, c))
    return out


# one function per channel: (client, post, the draft's text) -> {"id": ...} or None when there is nothing to do there

def _bluesky(client, post, text):
    slot = (post.get("platforms") or {}).get("bluesky") or {}
    uri = slot.get("id", "")
    if not uri.startswith("at://") or slot.get("removed"):
        return None
    repo, coll, rkey = uri[5:].split("/", 2)
    # already sent (a state commit lost): the original's thread holds a reply with this very text
    try:
        thread = client.form("GET", f"{client.APPVIEW}/xrpc/app.bsky.feed.getPostThread", {"uri": uri, "depth": 1}, "bluesky thread")
        for r in (thread.get("thread") or {}).get("replies") or []:
            if (r.get("post") or {}).get("record", {}).get("text") == text:
                return {"id": r["post"].get("uri", ""), "found": True}
    except P.PlatformError:
        pass
    parent = client.form("GET", f"{client.host}/xrpc/com.atproto.repo.getRecord",
                         {"repo": repo, "collection": coll, "rkey": rkey}, "bluesky getRecord")
    ref = {"uri": uri, "cid": parent["cid"]}
    sess = client.xrpc("com.atproto.server.createSession",
                       {"identifier": client.env["BSKY_HANDLE"], "password": client.env["BSKY_APP_PASSWORD"]})
    record = {"$type": "app.bsky.feed.post", "text": text, "langs": ["en"], "reply": {"root": (parent["value"].get("reply") or {}).get("root", ref), "parent": ref},
              "createdAt": datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")}
    url = _page(post)
    start = text.encode().find(url.encode())
    if start >= 0:
        record["facets"] = [{"index": {"byteStart": start, "byteEnd": start + len(url.encode())},
                             "features": [{"$type": "app.bsky.richtext.facet#link", "uri": url}]}]
    got = client.xrpc("com.atproto.repo.createRecord", {"repo": sess["did"], "collection": "app.bsky.feed.post", "record": record},
                      jwt=sess["accessJwt"])
    return {"id": got.get("uri", "")}


def _threads(client, post, text):
    slot = (post.get("platforms") or {}).get("threads") or {}
    if not slot.get("id") or slot.get("removed"):
        return None
    return client.reply(slot["id"], text)


class NeedsOwner(Exception):
    """Only the owner can correct this copy: not tried again, and no run fails for it."""


def notes(post, rows):
    """The "Corrected on" lines of this post, oldest first."""
    out = []
    for c in sorted((c for c in rows if c.get("id") == post["id"] and c.get("wrong") and not c.get("withdrawn")),
                    key=lambda c: c.get("time", "")):
        t = desk._stamp(c.get("time", ""))
        if t:
            out.append(NOTE.format(date=f"{t.day} {t:%B %Y}", wrong=" ".join(c["wrong"].split())))
    return out


def _facebook(client, post, lines):
    slot = (post.get("platforms") or {}).get("facebook") or {}
    if not slot.get("id") or slot.get("removed"):
        return None
    if "/videos/" in (slot.get("url") or ""):
        raise NeedsOwner("a video: Meta's Video reference documents no update of its text")
    pid = str(slot["id"])
    now_there = client.message(pid)
    if lines and all(x in now_there for x in lines):
        return {"id": pid, "mode": "edit", "found": True}
    fresh = (P.facebook_link_text if slot.get("format") == "link" else P.facebook_text)(post)
    head, mark, tail = fresh.partition("\nSources:")
    # the address, credit and AI line stay as they went out: the credit belongs to the picture on the post
    at = now_there.find("Sources:")
    kept = now_there[at:] if at >= 0 else (mark + tail).strip()
    kept = "\n".join(x for x in kept.split("\n") if not x.startswith("Corrected on ")).rstrip()
    try:
        client.edit(pid, "\n".join([head.rstrip(), "", kept, *lines]))
    except P.PlatformError as e:
        if "HTTP 403" in str(e) or "(#200)" in str(e):
            raise NeedsOwner(f"Facebook refused the edit: {str(e)[:200]}") from None
        raise
    return {"id": pid, "mode": "edit"}


def _telegram(client, post, text):
    slot = (post.get("platforms") or {}).get("telegram") or {}
    if not slot.get("id") or slot.get("removed"):
        return None
    mid = int(slot["id"])
    got = client.call("sendMessage", {"chat_id": client.env["TG_CHANNEL"], "text": text, "reply_parameters": {"message_id": mid},
                                      "disable_notification": True, "link_preview_options": {"is_disabled": True}})
    return {"id": str(got["message_id"]), "mode": "reply"}


def _instagram(client, post, text):
    media = post.get("media_id")
    if not media or post.get("status") != "published" or post.get("kind") == "story":
        return None
    return {"id": client.call("POST", f"{media}/comments", {"message": text})["id"]}


SEND = {"bluesky": _bluesky, "threads": _threads, "facebook": _facebook, "telegram": _telegram, "instagram": _instagram}


def run(now=None, factories=None, state_path=None, corrections_path=None):
    """Sends what is pending. Returns [(post id, channel, outcome)] and saves each post as its channels finish."""
    if not desk.CONFIG.get("propagate_corrections"):
        return []
    now = now or desk.now()
    sp = state_path or desk.STATE / STATE
    state = desk._load(sp, {})
    if not state.get("since"):
        state["since"] = now.isoformat(timespec="seconds")  # earlier corrections stay as they are
        desk._save(sp, state)
    since = desk._stamp(state["since"])
    todo = pending(since, corrections_path)
    rows = [c for c in desk._load(corrections_path or desk.HERE / "corrections.json", []) if isinstance(c, dict)]
    results, clients, gated = [], {}, []
    for post, path, c in todo:
        if (state.get("rejected") or {}).get(key(c)):
            continue
        fresh = False if already_out(post, c) else _draft(state, post, c, now)
        gated.append(key(c))
        if not approved(state, post, c, now):
            if fresh:
                results.append((post["id"], key(c), "draft: its text is not the fixed template, so it is never sent"))
            continue
        done = post.setdefault("corrections", {}).setdefault(key(c), {})
        texts = ((state.get("drafts") or {}).get(key(c)) or {}).get("channels") or {}
        for ch in CHANNELS:
            slot = done.get(ch, {})
            # tries spent on the comment the token may not write do not count against the edit
            spent = 0 if ch == "facebook" and "facebook POST comments" in slot.get("error", "") else slot.get("tries", 0)
            if slot.get("at") or slot.get("skipped") or slot.get("owner") or spent >= MAX_TRIES:
                continue
            try:
                if ch not in clients:
                    clients[ch] = (factories or {}).get(ch, lambda ch=ch: _client(ch))()
                text = texts.get(ch, reply_text(post))
                if text in _accepted(post):
                    text = reply_text(post)  # a draft saved with the old wording goes out as the current line
                if text != reply_text(post):  # the last guard: nothing but the template ever reaches a channel
                    raise ValueError("refused: the text is not the fixed correction template")
                got = SEND[ch](clients[ch], post, notes(post, rows) if ch == "facebook" else text)
                if got is None:
                    done[ch] = {"skipped": "no copy of the post there"}
                    results.append((post["id"], ch, "skipped"))
                else:
                    done[ch] = {**got, "at": now.isoformat(timespec="seconds")}
                    results.append((post["id"], ch, "sent"))
            except NeedsOwner as e:
                done[ch] = {"owner": str(e)}
                state.setdefault("needs_owner", {})[f"{key(c)} {ch}"] = {
                    "post": post["id"], "url": ((post.get("platforms") or {}).get(ch) or {}).get("url", ""), "why": str(e)}
                print(f"::warning::{post['id']}: the {ch} copy needs the owner: {e}")
                results.append((post["id"], ch, "needs the owner"))
            except Exception as e:  # noqa: BLE001  one channel's refusal never stops the others; the next run tries again
                # a missing secret is the owner's to fix, not a failed try: it is asked again every run
                missing = isinstance(e, P.Missing) or "must be set" in str(e)
                tries = spent + (0 if missing else 1)
                done[ch] = {"error": str(e)[:300], "tries": tries}
                results.append((post["id"], ch, f"failed: {str(e)[:120]}"))
            desk._save(path, post)  # after every channel: a crash later must not repeat what is already out
    if gated or state.get("drafts"):
        desk._save(sp, state)
    for r in results:
        print("corrections: " + " | ".join(r))
    return results


def _client(ch):
    if ch == "instagram":
        from . import instagram
        return instagram.Client()
    return P.CLIENTS[ch]()
