"""Read Commons again for every photo the live posts draw and list where the record is wrong.

usage: python3 scripts/verify_photos.py [--status published,web,queued] [--hash] [--json FILE]

For each post with a photo: Commons' own creator and licence for the file (photometa.truth), whether the desk may still draw
it (free licence, no ShareAlike/NonCommercial/NoDerivatives, no agency), and whether the stored credit says the same. With
--hash the image the card was cut from (photo.jpg on the media branch, read with git) is compared with Commons' thumbnail
of the named file, which catches a record that names another file than the one drawn. Nothing is written to queue/ or
state/: the corrected credit and photo_meta values are printed (and saved with --json) for whoever edits the records.
Needs the network (Commons) and, for --hash, `git fetch origin media`.
"""
import argparse
import json
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from aidaily import desk, entities, photometa  # noqa: E402


def drawn_hash(post_id):
    """dhash of the post's photo.jpg on the media branch, or None."""
    r = subprocess.run(["git", "-C", str(ROOT), "show", f"origin/media:{post_id}/photo.jpg"], capture_output=True)
    return photometa.dhash(r.stdout) if r.returncode == 0 and r.stdout else None


def commons_hash(filename):
    try:
        info = entities._commons_info(filename, width=400)
        return photometa.dhash(entities._get(info.get("thumburl") or info["url"], raw=True))
    except Exception:  # noqa: BLE001
        return None


def verify(post, hashes=False, cache=None):
    """[difference, ...] for one post; each {kind, file, stored, commons, fix}. Empty when the record is right."""
    cache = {} if cache is None else cache
    out = []
    for label, f, credit, _meta in photometa._files(post):
        t = photometa.truth(f)
        if t is None:
            out.append({"kind": "commons unreachable", "file": f, "stored": credit, "commons": None, "fix": None})
            continue
        if not t["ok"]:
            out.append({"kind": "may not be drawn", "file": f, "why": t["why"], "stored": credit,
                        "commons": f"{t['creator']}, {t['licence']}", "fix": "drop the photo (typographic card)"})
        elif photometa.parse_credit(credit) != (t["creator"], t["licence"]):
            out.append({"kind": "credit differs", "file": f, "stored": credit, "commons": t["credit"],
                        "fix": {"credit": t["credit"], "photo_meta": photometa.build_verified(f, t["credit"])}})
        if post.get("credit_file") and post["credit_file"] != post.get("photo_file") and label == "photo":
            out.append({"kind": "credit_file is another file", "file": f, "stored": post["credit_file"], "commons": f, "fix": {"credit_file": f}})
        if hashes and label == "photo":
            d = cache.setdefault(post["id"], drawn_hash(post["id"]))
            c = cache.setdefault(f, commons_hash(f))
            if d is not None and c is not None and photometa.distance(d, c) > 14:
                out.append({"kind": "photo.jpg is not the named file", "file": f, "stored": post["id"],
                            "commons": f"distance {photometa.distance(d, c)} of 64", "fix": "name the file that was drawn"})
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--status", default="published,web,queued")
    ap.add_argument("--hash", action="store_true")
    ap.add_argument("--json")
    args = ap.parse_args()
    photometa.LIVE = True
    want = set(args.status.split(","))
    rows = sorted((p for p, _ in desk.posts() if p.get("status") in want and photometa._files(p)), key=lambda p: p["id"])
    cache, report, files = {}, {}, set()
    for p in rows:
        new = [f for _, f, _, _ in photometa._files(p) if f not in files]
        files.update(new)
        diffs = verify(p, args.hash, cache)
        if new:
            time.sleep(0.15)  # Commons answers a burst with 429
        if diffs:
            report[p["id"]] = {"status": p["status"], "headline": p["headlines"][0], "differences": diffs}
    print(f"{len(rows)} posts with photos, {len(files)} files, {len(report)} posts differ")
    for pid, r in report.items():
        for d in r["differences"]:
            print(f"{pid} [{r['status']}] {d['kind']}: {d['file']}\n    stored : {d['stored']}\n    commons: {d['commons']}"
                  + (f" ({d['why']})" if d.get("why") else ""))
    if args.json:
        Path(args.json).write_text(json.dumps(report, indent=1, ensure_ascii=False))
    return 1 if report else 0


if __name__ == "__main__":
    sys.exit(main())
