"""A later death toll of an event that already has an article: the article takes the new number, in place.

The repeat rule (desk.grave_repeat) keeps a new toll from becoming a second post, which left the first article on the old number.
Nothing is written by a model and nothing is sent: the number is swapped in the headline, one attributed sentence is added, and
the old text is kept on the record ("updates")."""
import json
import re
from datetime import timedelta

from . import copy, desk, publicevents

_N = r"(\d[\d,]*|" + "|".join(publicevents._WORDS) + r")"
_AT = r"(?:(?:at least|more than|over|past|nearly) )?"
TOLL = [re.compile(p, re.I) for p in (
    rf"\bkill(?:s|ed|ing)? {_AT}{_N}\b",
    rf"\b(?:death toll|deaths|toll)\b[^.;]{{0,60}}?\b(?:to|at|top|tops|past|pass|passes|reach|reaches|hits?|is) {_AT}{_N}\b",
    rf"\b{_N} (?:people |workers |miners |passengers )?(?:are |were |have been )?(?:dead|killed|dies?|died)\b")]
# only a story that says the number moved: two attacks on one city a day apart are two events, not a higher toll
ROSE = re.compile(r"\b(?:death toll|toll)\b|\b(?:rises?|rose|risen|climbs?|climbed) to\b", re.I)


def _int(word):
    return int(publicevents._WORDS.get(word.lower(), word).replace(",", ""))


def found(text):
    """The death numbers of `text`, as (number, the digits or word as written, where it starts)."""
    out = []
    for rx in TOLL:
        for m in rx.finditer(text or ""):
            out.append((_int(m.group(1)), m.group(1), m.start(1)))
    return out


def newer(story, old):
    """(number, two newsrooms) when two newsrooms of `story` give the same death number above `old`, else None."""
    rooms = publicevents.newsroom_texts(story)
    if not any(ROSE.search(t) for t in rooms.values()):
        return None
    by = {}
    for name, text in rooms.items():
        for n, _, _ in found(text):
            if n > old and name not in by.setdefault(n, []):
                by[n].append(name)
    best = max((n for n, who in by.items() if len(who) >= 2), default=None)
    return None if best is None else (best, sorted(by[best])[:2])


def _swap(text, old, new):
    for n, word, at in found(text):
        if n == old:
            return text[:at] + f"{new:,}" + text[at + len(word):]
    return text


def _same(story, post):
    head_ = post["headlines"][0]
    return (desk.grave_repeat(story.get("title", ""), story.get("summary", ""), [{"headline": head_, "dek": post.get("dek") or ""}])
            and len(copy._stems(story.get("title", "")) & copy._stems(head_)) >= 2)


def updated(post, story, t):
    """The post with the story's newer toll, or None when there is nothing to change."""
    head_, dek = post["headlines"][0], post.get("dek") or ""
    have = [n for n, _, _ in found(head_) or found(dek)]
    if not have:
        return None
    old = max(have)
    got = newer(story, old)
    if not got:
        return None
    new, (a, b) = got
    line = f"The death toll has risen to {new:,}, according to {a} and {b}."
    trial = json.loads(json.dumps(post))
    was = {k: post.get(k) for k in ("headlines", "cover", "dek", "body", "supported")}
    trial["headlines"] = [_swap(h, old, new) for h in post["headlines"]]
    if post.get("cover"):
        trial["cover"] = _swap(post["cover"], old, new)
    if found(dek):
        trial["dek"] = line
        trial["body"] = post.get("body") or ""
    else:
        trial["body"] = "\n".join(x for x in (line, post.get("body")) if x)
    trial["supported"] = copy.fingerprint(trial["headlines"][0], trial.get("dek", ""), trial.get("body", ""))
    trial.setdefault("updates", []).append({"at": t.isoformat(timespec="seconds"), "toll": new, "newsrooms": [a, b], "was": was})
    return trial


def update_articles(stories, t=None):
    """Brings recent articles about a deadly event up to the newest toll two newsrooms give; returns their ids."""
    t = t or desk.now()
    cut = t - timedelta(hours=desk.GRAVE_HOURS)
    rows = [(p, path) for p, path in desk.posts() if not p.get("kind") and p.get("status") in ("web", "published")
            and p.get("headlines") and (desk._stamp(p.get("created", "")) or cut) > cut]
    done = []
    for story in stories:
        for i, (post, path) in enumerate(rows):
            if not _same(story, post):
                continue
            trial = updated(post, story, t)
            if not trial:
                continue
            before = {str(x) for x in desk.audit(post)}
            if problems := [x for x in desk.audit(trial) if str(x) not in before]:
                print(f"{post['id']}: newer death toll not written: {str(problems[0])[:120]}")
                continue
            desk._save(path, trial)
            rows[i] = (trial, path)
            done.append(post["id"])
            print(f"{post['id']}: death toll updated to {trial['updates'][-1]['toll']}")
    return done
