"""The three About stories of the Instagram profile's highlight, in the approved story look (storyfamily.stage).

Slide 1 says what BoardRead is, slide 2 what it posts (a real cover, story and Short as thumbnails), slide 3 how it checks and
corrects. The photos and thumbnails are in brand/about/src/ with their credits (credits.json); the frames are brand/about/about-N.jpg.

The frames are drawn here, on a machine, and committed. The desk's daily run then calls seed(): it copies each frame to the media
branch folder Instagram fetches it from and writes three story queue entries chained with "after", so they go out in order through
the ordinary publish step, once. An entry that already exists is left as it is (a story file is also the record of its send).
"""
import json
import re
import shutil
from pathlib import Path

from . import templates as T  # first: templates re-exports storyfamily, which imports it back
from . import storyfamily as F

e = T.e
HERE = Path(__file__).resolve().parent.parent
ABOUT = HERE / "brand" / "about"
SRC = ABOUT / "src"
IDS = [f"2026-12-08-1800-about-{n}" for n in (1, 2, 3)]
TITLES = ["About BoardRead: what it is", "About BoardRead: what it posts", "About BoardRead: how it checks and corrects"]
LABEL = "About"
EDITED = {"cover": "Photo: Senate Democrats, CC BY 2.0, via Wikimedia Commons. Edited",
          "short": "Photo: Office of the Director of National Intelligence, Public domain, via Wikimedia Commons. Edited"}


def _uri(name):
    return (SRC / name).resolve().as_uri()


def _credit(key):
    return json.loads((SRC / "credits.json").read_text())[key]["credit"]


def _para(text, size=44, color=F.DIM, top=34, weight=500):
    return (f'<div style="margin-top:{top}px;font-size:{size}px;font-weight:{weight};line-height:1.2;letter-spacing:-0.01em;'
            f'color:{color};text-wrap:pretty;padding-right:8px">{e(text)}</div>')


def slide_1():
    body = (F._kicker(LABEL)
            + F._head("Business and<br>world news.", 124, lh=1.0)
            + _para("Markets, the economy, politics, technology and AI.", 46, F.WHITE, 36, 600)
            + _para("Each story is written from the reporting of the newsrooms it names, and links to each original.", 44)
            + _para("Written by AI from the sources listed.", 36, F.MUTE, 40, 600))
    return F.stage(body, label="", foot="", photo=_uri("glass.jpg"), credit=_credit("glass"))


def _column(thumb, h, title, text):
    return (f'<div style="width:296px;display:flex;flex-direction:column;justify-content:flex-end">'
            f'<img data-bleed src="{_uri(thumb)}" style="display:block;width:296px;height:{h}px;object-fit:cover;border-radius:6px;'
            f'box-shadow:0 10px 40px rgba(0,0,0,.55)">'
            f'<div style="margin-top:22px;font-size:36px;font-weight:800;letter-spacing:-0.02em">{e(title)}</div>'
            f'<div style="margin-top:8px;font-size:27px;font-weight:500;line-height:1.22;color:{F.DIM}">{e(text)}</div></div>')


def slide_2():
    cols = (_column("thumb-cover.jpg", 370, "Covers", "One photo and headline for each story.")
            + _column("thumb-story.jpg", 526, "Stories", "The number, a quiz, who is this, markets, top 5.")
            + _column("thumb-short.jpg", 526, "Shorts", "Videos of about 30 seconds.")
            )
    body = (F._head("What it<br>posts.", 124, lh=1.0)
            + f'<div style="margin-top:56px;display:flex;justify-content:space-between;align-items:flex-end">{cols}</div>')
    return F.stage(body, label="", foot="", photo=_uri("street.jpg"), credit=[_credit("street"), EDITED["cover"], EDITED["short"]],
                   align="flex-start")


def _point(title, text):
    return (f'<div style="margin-top:44px;padding-top:30px;border-top:1px solid {F.HAIR}">'
            f'<div style="font-size:44px;font-weight:800;letter-spacing:-0.02em">{e(title)}</div>'
            f'<div style="margin-top:10px;font-size:40px;font-weight:500;line-height:1.2;color:{F.DIM};text-wrap:pretty">{text}</div></div>')


def slide_3():
    body = (F._kicker(LABEL)
            + F._head("How it checks<br>and corrects.", 112, lh=1.0)
            + _point("Sources", "Every article lists its newsrooms and links to each original.")
            + _point("Checks", "Code checks the text before it goes out. Every number has to appear in the source.")
            + _point("Corrections", "Every fix and withdrawal is public at <b style=\"color:#fff\">boardread.news/corrections</b>."))
    return F.stage(body, label="", foot="", photo=_uri("facade.jpg"), credit=_credit("facade"))


SLIDES = [slide_1, slide_2, slide_3]


def render(out_dir, names=("about-1", "about-2", "about-3")):
    """Draw the three frames to out_dir as JPEGs, returning [(name, html, problems)]: problems are the desk's visual gate's."""
    from . import desk
    from . import render as R
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    done = []
    for name, build in zip(names, SLIDES):
        html = build()
        png = out_dir / f"{name}.png"
        R.shoot(html, png, 1080, 1920)
        problems = desk._gate(html, png, None, "", "", fmt="story")
        R.jpeg(png)
        png.unlink()
        done.append((name, html, problems))
    return done


def seed(queue, media, now, save):
    """Queue the three frames once. queue, media: the desk's folders; now: the desk's clock; save: desk._save. Returns the ids queued.
    Each later frame waits for the one before it (desk._answer_state), and none goes to the Facebook Page ("only")."""
    made = []
    for n, pid in enumerate(IDS, 1):
        if (queue / pid / "post.json").exists():
            continue
        frame = ABOUT / f"about-{n}.jpg"
        if not frame.exists():
            print(f"{pid}: {frame.name} is missing, About stories not queued")
            return made
        folder = media / pid
        folder.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(frame, folder / "story.jpg")
        stamp = now().isoformat(timespec="seconds")
        post = {"id": pid, "kind": "story", "created": stamp, "publish_after": stamp, "status": "queued", "story": "story.jpg",
                "urls": [], "headlines": [TITLES[n - 1]], "only": "instagram", "about": n}
        if n > 1:
            post["after"] = IDS[n - 2]
        save(queue / pid / "post.json", post)
        made.append(pid)
        print(f"queued {pid}: {TITLES[n - 1]}")
    return made
