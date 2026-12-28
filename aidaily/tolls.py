"""A later death toll of an event that already has an article: the article takes the new number, in place.

The repeat rule (desk.grave_repeat) keeps a new toll from becoming a second post, which left the first article on the old number.
Nothing is written by a model and nothing is sent: the number is swapped in the headline, one attributed sentence is added, and
the old text is kept on the record ("updates")."""
import json
import re
from datetime import timedelta

from . import copy, desk, publicevents

_N = r"(?P<n>\d[\d,]*\d|\d|" + "|".join(publicevents._WORDS) + r")"
_Q = r"(?P<q>(?:at least|more than|over|past|nearly|almost|about|around|some|up to|as many as|an estimated) )?"
TOLL = [re.compile(p, re.I) for p in (
    rf"\bkill(?:s|ed|ing)? {_Q}{_N}\b",
    rf"\b(?:death toll|deaths|toll)\b[^.;]{{0,60}}?\b(?P<verb>to|at|top|tops|past|pass|passes|reach|reaches|hits?|is) {_Q}{_N}\b",
    rf"\b{_Q}{_N} (?:people |workers |miners |passengers |women |men |soldiers |civilians |residents |peacekeepers |staff )?"
    r"(?:are |were |have been )?(?:dead|killed|dies?|died)\b")]
# only a story that says the number moved: two attacks on one city a day apart are two events, not a higher toll
ROSE = re.compile(r"\b(?:death toll|toll)\b|\b(?:rises?|rose|risen|climbs?|climbed) to\b", re.I)
# a number for a war, a year, a season or a ministry's running count is not the toll of the event the article is about
TOTAL = re.compile(r"\b(?:since|total|totals|overall|cumulative|so far|to date|war|wars|conflict|campaign|offensive|uprising|crackdown|"
                   r"season|monsoon|summer|winter|this (?:year|month|week)|in (?:19|20)\d\d|years?|months|weeks|across|nationwide|countrywide)\b|\bministry\b.*\btoll\b|"
                   r"\btoll\b.*\bministry\b", re.I)
EPIDEMIC = re.compile(r"\b(?:epidemic|outbreak|pandemic|ebola|cholera|mpox|measles|dengue|covid|virus|disease|flu|mers|famine|"
                      r"heatwave|heat wave)\b", re.I)
# a toll that grows more than tenfold and by more than 100 is another count, unless the event is one of these and both name it
DISASTERS = [re.compile(p, re.I) for p in (r"\b(?:earth)?quake\b", r"\btsunami\b", r"\b(?:cyclone|hurricane|typhoon)\b",
                                           r"\bcollapse[ds]?\b")]
ATTRIBUTED = re.compile(r"\b(?:says?|said|according to|reports?|reported|claims?|claimed|told|officials?|police|ministry|agency)\b", re.I)


def _int(word):
    return int(publicevents._WORDS.get(word.lower(), word).replace(",", ""))


def found(text):
    """The death numbers of `text`, as (number, start, end, qualifier). The span covers the qualifier and the number; the
    qualifier is "", "at least", "more than" or "inexact" ("nearly 100" is not 100)."""
    out = []
    for rx in TOLL:
        for m in rx.finditer(text or ""):
            q = (m["q"] or "").strip().lower()
            if not q and (m.groupdict().get("verb") or "").lower() in ("top", "tops", "past", "pass", "passes"):
                q = "more than"
            qual = {"": "", "at least": "at least", "more than": "more than", "over": "more than", "past": "more than"}.get(q, "inexact")
            row = (_int(m["n"]), m.start("q") if m["q"] else m.start("n"), m.end("n"), qual)
            if row[:3] not in [o[:3] for o in out]:
                out.append(row)
    return out


def _sentences(text):
    return [s for s in re.split(r"(?<=[.!?])\s+", (text or "").strip()) if s]


def _texts(story):
    """{newsroom: [the sentences of its own titles and summaries]}."""
    rows = {}
    for r in [{"outlet": story.get("source", ""), "title": story.get("title", ""), "summary": story.get("summary", "")},
              *(story.get("reports") or [])]:
        name = desk.outlet(r.get("outlet") or "")
        if name and name not in desk.CONFIG["not_sources"]:
            rows.setdefault(name, []).extend(_sentences(r.get("title")) + _sentences(r.get("summary")))
    return rows


def newer(story, post, old):
    """(number, qualifier, two newsrooms) when two newsrooms of `story` give the same exact death number above `old` for this
    event, else None."""
    rooms = _texts(story)
    said = " ".join(s for rows in rooms.values() for s in rows)
    about = f"{story.get('title', '')} {post['headlines'][0]}"
    if not ROSE.search(said) or EPIDEMIC.search(f"{said} {post['headlines'][0]} {post.get('dek', '')} {post.get('body', '')}"):
        return None
    by = {}
    for name, sentences in rooms.items():
        for sentence in sentences:
            for n, _, _, qual in found(sentence):
                if n > old:
                    by.setdefault(n, []).append((name, qual, sentence))
    for new in sorted(by, reverse=True):
        names = sorted({name for name, _, _ in by[new]})
        if len(names) < 2:
            continue
        # the highest number two newsrooms give is judged; when it is refused, no lower one is taken in its place
        quals = [q for _, q, _ in by[new]]
        if "inexact" in quals or any(TOTAL.search(s) for _, _, s in by[new]):
            return None
        same_disaster = any(d.search(story.get("title", "")) and d.search(post["headlines"][0]) for d in DISASTERS)
        if new > 10 * old and new - old > 100 and not same_disaster:
            return None
        qual = ("at least" if "at least" in quals else "more than" if all(q == "more than" for q in quals)
                else "at least" if "more than" in quals else "")
        return new, qual, names[:2]
    return None


def _swap(text, old, new, qual):
    """`text` with every death toll equal to `old` written as the new one."""
    for n, start, end, _ in sorted(found(text), key=lambda r: -r[1]):
        if n == old:
            said = f"{qual} {new:,}".strip()
            if text[start].isupper():
                said = said[0].upper() + said[1:]
            text = text[:start] + said + text[end:]
    return text


def _still_says(text, old):
    words = "|".join(w for w, v in publicevents._WORDS.items() if v.replace(",", "") == str(old))
    return bool(re.search(rf"(?<![\d,.])(?:{old}|{old:,})(?!\d|[,.]\d)" + (rf"|\b(?:{words})\b" if words else ""), text, re.I))


def _same(story, post):
    head_ = post["headlines"][0]
    return (desk.grave_repeat(story.get("title", ""), story.get("summary", ""), [{"headline": head_, "dek": post.get("dek") or ""}])
            and len(copy._stems(story.get("title", "")) & copy._stems(head_)) >= 2)


def updated(post, story, t):
    """The post with the story's newer toll, or None when there is nothing to change or it cannot be written truthfully."""
    head_, dek = post["headlines"][0], post.get("dek") or ""
    have = [n for n, _, _, _ in found(head_) or found(dek)]
    if not have:
        return None
    old = max(have)
    got = newer(story, post, old)
    if not got:
        return None
    new, qual, (a, b) = got
    heads = post["headlines"] + ([post["cover"]] if post.get("cover") else [])
    # "police say 12" must not become "police say 40": an attributed headline is left alone, an attributed sentence goes
    if any(ATTRIBUTED.search(h) and old in [n for n, _, _, _ in found(h)] for h in heads):
        return None

    def rewrite(text):
        kept = []
        for s in _sentences(text):
            if old not in [n for n, _, _, _ in found(s)]:
                kept.append(s)
            elif not ATTRIBUTED.search(s):
                kept.append(_swap(s, old, new, qual))
        return " ".join(kept)
    trial = json.loads(json.dumps(post))
    was = {k: post.get(k) for k in ("headlines", "cover", "dek", "body", "supported")}
    trial["headlines"] = [_swap(h, old, new, qual) for h in post["headlines"]]
    if post.get("cover"):
        trial["cover"] = _swap(post["cover"], old, new, qual)
    if dek:
        trial["dek"] = rewrite(dek)
        if not trial["dek"]:
            return None
    body = "\n".join(x for x in (rewrite(p) for p in (post.get("body") or "").split("\n")) if x)
    said = f"{qual} {new:,}".strip()
    # the old number anywhere else on the page would stand beside the new one
    shown = [*trial["headlines"], trial.get("cover") or "", trial.get("dek") or "", body, post.get("so_what") or "",
             post.get("consequence") or "", str(post.get("figure") or "")]
    if any(_still_says(x, old) for x in shown):
        return None
    trial["body"] = "\n".join(x for x in (f"The death toll has risen to {said}, according to {a} and {b}.", body) if x)
    trial["supported"] = copy.fingerprint(trial["headlines"][0], trial.get("dek", ""), trial["body"])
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
