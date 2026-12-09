"""Take a published post down from the platforms it was copied to, on the owner's request.

`python3 -m aidaily withdraw POST_ID` (dry run, prints what it would delete) or `... --delete` (deletes), run from the
manual-only withdraw workflow where the platform secrets live. Instagram is left alone: the owner archives or
deletes it in the app (the API cannot archive, and Meta refuses DELETE on feed media: run 46839456984, 2026-12-02). YouTube is reported, not deleted: the token is upload-only by
design (videos.delete needs a wider scope). The site article is untouched.

Each platform is on its own; a refusal is reported with its reason and never stops the others. Endpoints:
  Telegram  deleteMessage (core.telegram.org/bots/api#deletemessage: a bot can delete its own channel posts)
  Threads   DELETE /{threads-media-id} (developers.facebook.com/docs/threads/posts, needs threads_delete)
  Bluesky   com.atproto.repo.deleteRecord on the app.bsky.feed.post record
  Facebook  DELETE /{post-id} with the Page token
"""
import json
import os
import urllib.error
import urllib.parse
import urllib.request

from . import desk
from . import platforms as P


def copies(post):
    """[(platform, id, url)] of every recorded copy of the post on the mirrored platforms."""
    out = []
    for name, slot in (post.get("platforms") or {}).items():
        if slot.get("id") and not slot.get("removed"):
            out.append((name, str(slot["id"]), slot.get("url", "")))
    return out


def short_of(post_id):
    st = desk._load(desk.STATE / "shorts.json", {})
    rec = (st.get("attempted") or {}).get(post_id) or {}
    return rec.get("url", "")


def _delete(name, pid, client):
    """Deletes one copy. Returns True when the platform's own answer confirms it (Meta's {"success": true}, Telegram's ok,
    Bluesky's accepted record delete); False when it answered something else. An exception is a refusal."""
    if name == "telegram":
        return client.call("deleteMessage", {"chat_id": client.env["TG_CHANNEL"], "message_id": int(pid)}) is True
    elif name == "threads":
        return bool((client.call("DELETE", pid, {}) or {}).get("success"))
    elif name == "bluesky":
        sess = client.xrpc("com.atproto.server.createSession",
                           {"identifier": client.env["BSKY_HANDLE"], "password": client.env["BSKY_APP_PASSWORD"]})
        client.xrpc("com.atproto.repo.deleteRecord", {"repo": sess["did"], "collection": "app.bsky.feed.post",
                                                      "rkey": pid.rsplit("/", 1)[-1]}, jwt=sess["accessJwt"])
        return True
    elif name == "facebook":
        tok = client.page_token()
        req = urllib.request.Request(f"{client.host}/{client.version}/{pid}?access_token={tok}", method="DELETE")
        got = json.loads(client._open(req, "facebook DELETE post") or b"{}")
        return bool(got.get("success"))
    raise P.PlatformError(f"no delete for {name}")


def permalink_status(url, opener=None):
    """The HTTP status a logged-out reader gets for a permalink: 404 or 410 once the post is gone. 0 when the request
    failed. Instagram, Threads and Facebook may answer a login wall with 200 for a live and a deleted post alike
    (audit 2026-12-02), so only 404/410 prove removal; 200 proves nothing either way."""
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (compatible; boardread-desk)"})
        with (opener or urllib.request.urlopen)(req, timeout=30, context=P.CTX) as r:
            return r.status
    except urllib.error.HTTPError as e:
        return e.code
    except (urllib.error.URLError, OSError, ValueError):
        return 0


def verify_gone(name, pid, url, status=None):
    """(verdict, detail) after a delete the platform confirmed. "gone": logged out the copy cannot be read. "up": it still
    can. "unconfirmed": the public side cannot tell (login wall), so the platform's own confirmation is all there is."""
    if name == "bluesky":
        # the public AppView answers a deleted record with no post in the list: the one check that does not depend on a page
        host = os.environ.get("BSKY_APPVIEW", "https://public.api.bsky.app")
        try:
            req = urllib.request.Request(f"{host}/xrpc/app.bsky.feed.getPosts?" + urllib.parse.urlencode({"uris": pid}))
            with urllib.request.urlopen(req, timeout=30, context=P.CTX) as r:
                posts = json.loads(r.read()).get("posts") or []
            return ("up", "AppView still lists it") if posts else ("gone", "AppView lists no post")
        except (urllib.error.URLError, OSError, ValueError) as e:
            return "unconfirmed", f"AppView unreadable: {str(e)[:80]}"
    if not url:
        return "unconfirmed", "no permalink recorded"
    code = (status or permalink_status)(url)
    if code in (404, 410):
        return "gone", f"permalink HTTP {code}"
    return "unconfirmed", f"permalink HTTP {code} (a login wall cannot tell live from deleted)"


def instagram_step(post):
    """The one manual step for a feed post, in words the owner can follow from the alarm alone."""
    link = post.get("permalink") or "(no permalink recorded: open the account's grid and find the post)"
    return (f"Open {link} in the Instagram app, tap the three dots, Delete. Then run the delete workflow again for "
            f"{post.get('id')} with confirmed=true, which checks the permalink logged out and marks the record.")


def instagram_takedown(post, client, confirmed=False, now=None, status=None):
    """Takes a post off Instagram as far as the API allows. Returns (state, lines); state is "done", "manual" or "failed".

    Meta refuses DELETE on feed media ("Unsupported delete request", run 46839456984, 2026-12-02: a wrong face stayed up
    until the owner found and deleted it by hand), so a feed post is never sent a DELETE: the record is marked
    takedown "manual" with the permalink and the step, and the caller raises the alarm. A story keeps the API path (it
    worked on 2026-11-26) and falls back to the same manual state when Meta refuses. confirmed=True is the owner saying
    he deleted it in the app: the permalink is read logged out and the result stored with the status "deleted"."""
    now = (now or desk.now()).isoformat(timespec="seconds")
    lines, kind = [], post.get("kind")
    mid = post.get("media_id")
    # a rerun on a post that is already down must not turn it back into a request or raise the alarm again (a "done" record is
    # never overwritten); only --confirmed runs on, to refresh the logged-out verdict
    if not confirmed and ((post.get("takedown") or {}).get("state") == "done" or post.get("status") == "deleted"):
        return "done", [f"{post['id']}: already taken down"]
    # a story that rides with a feed post (story_id) is a story: the API path is tried for it whatever the post is
    if post.get("story_id") and not (post.get("takedown") or {}).get("story_removed"):
        try:
            ok = client.delete(post["story_id"], story=True)
        except Exception as e:  # noqa: BLE001  the feed part below must still be marked
            ok, why = False, str(e)[:160]
            lines.append(f"story {post['story_id']}: Instagram refused the delete ({why}); delete the story in the app")
        if ok:
            post.setdefault("takedown", {})["story_removed"] = now
            lines.append(f"story {post['story_id']}: deleted")
    if kind == "story" and mid and not confirmed:
        try:
            if client.delete(mid, story=True):
                post.update(status="deleted", deleted=now, takedown={**(post.get("takedown") or {}), "state": "done", "at": now, "how": "api"})
                return "done", lines + [f"{post['id']}: story deleted through the API"]
            lines.append(f"{post['id']}: Instagram did not confirm the story delete")
        except Exception as e:  # noqa: BLE001
            lines.append(f"{post['id']}: Instagram refused the story delete: {str(e)[:160]}")
    if confirmed:
        link = post.get("permalink") or ""
        code = (status or permalink_status)(link) if link else 0
        verdict = "gone" if code in (404, 410) else "unconfirmed"
        post.update(status="deleted", deleted=now, takedown={**(post.get("takedown") or {}), "state": "done", "at": now, "how": "app",
                                                              "permalink_status": code, "verdict": verdict})
        note = "confirmed gone" if verdict == "gone" else f"marked deleted on the owner's word; logged-out permalink answers HTTP {code}, which cannot tell"
        return "done", lines + [f"{post['id']}: {note}"]
    if not mid:
        return "failed", lines + [f"{post['id']}: no media id recorded: nothing on Instagram to delete"]
    first = (post.get("takedown") or {}).get("requested") or now
    post["takedown"] = {**(post.get("takedown") or {}), "state": "manual", "requested": first, "permalink": post.get("permalink", ""),
                        "step": instagram_step(post)}
    return "manual", lines + [f"{post['id']}: the API cannot delete this post. " + instagram_step(post)]


def run(post_id, delete=False, factories=None, status=None, only=None):
    """Returns [(platform, id, url, outcome)] and records each removal on the post. `only` (platform names) limits it to those copies:
    the owner may want one copy gone and the rest kept (2026-12-09: Telegram 159 only)."""
    path = desk.QUEUE / post_id / "post.json"
    post = desk._load(path, {})
    if not post:
        raise SystemExit(f"{post_id}: no such post")
    rows = []
    for name, pid, url in copies(post):
        if only and name not in only:
            continue
        if not delete:
            rows.append((name, pid, url, "would delete"))
            continue
        try:
            client = (factories or P.CLIENTS)[name]()
            if not _delete(name, pid, client):
                raise P.PlatformError("the platform did not confirm the delete")
            verdict, detail = verify_gone(name, pid, url, status)
            slot = post["platforms"][name]
            if verdict == "up":
                slot["remove_error"] = f"delete confirmed but the copy is still readable: {detail}"
                rows.append((name, pid, url, f"NOT deleted: {detail}"))
                continue
            slot["removed"] = desk.now().isoformat(timespec="seconds")
            slot["removal_check"] = {"verdict": verdict, "detail": detail, "at": slot["removed"]}
            slot.pop("remove_error", None)
            rows.append((name, pid, url, f"deleted ({'confirmed gone' if verdict == 'gone' else 'platform confirmed'}: {detail})"))
        except Exception as e:  # noqa: BLE001  one platform's refusal never stops the others
            post["platforms"][name]["remove_error"] = str(e)[:300]
            rows.append((name, pid, url, f"NOT deleted: {str(e)[:200]}"))
    if post.get("permalink") and (post.get("takedown") or {}).get("state") != "done" and (not only or "instagram" in only):
        if delete:
            post["takedown"] = {**(post.get("takedown") or {}), "state": "manual",
                                "requested": (post.get("takedown") or {}).get("requested") or desk.now().isoformat(timespec="seconds"),
                                "permalink": post["permalink"], "step": instagram_step(post)}
        rows.append(("instagram", post.get("media_id", ""), post["permalink"],
                     ("NOT deleted: " if delete else "left to the owner: ") + instagram_step(post)))
    if delete:
        desk._save(path, post)
    yt = short_of(post_id)
    if not only or "youtube" in only:
        rows.append(("youtube", "", yt, "NOT deleted: the token is upload-only; delete it in YouTube Studio" if yt else "no Short made"))
    for r in rows:
        print(" | ".join(r))
    return rows


def correction(post_id, ckey, delete=False, factories=None):
    """Deletes the correction replies sent under a post (post["corrections"][ckey]). Used when the correction itself was
    wrong: on 2 Dec 2026 "Huang is Nvidia's former CEO" went out, but Nvidia had reinstated him on 23 Nov."""
    path = desk.QUEUE / post_id / "post.json"
    post = desk._load(path, {})
    done = (post.get("corrections") or {}).get(ckey)
    if not done:
        raise SystemExit(f"{post_id}: no correction {ckey}")
    rows = []
    for name, slot in done.items():
        if not slot.get("id") or slot.get("removed"):
            continue
        rid = str(slot["id"])
        if not delete:
            rows.append((name, rid, "", "would delete"))
            continue
        try:
            if name == "instagram":
                from . import instagram
                client = (factories or {}).get(name, instagram.Client)()
                if not client.delete(rid):
                    raise P.PlatformError("instagram did not confirm the delete")
            else:
                _delete(name, rid, (factories or P.CLIENTS)[name]())
            slot["removed"] = desk.now().isoformat(timespec="seconds")
            rows.append((name, rid, "", "deleted"))
        except Exception as e:  # noqa: BLE001  one platform's refusal never stops the others
            slot["remove_error"] = str(e)[:300]
            rows.append((name, rid, "", f"NOT deleted: {str(e)[:200]}"))
    if delete:
        desk._save(path, post)
    for r in rows:
        print(" | ".join(r))
    return rows
