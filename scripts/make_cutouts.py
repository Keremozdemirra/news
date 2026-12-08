"""Cut-outs for the covers about to be drawn, made on a Mac with Apple's Vision (aidaily/cutout.py).

    python3 scripts/make_cutouts.py <out dir> [--all]

The cover puts a company's logo between the photo and a cut-out of the person (cards._scene_logo). The desk publishes from
Linux, where nothing makes a cut-out (the one open model found was trained on a dataset with non-commercial terms and nothing
establishes its weights' licence: not used), so the cutouts.yml runs this on a macOS runner and uploads the files as an
artifact that publish.yml fetches; restyle.run then draws the card again with them in the cache.

For every queued, unsent post that carries a logo and whose photo is a person's and whose stored photo is in media/<id>/photo.jpg, the cut-out is made
(the file is named by the photo's bytes, cutout.name_for) and copied to <out dir>. --all includes posts of any status (a local
test). Always exits 0: a failure here costs a card its logo edit, never a post.
"""
import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))


def main(argv):
    from aidaily import cutout, desk
    out = Path(argv[0]) if argv else Path("cutouts-out")
    every = "--all" in argv
    out.mkdir(parents=True, exist_ok=True)
    desk.CONFIG.setdefault("growth", {})["cutouts"] = True
    made = tried = 0
    for post, _path in desk.posts():
        photo = desk.MEDIA / post.get("id", "") / "photo.jpg"
        if post.get("photo_kind") != "person" or not photo.exists() or not (every or post.get("logo_names")):
            continue   # a cut-out only stands between the photo and a logo (cards._scene_logo); --all ignores that, for a local test
        if not every and (post.get("status") != "queued" or post.get("media_id") or post.get("attempted")):
            continue
        tried += 1
        try:
            cut = cutout.make(photo)
        except Exception as e:  # noqa: BLE001
            print(f"cutouts: {post['id']}: {type(e).__name__}: {str(e)[:120]}")
            continue
        if cut:
            shutil.copy(cut, out / cut.name)
            on_stage = cutout.make(photo, stage=True)   # the matte for a subject staged on a dark field (cards._scene_logo)
            if on_stage:
                shutil.copy(on_stage, out / on_stage.name)
            made += 1
            print(f"cutouts: {post['id']}: {cut.name}")
        else:
            print(f"cutouts: {post['id']}: no subject found")
    print(f"cutouts: {made} made for {tried} posts")


if __name__ == "__main__":
    try:
        main(sys.argv[1:])
    except Exception as e:  # noqa: BLE001
        print(f"cutouts: failed ({type(e).__name__}: {str(e)[:160]}); the covers are drawn without them")
