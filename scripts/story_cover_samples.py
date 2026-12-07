"""Preview only: five one-post stories in the approved cover look (aidaily/storycover.py), drawn from real queue posts.

    python3 scripts/story_cover_samples.py PHOTO_DIR OUT_DIR

PHOTO_DIR holds the licensed photo of each post, saved from the Commons file the post records (photo_file). Nothing is queued."""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from aidaily import desk, entities, storycover  # noqa: E402
from aidaily import render as R  # noqa: E402

# post id, photo file, object-position, logo name (None: no licensed logo), logo css, shade, [zoom, white logo, photo top]
SAMPLES = [
    ("2026-12-07-0821-1", "huang.jpg", "50% 14%", "Nvidia", "right:30px;top:600px;width:285px", "86% 36%", 1.0, True, 120),
    ("2026-12-07-0748-3", "schumer.jpg", "50% 8%", None, "", "", 1.0, False, 340),
    ("2026-12-07-0821-3", "tiktok.jpg", "50% 50%", "TikTok", "right:72px;top:560px;width:330px", "80% 34%", 1.0, True),
    ("2026-12-07-1005-2", "ratcliffe.jpg", "50% 8%", None, "", "", 1.0, False, 120),
    ("2026-12-07-1005-1", "pentagon.jpg", "40% 100%", None, "", "", 1.75),
]


# the post's own photo is of Putin; the headline leads with Ratcliffe, so the story shows the CIA's public-domain portrait of him
CREDIT = {"ratcliffe.jpg": "Photo: CIA, public domain, via Wikimedia Commons"}


def main(photos, out, only=None):
    photos, out = Path(photos), Path(out)
    out.mkdir(parents=True, exist_ok=True)
    for n, (pid, photo, pos, logo_name, logo_css, shade, *more) in enumerate(SAMPLES, 1):
        if only and str(n) != only:
            continue
        post = json.loads((ROOT / "queue" / pid / "post.json").read_text())
        logo = entities.logo(logo_name, fetch=False) if logo_name else None
        if logo_name == "Nvidia":  # Commons "NVIDIA logo white.svg", Apache 2.0 (owner, 7 Dec: permissive licences are allowed)
            logo = photos / "nvidia-white.svg"
        if logo_name == "TikTok":  # the full mark with the note, white for a dark ground (Commons "TikTok logo.svg", public domain)
            logo = photos / "tiktok-white.svg"
        meta = entities.logo_meta(logo_name) if logo else None  # TikTok: public domain, ByteDance
        html = storycover.story_cover(
            (photos / photo).resolve().as_uri(), post["headlines"][0], post.get("topic") or "News", CREDIT.get(photo, post.get("credit", "")),
            logo.resolve().as_uri() if logo else "", logo_css,
            ("Logo: Nvidia, Apache 2.0" if logo_name == "Nvidia" else f"Logo: {meta['name']}, {meta['licence'].lower()}") if meta or logo_name == "Nvidia" else "", pos, shade, *more)
        png = out / f"{n}-{pid[11:]}.png"
        R.shoot(html, png, 1080, 1920)
        problems = desk._gate(html, png, None, "", "", fmt="story")
        print(png.name, "gate:", problems or "clean")


if __name__ == "__main__":
    main(*sys.argv[1:4])
