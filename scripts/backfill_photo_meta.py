"""Store photo_meta on posts built before E027, from what the post already holds: the Commons file name, the drawn
credit (creator, licence) and the file's page. Nothing is fetched and no credit is rewritten.

usage: python3 scripts/backfill_photo_meta.py [--days 7] [--dry]
A post is changed only when the credit parses and names the file it belongs to. The rest are listed, with the reason.
Logos are not backfilled: no source was stored for them, so a logo on an old post stays unsourced.
"""
import argparse
import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from aidaily import desk, photometa  # noqa: E402


def backfill(post):
    """(changed, reasons it could not be): fills photo_meta and each card photo's meta in place."""
    changed, skipped = False, []
    pairs = [(post, post.get("photo_file"), post.get("credit"), "photo_meta")] if post.get("photo_file") else []
    pairs += [(ph, ph.get("file"), ph.get("credit"), "meta") for ph in post.get("photos") or [] if ph.get("file")]
    for holder, file_, credit, key in pairs:
        if holder.get(key):
            continue
        if holder is post and post.get("credit_file") and post["credit_file"] != file_:
            skipped.append(f"credit belongs to {post['credit_file']!r}, not {file_!r}")
            continue
        meta = photometa.build(file_, credit)
        if meta:
            holder[key] = meta
            changed = True
        else:
            skipped.append(f"{file_!r}: credit {credit!r} has no creator and licence to record")
    return changed, skipped


def main(argv=None):
    a = argparse.ArgumentParser()
    a.add_argument("--days", type=int, default=7)
    a.add_argument("--dry", action="store_true")
    args = a.parse_args(argv)
    since = (datetime.now(timezone.utc) - timedelta(days=args.days)).strftime("%Y-%m-%d")
    done = left = 0
    for path in sorted(desk.QUEUE.glob("*/post.json")):
        post = json.loads(path.read_text())  # raw: desk.posts() marks withdrawn posts deleted and that must not be saved
        if post.get("id", "")[:10] < since or post.get("kind") == "data":
            continue
        changed, skipped = backfill(post)
        if changed and not args.dry:
            desk._save(path, post)
        done += changed
        for why in skipped:
            left += 1
            print(f"{post.get('id')} [{post.get('status')}]: {why}")
    print(f"photo_meta: {done} posts {'would be ' if args.dry else ''}filled, {left} photos left without")
    return 0


if __name__ == "__main__":
    sys.exit(main())
