"""The manual upload lane (.github/workflows/long-upload.yml): one video from a draft release, never the same file or title
twice. `claim DIR` checks the files and writes the upload down, the workflow commits that, then `upload DIR` sends it with
the Shorts credential (youtube.upload only). A claim whose upload failed stays: a broken transfer may still have published,
so the owner looks at the channel and removes the entry from state/long-uploads.json by hand."""
import hashlib
import json
import os
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from aidaily import channel, desk, shorts  # noqa: E402

LEDGER = "long-uploads.json"
FILES = ("video.mp4", "yt_meta.json", "thumbnail.jpg")
THUMB_URL = "https://www.googleapis.com/upload/youtube/v3/thumbnails/set"


def _ledger():
    return desk._load(desk.STATE / LEDGER, {"attempted": {}})


def claim(folder, sha256, release, want_notify, http=shorts._http):
    folder = Path(folder)
    missing = [f for f in FILES if not (folder / f).is_file() or not (folder / f).stat().st_size]
    if missing:
        sys.exit(f"missing from the draft release: {', '.join(missing)}")
    got = hashlib.sha256((folder / "video.mp4").read_bytes()).hexdigest()
    if got != sha256.lower():
        sys.exit(f"video.mp4 is not the file named: its sha256 is {got}")
    title = json.loads((folder / "yt_meta.json").read_text())["snippet"]["title"]
    ledger, live = _ledger(), channel.feed(http)
    if got in ledger["attempted"]:
        sys.exit("refused: this file was already uploaded, or an upload of it was started (state/long-uploads.json)")
    rows = channel.uploads(live)
    if channel.norm(title) in {channel.norm(r["title"]) for r in rows}:
        sys.exit(f"refused: a video with this title was already published: {title}")
    told = channel.covered(title, rows)
    if told:
        print(f"::warning::the channel told this story in the last {channel.SAME_STORY_HOURS} hours: {told['title']}")
    wait = channel.too_soon(rows)
    if wait:
        print(f"::warning::{wait}")
    notify = want_notify and channel.may_notify(rows)
    if want_notify and not notify:
        print(f"notify: off, {channel.NOTIFY_PER_DAY} uploads already asked for it in 24 hours")
    ledger["attempted"][got] = {"at": desk.now().isoformat(timespec="seconds"), "title": title, "release": release,
                                "notify": notify}
    desk._save(desk.STATE / LEDGER, ledger)


def upload(folder, sha256, http=shorts._http):
    folder = Path(folder)
    ledger = _ledger()
    rec = ledger["attempted"][sha256.lower()]
    if rec.get("video_id"):
        sys.exit("refused: already uploaded")
    token = shorts.access_token(http)
    meta = json.loads((folder / "yt_meta.json").read_text())
    rec["video_id"] = shorts.upload(folder / "video.mp4", meta, token, http, notify=rec["notify"])
    desk._save(desk.STATE / LEDGER, ledger)
    print("video id", rec["video_id"], "notify", rec["notify"], flush=True)
    code, _, raw = http("POST", f"{THUMB_URL}?videoId={rec['video_id']}",
                        {"Authorization": f"Bearer {token}", "Content-Type": "image/jpeg"}, (folder / "thumbnail.jpg").read_bytes())
    if code != 200:  # the video is up: say so, do not fail the upload
        print(f"::warning::thumbnail refused ({code}): {shorts._reason(raw)}")


def main(argv, env=os.environ):
    step, folder = argv
    sha, release = env.get("SHA256", ""), env.get("RELEASE", "")
    if not re.fullmatch(r"[0-9a-fA-F]{64}", sha):
        sys.exit("sha256 must be 64 hex digits")
    if step == "claim":
        claim(folder, sha, release, env.get("NOTIFY", "true") != "false")
    elif step == "upload":
        upload(folder, sha)
    else:
        sys.exit(f"unknown step {step}")


if __name__ == "__main__":
    main(sys.argv[1:])
