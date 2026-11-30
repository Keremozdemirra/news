"""One-off, approved by the owner on 2026-11-30: the photo credit missing from two Reels (fixed in 3452b54 for later
posts) is added where each platform allows it. Instagram: a comment from the account (a published caption cannot be
edited through the API). Threads and Bluesky: a reply under the post (no edits there). Telegram: the caption is edited.

The Telegram captions below are the live ones as t.me shows them on 2026-11-30, not a rebuild by today's caption code,
which would change other lines. The credit goes above the AI note, which stays the last line.

Idempotent: outcomes are kept in state/credit-repair.json and a done item is never sent again.
"""
import json
import sys
from datetime import datetime, timezone

sys.path.insert(0, ".")
from aidaily import desk  # noqa: E402
from aidaily import platforms as P  # noqa: E402

STATE = desk.STATE / "credit-repair.json"
AI = "Written by AI from named newsrooms."

ITEMS = [
    {"id": "2026-11-30-0007-1",
     "credit": "Photo: Anders Eidesvik, CC BY 4.0, via Wikimedia Commons. Edited.",
     "telegram": ('<b>Nvidia CEO Jensen Huang is due to testify before Congress this week</b>\n\n'
                  'Huang is scheduled to appear before three House committees in closed sessions Tuesday and a Senate '
                  'committee in public Thursday. The House panels meeting Huang on Tuesday include the intelligence and '
                  'foreign affairs committees.\n\n'
                  '<a href="https://boardread.news/s/2026-11-30-0007-1/">Sources</a> · #politics\n' + AI)},
    {"id": "2026-11-30-1028-1",
     "credit": "Photo: Tatiraju.rishabh, CC BY 4.0, via Wikimedia Commons. Edited.",
     "telegram": ("<b>Morgan Stanley (NYSE: MS)&#39;s Wilson says investors should buy US stocks now</b>\n\n"
                  "Morgan Stanley strategists see a rally because the Fed is unlikely to raise rates by as much as "
                  "markets expect.\n\n"
                  '<a href="https://boardread.news/s/2026-11-30-1028-1/">Sources</a> · #markets\n' + AI)},
]


def bluesky(client, uri, text):
    repo, coll, rkey = uri[5:].split("/", 2)
    thread = client.form("GET", f"{client.APPVIEW}/xrpc/app.bsky.feed.getPostThread", {"uri": uri, "depth": 1}, "bluesky thread")
    for r in (thread.get("thread") or {}).get("replies") or []:
        if (r.get("post") or {}).get("record", {}).get("text") == text:
            return {"id": r["post"].get("uri", ""), "found": True}
    parent = client.form("GET", f"{client.host}/xrpc/com.atproto.repo.getRecord",
                         {"repo": repo, "collection": coll, "rkey": rkey}, "bluesky getRecord")
    ref = {"uri": uri, "cid": parent["cid"]}
    sess = client.xrpc("com.atproto.server.createSession",
                       {"identifier": client.env["BSKY_HANDLE"], "password": client.env["BSKY_APP_PASSWORD"]})
    record = {"$type": "app.bsky.feed.post", "text": text, "langs": ["en"],
              "reply": {"root": (parent["value"].get("reply") or {}).get("root", ref), "parent": ref},
              "createdAt": datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")}
    got = client.xrpc("com.atproto.repo.createRecord", {"repo": sess["did"], "collection": "app.bsky.feed.post", "record": record},
                      jwt=sess["accessJwt"])
    return {"id": got.get("uri", "")}


def telegram(client, mid, caption, credit):
    before, ai = caption.rsplit("\n", 1)
    assert ai == AI, ai
    text = f"{before}\n{credit}\n{ai}"
    try:
        client.call("editMessageCaption", {"chat_id": client.env["TG_CHANNEL"], "message_id": int(mid),
                                           "parse_mode": "HTML", "caption": text})
    except P.PlatformError as e:
        if "message is not modified" not in str(e):
            raise
    return {"id": str(mid)}


def main():
    state = desk._load(STATE, {})
    clients = {}

    def client(ch):
        if ch not in clients:
            if ch == "instagram":
                from aidaily import instagram
                clients[ch] = instagram.Client()
            else:
                clients[ch] = P.CLIENTS[ch]()
        return clients[ch]

    failed = 0
    for it in ITEMS:
        post = desk._load(desk.HERE / "queue" / it["id"] / "post.json", {})
        slots = post.get("platforms") or {}
        done = state.setdefault(it["id"], {})
        for ch in ("instagram", "threads", "bluesky", "telegram"):
            if (done.get(ch) or {}).get("at"):
                continue
            try:
                if ch == "instagram":
                    got = {"id": client(ch).call("POST", f"{post['media_id']}/comments", {"message": it["credit"]})["id"]}
                elif ch == "threads":
                    got = client(ch).reply(slots["threads"]["id"], it["credit"])
                elif ch == "bluesky":
                    got = bluesky(client(ch), slots["bluesky"]["id"], it["credit"])
                else:
                    got = telegram(client(ch), slots["telegram"]["id"], it["telegram"], it["credit"])
                done[ch] = {**got, "at": datetime.now(timezone.utc).isoformat(timespec="seconds")}
                print(f"credit-repair: {it['id']} {ch} sent {got}")
            except Exception as e:  # noqa: BLE001  one refusal never stops the rest; a rerun retries only what failed
                failed += 1
                done[ch] = {"error": str(e)[:300]}
                print(f"credit-repair: {it['id']} {ch} FAILED {str(e)[:300]}")
            desk._save(STATE, state)
    return 1 if failed else 0


def verify():
    """Read back what was sent on Instagram and Threads, whose pages need a login: text and the post it hangs under."""
    from aidaily import instagram
    ig, th = instagram.Client(), P.CLIENTS["threads"]()
    state = desk._load(STATE, {})
    for it in ITEMS:
        done = state.get(it["id"], {})
        got = ig.call("GET", done["instagram"]["id"], {"fields": "text,media,hidden"})
        print(f"verify: {it['id']} instagram {json.dumps(got)}")
        got = th.call("GET", done["threads"]["id"], {"fields": "text,permalink,is_reply,replied_to,root_post"})
        print(f"verify: {it['id']} threads {json.dumps(got)}")


if __name__ == "__main__":
    sys.exit(verify() if sys.argv[1:] == ["verify"] else main())
