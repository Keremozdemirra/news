"""The second voice: "Curious" (VoxCPM2, open weights, Apache 2.0), for every Short and trial Reel the ElevenLabs plan does not cover.

Owner, 11 Dec 2026: the videos that went out silent take this voice; the ones voiced by ElevenLabs keep theirs. The voice is our own designed one
(aidaily/curious.flac, made with VoxCPM2 from a text description; no real person). The model needs a GPU, so narrate.yml speaks the next stories'
scripts on a macOS runner, ahead of time and with no secrets, and hands the files over as an artifact, as cutouts.yml does. publish.yml fetches the
latest one; the build uses the story's narration when it is there, and the silent design stays the last resort, so a post never waits for a voice.

    plan(dir)    Linux, has the script model: writes dir/<post id>/script.json for the next stories that have none
    voice(dir)   macOS: speaks every sentence not spoken yet, reads it back with Whisper, keeps the take with the right words
    ready(post)  the story's finished narration for the build, or None
"""
import difflib
import hashlib
import json
import re
import shutil
import subprocess
from datetime import datetime, timedelta
from pathlib import Path

from . import desk

VOICE = "curious"
DIR = desk.HERE / "assets" / "cache" / "narration"  # where publish.yml puts the artifact
REFERENCE = Path(__file__).with_name("curious.flac")
REFERENCE_TEXT = ("That's a pigeon on the Moon, and he's about to jump. He gets about six times higher than he would at home. "
                  "The flapping isn't helping much, because there's basically no air up here. ")
MODEL, MODEL_REV = "mlx-community/VoxCPM2-4bit", "dc9e5c187858da5f4a13dc4c247e297339216381"
EAR, EAR_REV = "mlx-community/whisper-small.en-asr-fp16", "0184174e26a8143e8bc4289394006bd37aeed7c4"
STORIES = 6          # stories kept ready, across both lanes
KEEP_HOURS = 48
SEEDS = (404, 505, 606, 707)
MATCH = 0.90         # share of the sentence's letters Whisper must hear back; names it spells its own way cost a few
STEPS = 25


# ---- text ---------------------------------------------------------------------------------------------------------------

ONES = "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen".split()
TENS = "twenty thirty forty fifty sixty seventy eighty ninety".split()
CURRENCY = {"$": "dollars", "€": "euros", "£": "pounds"}
UNITS = {"k": "thousand", "m": "million", "b": "billion", "bn": "billion", "t": "trillion", "tn": "trillion"}
TITLES = {"Sen": "Senator", "Rep": "Representative", "Gov": "Governor", "Gen": "General", "Lt": "Lieutenant", "Dr": "Doctor", "Mr": "Mister", "St": "Saint", "vs": "versus"}
MEASURES = {"km": "kilometers", "kg": "kilograms", "GW": "gigawatts", "MW": "megawatts"}
ORDINAL = {"one": "first", "two": "second", "three": "third", "five": "fifth", "eight": "eighth", "nine": "ninth", "twelve": "twelfth"}


def words_of_int(n):
    if n < 20:
        return ONES[n]
    if n < 100:
        return TENS[n // 10 - 2] + ("" if n % 10 == 0 else "-" + ONES[n % 10])
    if n < 1000:
        return ONES[n // 100] + " hundred" + ("" if n % 100 == 0 else " " + words_of_int(n % 100))
    for size, name in ((10 ** 12, "trillion"), (10 ** 9, "billion"), (10 ** 6, "million"), (1000, "thousand")):
        if n >= size:
            return words_of_int(n // size) + " " + name + ("" if n % size == 0 else " " + words_of_int(n % size))


def _number(s):
    whole, _, dec = s.replace(",", "").partition(".")
    return words_of_int(int(whole or 0)) + (" point " + " ".join(ONES[int(c)] for c in dec) if dec else "")


def _year(n):
    if 2000 <= n < 2010:
        return words_of_int(n)
    head, tail = divmod(n, 100)
    return words_of_int(head) + (" hundred" if tail == 0 else " oh " + ONES[tail] if tail < 10 else " " + words_of_int(tail))


def _ordinal(m):
    head, sep, last = re.match(r"(.*?)([ -]?)([a-z]+)$", words_of_int(int(m.group(1)))).groups()
    return head + sep + (ORDINAL.get(last) or (last[:-1] + "ieth" if last.endswith("y") else last + "th"))


def say(text):
    """The sentence as it is spoken: figures, money and symbols as words. Used for the voice and for Whisper's own spelling of what it heard."""
    num = r"(\d[\d,]*(?:\.\d+)?)"
    t = text.replace("’", "'").replace("boardread.news", "boardread dot news").replace("OPEC+", "OPEC plus")
    t = re.sub(r"\b(" + "|".join(TITLES) + r")\.(?=\s+[A-Z])", lambda m: TITLES[m.group(1)], t)
    t = re.sub(r"(?<=\d)\s?(km|kg|GW|MW)\b(?!/)", lambda m: " " + MEASURES[m.group(1)], t)
    t = re.sub(r"(?<![\d.,])1 (kilometer|kilogram|gigawatt|megawatt)s\b", r"1 \1", t)
    t = re.sub(r"\b(\d{1,3})[-\u2013](\d{1,3})\b(?![-\d])", r"\1 to \2", t)  # a vote, a score, a range
    t = re.sub(r"\b([A-Za-z]+)(\d)", r"\1 \2", t)  # T37, G20
    t = re.sub(r"([$€£])\s?" + num + r"(?:\s?(thousand|million|billion|trillion|bn|tn|[kmbt])\b)?",
               lambda m: " ".join(x for x in (_number(m.group(2).rstrip(",")), UNITS.get((m.group(3) or "").lower(), m.group(3) or ""), CURRENCY[m.group(1)]) if x)
               + ("," if m.group(2).endswith(",") else ""), t, flags=re.I)
    t = re.sub(r"(\d)\s?%", r"\1 percent", t)
    t = re.sub(r"\b(\d+)(?:st|nd|rd|th)\b", _ordinal, t)
    t = re.sub(r"\b(1[1-9]\d\d|20\d\d)(s?)\b(?![,.]\d)", lambda m: re.sub("ys$", "ies", _year(int(m.group(1))) + m.group(2)), t)
    t = re.sub(num, lambda m: _number(m.group(1).rstrip(",")) + ("," if m.group(1).endswith(",") else ""), t)
    return re.sub(r"\s+", " ", t.replace("&", " and ").replace("·", ",")).strip()


def letters(text):
    return re.sub(r"[^a-z]", "", say(text).lower().replace("and a half", "point five"))


def heard(text, back):
    """0..1: how much of the sentence's letters, in order, came back."""
    return difflib.SequenceMatcher(None, letters(text), letters(back), autojunk=False).ratio()


def align(text, timed, seconds):
    """[(word as the script spells it, start, end)] from Whisper's timed words. Each letter of the spoken sentence gets the time of the letter it
    matches in what was heard (the gaps filled evenly), so a figure, a name or an acronym Whisper spells its own way still has its moment."""
    shown = text.split()
    want, owner = "", []
    for i, w in enumerate(shown):
        s = letters(w) or "x"
        want += s
        owner += [i] * len(s)
    got, times = "", []
    for w, a, b in timed:
        s = letters(w)
        got += s
        times += [a + (b - a) * k / len(s) for k in range(len(s))]
    start, stop = (timed[0][1], timed[-1][2]) if timed else (0.0, seconds)
    at = {}
    for i, j, n in difflib.SequenceMatcher(None, want, got, autojunk=False).get_matching_blocks():
        if n >= 2:
            at.update({i + k: times[j + k] for k in range(n)})
    marks = [(0, start)] + [(i, at[i]) for i in sorted(at) if i > 0] + [(len(want), stop)]
    starts, m = [], 0
    for i in range(len(shown)):
        c = owner.index(i)
        while marks[m + 1][0] <= c and m + 2 < len(marks):
            m += 1
        (c0, t0), (c1, t1) = marks[m], marks[m + 1]
        t = t0 + (t1 - t0) * (c - c0) / max(1, c1 - c0)
        starts.append(max(t, starts[-1] + 0.04) if starts else t)
    ends = starts[1:] + [max(stop, starts[-1] + 0.12)]
    return [(w, round(a, 3), round(b, 3)) for w, a, b in zip(shown, starts, ends)]


# ---- the files ----------------------------------------------------------------------------------------------------------

def copy_key(post):
    """Changes when the published copy does: a narration of the old words is never used after a correction."""
    return hashlib.sha256("\n".join([post["headlines"][0], post.get("dek") or "", post.get("body") or ""]).encode()).hexdigest()[:16]


def _read(folder):
    try:
        return json.loads((Path(folder) / "script.json").read_text())
    except (OSError, ValueError):
        return None


def _write(folder, rec):
    (Path(folder) / "script.json").write_text(json.dumps(rec, ensure_ascii=False, indent=1))


def _complete(folder, rec):
    lines = (rec or {}).get("lines") or []
    return bool(lines) and len(lines) == len(rec["sentences"]) and all((Path(folder) / ln["file"]).is_file() for ln in lines)


def ready(post, root=None):
    """The story's finished narration ({"sentences", "lines", "folder"}) when it speaks the copy as published now, else None."""
    if not post.get("id") or not re.fullmatch(r"[\w-]+", str(post["id"])):
        return None
    folder = Path(root or DIR) / post["id"]
    rec = _read(folder)
    if not rec or rec.get("key") != copy_key(post) or not _complete(folder, rec):
        return None
    return dict(rec, folder=str(folder))


def speaker(rec):
    """newsshort's speak_fn for a finished narration: (text, out, key) -> (path, timed words)."""
    by_text = {s: ln for s, ln in zip(rec["sentences"], rec["lines"])}

    def speak(text, out_mp3, key=None):
        ln = by_text[text]
        shutil.copy(Path(rec["folder"]) / ln["file"], out_mp3)
        return Path(out_mp3), [tuple(w) for w in ln["words"]]
    speak.tempo = 1.0  # it already reads at a Short's pace; newsshort speeds the ElevenLabs voice up
    return speak


def ready_first(posts):
    """A lane's next stories, among the first STORIES: the ones with footage of their own event first (Kerem, 13 Dec 2026), then the ones that
    have a voice (a narration, or a video already built for the other lane). Until 15 Dec 2026 the voice came first and undid the lanes'
    footage-first order: on 14 Dec the 13:16 and 17:42 Shorts went out on photos while the desk held clips of two other stories."""
    from . import autoshort

    def key(p):
        have = autoshort.shared(p["id"])
        footage = autoshort.footage_known(p["id"]) or bool(have and autoshort.footage_seconds(have[1]))
        return (not footage, not (have or ready(p)))
    top = posts[:STORIES]
    return sorted(top, key=key) + posts[STORIES:]


def upcoming():
    """The stories both lanes would take next, theirs in turn, best first."""
    from . import shorts, trialreel
    lanes = []
    for pick in (shorts.candidates, lambda: trialreel.candidates(trialreel._state(), desk.now())):
        try:
            lanes.append(pick()[:STORIES])
        except Exception as e:  # noqa: BLE001  one lane's trouble leaves the other its voices
            print(f"narration: a lane gave no candidates: {type(e).__name__} {str(e)[:100]}")
    out = []
    for k in range(STORIES):
        for lane in lanes:
            if k < len(lane) and lane[k]["id"] not in [p["id"] for p in out]:
                out.append(lane[k])
    return out


def prune(root, now=None):
    now = now or desk.now()
    for folder in [d for d in Path(root).glob("*") if d.is_dir()]:
        rec = _read(folder)
        if not rec or now - datetime.fromisoformat(rec["at"]) > timedelta(hours=KEEP_HOURS):
            shutil.rmtree(folder)


def plan(root, stories=None, write=None):
    """Scripts for the next stories that have no narration of their present copy. Returns the ids still to be spoken."""
    from . import autoshort
    root = Path(root)
    root.mkdir(parents=True, exist_ok=True)
    prune(root)
    todo = []
    for post in [p for p in (stories if stories is not None else upcoming()) if not autoshort.shared(p["id"])][:STORIES]:
        folder = root / post["id"]
        rec = _read(folder)
        if rec and rec.get("key") == copy_key(post):
            if not _complete(folder, rec) and rec.get("tries", 0) < 2:
                todo.append(post["id"])
            continue
        sentences = autoshort.script_for(post, write=write)
        if len(sentences) < 2:
            continue
        shutil.rmtree(folder, ignore_errors=True)
        folder.mkdir(parents=True)
        _write(folder, {"id": post["id"], "key": copy_key(post), "at": desk.now().isoformat(timespec="seconds"), "voice": VOICE, "sentences": sentences, "lines": []})
        todo.append(post["id"])
    print(f"narration: {len(todo)} to speak: {', '.join(todo) or 'none'}")
    return todo


# ---- the voice (macOS only) ---------------------------------------------------------------------------------------------

def _models(tmp):
    import mlx.core as mx
    import numpy as np
    import soundfile as sf
    from huggingface_hub import snapshot_download
    from mlx_audio.stt.utils import load_model as load_ear
    from mlx_audio.tts.utils import load_model
    from .newsshort import respell
    mx.set_cache_limit(512 * 2 ** 20)  # the runner has 7 GB
    ref = str(Path(tmp) / "ref.wav")
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(REFERENCE), ref], check=True) if shutil.which("ffmpeg") else sf.write(ref, *sf.read(REFERENCE))
    tts = load_model(Path(snapshot_download(MODEL, revision=MODEL_REV)))
    ear = load_ear(Path(snapshot_download(EAR, revision=EAR_REV)))

    def take(text, seed, wav):
        mx.random.seed(seed)
        spoken = say(respell(text)[0])
        parts = []
        for x in tts.generate(text=spoken, ref_audio=ref, prompt_audio=ref, prompt_text=REFERENCE_TEXT, inference_timesteps=STEPS,
                              max_tokens=int(60 + 5 * len(spoken.split())), verbose=False):
            parts.append(np.array(x.audio).reshape(-1))
            rate = int(x.sample_rate)
        y = np.clip(np.concatenate(parts), -1, 1)
        sf.write(wav, y, rate)
        mx.clear_cache()
        return len(y) / rate

    def listen(wav):
        out = ear.generate(str(wav), word_timestamps=True, language="en")
        return out.text, [(w["word"], float(w["start"]), float(w["end"])) for s in out.segments for w in s["words"]]
    return take, listen


def best_take(text, take, listen, tmp, name):
    """The first take whose words came back, else the best of SEEDS if it reaches MATCH; None when none does."""
    best = None
    for seed in SEEDS:
        wav = Path(tmp) / f"{name}-{seed}.wav"
        seconds = take(text, seed, wav)
        back, timed = listen(wav)
        score, pace = heard(text, back), len(letters(text)) / max(seconds, 0.1)
        if not timed or not 8 <= pace <= 24:  # letters a second: a stall, a loop or a swallowed half is not a reading
            score = 0.0
        if best is None or score > best[0]:
            best = (score, wav, seconds, timed, seed, back)
        if score >= 0.97:
            break
    return best if best[0] >= MATCH else (print(f"narration: no good take ({best[0]:.2f}) of: {text[:80]} | heard: {best[5][:80]}") or None)


def unspoken(root):
    """[(folder, record)] of the stories with a script and no finished narration, newest first."""
    rows = [(d, _read(d)) for d in sorted(Path(root).glob("*"))]
    return sorted([(d, r) for d, r in rows if r and not _complete(d, r) and r.get("tries", 0) < 2], key=lambda x: x[1]["at"], reverse=True)


def voice(root, models=None, minutes=25):
    """Speak what plan() left open. A story with a sentence no take gets right stays unfinished and is never used. Returns the ids finished."""
    import tempfile
    import time
    root, done, began = Path(root), [], time.monotonic()
    open_ = unspoken(root)
    if not open_:
        return done
    with tempfile.TemporaryDirectory() as tmp:
        take, listen = models or _models(tmp)
        for folder, rec in open_:
            if time.monotonic() - began > minutes * 60:
                print("narration: out of time; the rest is spoken by the next run")
                break
            lines = []
            for i, text in enumerate(rec["sentences"]):
                got = best_take(text, take, listen, tmp, f"{folder.name}-{i}")
                if not got:
                    break
                score, wav, seconds, timed, seed, _ = got
                out = folder / f"{i}.m4a"
                subprocess.run(["afconvert", "-f", "m4af", "-d", "aac", "-b", "128000", str(wav), str(out)], check=True, capture_output=True)
                lines.append({"file": out.name, "words": align(text, timed, seconds), "seconds": round(seconds, 3), "seed": seed, "match": round(score, 3)})
            ok = len(lines) == len(rec["sentences"])
            rec.update(lines=lines if ok else [], tries=rec.get("tries", 0) + 1)
            _write(folder, rec)
            if ok:
                done.append(folder.name)
            print(f"narration: {folder.name}: {'spoken, ' + str(round(sum(x['seconds'] for x in lines), 1)) + ' s' if ok else 'not finished'}", flush=True)
    return done


if __name__ == "__main__":
    import sys
    if sys.argv[1] == "open":
        print(len(unspoken(sys.argv[2])))
    else:
        {"plan": plan, "voice": voice}[sys.argv[1]](sys.argv[2])
