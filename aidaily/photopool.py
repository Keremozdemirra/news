"""Offline photo pool (E045): reviewed Commons photos by beat, tried when no scene in scenes.json fits.

aidaily/photopool/manifest.json lists each file with its beat and photo_meta (creator, licence, file_page, title);
the downscaled JPEGs sit beside it. Every file was looked at by a person (no recognisable private person, no logo as
the subject, no watermark, no text overlay, not made by AI) and passed entities.photo_ok at fetch time. The pool is
read only while desk.json growth.photo_pool is true; scripts/build_photo_pool.py rebuilds it."""
import json
import re
from pathlib import Path

from . import entities, photofit, relevance, scenes

HERE = Path(__file__).resolve().parent
DIR = HERE / "photopool"
MANIFEST = DIR / "manifest.json"
# a beat's story must score at least this on the beat's own terms (scenes.rule_score), the bar a scene rule has
MIN_SCORE = 2


def enabled():
    """desk.json growth.photo_pool; read on each call so a test or a config edit takes effect at once."""
    try:
        return bool(json.loads((HERE.parent / "desk.json").read_text()).get("growth", {}).get("photo_pool"))
    except (OSError, ValueError):
        return False


def load():
    try:
        return json.loads(MANIFEST.read_text())
    except (OSError, ValueError):
        return {"beats": {}, "photos": []}


def credit(item):
    m = item["photo_meta"]
    return f"Photo: {m['creator']}, {m['licence']}, via Wikimedia Commons"


def has(file_):
    return any(i["file"] == file_ for i in load()["photos"])


def _named(company, text):
    """The headline names the company; "Meta|Facebook" lists the names a company goes by."""
    names = [n for n in (company or "").split("|") if n]
    return any(re.search(r"(?<![A-Za-z])" + re.escape(n) + r"(?![A-Za-z])", text or "", re.I) for n in names)


def beat_of(title, text, data=None):
    """The beat an article is most about, or None (scenes.best_rule: it must score 2 and not tie)."""
    data = data or load()
    rules = [dict(r, id=b) for b, r in data["beats"].items()]
    rule = scenes.best_rule(rules, title, text)
    return rule["id"] if rule else None


def fits(item, title, text, data=None):
    """The pool photo suits this article: a company's premises when the headline names the company, a beat photo
    when the article is most about that beat."""
    if item.get("kind") == "hq":
        return _named(item.get("company", ""), title)
    return beat_of(title, text, data) == item["beat"]


def pick(headline, topic, used, last=None, batch=(), title=None, data=None, known=()):
    """(path, credit, file, alt) of a pool photo that fits, or four empty strings. Same rotation as scenes.photo:
    never one already in this run's batch or on a post in the last 48 h; least recently used first."""
    none = (None, "", "", "")
    if topic == "Sport" or topic not in scenes.FALLBACK_FOR:
        return none
    data = data or load()
    title = headline if title is None else title
    items = [i for i in data["photos"] if (DIR / i["path"]).exists() and fits(i, title, headline, data)
             and not (relevance.enabled() and relevance.problem(i["file"], headline, "scene", topic, alt=i.get("alt", ""),
                                                                headline=title, owners=known))
             # a beat is a reason to look, never a reason to print: the photo itself must show a name the story holds
             and photofit.depicts(i["file"], headline, known)
             # a head office nobody would know by sight needs its sign or to be the company's own picture (29 December)
             and (i.get("kind") != "hq" or entities.recognisable(i["file"], i.get("alt", ""), i.get("company", "").split("|")[0], "hq"))]
    # the company's own premises before a beat's general view
    for group in ([i for i in items if i.get("kind") == "hq"], [i for i in items if i.get("kind") != "hq"]):
        for item in scenes.order(group, used, last, seed=headline):
            if item["file"] in batch or scenes._recent(last, item["file"]):
                continue
            return DIR / item["path"], credit(item), item["file"], item.get("alt", "")
    return none
