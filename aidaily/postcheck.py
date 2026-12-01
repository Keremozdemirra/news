"""The last read of a post's words before it leaves the site: what a copy editor would send back.

Audit 2026-12-01 found, on posts already out: a sentence opening in lowercase after a cut attribution ("…Aboud. the
attacks…"), two sentences in a row opening alike ("Lawmakers are set to question … Lawmakers are set to probe …"), a
dek that only says the headline again (Canada's 2.2%), and detail slides with no report under the dek. reasons()
lists them; desk.social_allowed keeps a post with any of them on the site, and the daily approval queue (built
separately) reads the same list, so a person sees why a post was held.

contribution() answers the owner's other rule of 1 Dec 2026 (every post carries something BoardRead added: a
primary-source figure, a chart, history, or why it matters). It is reported here for the queue and not yet enforced:
on 1 Dec nearly every post would fail it, which is the owner's call to switch on (desk.json growth.contribution)."""
import re

from . import copy as C

# a word before a full stop that does not end a sentence: "Apple Inc. said", "Sen. Warren"
ABBR = {"inc", "corp", "co", "ltd", "llc", "plc", "jr", "sr", "st", "no", "vs", "etc", "approx", "gov", "sen", "rep",
        "mr", "mrs", "ms", "dr", "prof", "gen", "lt", "col", "capt", "sgt", "dept", "univ", "est", "fig"}
LOWER_START = re.compile(r"\b([A-Za-z][A-Za-z'’-]*)([.!?])[\"”’)]?\s+([a-z])")


def lowercase_starts(text):
    """The sentences that open in lowercase, as the few words around the break."""
    out = []
    for m in LOWER_START.finditer(text or ""):
        word = m.group(1)
        if m.group(2) == "." and (word.lower() in ABBR or len(word) == 1 or word.isupper()):
            continue
        out.append(text[max(0, m.start()):m.end() + 12].strip())
    return out


def capitalise_starts(text):
    """The text with every sentence opening in a capital: a cut attribution ("Euronews says the appointment ...")
    leaves the clause's first word lowercase."""
    def up(m):
        word = m.group(1)
        if m.group(2) == "." and (word.lower() in ABBR or len(word) == 1 or word.isupper()):
            return m.group(0)
        return m.group(0)[:-1] + m.group(3).upper()
    return LOWER_START.sub(up, text or "")


def _opener(sentence, n=2):
    return " ".join(re.findall(r"[a-z0-9']+", (sentence or "").lower())[:n])


def repeated_openers(text):
    """Two sentences in a row of the report that open with the same three words ("Lawmakers are set to …")."""
    s = C.sentences(text or "")
    return [b[:40] for a, b in zip(s, s[1:]) if len(_opener(a, 3).split()) == 3 and _opener(a, 3) == _opener(b, 3)]


def dek_restates(headline, dek):
    """The dek adds nothing to the headline: its numbers are all the headline's and most of its words are too."""
    if not dek:
        return False
    nums = C._numbers(dek)
    if nums and not nums <= C._numbers(headline):
        return False
    a = C._stems(dek)
    share = len(a & C._stems(headline)) / len(a) if a else 1
    return share >= (0.4 if nums else 0.7)


def reasons(post):
    """What is wrong with the post's words, [] when nothing is."""
    head_ = ((post.get("headlines") or [post.get("headline") or ""])[0]) or ""
    dek, body = post.get("dek") or "", post.get("body") or ""
    out = []
    for field, text in (("headline", head_), ("dek", dek), ("body", body)):
        for bit in lowercase_starts(text):
            out.append(f"{field}: sentence opens in lowercase ({bit!r})")
    for bit in repeated_openers(body):
        out.append(f"two sentences in a row open alike ({bit!r})")
    if dek_restates(head_, dek):
        out.append("dek says the headline again")
    if not body.strip():
        out.append("no report under the dek")
    return out


def contribution(post):
    """What BoardRead added to the newsrooms' report, '' when nothing: a checked primary-source figure or context
    sentence (enrich), a why-it-matters line, or a data chart."""
    if post.get("context"):
        return "primary-source context"
    if (post.get("figure") or "").strip():
        return "figure"
    if (post.get("so_what") or "").strip():
        return "why it matters"
    if post.get("chart") or post.get("datacard"):
        return "chart"
    return ""


def review(post):
    """Everything the daily approval queue shows beside a post, in one place: {"words": [...], "photo": "" or why the
    photo fails, "contribution": what BoardRead added or ""}. Reads the post only; changes nothing."""
    from . import photofit
    photo = ""
    if post.get("visual") != "none" and post.get("photo_file") and post.get("photo_kind") != "person":
        head_ = (post.get("headlines") or [post.get("headline") or ""])[0]
        known = [post.get("company") or "", post.get("venue") or ""] + list(post.get("orgs") or [])
        if not photofit.depicts(post["photo_file"], f"{head_}. {post.get('dek') or ''}", known):
            photo = f"photo {post['photo_file']!r} shows nothing the headline or dek names"
    return {"words": reasons(post), "photo": photo, "contribution": contribution(post)}
