"""Carry a correction to the social posts of the article it corrects (desk.json "propagate_corrections").

corrections.json is the record; this puts the same note where the readers of the original post are:

  Bluesky    a reply under the original post, with a link to /corrections/
  Threads    a reply under the original post (the same reply call the desk's first-comment line uses)
  Telegram   the channel message is edited: the correction is added under the original caption (editMessageCaption, or
             editMessageText for a text post); when the caption has no room, a reply message under it instead
  Instagram  the Graph API cannot edit a published caption (a media object accepts comment_enabled only), so the note
             goes as a comment from the account under the post, the one place the API allows

Idempotent: every channel's outcome is stored on the post (post["corrections"][key][channel]) and a done channel is never
touched again; a Telegram edit is rebuilt from the same inputs, so a repeat is "message is not modified", counted as done;
a Bluesky reply is also looked up in the post's thread before it is sent. A refusal is stored with its reason and retried
by the next run, five times at most. Corrections from before the first run (state/corrections-push.json "since") and
withdrawals (the posts are taken down by `aidaily withdraw`) are left alone.

Approval gate (decision 2026-12-01, legal pass D1): nothing goes out on its own. A new correction is saved as a draft in
state/corrections-push.json "drafts", with the exact text each channel would get, and is sent only once
`python3 -m aidaily corrections approve <id>` has recorded an approval for that very text ("approved"); a correction whose
text changes after approval goes back to draft. `corrections list` shows the drafts, `corrections reject <id>` keeps one
from ever being sent. A correction that already reached a channel before the gate keeps being retried where it failed.
"""
import hashlib
import re
from datetime import datetime, timezone

from . import desk
from . import platforms as P

CHANNELS = ("bluesky", "threads", "telegram", "instagram")
MAX_TRIES = 5
STATE = "corrections-push.json"


def key(c):
    return hashlib.sha1(f"{c.get('id')}|{c.get('time')}".encode()).hexdigest()[:10]


def corrections_url():
    return desk.CONFIG["site_url"].rstrip("/") + "/corrections/"


def note(c, limit):
    """'Correction: <what is right>' with the corrections page address, cut to `limit` characters."""
    tail = " " + corrections_url()
    body = re.sub(r"\s+", " ", c.get("right", "")).strip()
    text = f"Correction: {body}"
    if len(text) + len(tail) > limit:
        text = text[:limit - len(tail) - 1].rsplit(" ", 1)[0].rstrip(",;:") + "…"
    return text + tail


def drafts_text(post, c):
    """{channel: text} the correction would put on each channel the post is on: what the approver reads."""
    plat = post.get("platforms") or {}
    out = {}
    if (plat.get("bluesky") or {}).get("id", "").startswith("at://"):
        out["bluesky"] = note(c, 290)
    if (plat.get("threads") or {}).get("id"):
        out["threads"] = note(c, 450)
    if (plat.get("telegram") or {}).get("id"):
        out["telegram"] = "Correction: " + re.sub(r"\s+", " ", c.get("right", "")).strip() + " (added under the original message)"
    if post.get("media_id") and post.get("status") == "published" and post.get("kind") != "story":
        out["instagram"] = note(c, 1000)
    return out


def _fingerprint(c):
    return hashlib.sha1(re.sub(r"\s+", " ", c.get("right", "")).strip().encode()).hexdigest()[:12]


def approved(state, post, c):
    """True when this correction may go out: approved for its current text, or already out on a channel before the gate."""
    a = (state.get("approved") or {}).get(key(c))
    if a and a.get("text") == _fingerprint(c):
        return True
    return any(v.get("at") for v in ((post.get("corrections") or {}).get(key(c)) or {}).values() if isinstance(v, dict))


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
    rows = [(k, d) for k, d in (state.get("drafts") or {}).items()
            if k not in no and (ok.get(k) or {}).get("text") != d.get("text")]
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
        if not (post.get("platforms") or post.get("media_id")):
            continue
        out.append((post, pp, c))
    return out


# one function per channel: (client, post, correction, all corrections of the post up to this one) -> {"id": ...} or None
# when there is nothing to do there

def _bluesky(client, post, c, notes):
    slot = (post.get("platforms") or {}).get("bluesky") or {}
    uri = slot.get("id", "")
    if not uri.startswith("at://") or slot.get("removed"):
        return None
    text = note(c, 290)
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
    url = corrections_url()
    start = text.encode().find(url.encode())
    if start >= 0:
        record["facets"] = [{"index": {"byteStart": start, "byteEnd": start + len(url.encode())},
                             "features": [{"$type": "app.bsky.richtext.facet#link", "uri": url}]}]
    got = client.xrpc("com.atproto.repo.createRecord", {"repo": sess["did"], "collection": "app.bsky.feed.post", "record": record},
                      jwt=sess["accessJwt"])
    return {"id": got.get("uri", "")}


def _threads(client, post, c, notes):
    slot = (post.get("platforms") or {}).get("threads") or {}
    if not slot.get("id") or slot.get("removed"):
        return None
    return client.reply(slot["id"], note(c, 450))


def _telegram_text(post, notes):
    """The original caption with every correction so far under it, or None when they do not fit in 1024 characters."""
    base = P.telegram_caption(post)
    extra = "".join(f"\n\n<b>Correction</b>: {P._h(re.sub(chr(10), ' ', n))}" for n in notes)
    text = base + extra
    return text if P._visible(text) <= 1024 else None


def _telegram(client, post, c, notes):
    slot = (post.get("platforms") or {}).get("telegram") or {}
    if not slot.get("id") or slot.get("removed"):
        return None
    chat, mid = client.env["TG_CHANNEL"], int(slot["id"])
    # each correction shortened to what the caption can carry; the full text is on the corrections page
    texts = [re.sub(r"\s+", " ", x.get("right", "")).strip() for x in notes]
    for room in (400, 240, 140, 80):
        text = _telegram_text(post, [t if len(t) <= room else t[:room - 1].rsplit(" ", 1)[0] + "…" for t in texts])
        if text:
            break
    if text:
        method = "editMessageText" if desk.photo_less_text(post) else "editMessageCaption"
        params = {"chat_id": chat, "message_id": mid, "parse_mode": "HTML"}
        params.update({"text": text, "link_preview_options": {"is_disabled": True}} if method == "editMessageText" else {"caption": text})
        try:
            client.call(method, params)
        except P.PlatformError as e:
            if "message is not modified" not in str(e):  # the same edit twice: already done
                raise
        return {"id": str(mid), "mode": "edit"}
    got = client.call("sendMessage", {"chat_id": chat, "text": note(c, 900), "reply_parameters": {"message_id": mid},
                                      "disable_notification": True, "link_preview_options": {"is_disabled": True}})
    return {"id": str(got["message_id"]), "mode": "reply"}


def _instagram(client, post, c, notes):
    media = post.get("media_id")
    if not media or post.get("status") != "published" or post.get("kind") == "story":
        return None
    return {"id": client.call("POST", f"{media}/comments", {"message": note(c, 1000)})["id"]}


SEND = {"bluesky": _bluesky, "threads": _threads, "telegram": _telegram, "instagram": _instagram}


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
    by_post = {}
    for post, _, c in todo:
        by_post.setdefault(post["id"], []).append(c)
    results, clients, gated = [], {}, []
    for post, path, c in todo:
        if not approved(state, post, c):
            if (state.get("rejected") or {}).get(key(c)):
                continue
            if _draft(state, post, c, now):
                results.append((post["id"], key(c), "draft: awaits `python3 -m aidaily corrections approve " + key(c) + "`"))
            gated.append(key(c))
            continue
        done = post.setdefault("corrections", {}).setdefault(key(c), {})
        notes = [x for x in by_post[post["id"]] if x["time"] <= c["time"]]
        for ch in CHANNELS:
            slot = done.get(ch, {})
            if slot.get("at") or slot.get("skipped") or slot.get("tries", 0) >= MAX_TRIES:
                continue
            try:
                if ch not in clients:
                    clients[ch] = (factories or {}).get(ch, lambda ch=ch: _client(ch))()
                got = SEND[ch](clients[ch], post, c, notes)
                if got is None:
                    done[ch] = {"skipped": "no copy of the post there"}
                    results.append((post["id"], ch, "skipped"))
                else:
                    done[ch] = {**got, "at": now.isoformat(timespec="seconds")}
                    results.append((post["id"], ch, "sent"))
            except Exception as e:  # noqa: BLE001  one channel's refusal never stops the others; the next run tries again
                # a missing secret is the owner's to fix, not a failed try: it is asked again every run
                missing = isinstance(e, P.Missing) or "must be set" in str(e)
                tries = slot.get("tries", 0) + (0 if missing else 1)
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
