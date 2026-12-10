"""The voiced brief: one 60 to 90 second vertical video a weekday, three of the day's checked stories told in one voice.

Why a second video format next to the 20-second Short (shorts.py): a brief a viewer finishes is worth more to YouTube's
recommendation than three Shorts abandoned at second four, and one narrated story is a thin offer for the "inauthentic
content" rule. Here the editorial work is visible: the stories are picked by the desk's own score, each is told from the
published copy and nothing else, every spoken number is checked against that copy (spoken.gate), the picture is the
story's own licensed photo, a chart we drew from data the desk holds (ownshort.py) appears where the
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
import hashlib
import json
import os
import re
import shutil
import subprocess
import tempfile
import time
from datetime import datetime, timedelta
from pathlib import Path

from . import audio
from . import briefmotion as BM
from . import cardvideo as CV
from . import desk
from . import ownshort
from . import render as R
from . import shorts
from . import spoken as SP
from . import templates as T
from . import video as V
from . import voice as VO

W, H = 1080, 1920
VOICE_ID = "CpGtoGY8SdJ5zkY4HAjX"  # Voice Library: Global Artist - Newsreader, picked by the owner 2026-12-01
MODEL = "eleven_v4"
SETTINGS = {"stability": 0.6, "similarity_boost": 0.8}  # the audition's settings (voice-samples README)
STORIES = 3
MIN_SOURCES = 2  # "verified": at least two named newsrooms reported it
PLAN_CAP = 0.85  # the brief never takes the month's characters past this share of the plan
SECONDS_MIN, SECONDS_MAX = 55.0, 95.0
LEAD, GAP, TAIL = 0.15, 0.55, 1.0  # silence before a voice, after it, and after the closing line
WEEKDAYS = (0, 1, 2, 3, 4)
MARGIN_X = BM.MARGIN_X
CAP_Y, CAP_H, FPS = BM.CAP_Y, BM.CAP_H, BM.FPS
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


def _cached(text, voice, model):
    """The folder named by BOARDREAD_TTS_CACHE (a local preview setting, never set in CI) keeps each stretch of speech and its
    timings under a hash of text, voice, model and settings, so a re-render of an unchanged script costs no characters."""
    d = os.environ.get("BOARDREAD_TTS_CACHE")
    if not d:
        return None
    h = hashlib.sha1(json.dumps([VO.spoken(text), voice, model, SETTINGS], sort_keys=True).encode()).hexdigest()[:20]
    return Path(d) / f"{h}.mp3", Path(d) / f"{h}.json"


def speak(text, out_mp3, key, voice=VOICE_ID, model=MODEL, post=VO._post):
    """(path, words) for one stretch of speech. Raises VoiceError with the status and the API's error code only."""
    hit = _cached(text, voice, model)
    if hit and hit[0].exists() and hit[1].exists():
        shutil.copy(hit[0], out_mp3)
        return Path(out_mp3), [tuple(w) for w in json.loads(hit[1].read_text())]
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
    words = words_of(got.get("alignment") or got.get("normalized_alignment") or {})
    if hit:
        hit[0].parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(out_mp3, hit[0])
        hit[1].write_text(json.dumps(words))
    return Path(out_mp3), words


# ---- captions ---------------------------------------------------------------------------------------------------

MAX_CHUNK_WORDS, MAX_CHUNK_CHARS, MAX_LINE_CHARS = 9, 54, 28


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
    """Caption chunks: a sentence end always closes one, a comma closes one of four words or more, and one never passes
    MAX_CHUNK_WORDS words or MAX_CHUNK_CHARS characters (two lines of MAX_LINE_CHARS). [[(word, start, end)]]."""
    out, cur = [], []
    for w in merge_domain(words):
        if cur and (len(cur) >= MAX_CHUNK_WORDS or len(" ".join(x[0] for x in cur + [w])) > MAX_CHUNK_CHARS):
            out.append(cur)
            cur = []
        cur.append(w)
        end = w[0][-1:]
        if end in ".!?" or (end in ",;:" and len(cur) >= 4):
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
    """The caption band (1080 x CAP_H, transparent): plain white lines, regular weight, no box. The words not yet spoken
    are a step dimmer and the one being said is full white, which is all the word sync shows."""
    rows, k = [], 0
    for line in lines_of(chunk):
        spans = []
        for w in line:
            cls = "on" if k == active else "past" if k < active else "next"
            spans.append(f'<span class="w {cls}">{T.e(w)}</span>')
            k += 1
        rows.append(f'<div class="l">{" ".join(spans)}</div>')
    css = (f".cap{{position:absolute;left:{MARGIN_X - 12}px;width:{W - 2 * MARGIN_X + 24 - 90}px;bottom:0;text-align:center}}"
           ".l{font-size:56px;font-weight:600;letter-spacing:-0.01em;line-height:1.28;white-space:nowrap}"
           ".w{text-shadow:0 2px 14px rgba(0,0,0,.9),0 0 3px rgba(0,0,0,.5)}"
           f".past{{color:rgba(244,244,242,.92)}}.next{{color:rgba(244,244,242,.58)}}.on{{color:#fff}}")
    return V.head_css() + f"<style>{css}</style><div class=cap>{''.join(rows)}</div></body></html>"


def caption_stream(tmp, words, total):
    """A concat-demuxer list over the whole brief that shows each word's caption for as long as it is the word being said.
    Gaps show a clear frame. Returns (list file, count of PNGs)."""
    chunks_ = chunks(words)
    d = Path(tmp) / "captions"
    d.mkdir(exist_ok=True)
    blank = BM.shoot("<!doctype html><html><body style='background:transparent'></body></html>", d / "blank.png", W, CAP_H)
    jobs = [(d / f"c{ci}w{wi}.png", chunk, wi) for ci, chunk in enumerate(chunks_) for wi in range(len(chunk))]
    BM.pmap(lambda j: CV.shoot_layer(caption_html(j[1], j[2]), j[0], W, CAP_H), jobs)
    lines, t = [], 0.0
    for ci, chunk in enumerate(chunks_):
        for wi, (_, a, b) in enumerate(chunk):
            nxt = chunk[wi + 1][1] if wi + 1 < len(chunk) else (chunks_[ci + 1][0][1] if ci + 1 < len(chunks_) else b + 0.25)
            end = max(min(nxt, b + 0.6), a + 0.08)
            if a > t + 0.01:
                lines += [f"file '{blank}'", f"duration {a - t:.3f}"]
            lines += [f"file '{d / f'c{ci}w{wi}.png'}'", f"duration {end - max(a, t):.3f}"]
            t = end
    lines += [f"file '{blank}'", f"duration {max(total - t, 0.5):.3f}", f"file '{blank}'"]
    lst = d / "list.txt"
    lst.write_text("\n".join(lines))
    return lst, len(jobs)


# ---- rendering ------------------------------------------------------------------------------------------------------

FINAL_ENC = ["-c:v", "libx264", "-profile:v", "high", "-preset", "fast", "-crf", "19", "-maxrate", "8M", "-bufsize", "16M",
             "-g", "60", "-keyint_min", "60", "-sc_threshold", "0", "-flags", "+cgop", "-pix_fmt", "yuv420p",
             "-color_range", "tv", "-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709",
             "-c:a", "aac", "-b:a", "128k", "-ar", "48000", "-ac", "2", "-movflags", "+faststart", "-use_editlist", "0"]


def assemble(tmp, beats, captions, audio_wav, total, out_mp4):
    """The beats in order as one stream, the caption band over it, the voice under it: the only pass that encodes for delivery."""
    tmp = Path(tmp)
    lst = tmp / "beats.txt"
    lst.write_text("\n".join(f"file '{b}'" for b in beats))
    chain = (f"[0:v]fps={FPS},setsar=1[b];[1:v]fps={FPS},format=rgba[c];"
             f"[b][c]overlay=x=0:y={CAP_Y}:format=auto:eval=frame:shortest=0,trim=duration={total:.3f},setpts=PTS-STARTPTS,format=yuv420p[v]")
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", str(lst), "-f", "concat", "-safe", "0",
                    "-i", str(captions), "-i", str(audio_wav), "-filter_complex", chain, "-map", "[v]", "-map", "2:a", "-t", f"{total:.3f}",
                    "-r", str(FPS)] + FINAL_ENC + [str(out_mp4)], check=True, capture_output=True, text=True, timeout=900)
    return out_mp4


def bed_track(tmp, seconds, cues):
    """The audio bed under the voice: silence, or the file named by growth.voiced_bed looped, faded and set well under
    the voice (growth.voiced_bed_db, default -20 dB), for the whole brief. Off by default; the file is the owner's to supply
    and licence (a CC0 or royalty-free track with its licence recorded), nothing is downloaded."""
    path = cfg("voiced_bed", "")
    if not path or not Path(path).is_file():
        return audio.silence(Path(tmp) / "bed.wav", seconds)
    return audio.bed(Path(tmp) / "bed.wav", path, seconds, float(cfg("voiced_bed_db", -20.0)))


def prepare(tmp, post, i, fetch=True):
    """The story's photos, fetched with their licences read again, and where the camera looks in each. Raises PostRefused
    when the main photo cannot carry a video of this story; nothing has been spoken yet, so a refusal costs no characters."""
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
    shown = lambda c: E.clean_credit(c) + (". Edited" if re.search(r"\bCC BY\b", c) else "")  # noqa: E731
    fx, fy = CV.reel_focus(story)[:2]
    found = [(photo, shown(credit), (fx, fy))]
    if fetch:
        for path, cr, _name in BM.extra_photos(post, tmp):
            try:
                st = shorts.story_from(post, path, cr)
                found.append((path, cr, tuple(CV.reel_focus(st)[:2])))
            except Exception:  # noqa: BLE001  focus not readable: this extra is skipped
                continue
    return {"photo": photo, "credit": credit, "focus": (fx, fy), "shown_credit": shown(credit), "found": found}


def hook_score(post, prep):
    """How well a story opens the brief: a figure in its headline, a chart of its own, a photo of a person or a place."""
    return (2 if BM.stat_of(post["headlines"][0]) else 0) + (1 if ownshort.element(post) else 0) + (post.get("score") or 0) / 100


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
    clock = {"start": time.time()}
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
            text, problems = (scripts or {}).get(p["id"]) or SP.write(p, ask=ask, variant=len(told))
            if problems:
                print(f"voiced: {p['id']} left out, script failed: {'; '.join(problems)[:200]}")
                continue
            told.append((p, prep, text))
        if len(told) < 2:
            raise shorts.PostRefused(f"only {len(told)} story with a photo that fits and a script that passes the gate")
        told.sort(key=lambda x: hook_score(x[0], x[1]), reverse=True)  # the strongest opening first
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
        clock["voice"] = time.time()
        beats, cues, all_words, t, scenes_info = [], [], [], 0.0, []
        for k, ((p, prep, text), (mp3, ws, secs)) in enumerate(zip(told, voices), start=1):
            dur = LEAD + secs + GAP
            local = [(w, a + LEAD, b + LEAD) for w, a, b in ws]
            photos = []
            for j, (path, credit, focus_xy) in enumerate(prep["found"]):
                try:
                    photos.append(BM.photo_assets(tmp, f"p{k}-{j}", path, credit, focus_xy))
                except Exception as e:  # noqa: BLE001  an extra that will not decode is dropped; the main photo must work
                    if j == 0:
                        raise
                    print(f"voiced: extra photo {j} of {p['id']} dropped: {str(e)[:80]}")
            clip = clip_for(tmp, p, k) if fetch else None
            el = ownshort.element(p)
            made = BM.scene_beats(tmp, k, n, p, p.get("topic") or "News", photos, el, local, t, dur, clip=clip, first=(k == 1))
            beats += [m[0] for m in made]
            cues.append((t + LEAD, mp3))
            all_words += [(w, a + t, b + t) for w, a, b in local]
            scenes_info.append({"id": p["id"], "headline": p["headlines"][0], "start": round(t, 2), "seconds": round(dur, 2),
                                "words": len(text.split()), "chars": len(text), "credit": prep["credit"],
                                # every picture shown: the frames carry no credit (10 Dec 2026), the description does
                                "credits": list(dict.fromkeys([c for _, c, _ in prep["found"]] + ([clip["credit"]] if clip else []))),
                                "data": ownshort.source_of(el),
                                "pictures": [m[3] for m in made], "cuts": [round(m[1], 2) for m in made],
                                "element": next((m[3] for m in made if m[3] in ("compare", "history", "stat")), None),
                                "sources": p.get("sources") or [], "script": text})
            t += dur
        end_items = [p["headlines"][0] for p, _, _ in told]
        dur = LEAD + csecs + TAIL
        beats.append(BM.anim_beat(tmp, "end", lambda tt: BM.end_frame(end_items, f"{day:%-d %B %Y}", tt), BM.frames_of(t + dur) / FPS - BM.frames_of(t) / FPS,
                                  2.0, full=True))
        cues.append((t + LEAD, cmp3))
        all_words += [(w, a + t + LEAD, b + t + LEAD) for w, a, b in cws]
        total = t + dur
        if not SECONDS_MIN <= total <= SECONDS_MAX:
            raise ValueError(f"brief would run {total:.1f} s, outside {SECONDS_MIN:.0f} to {SECONDS_MAX:.0f}")
        clock["beats"] = time.time()
        caps, _ = caption_stream(tmp, all_words, total)
        clock["captions"] = time.time()
        bed = VO.mix(bed_track(tmp, total, cues), cues, tmp / "voice.wav", total)
        assemble(tmp, beats, caps, bed, total, out_mp4)
        clock["end"] = time.time()
        info.update(day=f"{day:%Y-%m-%d}", seconds=round(total, 2), scenes=scenes_info, closer=closing,
                    chars=need, voice=VOICE_ID, model=MODEL,
                    timing={"voice_and_pictures_fetch": round(clock["voice"] - clock["start"], 1),
                            "beats": round(clock["beats"] - clock["voice"], 1),
                            "captions": round(clock["captions"] - clock["beats"], 1),
                            "final_encode": round(clock["end"] - clock["captions"], 1),
                            "total": round(clock["end"] - clock["start"], 1)})
    return out_mp4


def clip_for(tmp, post, k):
    """The vetted archive clip for the story, fetched, or None: broll.pick on the headline, the licence read again, no
    footage of people, and the on-screen label the library requires. Any failure means no clip, never a failed brief."""
    try:
        from . import broll
        clip = broll.pick(post["headlines"][0], seed=post["id"], min_seconds=4)
        if not clip or not broll.still_ok(clip)[0]:
            return None
        path = broll.fetch(clip, Path(tmp) / f"clip{k}.mp4", 6)
        return {"path": path, "credit": broll.credit(clip), "wh": BM.window_height(*CV.probe_size(path))}
    except Exception as e:  # noqa: BLE001
        print(f"voiced: no archive clip for {post['id']}: {str(e)[:80]}")
        return None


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
                  desk.photo_line({}, s.get("credits") or ([s["credit"]] if s["credit"] else [])), s.get("data") or None, ""]
    lines += [DISCLOSURE, "", "#Shorts #BusinessNews #BoardRead"]
    return {"snippet": {"title": title(info, day), "description": shorts._fit_description("\n".join(x for x in lines if x is not None)),
                        "categoryId": shorts.NEWS_CATEGORY, "tags": ["business news", "news", "daily brief", "markets"],
                        "defaultLanguage": "en", "defaultAudioLanguage": "en"},
            "status": shorts._status()}


# ---- local preview ------------------------------------------------------------------------------------------------------

def preview(ids, out_dir, floor=0.0, fetch=True, scripts_from=None, day=None):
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
    day = day or desk.now()
    scripts = None
    if scripts_from:  # an earlier preview's scripts, so a re-render of the picture costs no new text and no new voice
        scripts = {s["id"]: (s["script"], []) for s in json.loads(Path(scripts_from).read_text())["scenes"]}
    mp4 = build(posts, out_dir / "brief.mp4", key, day=day, fetch=fetch, info=info, scripts=scripts)
    info["problems"] = audit(mp4)
    (out_dir / "info.json").write_text(json.dumps(info, indent=1))
    (out_dir / "metadata.json").write_text(json.dumps(metadata(info, day, posts), indent=1))
    return mp4, info
