"""A story of the day's size reaches every channel. 28 Dec 2026: the US strike on Cuba (10.9, four newsrooms in eight minutes) went to the
website only: no Instagram slot had begun at 07:43, the picture search found nothing, and a card without a photo is sent nowhere.

"Big" is read from what a post already carries: its score and how many newsrooms had it within a short time, or the checker's
weight and how many newsrooms have it at all (desk.json big_story).
A big story has a place kept for it (at most per_day of them in 24 hours) past the desk's own slots and daily counts. Meta's limit,
the spacing between sends, blocks, fact checks, the QA gate and the licence rules hold as for any story."""
import re
from datetime import datetime, timedelta
from pathlib import Path


def _desk():
    from . import desk
    return desk


def _cfg():
    return _desk().CONFIG.get("big_story") or {}


def newsrooms_within(coverage, minutes):
    """The most different newsrooms that reported within `minutes` of one another; `coverage` is [[name, time], ...]."""
    rows = []
    for row in coverage or []:
        try:
            rows.append((datetime.fromisoformat(row[1]), str(row[0])))
        except (ValueError, TypeError, IndexError):
            continue
    rows.sort()
    span = timedelta(minutes=minutes)
    return max((len({n for at, n in rows[i:] if at - first <= span}) for i, (first, _) in enumerate(rows)), default=0)


def is_big(post):
    """Two ways in, each only for stories written since its own start, so neither rule reaches back. By score: "score" and
    "sources" newsrooms within "minutes" of one another. By weight: the checker's "weight" (copy.CHECK_PROMPT) and
    "newsrooms" newsrooms on record, however far apart, for a story the score undercounts (Finland, 28 Dec 2026: 8.0,
    a Russian missile over a NATO country, its second newsroom two hours after the first)."""
    c = _cfg()
    if not c or post.get("kind"):
        return False
    born = post.get("created") or "9"
    if ((post.get("score") or 0) >= c["score"] and born >= c.get("from", "")
            and newsrooms_within(post.get("coverage"), c["minutes"]) >= c["sources"]):
        return True
    return _big_by_weight(post, born, c)


def _big_by_weight(post, born, c):
    weight = post.get("weight")
    if not c.get("weight") or type(weight) is not int or weight < c["weight"] or born < c.get("weight_from", ""):
        return False
    if post.get("topic") in _desk().NO_SOCIAL_TOPICS:   # it could not go out, so it takes no place from one that can
        return False
    from . import outlets
    return len(outlets.newsrooms(post)) >= c["newsrooms"]


def meets(post, floor):
    """A platform's score floor, which a big story inside the reserve passes whatever its score."""
    return (post.get("score") or 0) >= floor or has_place(post)


def has_place(post):
    """True for a big story inside the reserve: fewer than per_day big stories that could go out were written in the 24 hours before it."""
    if not is_big(post):
        return False
    desk = _desk()
    at = post.get("created") or desk.now().isoformat(timespec="seconds")
    cut = (datetime.fromisoformat(at) - timedelta(hours=24)).isoformat()
    earlier = sum(1 for p, _ in desk.posts() if p.get("id") != post.get("id") and cut < (p.get("created") or "") < at
                  and p.get("status") not in ("held", "vetoed", "deleted") and is_big(p))
    return earlier < _cfg().get("per_day", 2)


def places(story, head_):
    """The places the story names, its own picture query first. "Port of Havana" is filed on Commons as "Havana Port" too."""
    from . import entities as E
    names = [story.get("image_query") or "", story.get("venue") or ""]
    names += [m.group(0) for m in E.PLACES.finditer(f"{head_} . {story.get('dek') or ''}")]
    out = []
    for name in (n.strip() for n in names):
        port = re.match(r"(?i)port of (.+)$", name)
        for form in [name] + ([f"{port[1]} Port", f"{port[1]} harbour"] if port else []):
            if form and form.lower() not in {x.lower() for x in out}:
                out.append(form)
    return out[:6]


def picture(story, head_, avoid=(), fetch=True):
    """(path, credit, file, kind) when the usual search found nothing for a big story, else None: a licensed picture of the person it
    names, then of a place it names. Every file passes fresh_photo's licence and subject checks and the picture check; the caption calls
    it an archive photo, as every Commons picture."""
    if not fetch:
        return None
    from . import entities as E
    from . import photoeye
    person = (story.get("person") or "").strip()
    tries = [("person", (person, True, story.get("person_role") or None))] if person else []
    for name in places(story, head_):
        tries += [("place", (name, False, None, mode)) for mode in ("venue-exact", "city", "query")]
    for kind, subject in tries:
        refused = set()
        for _ in range(3):
            try:
                path, credit, file_ = E.fresh_photo([subject], set(avoid) | refused, fetch=True, allow=f"{head_} {subject[0]}")
                if not file_:
                    break
                if (path and credit and "BY-SA" not in credit and not E.AI_MADE.search(file_)
                        and not (kind == "person" and E.photo_is_of(file_, person) is False)
                        and not photoeye.refuses(path, file_, dict(story, headline=head_))):
                    print(f"big story: {kind} picture of {subject[0]}: {file_}")
                    return Path(path), E.clean_credit(credit), file_, kind
                refused.add(file_)
            except Exception as e:  # noqa: BLE001  one failed lookup moves on to the next subject
                print(f"big story: picture of {subject[0]} failed: {str(e)[:120]}")
                break
    return None
