"""The voiced brief: one 60 to 90 second vertical video a weekday, three of the day's checked stories told in one voice.

Why a second video format next to the 20-second Short (shorts.py): a brief a viewer finishes is worth more to YouTube's
recommendation than three Shorts abandoned at second four, and one narrated story is a thin offer for the "inauthentic
content" rule. Here the editorial work is visible: the stories are picked by the desk's own score, each is told from the
published copy and nothing else, every spoken number is checked against that copy (spoken.gate), the picture is the
story's own licensed photo, a chart or timeline we drew from data the desk holds (ownshort.py) appears where the
story has one, the photo credit and the newsrooms are on screen.

Voice: ElevenLabs Voice Library "Global Artist - Newsreader" (UK, female), model eleven_v4 through the text-to-speech
endpoint with timestamps, so the captions come from the audio's own character timings and cannot drift. One request per
story; the silence between stories is ours. The key is ELEVENLABS_API_KEY from the environment (a GitHub secret in CI;
on a Mac, for local previews only, the keychain item voice.py reads). It is never printed, logged or written.

Cost: one character of text is one credit on eleven_v4 and half a credit on eleven_v4_turbo and the flash models
(GET /v1/models, model_rates.character_cost_multiplier, read 2026-12-01). A brief is about 1,150 characters. It runs
only while the month's use plus its own text stays under PLAN_CAP of the plan, so 15% of the monthly characters are
always left for re-renders and the narrated Shorts.

Switch: growth.voiced_video, off. This module renders and describes; nothing is uploaded unless the switch is on, and
the switch stays off until the output clears the bar in brand/research (see the report of 2026-12-01).

Standard library only, plus the desk's own modules, Chrome and ffmpeg.
"""
import base64
import json
import re
import shutil
import subprocess
import tempfile
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from pathlib import Path

from . import audio
from . import cardvideo as CV
from . import desk
from . import ownshort
from . import render as R
from . import reelcard as RC
from . import shorts
from . import spoken as SP
from . import templates as T
from . import video as V
from . import voice as VO

W, H, FPS = 1080, 1920, 30
VOICE_ID = "CpGtoGY8SdJ5zkY4HAjX"  # Voice Library: Global Artist - Newsreader, picked by the owner 2026-12-01
MODEL = "eleven_v4"
SETTINGS = {"stability": 0.6, "similarity_boost": 0.8}  # the audition's settings (voice-samples README)
STORIES = 3
MIN_SOURCES = 2  # "verified": at least two named newsrooms reported it
PLAN_CAP = 0.85  # the brief never takes the month's characters past this share of the plan
SECONDS_MIN, SECONDS_MAX = 55.0, 95.0
LEAD, GAP, TAIL = 0.15, 0.55, 1.0  # silence before a voice, after it, and after the closing line
WEEKDAYS = (0, 1, 2, 3, 4)
MARGIN_X = 72
INK, DIM, BG = "#f4f4f2", "rgba(244,244,242,.5)", "#0a0a0a"
ORDINALS = {1: "first", 2: "second", 3: "third", 4: "fourth", 5: "fifth", 6: "sixth", 7: "seventh", 8: "eighth", 9: "ninth",
            10: "tenth", 11: "eleventh", 12: "twelfth", 13: "thirteenth", 14: "fourteenth", 15: "fifteenth", 16: "sixteenth",
            17: "seventeenth", 18: "eighteenth", 19: "nineteenth", 20: "twentieth", 21: "twenty-first", 22: "twenty-second",
            23: "twenty-third", 24: "twenty-fourth", 25: "twenty-fifth", 26: "twenty-sixth", 27: "twenty-seventh",
            28: "twenty-eighth", 29: "twenty-ninth", 30: "thirtieth", 31: "thirty-first"}

DISCLOSURE = ("This brief is narrated with a synthetic voice (ElevenLabs) and its script is written by AI from the "
              "reporting of the newsrooms named for each story. Photos are real and credited as licensed; charts are "
              "drawn by BoardRead from the figures shown.")


def cfg(name, default):
    return desk.CONFIG.get("growth", {}).get(name, default)


def on():
    return bool(cfg("voiced_video", False))


# ---- the plan: which stories, how many characters -------------------------------------------------------------

def eligible(post, floor, since):
    """Why a story cannot be in the brief, or "". The Short's rules (shorts.candidates) plus a second newsroom."""
    if post.get("status") not in ("published", "web") or post.get("kind") in desk.NO_CROSSPOST or not desk.social_allowed(post):
        return "not on the site or not for social"
    if (post.get("score") or 0) < floor:
        return "below the score floor"
    if len([s for s in post.get("sources") or [] if s]) < MIN_SOURCES:
        return f"fewer than {MIN_SOURCES} newsrooms"
    when = shorts._dt(post.get("published")) if post.get("published") else None
    if not when or when < since:
        return "older than the window"
    if not post.get("photo_file") or not V.photo_ok({"credit": post.get("credit", "")}):
        return "no photo that may be edited"
    if not shorts.facts(post):
        return "no sentence to tell from"
    if not CV.photo_fits(shorts.story_from(post, post["photo_file"], post.get("credit", ""))):
        return "photo does not show what the story is about"
    return ""


def pick(posts, n=STORIES, floor=None, hours=24, used=()):
    """The n best stories, highest score first, at most two on one topic, none used in the last brief."""
    floor = float(desk.CONFIG.get("social_min_score", 0) or 0) if floor is None else floor
    since = desk.now() - timedelta(hours=hours)
    rows = [p for p in posts if p["id"] not in used and not eligible(p, floor, since)]
    rows.sort(key=lambda p: (p.get("score") or 0, p.get("published", "")), reverse=True)
    out, topics = [], {}
    for p in rows:
        t = p.get("topic") or ""
        if topics.get(t, 0) >= 2:
            continue
        topics[t] = topics.get(t, 0) + 1
        out.append(p)
        if len(out) == n:
            break
    return out


def day_words(day):
    """"Tuesday, the first of December": every number as a word, since the voice reads what it is given."""
    return f"{day:%A}, the {ORDINALS[day.day]} of {day:%B}"


def closer(day):
    return f"That's the brief for {day_words(day)}. Every source is listed at boardread dot news."


def characters(texts):
    return sum(len(t) for t in texts)


def budget(sub, need, cap=PLAN_CAP):
    """(ok, why) from the subscription record (GET /v1/user/subscription): the brief runs only if this month's characters
    plus its own stay under `cap` of the plan. Any gap in the record counts as no."""
    try:
        limit, used = int(sub["character_limit"]), int(sub["character_count"])
    except (KeyError, TypeError, ValueError):
        return False, "plan not readable"
    if limit <= 0:
        return False, "no character limit"
    if used + need > cap * limit:
        return False, f"{used} used + {need} needed is over {cap:.0%} of {limit}"
    return True, f"{used} used + {need} needed of {limit} ({(used + need) / limit:.0%})"


def subscription(key, get=None):
    import urllib.request
    if get:
        return get()
    req = urllib.request.Request("https://api.elevenlabs.io/v1/user/subscription", headers={"xi-api-key": key})
    with urllib.request.urlopen(req, timeout=20) as r:
        return json.loads(r.read())


# ---- the voice: audio and the time of every word --------------------------------------------------------------

def words_of(alignment):
    """[(word, start, end)] from ElevenLabs' character alignment: runs of non-space characters. Delivery tags in square
    brackets are not words."""
    chars = alignment.get("characters") or []
    t0 = alignment.get("character_start_times_seconds") or []
    t1 = alignment.get("character_end_times_seconds") or []
    out, cur, a, b, tag = [], "", 0.0, 0.0, False
    for i, c in enumerate(chars):
        if c == "[":
            tag = True
        if tag:
            tag = c != "]"
            continue
        if c.isspace():
            if cur:
                out.append((cur, a, b))
            cur = ""
            continue
        if not cur:
            a = t0[i]
        cur, b = cur + c, t1[i] if i < len(t1) else t0[i]
    if cur:
        out.append((cur, a, b))
    return out


def speak(text, out_mp3, key, voice=VOICE_ID, model=MODEL, post=VO._post):
    """(path, words) for one stretch of speech. Raises VoiceError with the status and the API's error code only."""
    body = json.dumps({"text": VO.spoken(text), "model_id": model, "voice_settings": SETTINGS}).encode()
    code, raw = post(VO.TIMED.format(voice=voice), {"xi-api-key": key, "Content-Type": "application/json"}, body, 120)
    try:
        got = json.loads(raw or b"{}")
    except ValueError:
        got = {}
    if code != 200 or not got.get("audio_base64"):
        d = got.get("detail")
        raise VO.VoiceError(f"text-to-speech refused ({code}): {d.get('status') if isinstance(d, dict) else str(d)[:80]}")
    Path(out_mp3).write_bytes(base64.b64decode(got["audio_base64"]))
    return Path(out_mp3), words_of(got.get("alignment") or got.get("normalized_alignment") or {})


# ---- captions ---------------------------------------------------------------------------------------------------

MAX_CHUNK_WORDS, MAX_CHUNK_CHARS, MAX_LINE_CHARS = 7, 36, 22


def merge_domain(words):
    """"boardread dot news" is spoken; the caption shows boardread.news."""
    out, i = [], 0
    while i < len(words):
        if words[i][0].lower().strip(".,") == "boardread" and i + 2 < len(words) and words[i + 1][0].lower() == "dot" \
                and words[i + 2][0].lower().startswith("news"):
            tail = words[i + 2][0][4:]
            out.append(("boardread.news" + tail, words[i][1], words[i + 2][2]))
            i += 3
        else:
            out.append(words[i])
            i += 1
    return out


def chunks(words):
    """Caption chunks: a sentence end always closes one, a comma closes one of three words or more, and one never passes
    MAX_CHUNK_WORDS words or MAX_CHUNK_CHARS characters (two lines of MAX_LINE_CHARS). [[(word, start, end)]]."""
    out, cur = [], []
    for w in merge_domain(words):
        if cur and (len(cur) >= MAX_CHUNK_WORDS or len(" ".join(x[0] for x in cur + [w])) > MAX_CHUNK_CHARS):
            out.append(cur)
            cur = []
        cur.append(w)
        end = w[0][-1:]
        if end in ".!?" or (end in ",;:" and len(cur) >= 3):
            out.append(cur)
            cur = []
    if cur:
        out.append(cur)
    return out


def lines_of(chunk):
    """The chunk split over one or two lines, as even as the words allow."""
    ws = [w[0] for w in chunk]
    whole = " ".join(ws)
    if len(whole) <= MAX_LINE_CHARS:
        return [ws]
    best = min(range(1, len(ws)), key=lambda i: abs(len(" ".join(ws[:i])) - len(" ".join(ws[i:]))))
    return [ws[:best], ws[best:]]


def caption_html(chunk, active):
    """The caption band (1080 x CAP_H, transparent): the words spoken so far in white, the word being said on a white
    pill, the rest dimmed."""
    rows, k = [], 0
    for line in lines_of(chunk):
        spans = []
        for w in line:
            cls = "on" if k == active else "past" if k < active else "next"
            spans.append(f'<span class="w {cls}">{T.e(w)}</span>')
            k += 1
        rows.append(f'<div class="l">{" ".join(spans)}</div>')
    css = (f".cap{{position:absolute;left:{MARGIN_X - 12}px;width:{W - 2 * MARGIN_X + 24 - 90}px;bottom:0;text-align:center}}"
           ".l{font-size:70px;font-weight:800;letter-spacing:-0.02em;line-height:1.3;white-space:nowrap}"
           ".w{display:inline-block;padding:0 14px;border-radius:16px;text-shadow:0 3px 20px rgba(0,0,0,.85)}"
           f".past{{color:{INK}}}.next{{color:{DIM}}}.on{{color:{BG};background:{INK};text-shadow:none}}")
    return V.head_css() + f"<style>{css}</style><div class=cap>{''.join(rows)}</div></body></html>"


CAP_Y, CAP_H = 1190, 300  # the band the captions sit in; the bottom edge, y 1490, stays above the Shorts player's own title


# ---- the layers ---------------------------------------------------------------------------------------------------

def _fit_px(text):
    n = len(text)
    return 76 if n <= 44 else 68 if n <= 70 else 60 if n <= 100 else 52


def chrome_html(topic, i, n, credit):
    """Scrims, the wordmark, the progress rail, the topic and the photo credit: what stays for the whole scene."""
    rail = "".join(f'<div class=a style="left:{MARGIN_X + k * 272}px;top:150px;width:260px;height:6px;border-radius:3px;'
                   f'background:{INK if k < i else "rgba(244,244,242,.28)"}"></div>' for k in range(n))
    return (V.head_css()
            + f'<div class=a style="left:0;top:0;width:{W}px;height:{H}px;background:linear-gradient(to bottom,rgba(10,10,10,.9) 0,'
              f'rgba(10,10,10,.72) 21%,rgba(10,10,10,0) 38%,rgba(10,10,10,0) 52%,rgba(10,10,10,.82) 70%,rgba(10,10,10,.94) 100%)"></div>'
            + f'<div class=a style="left:{MARGIN_X}px;top:62px;font-size:50px;font-weight:800;letter-spacing:-0.035em">boardread.</div>'
            + rail
            + f'<div class=a style="left:{MARGIN_X}px;top:176px;font-size:27px;font-weight:600;letter-spacing:.14em;'
              f'text-transform:uppercase;color:#cfcfca">{i} of {n} &middot; {T.e(topic)}</div>'
            + (f'<div class=a style="left:{MARGIN_X}px;top:1500px;width:{W - 2 * MARGIN_X - 90}px;font-size:25px;font-weight:500;'
               f'color:#b8b8b2;line-height:1.3">{T.e(credit)}</div>' if credit else "")
            + "</body></html>")


def head_html(headline):
    return (V.head_css() + f'<div class=a style="left:{MARGIN_X}px;top:244px;width:{W - 2 * MARGIN_X - 40}px;font-size:{_fit_px(headline)}px;'
            f'font-weight:800;letter-spacing:-0.035em;line-height:1.06;text-wrap:balance;text-shadow:0 2px 18px rgba(0,0,0,.6)">'
            f'{T.e(headline)}</div></body></html>')


def panel_html(el):
    # the photo dims behind the insert, so the panel never reads as a box laid over a face
    return RC._wrap(f'<div style="position:absolute;left:0;top:0;width:{W}px;height:{H}px;background:rgba(10,10,10,.68)"></div>'
                    f'<div style="position:absolute;left:160px;top:700px;width:{RC.RIGHT - RC.LEFT}px">{ownshort.html_of(el)}</div>')


def sting_html():
    return (V.head_css() + f'<div class=a style="left:0;top:0;width:{W}px;height:{H}px;background:rgba(10,10,10,.5)"></div>'
            f'<div class=a style="left:0;top:820px;width:{W}px;text-align:center;font-size:170px;font-weight:800;letter-spacing:-0.045em">'
            'boardread.</div></body></html>')


def end_html(items, day):
    rows = "".join(f'<div style="margin-top:34px"><div style="font-size:40px;font-weight:700;line-height:1.12">{T.e(h)}</div>'
                   f'<div style="font-size:27px;font-weight:500;color:#9c9c97;margin-top:8px">{T.e(o)}</div></div>' for h, o in items)
    return (V.head_css() + f'<div class=a style="left:0;top:0;width:{W}px;height:{H}px;background:{BG}"></div>'
            f'<div class=a style="left:{MARGIN_X}px;top:62px;font-size:50px;font-weight:800;letter-spacing:-0.035em">boardread.</div>'
            f'<div class=a style="left:{MARGIN_X}px;top:176px;font-size:27px;font-weight:600;letter-spacing:.14em;text-transform:uppercase;'
            f'color:#cfcfca">The brief &middot; {T.e(f"{day:%-d %B %Y}")}</div>'
            f'<div class=a style="left:{MARGIN_X}px;top:300px;width:{W - 2 * MARGIN_X - 40}px">{rows}</div>'
            f'<div class=a style="left:{MARGIN_X}px;top:1000px;font-size:64px;font-weight:800;letter-spacing:-0.03em">{T.e(desk.brand_domain())}</div>'
            '</body></html>')


def shoot(html_text, png, w=W, h=H):
    CV.shoot_layer(html_text, png, w, h)
    return png


# ---- rendering ------------------------------------------------------------------------------------------------------

ENC_TMP = ["-c:v", "libx264", "-preset", "fast", "-crf", "14", "-pix_fmt", "yuv420p", "-an"]


def caption_stream(tmp, name, chunks_, seconds):
    """A concat-demuxer list that shows each word's caption for as long as it is the word being said. Returns (list file,
    count of PNGs). Gaps show a clear frame."""
    d = Path(tmp) / name
    d.mkdir()
    blank = shoot("<!doctype html><html><body style='background:transparent'></body></html>", d / "blank.png", W, CAP_H)
    jobs = []
    for ci, chunk in enumerate(chunks_):
        for wi in range(len(chunk)):
            jobs.append((d / f"c{ci}w{wi}.png", chunk, wi))
    with ThreadPoolExecutor(6) as ex:
        list(ex.map(lambda j: CV.shoot_layer(caption_html(j[1], j[2]), j[0], W, CAP_H), jobs))
    lines, t = [], 0.0
    for ci, chunk in enumerate(chunks_):
        for wi, (_, a, b) in enumerate(chunk):
            nxt = chunk[wi + 1][1] if wi + 1 < len(chunk) else (chunks_[ci + 1][0][1] if ci + 1 < len(chunks_) else b + 0.25)
            end = max(min(nxt, b + 0.6), a + 0.08)
            if a > t + 0.01:
                lines += [f"file '{blank}'", f"duration {a - t:.3f}"]
            lines += [f"file '{d / f'c{ci}w{wi}.png'}'", f"duration {end - max(a, t):.3f}"]
            t = end
    lines += [f"file '{blank}'", "duration 0.5", f"file '{blank}'"]
    lst = d / "list.txt"
    lst.write_text("\n".join(lines))
    return lst, len(jobs)


def scene(tmp, name, photo, focus_xy, seconds, layers, words, kind="story"):
    """One scene as a silent MP4. layers: dict of PNG paths (chrome, head, panel, sting) and times."""
    tmp = Path(tmp)
    cmd = ["ffmpeg", "-y", "-loglevel", "error"]
    chain, n = [], 0
    if kind == "story":
        cmd += ["-loop", "1", "-framerate", str(FPS), "-t", f"{seconds:.3f}", "-i", str(photo)]
        chain.append(CV.camera(*CV.probe_size(photo), H, *focus_xy, seconds).replace("[bg]", "[v0]"))
    else:
        cmd += ["-f", "lavfi", "-t", f"{seconds:.3f}", "-i", f"color=c={BG}:s={W}x{H}:r={FPS}"]
        chain.append("[0:v]format=rgba[v0]")
    last = "v0"

    def add(png, fade_in=None, fade_out=None, y="0", enable=None):
        nonlocal n, last
        n += 1
        cmd.extend(["-loop", "1", "-framerate", str(FPS), "-t", f"{seconds:.3f}", "-i", str(png)])
        f = "format=rgba"
        if fade_in:
            f += f",fade=t=in:st={fade_in[0]:.2f}:d={fade_in[1]}:alpha=1"
        if fade_out:
            f += f",fade=t=out:st={fade_out[0]:.2f}:d={fade_out[1]}:alpha=1"
        chain.append(f"[{n}:v]{f}[l{n}];[{last}][l{n}]overlay=x=0:y='{y}':format=auto:eval=frame"
                     + (f":enable='{enable}'" if enable else "") + f"[v{n}]")
        last = f"v{n}"
    if layers.get("chrome"):
        add(layers["chrome"])
    if layers.get("head"):
        first = layers.get("first")
        add(layers["head"], None if first else (0.05, 0.4), None, y="0" if first else f"28*pow(1-min(max((t-0.05)/0.4,0),1),3)")
    if layers.get("panel"):
        a, b = layers["panel_at"]
        add(layers["panel"], (a, 0.4), (b - 0.3, 0.3), y=f"24*pow(1-min(max((t-{a:.2f})/0.4,0),1),3)")
    if layers.get("sting"):
        add(layers["sting"], (0.12, 0.18), (0.78, 0.2))
    if layers.get("end"):
        add(layers["end"])
    if words:
        lst, _ = caption_stream(tmp, f"{name}-cap", chunks(words), seconds)
        n += 1
        cmd.extend(["-f", "concat", "-safe", "0", "-i", str(lst)])
        chain.append(f"[{n}:v]fps={FPS},format=rgba[cp];[{last}][cp]overlay=x=0:y={CAP_Y}:format=auto:eval=frame:shortest=0[v{n}]")
        last = f"v{n}"
    chain.append(f"[{last}]scale=out_color_matrix=bt709:out_range=tv:flags=lanczos,format=yuv420p,trim=duration={seconds:.3f}[v]")
    out = tmp / f"{name}.mp4"
    cmd += ["-filter_complex", ";".join(chain), "-map", "[v]", "-t", f"{seconds:.3f}", "-r", str(FPS)] + ENC_TMP + [str(out)]
    subprocess.run(cmd, check=True, capture_output=True, text=True, timeout=900)
    return out


def panel_window(seconds):
    """When the chart or timeline is on screen: a few seconds in, for 5.5 s, only in a scene long enough to carry it."""
    return (6.0, 11.5) if seconds >= 15.5 else None


def prepare(tmp, post, i, fetch=True):
    """The story's photo, fetched with its licence read again, and where the camera looks. Raises PostRefused when the photo
    cannot carry a video of this story; nothing has been spoken yet, so a refusal costs no characters."""
    tmp = Path(tmp)
    photo, credit = shorts.source_photo(post, tmp / f"photo{i}.jpg", fetch)
    if not V.photo_ok({"credit": credit}):
        raise shorts.PostRefused("photo licence does not allow an edited video")
    story = shorts.story_from(post, photo, credit)
    why = CV.eligible(story)
    if why:
        raise shorts.PostRefused(why)
    if not CV.photo_fits(story):
        raise shorts.PostRefused("photo does not show what the story is about")
    from . import entities as E
    fx, fy = CV.reel_focus(story)[:2]
    return {"photo": photo, "credit": credit, "focus": (fx, fy),
            "shown_credit": E.clean_credit(credit) + (". Edited" if re.search(r"\bCC BY\b", credit) else "")}


def build_story(tmp, post, prep, i, n, words, seconds, first=False):
    """(scene mp4, element kind) for one story: the photo moving behind the headline, the chart or timeline where the
    story has one, the captions."""
    tmp = Path(tmp)
    layers = {"first": first, "chrome": shoot(chrome_html(post.get("topic") or "News", i, n, prep["shown_credit"]), tmp / f"chrome{i}.png"),
              "head": shoot(head_html(post["headlines"][0]), tmp / f"head{i}.png")}
    el = ownshort.element(post)
    win = panel_window(seconds)
    if el and win:
        layers["panel"], layers["panel_at"] = shoot(panel_html(el), tmp / f"panel{i}.png"), win
    if first:
        layers["sting"] = shoot(sting_html(), tmp / "sting.png")
    return scene(tmp, f"s{i}", prep["photo"], prep["focus"], seconds, layers, words), (el["kind"] if el and win else None)


def build_end(tmp, items, day, words, seconds):
    tmp = Path(tmp)
    return scene(tmp, "end", None, None, seconds, {"end": shoot(end_html(items, day), tmp / "end.png")}, words, kind="end")


def build(posts, out_mp4, key, day=None, fetch=True, ask=None, speak_fn=speak, scripts=None, info=None, budget_check=None):
    """Render the brief for `posts` (best first). Returns out_mp4. info receives the scripts, characters, timings and the
    credit and element of every scene. Nothing here uploads. A story whose script fails its gate or whose photo does not
    fit is left out and the next candidate (posts beyond STORIES) takes its place."""
    if not (shutil.which("ffmpeg") and shutil.which("ffprobe")):
        raise RuntimeError("ffmpeg not found")
    day = day or desk.now()
    out_mp4 = Path(out_mp4)
    out_mp4.parent.mkdir(parents=True, exist_ok=True)
    info = info if info is not None else {}
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        told = []  # (post, prep, script)
        for p in posts:
            if len(told) == STORIES:
                break
            try:
                prep = prepare(tmp, p, len(told) + 1, fetch)
            except shorts.PostRefused as e:
                print(f"voiced: {p['id']} left out: {e}")
                continue
            text, problems = (scripts or {}).get(p["id"]) or SP.write(p, ask=ask)
            if problems:
                print(f"voiced: {p['id']} left out, script failed: {'; '.join(problems)[:200]}")
                continue
            told.append((p, prep, text))
        if len(told) < 2:
            raise shorts.PostRefused(f"only {len(told)} story with a photo that fits and a script that passes the gate")
        closing = closer(day)
        n = len(told)
        need = characters([t_ for _, _, t_ in told]) + len(closing)
        if budget_check:
            ok, why = budget_check(need)
            if not ok:
                raise VO.VoiceError(f"character budget: {why}")
        voices = []
        for k, (p, prep, text) in enumerate(told):
            mp3, ws = speak_fn(text, tmp / f"v{k}.mp3", key)
            voices.append((mp3, ws, VO.duration(mp3)))
        cmp3, cws = speak_fn(closing, tmp / "vend.mp3", key)
        csecs = VO.duration(cmp3)
        clips, cues, t, scenes_info = [], [], 0.0, []
        for k, ((p, prep, text), (mp3, ws, secs)) in enumerate(zip(told, voices), start=1):
            dur = LEAD + secs + GAP
            clip, el = build_story(tmp, p, prep, k, n, [(w, a + LEAD, b + LEAD) for w, a, b in ws], dur, first=(k == 1))
            clips.append(clip)
            cues.append((t + LEAD, mp3))
            scenes_info.append({"id": p["id"], "headline": p["headlines"][0], "start": round(t, 2), "seconds": round(dur, 2),
                                "words": len(text.split()), "chars": len(text), "credit": prep["credit"], "element": el,
                                "sources": p.get("sources") or [], "script": text})
            t += dur
        end_items = [(p["headlines"][0], shorts.outlets_line(p)) for p, _, _ in told]
        dur = LEAD + csecs + TAIL
        clips.append(build_end(tmp, end_items, day, [(w, a + LEAD, b + LEAD) for w, a, b in cws], dur))
        cues.append((t + LEAD, cmp3))
        total = t + dur
        if not SECONDS_MIN <= total <= SECONDS_MAX:
            raise ValueError(f"brief would run {total:.1f} s, outside {SECONDS_MIN:.0f} to {SECONDS_MAX:.0f}")
        lst = tmp / "scenes.txt"
        lst.write_text("\n".join(f"file '{c}'" for c in clips))
        bed = VO.mix(audio.silence(tmp / "bed.wav", total), cues, tmp / "voice.wav", total)
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", str(lst), "-i", str(bed),
                        "-map", "0:v", "-map", "1:a", "-t", f"{total:.3f}", "-r", str(FPS)] + CV.ENCODE + [str(out_mp4)],
                       check=True, capture_output=True, text=True, timeout=900)
        info.update(day=f"{day:%Y-%m-%d}", seconds=round(total, 2), scenes=scenes_info, closer=closing,
                    chars=need, voice=VOICE_ID, model=MODEL)
    return out_mp4


# ---- the checks on the file -------------------------------------------------------------------------------------------

def audit(mp4):
    """Problems with the finished file; empty passes. YouTube's own needs (h264, aac, 9:16, under three minutes), the length
    this format promises, a voice at broadcast level, and no black stretch."""
    out = [p for p in CV.audit_file(mp4, "reel") if "duration" not in p]
    secs = VO.duration(mp4)
    if not SECONDS_MIN <= secs <= SECONDS_MAX:
        out.append(f"{secs:.1f} s, not {SECONDS_MIN:.0f} to {SECONDS_MAX:.0f}")
    lufs = audio.loudness(mp4)
    if not -17.5 <= lufs <= -14.0:
        out.append(f"loudness {lufs:.1f} LUFS, not -17.5 to -14")
    r = subprocess.run(["ffmpeg", "-hide_banner", "-i", str(mp4), "-vf", "blackdetect=d=0.4:pix_th=0.06", "-an", "-f", "null", "-"],
                       capture_output=True, text=True, timeout=300)
    black = re.findall(r"black_start:([\d.]+) black_end:([\d.]+)", r.stderr)
    if black:
        out.append(f"black frames at {', '.join(f'{a}-{b} s' for a, b in black[:3])}")
    return out


# ---- the YouTube resource ---------------------------------------------------------------------------------------------

def chapters(info):
    """One chapter a story, the first at 0:00 (YouTube needs three of at least ten seconds)."""
    return [f"{int(s['start']) // 60}:{int(s['start']) % 60:02d} {shorts._clean(s['headline'])[:60]}" for s in info["scenes"]]


def title(info, day):
    lead = shorts._clean(info["scenes"][0]["headline"])
    t = f"BoardRead brief, {day:%-d %b}: {lead}"
    return t if len(t) <= shorts.TITLE_MAX else t[:shorts.TITLE_MAX].rsplit(" ", 1)[0].rstrip(",;:")


def metadata(info, day, posts):
    """The videos resource for videos.insert. containsSyntheticMedia is true: the voice is synthetic, and the label costs no
    reach (support.google.com/youtube/answer/14328491, read 2026-12-01). The description names every newsroom and
    photo credit, links each story, and says in one paragraph how the brief was made."""
    by_id = {p["id"]: p for p in posts}
    lines = ["Three stories from today's BoardRead, told in about a minute, each from the reporting of the newsrooms named.", ""]
    lines += chapters(info) + [""]
    for s in info["scenes"]:
        p = by_id[s["id"]]
        lines += [f"{shorts._clean(s['headline'])}", f"Reported by {shorts.outlets_line(p)}. {desk.story_url(p['id'], 'youtube')}",
                  f"Photo: {s['credit']}" if s["credit"] else "", ""]
    lines += [DISCLOSURE, "", "#Shorts #BusinessNews #BoardRead"]
    return {"snippet": {"title": title(info, day), "description": shorts._fit_description("\n".join(x for x in lines if x is not None)),
                        "categoryId": shorts.NEWS_CATEGORY, "tags": ["business news", "news", "daily brief", "markets"],
                        "defaultLanguage": "en", "defaultAudioLanguage": "en"},
            "status": shorts._status()}


# ---- local preview ------------------------------------------------------------------------------------------------------

def preview(ids, out_dir, floor=0.0, fetch=True):
    """Render a brief from queue ids into out_dir (mp4, info.json, metadata.json). Never uploads. Reads the key from the
    environment or the Mac keychain (voice.api_key); the key goes nowhere else."""
    key = VO.api_key()
    if not key:
        raise VO.VoiceError("no ElevenLabs key (ELEVENLABS_API_KEY)")
    by_id = {p["id"]: p for p, _ in desk.posts()}
    posts = [by_id[i] for i in ids]
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    info = {}
    day = desk.now()
    mp4 = build(posts, out_dir / "brief.mp4", key, day=day, fetch=fetch, info=info)
    info["problems"] = audit(mp4)
    (out_dir / "info.json").write_text(json.dumps(info, indent=1))
    (out_dir / "metadata.json").write_text(json.dumps(metadata(info, day, posts), indent=1))
    return mp4, info
