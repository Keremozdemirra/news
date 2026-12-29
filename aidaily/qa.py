"""The pre-publish QA gate: nothing goes to a platform until a judge has looked at what will be sent.

Owner, 8 Dec 2026: old boxed-plate covers on Instagram, Threads and Bluesky, an old-look Short, Woolworths South Africa's
shop on an Australian Woolworths story, slop copy and "Shorts" on an Instagram frame all went live and he caught them. The
desk's own gates measure a page before it is drawn (gate.py) and read words (captionlint, audit); none of them looks at
the picture that is sent. This module does, once per post:

  1. deterministic checks on the sent frames (pixels: a boxed plate, a paper field) and on the words (caption lint, the
     house slop list, platform terms): cheap, certain, no model call. A hit fails the post without asking a model.
  2. one vision call through the model path the desk already writes with (copy.cli_env, the claude CLI with no tools, the
     pinned copy.MODEL), with the downscaled frames, the caption, the headline and dek, the photo's Commons title and
     categories, the story's newsrooms and a text style guide built from the approved references. It answers JSON.

On a fail the post is redrawn once (remedy: the current covers, or a cover without the photo); a second fail keeps it off
every platform ("web only") and names it in the desk health issue. The gate never raises into the desk: a judge that cannot
run leaves the post unsent until the next run; after MAX_ERRORS such looks the post goes out unjudged.

Switches (desk.json growth): qa_gate (default on) and qa_gate_dry (log verdicts, block nothing, redraw nothing: day one).
The verdict lives on the post record as `qa`, keyed by the content (headline, dek, caption, photo, render), so a post is
judged once however many runs look at it; state/qa.json keeps the same verdicts by key (a re-queued twin costs no call), the
daily call count and the spend. Calls per day are capped by desk.json qa_daily_calls.
"""
import base64
import hashlib
import io
import json
import re
import subprocess
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

from . import bigstory, copy

VERSION = "2"                      # part of every key: a new style guide or prompt judges again
STATE_FILE = "qa.json"
CACHE_MAX = 600
FRAME_SIDE = 720                   # longest side of a frame sent to the model: 1080x1350 becomes 576x720
MAX_FRAMES = 3
ATTEMPTS = 2                       # the first look and one look after the redraw
JUDGE_WAIT_MINUTES = 60             # a post no run has looked at for this long after its time goes out: an empty slot costs more
MAX_ERRORS = 2                     # looks the judge could not take, after which the post goes out unjudged
PLATFORMS = ("instagram", "facebook", "threads", "bluesky", "telegram")
SKIP_KINDS = {"data", "digest", "reel"}   # own fixed templates with no photo and no claim of ours to judge

STYLE_GUIDE = """BoardRead's approved look (owner-approved 7 and 8 Dec 2026).
FEED COVER (4:5): one photograph running to all four edges; a soft black fade rising from the bottom; a small topic kicker in
capitals, then the headline in white Libre Franklin (a heavy sans-serif, tight lines) on the fade, and nothing else: no photo credit
and no source line on the picture, the caption carries both (a story, which has no caption, may keep a small credit);
"boardread." in white sans-serif at the top left; "boardread.news" small at the bottom right. A company logo may sit beside a person.
STORY AND SHORT FRAMES (9:16): the same look: a full-bleed photograph with a dark fade, or near-black with white sans-serif type
(data and list stories are white type on black and are fine); "boardread." top left, "boardread.news" bottom right.
THE OLD LOOKS, ALL REJECTED, FAIL ON SIGHT:
- any serif typeface for the headline or body (a book-like face with little feet on the letters); the approved look has none
- a boxed plate: a solid dark rectangle with the photo visible on its left, right or both sides, holding the headline
- a tab box: a black rectangle behind "boardread." (a label sitting on a plate or on white)
- a paper, white or grey field: a photo set in a window on a flat light field, or a light page with a photo block and type below it
- yellow accent bars, yellow dots or a yellow kicker; "Reported by N newsrooms"; a white pill around a logo
PLATFORM TERMS: Instagram has Posts, Reels and Stories; YouTube has Shorts. "Shorts", "a Short" or "YouTube Shorts" shown on or
written under an Instagram, Facebook, Threads, Bluesky or Telegram item is wrong, and so is "Reel" or "Story" on a YouTube Short."""

PROMPT = """You are the last check before a news desk posts to social media. Judge only what is in front of you, strictly but fairly.

{style}

WHAT TO JUDGE
Item: {kind} for {platforms}.
Headline: {headline}
Dek: {dek}
Caption or description that will be sent: {caption}
Story context (not shown on the picture): reported by {newsrooms}. Opening of the report: {body}
Photo file title on Wikimedia Commons: {photo_title}
Commons categories of the photo: {photo_categories}
Photo credit (in the caption, not on the picture): {credit}
Company or person the story is about: {about}
Deterministic hints from pixel measures (may be wrong, judge the picture yourself): {hints}
The attached images are, in order: {frame_names}.

FAIL when any of these is clearly true (give the code):
- old_design: any rejected old look above (serif type, boxed plate, tab box, paper or grey field, yellow, "Reported by N newsrooms")
- wrong_subject: the picture does not match the named subject: a different company, brand, product, country or place than the story's, or a frame labelled with a name ("Nvidia") whose picture shows no sign of it, only trees, sky or a bare wall (for example a South African shop sign or rand prices on an Australian story, or a different company's building), or a Commons title or category that places the photo with another entity than the story's. You never identify a person from a face; for people rely on the Commons title, categories and credit, and fail only if they name someone else or the picture shows a visible name or caption of someone else. A photo labelled as an archive photo of the right entity is fine.
- text_on_face: headline, caption or any text drawn over a person's face (eyes, nose, mouth); a fade over the chin or suit is fine
- cut_text: a word or line clipped by the frame edge or hidden, a headline that stops mid-word, text running into the screen edge or the platform's own UI zone
- platform_term: a wrong platform term anywhere on the frames or in the caption (see PLATFORM TERMS)
- slop: stock AI phrasing in the headline, dek or caption (for example "in today's fast-paced", "game-changer", "landscape", "delve", "not just X but Y", "stay tuned", rhetorical-question hooks, hype, emoji), or filler that says nothing
- unsupported_claim: a specific figure, name, cause, place or date in the caption or on the frames that the headline, dek and opening of the report neither state nor plainly follow from, or that contradicts them. The headline is the desk's reviewed claim: judge the caption and the frames against it, never its own wording. A video's on-screen sentences come from the whole report and its sources, of which you see the opening only: fail those only when they contradict the headline or dek or are about something else
- other: anything else a careful editor would stop before posting (broken layout, unreadable text, an empty or placeholder frame, wrong language)
The desk's own standard lines are never slop: "Reported by ...", "Full article and sources: boardread.news/...", the closing ask ("Send this on if you ..." or "Send this to a colleague who ..."), "Written by AI from named newsrooms.", "Voice: AI.", the photo line ("Photo: <author>, <licence>, via Wikimedia Commons, edited. Archive photo from before this event. Logo: ..."), "Earlier on BoardRead: ..." (the desk's own archive) and the hashtags at the end.
PASS when none of these is clearly true. Do not fail on taste, on small credit text, or on things you cannot see at this size.

Reply with JSON only, no prose, exactly this shape:
{{"pass": true or false, "reasons": [{{"code": "<one code above>", "frame": "<which image, by its name>", "detail": "<one short sentence saying what you see>"}}]}}
An empty reasons list when it passes."""

CODES = ("old_design", "wrong_subject", "text_on_face", "cut_text", "platform_term", "slop", "unsupported_claim", "other")
PHOTO_CODES = {"wrong_subject", "text_on_face"}     # the redraw that fixes them takes the photo out
DESIGN_CODES = {"old_design", "cut_text", "other"}  # the redraw that fixes them draws the card again in the current look

# a platform's own name for a format, said on a platform that does not have it. "shorts" as clothing or short sellers is not one.
SHORTS_TERM = re.compile(r"\byoutube\s+shorts?\b|#shorts?\b|\bwatch\s+(?:the\s+|our\s+|this\s+)?(?:full\s+)?short\b|\bShorts\b(?!\s+(?:maker|brand|sellers?|sale)\b)",
                         re.I)
SHORTS_CASE = re.compile(r"\bShorts\b(?!\s+(?:maker|brand|sellers?|sale)\b)")   # bare "shorts" needs the capital S
REEL_TERM = re.compile(r"\b(?:instagram\s+)?(?:reels?|stories)\b", re.I)


# ---------------------------------------------------------------- switches, state

def _desk():
    from . import desk
    return desk


def enabled():
    return bool(_desk().growth("qa_gate"))


def dry():
    return bool(_desk().growth("qa_gate_dry"))


def _cap():
    return int(_desk().CONFIG.get("qa_daily_calls", 80))


def _from():
    return _desk().CONFIG.get("qa_from", "")


def _state():
    d = _desk()
    st = d._load(d.STATE / STATE_FILE, {})
    st.setdefault("days", {})
    st.setdefault("cache", {})
    return st


def _save_state(st):
    d = _desk()
    st["days"] = dict(sorted(st["days"].items())[-30:])
    if len(st["cache"]) > CACHE_MAX:
        st["cache"] = dict(sorted(st["cache"].items(), key=lambda kv: kv[1].get("at", ""))[-CACHE_MAX:])
    d._save(d.STATE / STATE_FILE, st)


def _day(st, now=None):
    day = f"{(now or _desk().now()):%Y-%m-%d}"
    return st["days"].setdefault(day, {"calls": 0, "pass": 0, "fail": 0, "error": 0, "cached": 0, "deterministic": 0,
                                       "cost_usd": 0.0, "seconds": 0.0, "dry": 0})


# ---------------------------------------------------------------- what is judged

def _out_already(post):
    """A platform has the post, so its verdict is settled, unless it now waits for Instagram with a moving card nobody has looked at."""
    return bool(post.get("platforms")) and not (post.get("status") == "queued" and post.get("video"))


def needs_review(post):
    """True for a post that would leave for a platform: a feed post or story that is queued, or a web-tier post strong enough
    to be crossposted, that nothing has sent yet, and that every other social rule lets through."""
    if not post or post.get("kind") in SKIP_KINDS or _out_already(post) or post.get("media_id") or post.get("permalink"):
        return False
    if post.get("status") not in ("queued", "web"):
        return False
    if not (post.get("cards") or post.get("story")) or not (post.get("headlines") or post.get("headline")):
        return False
    d = _desk()
    if post.get("status") == "web" and not post.get("kind") and not bigstory.meets(post, d.CONFIG["social_min_score"]):
        return False
    if _from() and (post.get("created") or "") < _from():
        return False
    return not d.social_block(post, qa=False)


def content_key(post, extra=""):
    """What the verdict is about: the words, the photo and the render. A redraw, a new caption or another photo changes it."""
    video = post.get("video") or {}
    parts = [VERSION, post.get("kind") or "feed", (post.get("headlines") or [post.get("headline", "")])[0], post.get("dek", ""),
             post.get("caption", ""), post.get("photo_file", ""), post.get("layout", ""), str(post.get("render_version", "")),
             str(post.get("restyled", "")), ",".join(post.get("cards") or []), post.get("story", ""), video.get("file", ""),
             json.dumps(post.get("photo_dropped") or "", sort_keys=True), extra]
    # a field present as null (a quiz's layout: None, 12 Dec 2026) failed the join, and every caller of social_allowed with it:
    # the Telegram quiz and the scheduled stories stopped for 23 runs. A missing value hashes as an empty one.
    return hashlib.sha256("\x1f".join("" if x is None else str(x) for x in parts).encode()).hexdigest()[:24]


def settled(post):
    """True when the post's stored verdict is final for the way the gate runs now: a pass, a fail that was acted on, or a dry-run
    fail while the gate is still in dry-run. A dry-run fail is looked at again the day the gate starts to enforce."""
    q = post.get("qa") or {}
    if q.get("key") != content_key(post):
        return False
    return q.get("verdict") == "pass" or (q.get("verdict") == "fail" and (q.get("final") or (q.get("dry") and dry())))


def _waited(post):
    """True when a post with no verdict has been due for JUDGE_WAIT_MINUTES: the judge's step never ran or its daily budget is spent."""
    d = _desk()
    due = d._stamp(post.get("publish_after") or post.get("published") or post.get("created") or "")
    return bool(due) and d.now() - due > timedelta(minutes=JUDGE_WAIT_MINUTES)


def block(post):
    """Why the QA gate keeps this post off every platform, "" when it may go. Reads the stored verdict only: no model, no
    network, so every send path can ask it. Silent in dry-run and with the switch off."""
    if not enabled() or dry():
        return ""
    q = post.get("qa") if isinstance(post, dict) else None
    fresh = bool(q) and q.get("key") == content_key(post)
    if fresh and q.get("verdict") == "pass":
        return ""
    if fresh and q.get("verdict") == "fail" and q.get("final"):
        return "qa gate: " + "; ".join(r_text(r) for r in q.get("reasons") or [])[:300]
    if fresh and q.get("verdict") == "error" and int(q.get("errors") or 0) >= MAX_ERRORS:
        return ""   # the judge is down, not the post: the desk never stops posting for it (9 and 10 Dec 2026: 21 of 43 looks failed)
    if not (post.get("cards") or post.get("story")) or post.get("kind") in SKIP_KINDS or _out_already(post):
        return ""
    if _from() and (post.get("created") or "") < _from():
        return ""
    # not yet judged, judged under an older render, or judged and sent back for a redraw: held back until a run has looked.
    # A web post under the crosspost bar never goes to a platform, so nothing waits for it (needs_review's own rule).
    if not fresh and _waited(post):
        return ""
    if post.get("status") == "queued" or (post.get("status") == "web" and (post.get("kind") or bigstory.meets(post, _desk().CONFIG["social_min_score"]))):
        return "qa gate: not judged yet" if not fresh else "qa gate: waiting for the redraw"
    return ""


def r_text(r):
    return f"{r.get('code', 'other')}: {r.get('detail', '')}".strip()


# ---------------------------------------------------------------- frames

def _repo():
    import os
    return os.environ.get("GITHUB_REPOSITORY") or "Keremozdemirra/news"


def _fetch(post_id, name, dest):
    d = _desk()
    url = d.media_url(post_id, name) if _env("GITHUB_REPOSITORY") else \
        f"https://raw.githubusercontent.com/{_repo()}/{d.CONFIG['media_branch']}/{post_id}/{name}"
    from . import entities
    dest.write_bytes(entities._get(url, raw=True))  # the desk's one HTTP helper: its certificate store, its retries
    return dest


def _env(name):
    import os
    return os.environ.get(name)


def small(path, side=FRAME_SIDE):
    """The frame as JPEG bytes, longest side `side`: one frame costs about 500 image tokens."""
    from PIL import Image
    im = Image.open(path).convert("RGB")
    im.thumbnail((side, side))
    buf = io.BytesIO()
    im.save(buf, "JPEG", quality=72)
    return buf.getvalue()


def video_frames(mp4, out_dir, shares=(0.08, 0.5, 0.95)):
    """Key frames of a video as JPEG files (ffmpeg): the first look, the middle and the end."""
    secs = float(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(mp4)],
                                capture_output=True, text=True, timeout=60).stdout or 0)
    out = []
    for i, share in enumerate(shares, start=1):
        f = Path(out_dir) / f"frame{i}.jpg"
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-ss", f"{max(secs * share, 0.05):.2f}", "-i", str(mp4),
                        "-frames:v", "1", str(f)], check=True, timeout=60)
        out.append(f)
    return out


VIDEO_SHARES = (0.08, 0.25, 0.42, 0.58, 0.75, 0.95)   # a built video changes picture every three or four seconds: three looks missed one of them


def judge_video(post, mp4, caption="", platforms=("instagram",)):
    """Why a video built from `post` must not go up, "" when it may. A judge that cannot look says nothing."""
    if not enabled() or dry():
        return ""
    import tempfile
    try:
        with tempfile.TemporaryDirectory() as work:
            file_ = post.get("photo_file") or ""
            v = gate_files(post["id"], [(f"video {q.stem}", q) for q in video_frames(mp4, work, VIDEO_SHARES)], caption=caption,
                           headline=(post.get("headlines") or [""])[0], dek=post.get("dek", ""), platforms=platforms, photo_file=file_,
                           credit=post.get("credit", ""), post_id=post["id"], sources=post.get("sources") or [], body=post.get("body", ""),
                           categories=commons_categories(file_) if file_ else [])
    except Exception as e:  # noqa: BLE001
        print(f"{post.get('id')}: qa gate could not look at the video: {type(e).__name__}: {str(e)[:160]}")
        return ""
    return "; ".join(r_text(r) for r in v["reasons"])[:300] or "fail" if v["verdict"] == "fail" else ""


def frames_of(post, work):
    """[(name, Path)] of what the post sends, from the local media folder when it is there, else the public media branch.
    A feed post sends its slides, a story its frame; a post with a video adds the video's key frames."""
    d = _desk()
    pid = post["id"]
    names = [post["story"]] if post.get("kind") == "story" and post.get("story") else list((post.get("cards") or [])[:MAX_FRAMES])
    out = []
    for n in names:
        local = d.MEDIA / pid / n
        if not local.exists():
            local = _fetch(pid, n, Path(work) / f"{pid}-{n}")
        out.append((n.rsplit(".", 1)[0], local))
    v = post.get("video")   # with ig_stills Instagram shows the stills, the other platforms still send the video
    if v and v.get("file") and (d.MEDIA / pid / v["file"]).exists():
        try:
            out += [(f"video {p.stem}", p) for p in video_frames(d.MEDIA / pid / v["file"], work)]
        except (OSError, subprocess.SubprocessError, ValueError):
            pass
    return out[:MAX_FRAMES + 3]


# ---------------------------------------------------------------- deterministic checks

def pixel_signals(path):
    """{plate, paper, yellow} measured on a 216 px wide copy: the share of the height that is a boxed plate (a near-black
    block with photo or field showing at both sides), the share that is a flat light field, and the share of yellow ink in
    percent. Calibrated on the approved 7 Dec covers and stories (all 0 or near it) against the rejected v4 and paper cards."""
    import colorsys
    from PIL import Image
    im = Image.open(path).convert("RGB")
    w0, h0 = im.size
    im = im.resize((216, max(int(216 * h0 / w0), 1)))
    w, h = im.size
    px = im.load()
    lum = lambda c: (c[0] * 299 + c[1] * 587 + c[2] * 114) / 1000  # noqa: E731
    plate = paper = 0
    for y in range(h):
        row = [px[x, y] for x in range(w)]
        ls = [lum(c) for c in row]
        if y >= int(h * 0.35):
            mid = ls[int(w * .15):int(w * .85)]
            side = ls[:int(w * .04)] + ls[int(w * .96):]
            if sum(v < 40 for v in mid) / len(mid) >= 0.7 and sum(v < 40 for v in side) / len(side) < 0.3:
                plate += 1
        if min(ls) > 200 and max(ls) - min(ls) < 14 and max((max(c) - min(c)) / 255 for c in row) < 0.1:
            paper += 1
    ys = 0
    for y in range(h):
        for x in range(w):
            hh, s, v = colorsys.rgb_to_hsv(*(c / 255 for c in px[x, y]))
            if 0.11 <= hh <= 0.17 and s > 0.7 and v > 0.75:
                ys += 1
    return {"plate": round(plate / h, 3), "paper": round(paper / h, 3), "yellow": round(ys / (w * h) * 100, 2),
            "aspect": round(w0 / h0, 2)}


PLATE_FAIL, PAPER_FAIL = 0.15, 0.15


def pixel_problems(signals):
    """Hard fails from pixel_signals: the old look is structural. The boxed plate is read on feed frames only (a story has its
    own black panels); yellow is only a hint for the model, since a photo can be yellow."""
    out = []
    if signals["aspect"] > 0.7 and signals["plate"] >= PLATE_FAIL:
        out.append({"code": "old_design", "frame": "", "detail": f"a boxed plate holds the headline ({signals['plate']:.0%} of the height)"})
    if signals["paper"] >= PAPER_FAIL:
        out.append({"code": "old_design", "frame": "", "detail": f"a flat light field fills {signals['paper']:.0%} of the frame"})
    return out


def text_problems(post, platforms, short=False):
    """Words that fail without a model: wrong platform terms in what is sent, the caption lint, the house slop list."""
    d = _desk()
    out = []
    caption = post.get("caption") or post.get("description") or ""
    head = (post.get("headlines") or [post.get("headline", "")])[0]
    on_yt = short or platforms == ["youtube"]
    for field, text in (("caption", caption), ("headline", head), ("dek", post.get("dek") or "")):
        if not on_yt:
            m = next((x for x in (SHORTS_TERM.search(text),) if x and (x.group(0).lower() != "shorts" or SHORTS_CASE.search(text))), None)
            if m:
                out.append({"code": "platform_term", "frame": field, "detail": f"{m.group(0)!r} is YouTube's word, not this platform's"})
        elif REEL_TERM.search(text) and field == "caption":
            out.append({"code": "platform_term", "frame": field, "detail": "an Instagram format name in a YouTube description"})
    for field, text in (("caption", caption), ("headline", head), ("dek", post.get("dek") or "")):
        m = d.SLOP.search(text or "")
        if m:
            out.append({"code": "slop", "frame": field, "detail": f"stock phrase {m.group(0)!r}"})
        for t in copy.tells(text or "")[:1]:
            out.append({"code": "slop", "frame": field, "detail": str(t)[:120]})
    if post.get("caption") and not on_yt and not post.get("kind") and "topic" in post and "audit_version" in post:  # a full queue record only
        from . import captionlint
        for x in captionlint.problems(post)[:2]:
            out.append({"code": "other", "frame": "caption", "detail": f"caption lint: {x}"[:160]})
    return out


# ---------------------------------------------------------------- the model

def commons_categories(filename):
    """The Commons categories of a photo file, [] when Commons cannot be reached (the judge then has the title alone)."""
    if not filename:
        return []
    try:
        import urllib.parse
        from . import entities
        t = urllib.parse.quote("File:" + filename)
        pages = entities._get("https://commons.wikimedia.org/w/api.php?action=query&format=json&prop=categories"
                              f"&cllimit=60&titles={t}")["query"]["pages"]
        cats = list(pages.values())[0].get("categories") or []
        return [c["title"].split(":", 1)[-1] for c in cats
                if not re.search(r"licen|CC[- ]|flickr|reviewed|self-published|photographs? by|public domain|PD", c["title"], re.I)][:20]
    except Exception:  # noqa: BLE001  an extra: the title and the picture are still judged
        return []


def build_prompt(post, platforms, hints, frame_names, categories):
    head = (post.get("headlines") or [post.get("headline", "")])[0]
    meta = post.get("photo_meta") or {}
    about = ", ".join(x for x in (post.get("company"), post.get("person")) if x) or "not named"
    return PROMPT.format(
        style=STYLE_GUIDE, kind=("story frame" if post.get("kind") == "story" else "video" if post.get("video") and not post.get("ig_stills")
                                 else "feed carousel"),
        platforms=", ".join(platforms), headline=head, dek=post.get("dek") or "-",
        caption=(post.get("caption") or post.get("description") or "-")[:900].replace("\n", " / "),
        newsrooms="; ".join(post.get("sources") or []) or "unknown", body=(post.get("body") or "-")[:1600].replace("\n", " "),
        photo_title=meta.get("title") or post.get("photo_file") or "no photo", photo_categories="; ".join(categories) or "none read",
        credit=post.get("credit") or "-", about=about, hints=hints or "none", frame_names="; ".join(frame_names))


def _stream_json(prompt, images):
    """The one stdin message the CLI reads: the images, then the prompt."""
    content = [{"type": "image", "source": {"type": "base64", "media_type": "image/jpeg", "data": base64.b64encode(b).decode()}}
               for b in images] + [{"type": "text", "text": prompt}]
    return json.dumps({"type": "user", "message": {"role": "user", "content": content}}) + "\n"


def ask_vision(prompt, images, runner=subprocess.run, model=None):
    """(reply text, meta). The same CLI call as copy.call (no tools, no MCP, restricted, the scrubbed environment, the pinned
    model) with the pictures as image blocks on stdin, which the CLI reads only as stream-json."""
    model = model or copy.MODEL
    t0 = datetime.now(timezone.utc)
    r = runner(["claude", "-p", "--model", model, "--tools", "", "--restricted", "--strict-mcp-config", "--no-session-persistence",
                "--input-format", "stream-json", "--output-format", "stream-json", "--verbose"],
               input=_stream_json(prompt, images), capture_output=True, text=True, timeout=300, env=copy.cli_env())
    if r.returncode != 0:
        raise RuntimeError(f"claude exited {r.returncode}: {r.stderr[-300:]}")
    result = None
    for line in r.stdout.splitlines():
        try:
            j = json.loads(line)
        except ValueError:
            continue
        if j.get("type") == "result":
            result = j
    if not result or result.get("is_error") or not isinstance(result.get("result"), str):
        raise RuntimeError("no result from the model: " + json.dumps(result or {})[:200])
    served = ",".join(sorted(result.get("modelUsage") or {})) or model
    print(f"qa call: model={model} served={served}" + ("" if model in served.split(",") else "  MISMATCH"))
    return result["result"], {"model": model, "served": served, "cost_usd": float(result.get("total_cost_usd") or 0),
                              "seconds": (datetime.now(timezone.utc) - t0).total_seconds()}


def parse_reply(text):
    """(pass, reasons) from the model's JSON. Raises ValueError on anything that is not the answer asked for: an unreadable
    reply is never a pass."""
    m = re.search(r"\{.*\}", text, re.S)
    if not m:
        raise ValueError("no JSON in the reply")
    j = json.loads(m.group(0))
    if not isinstance(j.get("pass"), bool):
        raise ValueError("no pass field")
    reasons = []
    for r in j.get("reasons") or []:
        if isinstance(r, dict):
            code = r.get("code") if r.get("code") in CODES else "other"
            reasons.append({"code": code, "frame": str(r.get("frame") or "")[:40], "detail": str(r.get("detail") or "")[:240]})
    if not j["pass"] and not reasons:
        reasons = [{"code": "other", "frame": "", "detail": "the judge failed it without a reason"}]
    return (j["pass"] and not reasons), reasons


# ---------------------------------------------------------------- the verdict

def judge(post, platforms=None, runner=subprocess.run, st=None, categories=None, frames=None):
    """One verdict for what this post would send: {"key", "verdict": pass|fail|error, "reasons", "source", ...}. Never raises.
    Cached by content key (state/qa.json); the daily call cap and the cost are counted there."""
    d = _desk()
    own = st is None
    st = _state() if own else st
    explicit, platforms = platforms, platforms or list(PLATFORMS)
    # frames handed in (a built video's key frames) are not on the record, so the pixels join the key: two Shorts of one story are two verdicts
    px = hashlib.sha256(b"".join(Path(p).read_bytes() for _, p in frames)).hexdigest()[:12] if frames else ""
    key = content_key(post, ("" if explicit is None else ",".join(explicit)) + px)
    day = _day(st)
    hit = st["cache"].get(key)
    if hit and hit.get("verdict") in ("pass", "fail"):
        day["cached"] += 1
        return dict(hit, cached=True)
    verdict = {"key": key, "verdict": "error", "reasons": [], "at": d.now().isoformat(timespec="seconds"), "version": VERSION}
    try:
        with tempfile.TemporaryDirectory() as work:
            fr = frames if frames is not None else frames_of(post, work)
            if not fr:
                raise RuntimeError("no frames to look at")
            signals = {n: pixel_signals(p) for n, p in fr}
            reasons = []
            for n, s in signals.items():
                reasons += [dict(r, frame=n) for r in pixel_problems(s)]
            reasons += text_problems(post, platforms, short=post.get("kind") == "short")
            if reasons:
                day["deterministic"] += 1
                verdict.update(verdict="fail", reasons=reasons[:6], source="deterministic")
            else:
                if day["calls"] >= _cap():
                    raise RuntimeError(f"daily judge budget spent ({_cap()} calls)")
                cats = categories if categories is not None else commons_categories((post.get("photo_meta") or {}).get("file") or post.get("photo_file"))
                hints = "; ".join(f"{n}: yellow ink {s['yellow']}%" for n, s in signals.items() if s["yellow"] >= 0.3) or "none"
                prompt = build_prompt(post, platforms, hints, [n for n, _ in fr], cats)
                day["calls"] += 1
                text, meta = ask_vision(prompt, [small(p) for _, p in fr], runner)
                day["cost_usd"] = round(day["cost_usd"] + meta["cost_usd"], 4)
                day["seconds"] = round(day["seconds"] + meta["seconds"], 1)
                ok, why = parse_reply(text)
                verdict.update(verdict="pass" if ok else "fail", reasons=why[:6], source="model", model=meta["served"],
                               cost_usd=round(meta["cost_usd"], 4), seconds=round(meta["seconds"], 1))
    except Exception as e:  # noqa: BLE001  a judge that cannot run is not a verdict: nothing is cached, the post waits
        verdict.update(verdict="error", error=f"{type(e).__name__}: {str(e)[:200]}")
    if verdict["verdict"] in ("pass", "fail"):
        st["cache"][key] = {k: v for k, v in verdict.items() if k != "cached"}
    day[verdict["verdict"] if verdict["verdict"] in ("pass", "fail", "error") else "error"] += 1
    if own:
        _save_state(st)
    return verdict


def remedy(post, path, reasons):
    """Draw the post again once, for the reasons: a photo reason takes the photo out (the cover is then the site's), a design
    reason draws the card again in the current look. Returns what was done ("" when nothing could be). A change moves the
    content key, so the next look judges what is actually sent."""
    d = _desk()
    codes = {r["code"] for r in reasons}
    if post.get("status") != "queued" and post.get("tier") != "web":
        return ""
    try:
        if post.get("video") and reasons and all(str(r.get("frame") or "").startswith("video") for r in reasons):
            # only the video is wrong (two headlines over each other in the Reel of 2026-12-10-1443-1): the post goes out as its stills
            post["video_held"] = ["qa gate: " + r_text(r) for r in reasons]
            post.pop("video")
            return "video dropped, stills instead"
        if codes & PHOTO_CODES and post.get("photo_file"):
            problems = [d.PhotoProblem("qa gate: " + r_text(r)) for r in reasons if r["code"] in PHOTO_CODES]
            left = d.without_photo(post, path, problems, images=True)
            return "photo dropped" if not left else ""
        if codes & DESIGN_CODES and not post.get("kind"):
            from . import restyle
            ok, why = restyle.redraw(post, path)
            if ok:
                from . import templates as T
                post.update(render_version=T.RENDER_VERSION, restyled=d.now().isoformat(timespec="seconds"))
                return "drawn again in the current look"
            print(f"{post['id']}: qa redraw not possible: {why}")
        if "platform_term" in codes or "slop" in codes:
            from . import captionlint
            mended, fixes = captionlint.repair(post)
            if fixes and mended != post.get("caption"):
                post["caption"] = mended
                return "caption mended"
    except Exception as e:  # noqa: BLE001  a redraw never costs the post anything but the look it already had
        print(f"{post['id']}: qa redraw failed: {type(e).__name__}: {str(e)[:160]}")
    return ""


def review(post, path, runner=subprocess.run, st=None, redraw=True):
    """Judge one post and apply the outcome to its record (the caller saves nothing: this does). Pass: the verdict is stored.
    Fail, enforcing: one remedy and one more look; a second fail keeps the post off every platform (status web, tier web, final).
    Dry-run: the verdict is stored and logged, nothing else changes. Returns the stored `qa` dict."""
    d = _desk()
    is_dry = dry()
    before = post.get("qa") or {}
    attempts = 0 if before.get("dry") else int(before.get("attempts") or 0)   # a dry-run look is not one of the two
    v = judge(post, runner=runner, st=st)
    redrawn = ""
    for _ in range(ATTEMPTS):
        attempts += 1 if v["verdict"] != "error" else 0
        post["qa"] = {k: v[k] for k in ("key", "verdict", "reasons", "at", "source", "model", "cost_usd", "error") if k in v}
        if v["verdict"] == "error":
            post["qa"]["errors"] = 1 + (int(before.get("errors") or 0) if before.get("key") == v["key"] else 0)
        post["qa"].update(attempts=attempts, dry=is_dry, **({"redrawn": redrawn} if redrawn else {}))
        if v["verdict"] != "fail":
            break
        print(f"{post['id']}: qa gate {'(dry-run) ' if is_dry else ''}FAIL: " + "; ".join(r_text(r) for r in v["reasons"])[:300])
        if is_dry or not redraw or attempts >= ATTEMPTS:
            break
        done = remedy(post, path, v["reasons"])
        if not done:
            break
        post["qa"]["redrawn"] = redrawn = done
        if done == "photo dropped":
            break   # the cover is the site's now: no social post to judge again
        d._save(path, post)
        v = judge(post, runner=runner, st=st)
    q = post["qa"]
    if q["verdict"] == "fail" and not is_dry:
        q["final"] = True
        why = "qa gate: " + "; ".join(r_text(r) for r in q["reasons"])[:200]
        if post.get("status") == "queued" and post.get("kind") == "story":
            post.update(status="held", held=[why])          # a story has no site page: it is simply not sent
        elif post.get("status") == "queued":
            post.update(status="web", tier="web", published=post.get("published") or post["created"], story="",
                        web_at=d.now().isoformat(timespec="seconds"), web_reason=why)
            post.pop("publish_after", None)
        print(f"{post['id']}: qa gate: kept off social" + ("" if post.get("kind") else ", web only"))
    if q["verdict"] in ("pass", "fail"):
        q["key"] = content_key(post)   # the record as it stands now: a remedy may have changed it after the look
    d._save(path, post)
    return q


def pending():
    """[(post, path)] that would go to a platform and have no verdict for what they hold now. No model, no network."""
    if not enabled():
        return []
    return [(p, path) for p, path in _desk().posts() if needs_review(p) and not settled(p)]


def run(limit=15, runner=subprocess.run):
    """Judge every post that would go out and has no current verdict (the daily run after the queue is built, and the publish
    job before the sends). Returns the number looked at. Never raises."""
    if not enabled():
        return 0
    d = _desk()
    n = 0
    st = _state()
    try:
        for post, path in sorted(pending(), key=lambda r: r[0].get("created", ""), reverse=True):
            if n >= limit:
                break
            if _day(st)["calls"] >= _cap():
                print(f"qa gate: the day's {_cap()} judge calls are spent; the rest wait for tomorrow")
                break
            n += 1
            review(post, path, runner=runner, st=st)
    except Exception as e:  # noqa: BLE001
        print(f"qa gate: stopped: {type(e).__name__}: {str(e)[:200]}")
    finally:
        _save_state(st)
    day = _day(st)
    print(f"qa gate: {n} posts looked at; today {day['calls']} model calls, {day['cached']} cached, {day['deterministic']} caught without a call, "
          f"{day['fail']} fail, {day['error']} errors, ${day['cost_usd']:.2f}")
    return n


def gate_files(label, frames, caption="", headline="", dek="", platforms=("youtube",), photo_file="", credit="", post_id="", sources=(), body="",
               categories=None, runner=subprocess.run):
    """The same judge for a video the desk has just built (a Short, before upload): `frames` are [(name, Path)]. Returns the
    verdict dict; with the gate off, in dry-run or on a judge error the caller still uploads, so only a real fail blocks."""
    post = {"id": post_id or label, "kind": "short", "headlines": [headline], "headline": headline, "dek": dek, "caption": caption,
            "photo_file": photo_file, "credit": credit, "sources": list(sources), "body": body, "created": _desk().now().isoformat(),
            "cards": [], "status": "queued"}
    post["photo_meta"] = {"title": photo_file.rsplit(".", 1)[0], "file": photo_file} if photo_file else {}
    v = judge(post, platforms=list(platforms), runner=runner, frames=frames, categories=categories)
    if v["verdict"] == "fail":
        print(f"{label}: qa gate {'(dry-run) ' if dry() else ''}FAIL: " + "; ".join(r_text(r) for r in v["reasons"])[:300])
    return v


def alarms(rows, t):
    """[(key, message)] for the health issue: posts the gate kept off social in the last day (enforcing), and a judge that cannot
    run (every look in a day ended in error)."""
    if not enabled():
        return []
    cut = (t - timedelta(hours=24)).isoformat()
    kept = [p for p in rows if (p.get("qa") or {}).get("final") and (p["qa"].get("at") or "") > cut]
    out = []
    if kept:
        out.append(("qa-gate-kept", f"The QA gate kept {len(kept)} post{'s' if len(kept) != 1 else ''} off social in the last 24 hours (web only): "
                    + "; ".join(f"{p['id']} {(p.get('headlines') or [''])[0][:50]!r}: " + "; ".join(r_text(r) for r in p['qa']['reasons'])[:140]
                                for p in kept[:3]) + (f"; and {len(kept) - 3} more" if len(kept) > 3 else "") + "."))
    waiting = [p for p in rows if needs_review(p) and (p.get("qa") or {}).get("verdict") == "error" and (p["qa"].get("at") or "") < (t - timedelta(hours=3)).isoformat()]
    if waiting:
        out.append(("qa-gate-judge-down", f"The QA judge could not run for {len(waiting)} queued post{'s' if len(waiting) != 1 else ''} for over 3 hours "
                    f"(they stay off social): {waiting[0]['qa'].get('error', '')[:160]}"))
    return out
