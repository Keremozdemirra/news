"""A Short or Reel that shares the story's own clip with its own sound: the person speaking in it is the news.

Kerem's rule (15 Dec 2026): when we have the video, its sound is the audio. No narrator and no music bed over it; context goes in the
caption, the description and, on Instagram, a slide after the video, never as a voice-over. The clip plays whole, fitted to the frame,
with exact captions of what is said in it (whisper.cpp, run on the machine that builds the video) and one plain line at the top: who
and when (and where, when the clip says so).

The sound is used only when it is checked here:
  - it has speech level at all (a silent arrival video is no speech Short)
  - whisper hears English speech in it, and every segment kept passes four checks: mean token probability, a speaking rate a person
    can have, none of the phrases whisper invents over silence, no music markers
  - 20 to 45 s of that speech run together, cut at segment boundaries
  - the sound between the words is quiet against the words: a steady bed under the speech (music, a crowd) is refused
Anything else returns the reason, and the lane builds the reading design (on-screen text) with the clip silent. Never the narrator.

The licence and source rules for the sound are the clip's own: the sound is part of the same file (videodesk, broll). A desk clip's
new window is checked for a broadcaster's marks again, as videodesk checks the segment it chose. Credits go in the caption only.
"""
import json
import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

from . import newsshort as N
from . import templates as T

W, H, FPS = N.W, N.H, N.FPS
MIN_SECONDS, MAX_SECONDS, BEST_SECONDS = 20.0, 45.0, 32.0
SCAN_SECONDS = 120  # how much of the clip the scan hears: two minutes of a statement or briefing hold its strongest passage (the
                    # small model takes about 40 s for it on a runner, the careful one about four times that: 15 Dec 2026 probe)
WIDEN = 8.0         # seconds the careful pass hears on each side of the scan's passage: the scan's times run up to 4 s off (transcribe())
MIN_P = 0.55        # mean token probability of a kept segment (a hallucination over silence measured 0.07, clear speech 0.8 and up)
WPS = (0.8, 5.5)    # words a second a person can say; a segment outside it is a timing or decoding error
MAX_GAP = 2.0       # seconds of pause that still joins two segments into one passage
SILENT_DB = -45.0   # median level of the speech frames under which the clip is silent
BED_MARGIN = 24.0   # dB between the loud and the quiet frames of a passage under which a bed runs under the speech (bed())
LABEL_TOP = N.WORDMARK_TOP + 78  # the who-and-when line, under the wordmark and clear of the platforms' top rows (videogate.TOP_PX)
TOP = 560           # where a landscape clip's picture starts: under the label, its bottom clear of the caption band
INVENTED = re.compile(r"(?i)thank(?:s| you) for watching|see you (?:next time|in the next)|subscribe|subtitles? by|amara\.org|"
                      r"like and share|captions? by|transcript(?:ion)? by")
MUSIC = re.compile(r"[♪♫]|\[(?:music|applause|singing)\]|\((?:music|applause|singing)\)", re.I)
EN_WORDS = set("the a an and or but of to in on for with at by from is are was were be been it this that these those we you i he she "
               "they our your their my his her its not no will would can could should have has had do does did what which who how "
               "there here all more very about as so if than then also just now us them me".split())
TOOLS = Path(os.environ.get("WHISPER_HOME", Path.home() / "whisper"))


class Unusable(Exception):
    """The clip's sound cannot carry the video (the reason is the message): the lane builds the reading design instead."""


# ---- whisper ----------------------------------------------------------------------------------------------------------

MAC = Path.home() / "agents/models/whisper"


def _first(*paths):
    return next((str(p) for p in paths if p and Path(p).exists()), "")


def whisper_paths():
    """(binary, careful model, scan model, voice detector): the runner's install (scripts/ensure-tools.sh whisper), else the desk's Mac.
    The scan model finds the passage, the careful model writes its captions; with one model on the machine it does both."""
    exe = os.environ.get("WHISPER_CLI") or shutil.which("whisper-cli") or str(TOOLS / "whisper-cli")
    careful = _first(os.environ.get("WHISPER_MODEL"), TOOLS / "model.bin", MAC / "ggml-large-v3-turbo.bin")
    scan = _first(os.environ.get("WHISPER_SCAN_MODEL"), TOOLS / "scan.bin", MAC / "ggml-small.bin") or careful
    vad = _first(os.environ.get("WHISPER_VAD"), TOOLS / "vad.bin", MAC / "ggml-silero-v5.1.2.bin")
    return exe, careful, scan, vad


def transcribe(wav, out_base, model=None, threads=None, detector=True):
    """whisper.cpp's full JSON for a 16 kHz mono WAV, language detected. With `detector`, silence is cut by the voice detector before
    decoding (a silent stretch decoded without it came back as an invented sentence), but the times come back shifted: whisper.cpp
    1.9.5 put Carney's "Over the course" at 11.1 s, the sound and the run without it have it at 14.9 (15 Dec 2026). So the scan uses
    the detector to find speech and the careful pass, whose times cut the clip and time the captions, runs without it. Raises Unusable
    when whisper is missing or fails."""
    exe, careful, _, vad = whisper_paths()
    model = model or careful
    if not (shutil.which(exe) or Path(exe).exists()) or not model or not vad:
        raise Unusable(f"whisper is not installed here ({exe}, model {model or 'missing'}, voice detector {vad or 'missing'})")
    threads = threads or max(2, min(8, os.cpu_count() or 4))
    p = subprocess.run([exe, "-m", model, "-l", "auto", "-f", str(wav), "-np", "-ojf", "-of", str(out_base), "-t", str(threads)]
                       + (["--vad", "-vm", vad] if detector else []), capture_output=True, text=True, timeout=600)
    out = Path(f"{out_base}.json")
    if p.returncode != 0 or not out.exists():
        raise Unusable(f"whisper failed: {(p.stderr or '')[-160:]}")
    return json.loads(out.read_text(errors="replace"))


def shifted(segs, by):
    """Segments of a cut-out piece moved to the clip's own time."""
    return [dict(s, a=s["a"] + by, b=s["b"] + by, words=[(w, x + by, y + by, q) for w, x, y, q in s["words"]]) for s in segs]


def words_of(seg):
    """[(word, start, end, p)] of one whisper segment: a token whose text begins with a space begins a word, special tokens dropped."""
    out = []
    for t in seg.get("tokens", []):
        text = t.get("text", "")
        if text.startswith("[_") or not text.strip():
            continue
        a, b = t["offsets"]["from"] / 1000, t["offsets"]["to"] / 1000
        if text.startswith(" ") or not out:
            out.append([text.strip(), a, b, [t.get("p", 0.0)]])
        else:
            out[-1][0] += text
            out[-1][2] = b
            out[-1][3].append(t.get("p", 0.0))
    return [(w, a, b, sum(ps) / len(ps)) for w, a, b, ps in out if w]


def english(text):
    """True when a segment reads as English: mostly ASCII letters and, from five words on, English function words among them."""
    letters = [c for c in text if c.isalpha()]
    if not letters or sum(1 for c in letters if c.isascii()) / len(letters) < 0.97:
        return False
    ws = re.findall(r"[a-z']+", text.lower())
    return len(ws) < 5 or sum(1 for w in ws if w in EN_WORDS) / len(ws) >= 0.18


def segments(doc):
    """Every segment with what the checks need: [{a, b, text, words, p, ok, why}]."""
    out = []
    for s in doc.get("transcription", []):
        words = words_of(s)
        text = re.sub(r"\s+", " ", s.get("text", "")).strip()
        a, b = s["offsets"]["from"] / 1000, s["offsets"]["to"] / 1000
        p = sum(w[3] for w in words) / len(words) if words else 0.0
        rate = len(words) / max(b - a, 0.1)
        why = ("no words" if not words else "music" if MUSIC.search(text) else "invented phrase" if INVENTED.search(text)
               else "not English" if not english(text) else f"unsure ({p:.2f})" if p < MIN_P
               else f"rate {rate:.1f} words/s" if not WPS[0] <= rate <= WPS[1] else "")
        out.append({"a": a, "b": b, "text": text, "words": words, "p": round(p, 3), "ok": not why, "why": why})
    return out


# ---- the passage ------------------------------------------------------------------------------------------------------

def _keywords(text):
    return {w for w in re.findall(r"[a-z]{4,}", (text or "").lower()) if w not in EN_WORDS}


END = re.compile(r"[.?!][\"\u201d')]*$")


def sentences(segs):
    """Whisper's segments regrouped into whole sentences, so a passage starts on a sentence's first word and ends on a full stop
    (whisper splits by time: "...a principled Prime Minister, a great Canadian." was one segment's end, the passage's first words, in
    the first render of 15 Dec 2026). A sentence is checked as its segments are: one failed segment fails it, with that reason. A sentence
    still open when the transcript ends is kept open (`whole` false) and never ends a passage."""
    out, cur = [], None
    for s in segs:
        for w in s["words"]:
            if cur is None:
                cur = {"words": [], "ok": True, "why": "", "ps": []}
            cur["words"].append(w)
            cur["ps"].append(w[3])
            if not s["ok"] and cur["ok"]:
                cur["ok"], cur["why"] = False, s["why"]
            if END.search(w[0]):
                out.append(cur)
                cur = None
    if cur is not None:
        cur["whole"] = False
        out.append(cur)
    for u in out:
        u["a"], u["b"] = u["words"][0][1], u["words"][-1][2]
        u["text"] = " ".join(w[0] for w in u["words"])
        u["p"] = round(sum(u.pop("ps")) / len(u["words"]), 3)
        u.setdefault("whole", True)
    return out


def choose(units, headline="", lo=MIN_SECONDS, hi=MAX_SECONDS):
    """(i, j) of the whole, checked sentences i..j that make the strongest passage of lo to hi seconds, or None. A passage is a run of
    checked sentences with no pause over MAX_GAP, the first opening on a capital (the transcript's first sentence may be the end of one
    the clip cut into), the last closed. It is scored by how much of it is speech and the headline's words it says."""
    keys = _keywords(headline)
    best, best_score = None, -1.0
    for i, si in enumerate(units):
        if not si["ok"] or not si["text"][:1].isupper():
            continue
        for j in range(i, len(units)):
            sj = units[j]
            if not sj["ok"] or (j > i and sj["a"] - units[j - 1]["b"] > MAX_GAP):
                break
            span = sj["b"] - si["a"]
            if span > hi:
                break
            if span < lo or not sj["whole"]:
                continue
            speech = sum(u["b"] - u["a"] for u in units[i:j + 1]) / span
            said = _keywords(" ".join(u["text"] for u in units[i:j + 1]))
            score = speech + 0.15 * len(keys & said) - abs(span - BEST_SECONDS) / 60
            if score > best_score:
                best, best_score = (i, j), score
    return best


VOICED = 12.0  # dB over the floor (the quietest tenth of the frames) above which a 50 ms frame carries a voice


def retime(segs, db, floor, frame=0.05):
    """Segments whose words are timed by the sound: each segment's words laid over its voiced frames in proportion to their length.
    Whisper's own word times are no help: inside a segment they can all sit on its first instant ("So today, the Commission" all at
    11.46 s, the Commission's briefing, 15 Dec 2026), and a caption then shows a sentence at once and a cut lands in the word before.
    Laid over the voiced frames, a word never starts in a pause, and the passage is cut where the sound breaks."""
    out = []
    for s in segs:
        voiced = [k for k in range(int(s["a"] / frame), min(int(s["b"] / frame) + 1, len(db))) if db[k] > floor + VOICED]
        if not voiced or not s["words"]:
            out.append(s)
            continue
        weights = [len(w[0]) + 1 for w in s["words"]]
        total, n, done, words = sum(weights), len(voiced), 0, []
        for w, wt in zip(s["words"], weights):
            k0 = min(int(done / total * n), n - 1)
            done += wt
            k1 = max(k0 + 1, min(int(done / total * n), n))
            words.append((w[0], round(voiced[k0] * frame, 3), round(voiced[k1 - 1] * frame + frame, 3), w[3]))
        out.append(dict(s, words=words, a=words[0][1], b=words[-1][2]))
    return out


def edges(db, floor, first, last, frame=0.05, reach=10):
    """(start, end): the passage cut in silence. The start walks back from the first word to where its voice begins (Carney's "Over"
    starts at 14.80 s, whisper's segment at 14.92, 15 Dec 2026) and sits a tenth of a second before it; the end walks on from the last
    word to where the voice stops and sits 0.15 s after. A side that finds no silence within `reach` frames keeps the word's own time,
    with a breath around it."""
    on = floor + VOICED
    k = int(first / frame)
    for _ in range(reach):
        if k <= 0 or db[k - 1] <= on:
            break
        k -= 1
    start = k * frame - 0.1 if k <= 0 or db[k - 1] <= on else first - 0.2
    k = min(int(last / frame), len(db) - 1)
    for _ in range(reach):
        if k >= len(db) - 1 or db[k] <= on:
            break
        k += 1
    end = k * frame + 0.15 if k >= len(db) - 1 or db[k] <= on else last + 0.35
    return max(start, 0.0), end


def levels(wav, rate=16000, frame=0.05):
    """dBFS of every 50 ms frame of a mono 16-bit WAV (ffmpeg decodes, the arithmetic is here: no numpy on the runner path)."""
    raw = subprocess.run(["ffmpeg", "-v", "error", "-i", str(wav), "-ac", "1", "-ar", str(rate), "-f", "s16le", "-"],
                         capture_output=True, timeout=120).stdout
    import array
    import math
    s = array.array("h", raw[: len(raw) // 2 * 2])
    n = int(rate * frame)
    out = []
    for k in range(0, len(s) - n + 1, n):
        chunk = s[k:k + n]
        rms = math.sqrt(sum(x * x for x in chunk) / n) / 32768
        out.append(20 * math.log10(rms) if rms > 0 else -100.0)
    return out


def bed(db, a, b, frame=0.05):
    """(loud dB, floor dB) of a..b: the 90th and the 10th percentile of its 50 ms frames. Speech has pauses, between sentences and between
    words, and in a clean recording they fall to the room: 30 to 37 dB under the loud frames (Carney's statement, the Commission's
    briefing, 15 Dec 2026). A bed under the speech fills them: the G20 arrival video, music and crowd, measured 15 dB. Measured on the
    sound itself, since whisper's word times stretch across the pauses the voice detector cut."""
    xs = sorted(db[int(a / frame):int(b / frame)]) or [-100.0]
    return xs[int(len(xs) * 0.9)], xs[int(len(xs) * 0.1)]


def passage(segs, headline, what, cut_at=None):
    """(units, i, j): the transcript's sentences and the strongest passage among them, or raises Unusable saying why there is none.
    `cut_at`: where a cut-out piece begins; its first sentence, heard from the middle, can open nothing."""
    if not segs:
        raise Unusable(f"no speech in the clip ({what}: the voice detector found none)")
    kept = [s for s in segs if s["ok"]]
    if not kept:
        raise Unusable(f"no segment of clear English speech ({what}): " + ", ".join(sorted({s["why"] for s in segs}))[:160])
    units = sentences(segs)
    if cut_at is not None and units and units[0]["a"] < cut_at + 0.5:
        units[0].update(ok=False, why="heard from its middle")
    ij = choose(units, headline)
    if ij is None:
        ok = [u for u in units if u["ok"]]
        raise Unusable(f"no {MIN_SECONDS:.0f} to {MAX_SECONDS:.0f} s run of whole sentences of clear English speech ({what}: {len(ok)} of "
                       f"{len(units)} sentences pass, {sum(u['b'] - u['a'] for u in ok):.0f} s of them)")
    return (units, *ij)


def cut(wav, a, b, dest):
    N.run(["ffmpeg", "-y", "-loglevel", "error", "-ss", f"{a:.3f}", "-t", f"{b - a:.3f}", "-i", str(wav), "-c:a", "pcm_s16le", str(dest)])
    return dest


def plan(wav, json_base, headline="", end_of_clip=None):
    """The checked passage of a clip's sound: {start, end, words [(w, a, b)] relative to start, text, p, speech_db, bed_db}, or raises
    Unusable with the reason. Two passes: the scan model hears the whole stretch with the voice detector on and finds the passage; the
    careful model hears only that passage, WIDEN seconds wider, without the detector, and its words and times are the captions and the
    cut, checked again. The small model put a French sentence into
    English (the Commission's 12 Dec briefing, 15 Dec 2026 runner probe); the careful one wrote it in French, which the checks drop."""
    db = levels(wav)
    end_of_clip = end_of_clip or len(db) * 0.05
    loud = sorted(db)[int(len(db) * 0.9)] if db else -100.0
    if loud < SILENT_DB:
        raise Unusable(f"no sound to share: the clip's loud frames sit at {loud:.0f} dBFS")
    _, careful, scan, _ = whisper_paths()
    units, i, j = passage(segments(transcribe(wav, f"{json_base}-scan", scan)), headline, "scan")
    # the careful pass always runs, even with one model on the machine: its times, not the scan's, cut the clip (transcribe())
    a0, b0 = max(units[i]["a"] - WIDEN, 0.0), min(units[j]["b"] + WIDEN, end_of_clip)
    piece = cut(wav, a0, b0, Path(f"{json_base}-piece.wav"))
    floor = sorted(db)[len(db) // 10]
    heard = retime(shifted(segments(transcribe(piece, f"{json_base}-careful", careful, detector=False)), a0), db, floor)
    units, i, j = passage(heard, headline, "careful pass", cut_at=a0 if a0 > 0 else None)
    a, b = edges(db, floor, units[i]["a"], units[j]["b"])
    b = min(b, end_of_clip)
    speech, between = bed(db, a, b)
    if speech < SILENT_DB:
        raise Unusable(f"the speech is too quiet to share ({speech:.0f} dBFS)")
    if between > speech - BED_MARGIN:
        raise Unusable(f"a steady sound under the speech: its quiet frames sit at {between:.0f} dBFS against {speech:.0f} dBFS loud, "
                       f"{speech - between:.0f} dB apart (music or a crowd; clean speech measures 30 and more)")
    words = [(w[0], round(w[1] - a, 3), round(w[2] - a, 3)) for u in units[i:j + 1] for w in u["words"]]
    return {"start": round(a, 3), "end": round(b, 3), "words": words, "text": " ".join(u["text"] for u in units[i:j + 1]),
            "p": round(sum(u["p"] for u in units[i:j + 1]) / (j - i + 1), 3), "speech_db": round(speech, 1), "bed_db": round(between, 1),
            "sentences": f"{j - i + 1} of {len(units)}"}


# ---- the picture ------------------------------------------------------------------------------------------------------

MONTHS = N.MONTHS


def when_of(date):
    m = re.match(r"(\d{4})-(\d{2})-(\d{2})", date or "")
    return f"{int(m.group(3))} {MONTHS[int(m.group(2)) - 1]} {m.group(1)}" if m else ""


def who_of(post, clip):
    """The person the clip is of: the story's person when the clip names them (its title or its account), else the account."""
    person = (post.get("person") or "").strip()
    said = f"{clip.get('alt', '')} {clip.get('author', '')}".lower()
    if person and person.split()[-1].lower() in said:
        return person
    return re.sub(r"\s+", " ", clip.get("author") or "").strip()


PLACES = ("Brussels", "Strasbourg", "Luxembourg", "Ottawa", "Washington", "London", "Paris", "Berlin", "Rome", "Madrid", "Moscow", "Kyiv",
          "Johannesburg", "Geneva", "New York", "Tokyo", "Beijing", "Delhi", "New Delhi", "Ankara", "Warsaw", "Vienna", "The Hague", "Copenhagen")


def where_of(clip):
    """A place the clip's own title names (one of the capitals and seats the desk's sources film in), or ""."""
    title = clip.get("alt") or ""
    return next((p for p in PLACES if re.search(rf"\b{re.escape(p)}\b", title)), "")


def label_text(post, clip):
    return " · ".join(x for x in (who_of(post, clip), where_of(clip), when_of(clip.get("date"))) if x)


def label_layer(text):
    body = (f'<div class=a style="left:{N.LEFT}px;top:{LABEL_TOP}px;width:{N.TEXT_W}px;font-size:36px;font-weight:600;'
            f'letter-spacing:-0.01em;line-height:1.2;color:rgba(255,255,255,.92)">{T.e(N.curly(text))}</div>')
    return N.page(body)


def size_of(path):
    j = json.loads(N.run_bytes(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=width,height", "-of", "json", str(path)]))
    return j["streams"][0]["width"], j["streams"][0]["height"]


def picture_chain(sw, sh, seconds):
    """Input 0 to the 9:16 frame as [win]: a landscape clip whole, fitted to the width over a blurred, darkened copy of itself (nobody
    at the edge of a podium shot is cut away); an upright clip cover-cropped as the footage beats are."""
    from . import broll
    if sw / sh < 0.9:
        return broll.background(sw, sh, W, H, seconds, FPS, 0.5, src="[0:v]", out="[win]")
    fh = round(sh * W / sw / 2) * 2
    return (f"[0:v]fps={FPS},split[s0][s1];"
            f"[s0]scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H},gblur=sigma=40,eq=brightness=-0.18:saturation=0.8[g];"
            f"[s1]scale={W}:{fh}:flags=lanczos,setsar=1[f];"
            f"[g][f]overlay=x=0:y={TOP},trim=duration={seconds:.3f},setpts=PTS-STARTPTS,format=rgba[win]")


SUBTITLE_PROMPT = """These are {n} still frames, in order, from one short video of a person speaking. Decide whether the video itself carries
subtitles: lines of text burned into the picture that write out what is being said and change as the speech goes on.

A name strap, a title card, a logo, a sign, a slide or a banner that stays the same is not subtitles.

Reply with JSON only: {{"subtitles": true or false, "why": "<what you saw and where, under 15 words>"}}"""


def _read_band(still):
    """The words tesseract reads in the lower half of a still, white type made black on white first; '' when it cannot read."""
    band = Path(still).with_suffix(".band.png")
    N.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(still), "-vf",
           "crop=iw:ih*0.5:0:ih*0.45,format=gray,lutyuv=y='if(gt(val,200),0,255)',scale=iw*2:-1", str(band)])
    r = subprocess.run(["tesseract", str(band), "-", "--psm", "6"], capture_output=True, text=True, timeout=60)
    return r.stdout or ""


def own_subtitles(seg_mp4, transcript, seconds, tmp, runner=subprocess.run):
    """(True, why) when the clip already carries subtitles of its speech (Carney's own videos do): ours would write the same words a
    second time just under them (the first render, 15 Dec 2026). The picture model that judges the desk's photos looks where it is on
    (PHOTO_EYE, as videodesk's broadcaster check); elsewhere tesseract reads the lower half of the stills and the words it finds are
    held against the transcript. (False, why) when there are none or no look can run."""
    from . import photoeye, qa
    stills = []
    for k, share in enumerate((0.1, 0.22, 0.34, 0.46, 0.58, 0.7, 0.82, 0.94)):
        f = Path(tmp) / f"sub{k}.jpg"
        N.run(["ffmpeg", "-y", "-loglevel", "error", "-ss", f"{seconds * share:.2f}", "-i", str(seg_mp4), "-frames:v", "1", "-q:v", "3", str(f)])
        stills.append(f)
    if photoeye.enabled():
        try:
            text, _ = qa.ask_vision(SUBTITLE_PROMPT.format(n=4), [qa.small(f, 800) for f in stills[1::2]], runner)
            m = re.search(r"\{.*\}", text, re.S)
            j = json.loads(m.group(0)) if m else {}
            if isinstance(j.get("subtitles"), bool):
                return j["subtitles"], f"picture model: {str(j.get('why') or '')[:120]}"
        except Exception as e:  # noqa: BLE001  the text look below still runs
            print(f"clipshort: subtitle check by the picture model failed: {str(e)[:120]}")
    if not shutil.which("tesseract"):
        return False, "not checked: the picture model is off and there is no tesseract"
    said = set(re.findall(r"[a-z]{4,}", transcript.lower()))
    hits = [set(re.findall(r"[a-z]{4,}", _read_band(f).lower())) & said for f in stills]
    found = set().union(*hits)
    if len(found) >= 3 and sum(1 for h in hits if h) >= 2:  # Carney's own subtitles read as 2 to 4 words a still (15 Dec 2026)
        return True, f"tesseract: {len(found)} words of the speech on screen ({', '.join(sorted(found)[:5])})"
    return False, f"tesseract: {len(found)} words of the speech on screen"


def render(seg_mp4, words, seconds, label, out_mp4, tmp):
    """The video: the clip with its own sound, the shared base layer (fades, wordmark), the label, the captions word by word."""
    tmp = Path(tmp)
    base = tmp / "base.png"
    N.CV.shoot_layer(N.base_layer(""), base, W, H)
    lab = tmp / "label.png"
    N.CV.shoot_layer(label_layer(label), lab, W, H)
    sw, sh = size_of(seg_mp4)
    beat = tmp / "picture.mp4"
    n = f"-loop 1 -framerate {FPS} -t {seconds + 0.2:.3f}".split()
    fade_out = max(seconds - 0.4, 0)
    chain = [picture_chain(sw, sh, seconds), "[1:v]format=rgba[bl]", "[win][bl]overlay=0:0:format=auto[b0]",
             "[2:v]format=rgba[lb]", "[b0][lb]overlay=0:0:format=auto[b1]",
             # no fade in: the first frame is the cover a feed shows
             f"[b1]fade=t=out:st={fade_out:.3f}:d=0.4,trim=duration={seconds:.3f},setpts=PTS-STARTPTS,fps={FPS},format=yuv420p[v]"]
    N.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(seg_mp4)] + n + ["-i", str(base)] + n + ["-i", str(lab),
          "-filter_complex", ";".join(chain), "-map", "[v]", "-an", "-t", f"{seconds:.3f}"] + N.BM.BEAT_ENC + [str(beat)])
    wav = tmp / "sound.wav"
    N.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(seg_mp4), "-vn", "-af",
           f"atrim=0:{seconds:.3f},asetpts=PTS-STARTPTS,highpass=f=70,loudnorm=I={N.LUFS}:TP={N.PEAK}:LRA=11,"
           f"afade=t=in:st=0:d=0.05,afade=t=out:st={max(seconds - 0.4, 0):.3f}:d=0.4,aresample=48000",
           "-ac", "2", "-c:a", "pcm_s16le", "-t", f"{seconds:.3f}", str(wav)])
    caps = N.caption_stream(tmp, words, seconds)
    return N.assemble(tmp, [beat], caps, wav, seconds, out_mp4)


# ---- the whole ---------------------------------------------------------------------------------------------------------

def fetch(clip, start, seconds, dest, audio_only=False):
    """`seconds` of the clip from `start` (relative to the clip's own start), with its sound: a 16 kHz mono WAV for whisper, or the
    1080p (else 720p) picture with the original sound."""
    from . import broll
    at = float(clip.get("from", 0)) + start
    for size in ("1080p", "720p"):
        url = broll.source_url(clip, size)
        args = ["-vn", "-ac", "1", "-ar", "16000", "-c:a", "pcm_s16le"] if audio_only else \
               ["-c:v", "libx264", "-preset", "veryfast", "-crf", "14", "-c:a", "aac", "-b:a", "192k", "-ac", "2"]
        p = subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-user_agent", broll.UA, "-ss", f"{at:.3f}", "-t", f"{seconds:.3f}",
                            "-i", url, *args, str(dest)], capture_output=True, text=True, timeout=300)
        if p.returncode == 0 and Path(dest).exists() and Path(dest).stat().st_size:
            return Path(dest)
        if audio_only:
            break
    raise Unusable(f"the clip's {'sound' if audio_only else 'picture'} could not be fetched: {(p.stderr or '')[-160:]}")


def has_sound(clip):
    """Does the clip's file carry an audio stream at all (ffprobe on the source, no download)."""
    from . import broll
    p = subprocess.run(["ffprobe", "-v", "error", "-user_agent", broll.UA, "-select_streams", "a", "-show_entries", "stream=index", "-of", "csv=p=0",
                        broll.source_url(clip, "720p")], capture_output=True, text=True, timeout=60)
    return bool(p.stdout.strip())


def build(post, clip, out_mp4, info=None, overlay_fn=None):
    """Render the clip-sound video of `post` from its story clip (broll shape). Returns (path, credit); raises Unusable with the reason
    when the sound cannot carry it (the lane then builds the reading design with the clip silent, never the narrator)."""
    from . import broll, videodesk
    sid = post.get("id", "")
    if not shutil.which("ffmpeg"):
        raise Unusable("ffmpeg not found")
    out_mp4 = Path(out_mp4)
    out_mp4.parent.mkdir(parents=True, exist_ok=True)
    whole = float(clip.get("full") or 0) or None
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        if not has_sound(clip):
            raise Unusable("the clip's file has no sound track")
        clip = dict(clip, **{"from": 0})
        span = min(SCAN_SECONDS, whole) if whole else SCAN_SECONDS
        wav = fetch(clip, 0, span, tmp / "hear.wav", audio_only=True)
        p = plan(wav, tmp / "hear", " ".join(post.get("headlines") or [post.get("headline", "")]))
        seconds = round(p["end"] - p["start"], 3)
        print(f"clipshort: {sid}: {clip['id']} {p['start']:.1f} to {p['end']:.1f} s ({seconds:.1f} s, {p['sentences']} sentences, "
              f"p {p['p']:.2f}, speech {p['speech_db']:.0f} dBFS, between words {p['bed_db']:.0f})")
        if clip.get("desk"):
            # the desk checked a different segment for a broadcaster's marks: this window is checked again
            tv, why = (overlay_fn or videodesk.broadcast_overlay)(broll.source_url(clip, "720p"), p["start"], seconds, clip["source"])
            if tv:
                raise Unusable(f"a broadcaster's marks on the spoken passage: {why}")
        seg = fetch(clip, p["start"], seconds + 0.1, tmp / "clip.mp4")
        label = label_text(post, clip)
        theirs, sub_why = own_subtitles(seg, p["text"], seconds, tmp)
        print(f"clipshort: {sid}: {'the clip carries its own subtitles, ours are not drawn' if theirs else 'our captions are drawn'} ({sub_why})")
        render(seg, [] if theirs else p["words"], seconds, label, out_mp4, tmp)
    credit = broll.credit(clip).removeprefix(broll.LABEL + ". ")
    print(f"clipshort: {sid}: built {out_mp4.name}, {seconds:.1f} s of {clip['id']} with its own sound; label \"{label}\"")
    if info is not None:
        info.update(layout="clipshort", seconds=seconds, narrated=False, clip_audio=True, silent_build=False, beats=[[0.0, seconds, 0]],
                    beat_keys=[f"clip:{clip['id']}"], footage_seconds=seconds, footage=clip["id"], pictures=1, credits=[credit],
                    sentences=[p["text"]], transcript=p["text"], window=[p["start"], p["end"]], label=label,
                    captions="the clip's own" if theirs else "whisper",
                    files=[{"file": clip["id"], "kind": "footage", "solo": False, "group": False}])
    return out_mp4, credit
