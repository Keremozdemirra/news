"""One caption lint, before any send and over any published or queued caption (owner, 2 Dec 2026: "#pedrosnchez" and
"#l3harristechnologies" live, four captions with one tag, "Send this to a colleague who covers Hyundai" under a port
story, a "Send this on if you hold Berkshire Hathaway" ask under Warren Buffett's obituary, "Boardread" in a stray line).

A feed caption passes when it has three to five hashtags, none mangled and none over 18 characters (the "#" counts), the
"Name · Topic" line under the headline when the story names a company or person, one closing ask the desk's own lines
allow and none under a death or a tribute, the brand spelled BoardRead, and the AI line as its last line.

repair() mends what it can without a model: it drops a bad tag or an ask the story does not own, spells the brand, writes the
name line and the AI line from the record, and fills the tags from the same story fields the writer uses. A caption that
still fails after it is held by desk.audit and never sent. The payload lint (payload_problems) does the same sums for what
each other platform composes: it cannot rewrite text a platform builds itself, so a failing payload is not sent."""
import re
import unicodedata

from . import copy, desk

TAG_MAX_CHARS = desk.TAG_TOTAL_MAX  # "#" included (audit 2026-12-02: #l3harristechnologies is 22)
ASK = re.compile(r"^(?:Send this\b|Follow for\b)")
# an address, a handle or a path is not the brand's name in running text
_BRAND = re.compile(r"(?<![\w@./-])(?:[Bb][Oo][Aa][Rr][Dd][Rr][Ee][Aa][Dd]|Board Read)(?![\w-]|\.\w)")
_TAG = re.compile(r"(?<![\w&/])#(?!\d+\b)(\w+)")


def _fold(text):
    return desk.fold_ascii(text)


def _dropped(text):
    """What the old tag code made of a name: accented letters thrown away instead of folded ("Sánchez" -> "snchez")."""
    return re.sub(r"[^a-z0-9]", "", (text or "").lower())


def view(post):
    """The post record as the writer's story dict: the fields the caption builders read."""
    return {"topic": post.get("topic") or "", "company": post.get("company") or "", "person": post.get("person") or "",
            "orgs": post.get("orgs") or [], "dek": post.get("dek") or "", "linkedin_post": post.get("body") or "",
            "headline": (post.get("headlines") or [""])[0], "share_for": post.get("share_for") or "",
            "_assets": {"ticker": post.get("ticker"), "logo_names": post.get("logo_names") or []}}


def tags(text):
    """The hashtags of a text, in order, with the "#"."""
    return ["#" + m.group(1) for m in _TAG.finditer(text or "")]


def _names(post):
    """Every phrase a tag could have been made from: the named fields, and one to three words of the headline and dek."""
    out = [post.get("company"), post.get("person"), *(post.get("orgs") or [])]
    for src in ((post.get("headlines") or [""])[0], post.get("dek") or ""):
        words = re.findall(r"[^\W\d_][\w'’-]*|\d[\w'’-]*", src or "")
        out += [" ".join(words[i:i + n]) for n in (1, 2, 3) for i in range(max(len(words) - n + 1, 0))]
    return [x for x in out if x]


def mangled(tag, post):
    """The right tag when `tag` is a name with its accents thrown away, "" when it is fine, None when it is broken and
    nothing says what it should be (a non-ASCII letter left in it)."""
    body = tag.lstrip("#").lower()
    for n in _names(post):
        if _dropped(n) == body and _fold(n) != body and _fold(n):
            return "#" + _fold(n)
    if not body.isascii():
        return "#" + _fold(body) if len(_fold(body)) > 2 else None
    return ""


def _story_tags(post, head):
    """The tags the writer would give this post (desk.hashtags, no "same as the post before" rule)."""
    return desk.hashtags({"headline": head, "id": ""}, view(post))


def _rows(text):
    return (text or "").split("\n")


def _is_tag_row(row):
    return row.startswith("#") and not row.startswith("# ")


def ask_lines(text):
    return [r for r in _rows(text) if ASK.match(r)]


# fixed lines the desk wrote before desk.json's current ones: still approved wording, so a queued caption that carries one is
# not rewritten, but only under the section it was written for ("Send this to a colleague who follows markets" under a
# ski race, 2026-11-28: three Sport posts). The "whoever on your team covers {company}" template is not here: it named
# Hyundai on a port story and Vox on an election survey.
LEGACY_ASKS = {None: ("Follow for the news that moves business.",),
               "AI": ("Send this to whoever on your team builds with AI.",),
               "Politics": ("Send this to whoever on your team follows policy.",),
               "World": ("Send this to whoever on your team tracks global risk.",),
               "Economy": ("Send this to whoever on your team tracks the economy.",),
               "Markets": ("Send this to whoever on your team watches the markets.",)}


def ask_ok(post, line):
    """Whether a closing ask is one the desk may write for this post: its approved fixed lines, or the writer's own reason
    that names the story's own subject. Never under a death or a tribute, never the old "who covers X" template."""
    head = (post.get("headlines") or [""])[0]
    if desk.no_ask(head, post.get("dek", ""), len(post.get("sources") or []), post.get("person") or ""):
        return False
    if line == desk.CONFIG.get("send_line"):
        return True
    topic = post.get("topic") or ""
    if line in [r["line"] for r in desk.CONFIG.get("send_prompts", []) if topic in r.get("topics", [])]:
        return True
    if line in LEGACY_ASKS[None] or line in LEGACY_ASKS.get(topic, ()):
        return True
    reason = (post.get("share_for") or "").strip().rstrip(".")
    if reason and line == f"Send this on {reason}.":
        s = view(post)
        known = " ".join([head, post.get("dek") or "", post.get("body") or "", s["company"], s["person"], *s["orgs"]])
        # the writer checked every name against the newsrooms' own text (copy.share_problems); the record keeps only the report, so
        # a name from the source that the report lacks ("Premier League") is not held against it here
        return not [x for x in copy.share_problems({"title": known, "summary": known}, reason) if not x.startswith("name not in source")]
    return False


_LANE_ROW = re.compile(r"^(?i:board ?read) · (.+)$")


def stray_lane_rows(post, rows):
    """The "BoardRead · Section" rows the post has no lane for (desk.with_lane writes one only for a Reel or Short in a lane)."""
    return [r for r in rows if (m := _LANE_ROW.match(r)) and m.group(1) != (post.get("lane") or "")]


_NAMED_ROW = re.compile(r"^([^.?!\"\u201c\u201d]{2,}?) · ([^.?!\"\u201c\u201d·]{1,30})$")


def _split_row(row):
    """(names, topic) of a "Name, Name · Topic" row, or None. A row with sentence punctuation is a lead, never a name line."""
    m = _NAMED_ROW.match(row.strip())
    return ([n.strip() for n in m.group(1).split(", ") if n.strip()], m.group(2).strip()) if m else None


def _subtitle(rows, post):
    """The index of the old "Name · Topic" row (or a list of known names on its own) under the headline, or -1. Only a row of
    that shape counts: a lead that happens to be short and to name the company ("Jared Kushner says ... 'something new.'",
    2026-11-26-1907-5) is report text and stays."""
    names = {n.strip() for n in (post.get("company"), post.get("person"), *(post.get("orgs") or [])) if n}
    for i in range(2, min(len(rows), 4)):
        r = rows[i].strip()
        if rows[i - 1].strip() or not r or r.startswith("BoardRead") or i + 1 < len(rows) and rows[i + 1].strip():
            continue
        if _split_row(r) or all(x.strip() in names for x in re.split(r",\s*| and ", r)):
            return i
    return -1


def _name_line_ok(rows, want):
    """Whether the name line the writer would give is there: exactly, or as an older row that names everything the writer names
    under the same topic and may name more ("Steelers, Aaron Rodgers · Sport")."""
    if want in rows:
        return True
    w = _split_row(want)
    for i in range(2, min(len(rows), 4)):
        got = _split_row(rows[i]) if not rows[i - 1].strip() else None
        if got and w and got[1] == w[1] and all(n in got[0] for n in w[0]):
            return True
    return False


def _merged_line(want, old_row):
    """The writer's line plus any name the old row carried that the writer's lacks: a person who was on the line must not vanish."""
    w, o = _split_row(want), _split_row(old_row)
    if not w:
        return want
    names = list(w[0])
    for n in (o[0] if o else [x.strip() for x in re.split(r",\s*| and ", old_row)]):
        if n and not any(n.lower() in x.lower() or x.lower() in n.lower() for x in names):
            names.append(n)
    return f"{', '.join(names)} · {w[1]}"


def problems(post, caption=None):
    """Why this caption fails the lint, in words; empty when it passes. `caption` defaults to the post's own."""
    cap = post.get("caption") if caption is None else caption
    cap = cap or ""
    out = []
    feed = not post.get("kind") and bool(post.get("headlines"))
    if not cap.strip():
        return ["no caption"] if feed else []
    rows = _rows(cap)
    ai = desk.ai_line()
    if ai and ai not in [r.strip() for r in rows[-1:]] and not (not feed and "by AI" in rows[-1]):
        out.append("the AI line is not the last line")
    for m in _BRAND.finditer(cap):
        if m.group(0) != "BoardRead":
            out.append(f"brand spelled {m.group(0)!r}")
            break
    for line in ask_lines(cap):
        if not ask_ok(post, line):
            out.append(f"closing ask {line!r} is not this story's own")
    for line in stray_lane_rows(post, rows):
        out.append(f"stray brand line {line!r}")
    if not feed:
        return out
    head = post["headlines"][0]
    found = tags(desk.drop_news_tag(cap))  # the send strips #news: count what goes out
    seen = set()
    for t in found:
        if t.lower() in seen:
            out.append(f"hashtag {t} twice")
        seen.add(t.lower())
        if len(t) > TAG_MAX_CHARS:
            out.append(f"hashtag {t} is {len(t)} characters")
        fix = mangled(t, post)
        if fix or fix is None:
            out.append(f"hashtag {t} is mangled" + (f" (the name is {fix})" if fix else ""))
    if not desk.TAGS_MIN <= len(found) <= desk.TAGS_MAX:
        out.append(f"{len(found)} hashtags, not {desk.TAGS_MIN} to {desk.TAGS_MAX}")
    if desk.growth("keyword_caption"):
        want = desk.keyword_line(head, "", view(post))
        if want and not _name_line_ok(rows, want):
            out.append(f"no {want!r} line under the headline")
    return out


def _tag_rx(tag):
    return re.compile(r"(?<![\w&/])" + re.escape(tag) + r"(?!\w)", re.I)


def _drop_nth(text, tag, n):
    """text without the n-th occurrence of the tag and one space beside it; a row left empty goes at the next blank-line squeeze."""
    hits = list(_tag_rx(tag).finditer(text))
    if len(hits) <= n:
        return text
    a, b = hits[n].start(), hits[n].end()
    if a and text[a - 1] == " ":
        a -= 1
    elif b < len(text) and text[b] == " ":
        b += 1
    return re.sub(r"\n{3,}", "\n\n", text[:a] + text[b:])


def _mend_tags(post, head, cap, fixes):
    """Mangled tags are mended in place, over-long and broken ones dropped, repeats and everything past five cut, and tags added from
    the story's own fields (desk.hashtags) up to three: on the caption's last tag row, or on a new one above the AI line."""
    for t in dict.fromkeys(tags(cap)):
        fix = mangled(t, post)
        if len(t) > TAG_MAX_CHARS or fix is None:
            while _tag_rx(t).search(cap):
                cap = _drop_nth(cap, t, 0)
            fixes.append(f"dropped the tag {t}")
        elif fix:
            cap = _tag_rx(t).sub(fix, cap)
            fixes.append(f"mended {t} to {fix}")
    for t in dict.fromkeys(x.lower() for x in tags(cap)):  # a tag met again goes: the first spelling stays
        while len(_tag_rx(t).findall(cap)) > 1:
            cap = _drop_nth(cap, t, 1)
            fixes.append(f"dropped the repeated tag {t}")
    have = tags(cap)
    while len(have) > desk.TAGS_MAX:
        cap = _drop_nth(cap, have[-1], len(_tag_rx(have[-1]).findall(cap)) - 1)
        fixes.append(f"dropped the tag {have[-1]}")
        have = tags(cap)
    add = []
    if len(have) < desk.TAGS_MIN:
        known = {t.lower() for t in have}
        for t in _story_tags(post, head):
            if t.lower() not in known and len(t) <= TAG_MAX_CHARS and len(have) + len(add) < desk.TAGS_MIN:
                add.append(t)
                known.add(t.lower())
    if add:
        rows = cap.split("\n")
        ai = desk.ai_line()
        tag_rows = [i for i, r in enumerate(rows) if _is_tag_row(r)]
        if tag_rows:
            rows[tag_rows[-1]] += " " + " ".join(add)
        else:
            end = max((i for i, r in enumerate(rows) if ai and r.strip() == ai), default=len(rows))
            rows[end:end] = [" ".join(add), ""] if end < len(rows) else ["", " ".join(add)]
        cap = "\n".join(rows)
        fixes += [f"added the tag {t}" for t in add]
    return re.sub(r"\n{3,}", "\n\n", cap), fixes


def repair(post, caption=None):
    """(caption, fixes): the caption mended by rules, and what was done. Idempotent. Nothing is invented: a tag comes from
    the post's own fields, a line from the same builders the writer uses, an ask is dropped, never reworded."""
    cap = post.get("caption") if caption is None else caption
    cap, fixes = cap or "", []
    if not cap.strip():
        return cap, fixes
    stripped = desk.drop_news_tag(cap)  # the catch-all #news goes at the send; mend as the send will see the caption
    if stripped != cap:
        cap, fixes = stripped, fixes + ["dropped the catch-all #news"]
    feed = not post.get("kind") and bool(post.get("headlines"))
    strays = stray_lane_rows(post, _rows(cap))
    if strays:
        cap = re.sub(r"\n{3,}", "\n\n", "\n".join(r for r in _rows(cap) if r not in strays))
        fixes += [f"dropped the stray line {r!r}" for r in strays]
    fixed = _BRAND.sub(lambda m: "BoardRead" if m.group(0) != "BoardRead" else m.group(0), cap)
    if fixed != cap:
        cap, fixes = fixed, fixes + ["brand spelled BoardRead"]
    rows = _rows(cap)
    for line in ask_lines(cap):
        if not ask_ok(post, line):
            rows = [r for r in rows if r != line]
            fixes.append(f"dropped the ask {line!r}")
    cap = re.sub(r"\n{3,}", "\n\n", "\n".join(rows))
    if feed:
        head = post["headlines"][0]
        s = view(post)
        rows = _rows(cap)
        if desk.growth("keyword_caption"):
            want = desk.keyword_line(head, "", s)
            if want and not _name_line_ok(rows, want):
                i = _subtitle(rows, post)
                if i >= 0:
                    want = _merged_line(want, rows[i])
                    rows[i] = want
                else:
                    rows[2:2] = [want, ""] if len(rows) > 2 else ["", want]
                fixes.append(f"wrote the line {want!r}")
        cap = "\n".join(rows)
        cap, fixes = _mend_tags(post, head, cap, fixes)
    last = cap.strip().rsplit("\n", 1)[-1]
    mended = desk.with_ai_line(cap) if desk.ai_line() and (feed or "by AI" not in last) and last.strip() != desk.ai_line() else cap
    if mended != cap:
        fixes.append("AI line last")
    return mended.rstrip(), fixes


# what each platform composes itself (platforms.py): no rewriting, only a verdict
PAYLOAD_AI_LINE = ("threads", "facebook", "telegram")  # Bluesky says it as the account's self-label, not in the text


def payload_problems(post, name, text):
    """Why a platform text may not go out as composed; empty means it may. The AI line, the brand, tags and asks."""
    import html
    plain = html.unescape(re.sub(r"<[^>]+>", "", text or ""))
    out = []
    if not plain.strip():
        return [f"{name} text is empty"]
    ai = desk.ai_line()
    if ai and name in PAYLOAD_AI_LINE and ai not in plain:
        out.append("no AI line")
    for m in _BRAND.finditer(plain):
        if m.group(0) != "BoardRead":
            out.append(f"brand spelled {m.group(0)!r}")
            break
    for t in tags(plain):
        if len(t) > TAG_MAX_CHARS:
            out.append(f"hashtag {t} is {len(t)} characters")
        fix = mangled(t, post)
        if fix or fix is None:
            out.append(f"hashtag {t} is mangled")
    head = (post.get("headlines") or [""])[0]
    for line in ask_lines(plain):
        if desk.no_ask(head, post.get("dek", ""), len(post.get("sources") or []), post.get("person") or "") or not ask_ok(post, line):
            out.append(f"closing ask {line!r} is not this story's own")
    return out


# Threads' engagement question: one line per topic in desk.json threads_questions. "What should the next report on this
# answer?" (Politics, World) went out on 6 of 27 posts, 2026-11-29 to 12-01; the feature is off, but the lines stayed.
# A line is used only when it is on this reviewed list; new wording is added here once the owner has approved it.
QUESTIONS_OK = frozenset({
    "Does this change how you read the market this week?", "Are you seeing this in your own numbers?",
    "Does your own company see the same thing?", "Does this change what you build or buy?"})


def question_ok(line):
    return line in QUESTIONS_OK
