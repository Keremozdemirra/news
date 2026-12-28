"""Checked: a YouTube Short in which the verification is the content.

Frame 0 is the claim, one full sentence with its figure in inverse type (white on an ink block). Then each source is checked in turn: the
outlet's name, the words it used (a span of at most crosscheck.SPAN_WORDS words, taken word for word from the feed text
the desk read), and a tick that lands when the source states the figure. A primary source (SEC, FRED, Eurostat, a
central bank: enrich.py's checked facts) closes the check. When a source states another figure, the replay stops on an
ink "Sources differ" block with both figures; there is no colour in it.

Everything on screen comes from the post's own "crosscheck" log (crosscheck.py, built when the post was made): the
video adds no claim of its own. Silent, a thin photo band of the story above the checklist (every video carries a
picture, Kerem 2026-11-29), the Short's usual end frame. One a day, the story with the most independent confirmations
(crosscheck.score); behind desk.json growth.replay, off until the samples are approved. The description names every
source with its link and carries "Written by AI from the sources listed.".

The video path is shorts.py's: this module plans the job (plan), draws the pages (timeline), renders (build) and writes
the YouTube resource (metadata); shorts.run() calls it when the job's structure is "replay".
"""
import re
import tempfile
from datetime import timedelta
from pathlib import Path

from . import crosscheck as CC
from . import desk
from . import reelcard as RC
from . import templates as T

LAYOUT = "check"
MAX_ITEMS = 5           # sources on the checklist, the primary source included: a phone screen holds this many rows
CLAIM_SECONDS, RESULT_SECONDS, END_SECONDS = 5.0, 4.0, 2.6
ITEM_SECONDS = (4.6, 6.5)  # a source holds this long, longer when few sources would leave the Short under 30 s
TICK_AT = 1.9           # seconds into a source's beat when its tick lands
TARGET_SECONDS = 31.5   # the Short runs 30 to 40 s
MIN_AGREE = 3           # sources (the primary source counts) that must state the figure, unless they disagree
INK, PAPER, GREY = T.TEXT, T.FIELD, T.GREY  # ink on the field, grey for what is still to check; no colour: a disagreement is an ink block
ROOM = RC.room(LAYOUT)  # the box's height, whatever the geometry makes it
LIST_Y = 62             # inside the box: the header, then the checklist
CARD_H = 330


def cfg(name, default):
    return desk.CONFIG.get("growth", {}).get(name, default)


# choice

def claim_problems(post, log):
    """Why the log's claim cannot be frame 0, or []: the headline is the claim (30 to 95 characters, 4 to 14 words) and
    passes frame 0's own gate (hooks.gate) with the figure as the highlighted word."""
    from . import hooks as HK
    claim = log.get("claim") or ""
    return HK.gate(claim, log.get("figure", ""), " ".join([post["headlines"][0], post.get("dek", "")]), post["headlines"][0])


def eligible(post, log=None):
    """True when the post's log can be a Checked Short: sources that agree on a figure (MIN_AGREE with the primary source
    counted) or that disagree, and a claim that passes frame 0's gate."""
    log = log if log is not None else post.get("crosscheck") or {}
    if log.get("verdict") not in ("agree", "differ") or not log.get("rows"):
        return False
    if log["verdict"] == "agree" and log.get("agree", 0) < MIN_AGREE:
        return False
    return not claim_problems(post, log)


def pool(used_ids=(), used_heads=()):
    """Posts that may become a Checked Short now, best first: the most independent confirmations, then the newest. The
    same filters as shorts.candidates() (published or web, social-safe, recent, a licensed photo of the story, not told
    in a Short already), without its copy and originality gates: the log is the originality."""
    from . import shorts as SH
    since = desk.now() - timedelta(hours=float(cfg("replay_max_age_hours", 24)))
    rows = []
    for p, _ in desk.posts():
        log = p.get("crosscheck")
        if not log or p.get("status") not in ("published", "web") or p.get("kind") in desk.NO_CROSSPOST or not desk.social_allowed(p):
            continue
        if p["id"] in used_ids or SH._norm(p["headlines"][0]) in used_heads or not p.get("photo_file"):
            continue
        when = SH._dt(p["published"]) if p.get("published") else None
        if not when or when < since or not SH.V.photo_ok({"credit": p.get("credit", "")}) or not eligible(p, log):
            continue
        rows.append(p)
    rows.sort(key=lambda p: (CC.score(p["crosscheck"]), p.get("published", "")), reverse=True)
    return rows


def plan(st):
    """The job for today's Checked Short, or None: the switch is on, none went out today, and a post qualifies."""
    if not desk.growth("replay"):
        return None
    day = f"{desk.now():%Y-%m-%d}"
    if st.get("replay_day") == day:
        return None
    from . import shorts as SH
    ids, heads = SH.used_stories(st)
    best = pool(ids, heads)
    return {"structure": "replay", "key": f"replay-{best[0]['id']}", "post": best[0]} if best else None


# the checklist

def items_of(log):
    """The sources the replay walks through, in order: newsrooms that state the figure (the lead first), the primary
    source, and, when the sources disagree, the newsroom that states another figure, last: the replay stops there."""
    agree = [dict(r, kind="source") for r in log["rows"] if r["verdict"] == "agree"]
    differ = next((dict(r, kind="source") for r in log["rows"] if r["verdict"] == "differ"), None)
    prim = log.get("primary")
    prim = dict(prim, outlet=prim["label"], kind="primary") if prim and prim.get("label") else None
    tail = [prim] if prim else []
    if differ and not (prim and prim["verdict"] == "differ"):
        tail.append(differ)
    elif prim and prim["verdict"] == "differ":
        tail = [prim]  # a primary source that differs ends the check by itself
    keep = MAX_ITEMS - len(tail)
    out = agree[:max(keep, 0)] + tail
    for i, it in enumerate(out):  # the replay stops at the first source that differs
        if it["verdict"] == "differ":
            return out[:i + 1]
    return out


def _icon(kind, px=44, color=INK, box=False):
    """A tick or a cross drawn as SVG, so no font has to carry the glyph. `box`: set in an ink square in white, the one
    emphasis of a beat (the square also covers the arrow it lands on)."""
    ground = f'<rect width="24" height="24" fill="{INK}" stroke="none"/>' if box else ""
    if box:
        color = PAPER
    mark = {"tick": '<polyline points="5.8,12.6 10.2,16.8 18.2,7.4"/>', "cross": '<path d="M7.2 7.2L16.8 16.8M16.8 7.2L7.2 16.8"/>',
            "ring": '<circle cx="12" cy="12" r="9.2" stroke-width="2"/>',
            "arrow": '<polyline points="9,5.6 15.4,12 9,18.4"/>'}[kind]
    return (f'<svg width="{px}" height="{px}" viewBox="0 0 24 24" fill="none" stroke="{color}" stroke-width="2.8" '
            f'stroke-linecap="square" stroke-linejoin="miter">{ground}{mark}</svg>')


def _mark_figure(text, figure, inverse=True):
    """The text escaped, with the figure set apart: in inverse type (the one ink block of a frame) or, inside a quoted
    extract, underlined."""
    m = CC.FIGURE.search(text or "") or (re.search(re.escape(figure), text or "", re.I) if figure else None)
    if not m:
        return T.t(text)
    style = (f"background:{INK};color:{PAPER};padding:0 .12em;box-decoration-break:clone;-webkit-box-decoration-break:clone" if inverse
             else f"text-decoration:underline;text-decoration-thickness:4px;text-underline-offset:7px")
    return T.t(text[:m.start()]) + f'<span style="{style}">{T.t(m.group(0))}</span>' + T.t(text[m.end():])


def shown(span):
    """The extract as it is set on screen: an ellipsis where it starts or stops inside a sentence."""
    span = (span or "").strip()
    if not span:
        return ""
    return ("\u2026" if span[0].islower() else "") + span + ("" if span[-1] in ".!?" else "\u2026")


def _box(inner, top=0, h=None):
    """Absolutely placed block in the layout's text box, so every layer of a beat has the same coordinates."""
    ytop = RC.GEO[LAYOUT]["box"][0] + top
    height = f"height:{h}px;" if h else ""
    return (f'<div style="position:absolute;left:{RC.LEFT}px;width:{RC.RIGHT - RC.LEFT}px;top:{ytop}px;{height}">{inner}</div>')


def _label(text, right=""):
    return (f'<div style="display:flex;justify-content:space-between;font-size:34px;font-weight:700;letter-spacing:-0.005em;'
            f'color:{T.TEXT}"><span>{T.e(text)}</span><span>{T.e(right)}</span></div>')


def _row_h(n):
    return 84 if n <= 3 else 72 if n == 4 else 62


def _row_y(i, n):
    return LIST_Y + i * _row_h(n)


def _card_y(n):
    return LIST_Y + n * _row_h(n) + 26


ROW_CHARS = 24  # a checklist row is one line: 760 px at 42 to 46 px holds about this many characters


def short_label(label):
    """A primary source's label on one checklist row: "U.S. Securities and Exchange Commission (EDGAR)" is "SEC EDGAR";
    otherwise the part in brackets when the whole is too long, else the words that fit."""
    label = re.sub(r"\bU\.S\. Securities and Exchange Commission\b", "SEC", label or "")
    label = re.sub(r"\s+via\s+\w+$", "", label)
    if len(label) <= ROW_CHARS:
        return label.replace("(", "").replace(")", "")
    m = re.search(r"\(([^)]{3,})\)", label)
    if m and len(m.group(1)) <= ROW_CHARS:
        return m.group(1)
    return label[:ROW_CHARS + 1].rsplit(" ", 1)[0]


def _name(it):
    return it["outlet"] if it["kind"] == "source" else short_label(it["outlet"])


def _state_icon(it, i, k):
    if i < k:
        return _icon("cross" if it["verdict"] == "differ" else "tick")
    return _icon("arrow", color=INK) if i == k else _icon("ring", color=GREY)


def claim_page(log, items):
    claim = log["claim"]
    said = _mark_figure(claim, log["figure"])
    names = " · ".join(_name(it) for it in items)
    top = _label("Checked", f"{len(items)} to check")
    body = (f'<div style="margin-top:34px"><div class="hd" data-fit data-max="112" data-min="64" data-lines="6" data-room="470" data-lh="1.07" '
            f'style="font-size:112px;font-weight:600;line-height:1.07;letter-spacing:{T.HEAD_TRACK};text-wrap:balance">{said}</div></div>')
    foot = (f'<div style="position:absolute;left:0;right:0;top:570px"><div style="font-size:34px;font-weight:700;letter-spacing:-0.005em;'
            f'color:{T.TEXT}">Checking against</div>'
            f'<div style="margin-top:12px;font-size:44px;font-weight:600;line-height:1.2;color:{INK}">{T.t(names)}</div></div>')
    return RC._wrap(_box(top + body + foot, h=ROOM))


def beat_page(log, items, k):
    n = len(items)
    rows = ""
    for i, it in enumerate(items):
        now, done = i == k, i < k
        color = INK if (now or done) else GREY
        rows += (f'<div style="position:absolute;left:0;right:0;top:{_row_y(i, n)}px;height:{_row_h(n)}px;display:flex;align-items:center;gap:22px;'
                 f'border-bottom:1px solid {T.LINE}">'
                 f'{_state_icon(it, i, k)}<span style="font-size:{46 if n <= 4 else 42}px;font-weight:{700 if now else 600};'
                 f'letter-spacing:-0.01em;white-space:nowrap;color:{color}">{T.t(_name(it))}</span></div>')
    it = items[k]
    card = (f'<div style="position:absolute;left:0;right:0;top:{_card_y(n)}px;height:{CARD_H}px;border-top:3px solid {INK};padding-top:22px">'
            f'<div style="font-size:30px;font-weight:700;letter-spacing:-0.005em;color:{T.TEXT}">'
            f'{T.e("Primary source" if it["kind"] == "primary" else "Source")} {k + 1} of {n}</div>'
            f'<div class="hd" data-fit data-max="48" data-min="32" data-lines="3" data-room="170" data-lh="1.14" style="margin-top:12px;'
            f'font-size:48px;font-weight:500;line-height:1.14;letter-spacing:{T.HEAD_TRACK}">'
            f'&ldquo;{_mark_figure(shown(it["span"]), it.get("figure", ""), inverse=False)}&rdquo;</div></div>')
    return RC._wrap(_box(_label("Checked", f"{k + 1} / {n}") + rows + card, h=ROOM))


def tick_page(log, items, k):
    """Only the tick (or the cross) in the checklist row and the verdict line in the card, on the same coordinates as the
    beat page: it fades in over the beat when the source's words have been read."""
    n, it = len(items), items[k]
    differ = it["verdict"] == "differ"
    icon = (f'<div style="position:absolute;left:0;top:{_row_y(k, n) + (_row_h(n) - 44) // 2}px">'
            f'{_icon("cross" if differ else "tick", box=True)}</div>')
    said = (f"Says {it['figure']} instead" if differ else f"States {log['figure']}")
    line = (f'<div style="position:absolute;left:0;right:0;top:{_card_y(n) + CARD_H - 76}px;display:flex;align-items:center;gap:16px;'
            f'font-size:42px;font-weight:700;letter-spacing:-0.01em">{_icon("cross" if differ else "tick", 46)}'
            f'<span>{T.t(said)}</span></div>')
    return RC._wrap(_box(icon + line, h=ROOM))


def result_page(log, items):
    """The count, or the ink block that says the sources differ, with both figures. Both stand under the photo window like
    every beat: the picture stays, so the verdict has the same frame as the check."""
    differ = items[-1]["verdict"] == "differ"
    if differ:
        agree = next((it for it in items if it["verdict"] == "agree"), None)
        pairs = ([(agree["outlet"], log["figure"])] if agree else []) + [(items[-1]["outlet"], items[-1]["figure"])]
        lines = "".join(f'<div class="hd" style="margin-top:22px;font-size:54px;font-weight:800;line-height:1.1;letter-spacing:{T.HEAD_TRACK}">'
                        f'{T.t(o)}<span style="font-weight:500;color:{GREY}"> says </span>{T.t(f)}</div>' for o, f in pairs)
        block = (f'<div class="hd" style="margin-top:22px;background:{INK};color:{PAPER};padding:30px 36px 38px;font-size:150px;font-weight:800;'
                 f'line-height:.98;letter-spacing:-0.02em">Sources<br>differ</div>')
        return RC._wrap(_box(_label("Checked") + block + lines, h=ROOM)), "text"
    n = sum(it["verdict"] == "agree" for it in items)
    prim = next((it for it in items if it["kind"] == "primary"), None)
    sub = (f'<div class="hd" style="margin-top:30px;font-size:46px;font-weight:500;line-height:1.2;letter-spacing:{T.HEAD_TRACK}">'
           f'<span style="color:{GREY}">Primary source:</span> {T.t(prim["outlet"])}</div>' if prim else "")
    inner = (_label("Result") +
             f'<div class="hd num" style="margin-top:30px;font-size:250px;font-weight:800;line-height:.92;letter-spacing:-0.03em;white-space:nowrap">{n} of {len(items)}</div>'
             f'<div class="hd" style="margin-top:34px;font-size:70px;font-weight:800;line-height:1.1;letter-spacing:{T.HEAD_TRACK}">state '
             f'<span style="background:{INK};color:{PAPER};padding:0 .12em;box-decoration-break:clone;-webkit-box-decoration-break:clone">'
             f'{T.t(log["figure"])}</span></div>{sub}')
    return RC._wrap(_box(inner, h=ROOM)), "text"


def with_credit(base, story):
    """The base page with the photo's credit under the picture when the card's own foot left it out (the foot draws it only
    for a photo of the subject): a CC BY photo is never shown without its attribution."""
    if "data-credit" in base:
        return base
    from . import entities
    credit = entities.clean_credit((story.get("_assets") or {}).get("credit", ""))
    if not credit:
        return base
    if re.search(r"\bCC BY\b", credit) and not credit.endswith("Edited"):
        credit += ". Edited"
    line = (f'<div data-credit style="position:absolute;left:{RC.LEFT}px;width:{RC.RIGHT - RC.LEFT}px;top:{RC.GEO[LAYOUT]["credit"]}px;'
            f'font-size:{RC.CREDIT_PX - 2}px;font-weight:500;line-height:1.3;color:{T.GREY};font-family:\'Libre Franklin\',sans-serif">{T.e(credit)}</div>')
    return base.replace("</body>", line + "</body>", 1)


def timeline(log, story):
    """([(html, t_in, t_out, kind)], total seconds) for the Short: claim, one beat per source with its tick, the result,
    the end frame. A source holds longer when few sources would leave the Short under 30 s."""
    items = items_of(log)
    if len(items) < 2:
        raise ValueError("fewer than two sources to check")
    n = len(items)
    dwell = min(max((TARGET_SECONDS - CLAIM_SECONDS - RESULT_SECONDS - END_SECONDS) / n, ITEM_SECONDS[0]), ITEM_SECONDS[1])
    pages, t = [(with_credit(RC.layer(story, LAYOUT, "base"), story), 0.0, None, "base")], 0.0
    pages.append((claim_page(log, items), 0.0, CLAIM_SECONDS, "text"))
    t = CLAIM_SECONDS
    for k in range(n):
        pages.append((beat_page(log, items, k), round(t, 2), round(t + dwell, 2), "text"))
        pages.append((tick_page(log, items, k), round(t + TICK_AT, 2), round(t + dwell, 2), "text"))
        t = round(t + dwell, 2)
    html_, kind = result_page(log, items)
    pages.append((html_, round(t, 2), round(t + RESULT_SECONDS, 2), kind))
    t = round(t + RESULT_SECONDS, 2)
    story = dict(story, end_line="Full story and sources:")
    pages.append((RC.layer(story, LAYOUT, "end"), t, None, "end"))
    return pages, round(t + END_SECONDS, 2)


# render

def build(job, out_mp4, fetch=True, info=None):
    """Render the Checked Short of job["post"]. Returns (path, credit); raises when the post cannot be one or a tool
    fails (the visual gate included): shorts.run() counts the failure and moves on."""
    from . import cardvideo as CV
    from . import shorts as SH
    post = job["post"]
    log = post.get("crosscheck") or {}
    if not eligible(post, log):
        raise ValueError("no cross-check log that qualifies: " + "; ".join(claim_problems(post, log) or ["too few sources"]))
    with tempfile.TemporaryDirectory() as tmp:
        photo, credit = SH.source_photo(post, Path(tmp) / "photo.jpg", fetch)
        if not SH.V.photo_ok({"credit": credit}):
            raise ValueError("photo licence does not allow an edited video")
        from . import autoshort
        shown = dict(name=post.get("photo_file") or "", kind=post.get("photo_kind") or "place")
        if not any(p.get("name") and p["opens"] for p in autoshort.checked_pictures(post, [shown], tmp)):
            raise ValueError("the story's photo does not show the story's own subject")
        story = SH.story_from(post, photo, credit)
        pages, total = timeline(log, story)
        fx, fy = CV.reel_focus(story)[:2]
        CV.build_sequence(Path(out_mp4), pages, total, RC.GEO[LAYOUT]["band"], photo=photo, focus_xy=(fx, fy))
    if info is not None:
        info.update(structure="replay", layout=LAYOUT, seconds=total, narrated=False, claim=log["claim"],
                    sources=len(items_of(log)), verdict=log["verdict"])
    return Path(out_mp4), credit


# the YouTube resource

def metadata(job, credit=""):
    """Title: the claim. Description: the claim and what the check found, every source with its link (an aggregator
    link is left out), the story, the photo credit, the series, and the AI line, which never gives way."""
    from . import shorts as SH
    post, log = job["post"], job["post"]["crosscheck"]
    items = items_of(log)
    named = [it for it in items if it["kind"] == "source"]
    if items[-1]["verdict"] == "differ":
        found = f"Sources differ: {items[-1]['outlet']} says {items[-1]['figure']}, others say {log['figure']}."
    else:
        found = (f"{sum(it['verdict'] == 'agree' for it in items)} of {len(items)} sources state {log['figure']}"
                 + (f", including the primary source, {items[-1]['outlet']}." if items[-1]["kind"] == "primary" else "."))
    lines = [SH._clean(log["claim"]), found, "", "Checked against:"]
    for it in items:
        url = it.get("url", "")
        if url and not re.search(r"news\.google\.|techmeme\.|news\.ycombinator\.", url):
            lines.append(f"- {it['outlet']}: {url}")
        else:
            lines.append(f"- {it['outlet']}")
    lines += ["", f"Full story and sources: {desk.story_url(post['id'], 'youtube')}"]
    if credit:
        from . import entities
        credit = entities.clean_credit(credit)
        edited = re.search(r"\bCC BY\b", credit) and not credit.endswith("Edited")
        lines += ["", SH._clean(credit) + (". Edited" if edited else "")]
    lines += ["", "BoardRead · Checked", "", SH.hashtags(post)]
    text = "\n".join(lines).strip()
    tail = f"\n\n{SH.AI_LINE}"  # always: a Checked Short is a machine's reading of named newsrooms
    while len((text + tail).encode("utf-8")) > SH.DESCRIPTION_MAX:
        text = text[:-50]
    title = SH.final_title(SH.title(post))
    tags = ["BoardRead Checked", post.get("topic"), "business news", "news"]
    return {"snippet": {"title": title, "description": text + tail, "categoryId": SH.NEWS_CATEGORY, "tags": [x for x in tags if x],
                        "defaultLanguage": "en", "defaultAudioLanguage": "en"},
            "status": SH._status()}
