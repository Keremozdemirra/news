"""The pre-post video gate: a built video file is looked at before it is posted, with ffmpeg and ffprobe only (no model).

On 2026-12-09 an Instagram Reel went out that was one photo for 20 seconds, silent, with the wordmark under Instagram's header row: an old Short file
reused by the Reel lane. The design stamp (autoshort.VIDEO_DESIGN) now stops an old file from being reused; this gate checks the file itself,
whatever built it:

  stills      no single picture holds longer than MAX_HOLD seconds (the build's own beat plan, info["beats"]; with no plan, cuts found in the frames).
              A beat of moving footage (beat_keys "clip:...") is not a still: it may run long, but it may not freeze for MAX_HOLD
  repeats     no two neighbouring beats show the same picture (info["beat_keys"], and the frames at the middle of each)
  sound       decode the final mix through EOF and check timing and peaks. Narration and a clip's own sound also need speech level and no long dropouts.
              Silent news videos must come from the silent
              design (info["silent_build"]), so a voiced build that lost its voice cannot go out as a silent one by accident
  empty       no frame is near-uniform for more than EMPTY_SECONDS, but the last frame, which is deliberate
  overlays    no wordmark or text in the top 250 px or the bottom 320 px of 1920 (Instagram's header and caption, YouTube's bar and title): the
              build's own layout constants are checked, and a bright shape that stays in those rows across the whole video is an overlay
  length      MIN_SECONDS to MAX_SECONDS

guard() is what the lanes call: a refused file is forgotten (the registry entry goes), the story is built once more, and when that fails too the
story is set aside (Refused). The reason is one printed line and a record in state/videogate.json that status.health() reports. A refusal never
stops a lane for the day: the next story is tried.
"""
import json
import math
import re
import shutil
import subprocess
from datetime import datetime, timedelta

from . import desk

MAX_HOLD = 5.0
MIN_SECONDS, MAX_SECONDS = 8.0, 60.0
SPEECH_DB = -40.0  # mean volume of a narrated video; the silent track measures about -91 dB, speech about -25 to -15
# Local guardrails for short narrated news edits. Allow AAC padding, brief pauses and the end card.
AV_TOLERANCE = 0.25
MAX_SILENCE = 1.5
MIN_LUFS, MAX_LUFS = -30, -8
EMPTY_SECONDS = 0.3
EMPTY_SPREAD = 6  # a frame whose 2nd to 98th percentile luma differ by no more than this is empty
TOP_PX, BOTTOM_PX, FRAME_H, FRAME_W = 250, 320, 1920, 1080
SAME_PICTURE = 1.0  # mean luma difference below which the middles of two neighbouring beats are the same picture
CUT = 14.0  # mean luma difference between frames 0.1 s apart that counts as a cut, when there is no beat plan
OVERLAY_LUMA, OVERLAY_PIXELS = 235, 25  # a pixel this white (text; a pale sky is darker) in 80% of the frames, at least this many of them, in a strip: an overlay
SW, SH = 135, 240  # the analysis size of a frame, 1/8 of 1080x1920
FPS = 10
INFO_KEYS = ("layout", "seconds", "narrated", "beats", "beat_keys", "silent_build", "clip_audio")  # what check() reads from a build's info
# mean luma difference between frames 0.1 s apart under which footage has stopped: a still measures 0, the Commission's podium shot 0.31
# at the median and 0.12 at the 10th percentile (15 Dec 2026)
FROZEN = 0.05
KEEP_EVENTS = 40
HEALTH_HOURS = 24


class Refused(Exception):
    """The file failed the gate, once rebuilt too (or could not be rebuilt). .reasons is the list."""

    def __init__(self, reasons):
        super().__init__("; ".join(reasons))
        self.reasons = reasons


def _run(cmd, timeout=180):
    return subprocess.run(cmd, capture_output=True, timeout=timeout)


def probe(path):
    """Use stream timings: a container can report the longer track even when narration was cut short."""
    r = _run(["ffprobe", "-v", "error", "-show_entries", "format=duration:stream=codec_type,start_time,duration,sample_rate",
              "-of", "json", str(path)], 60)
    r.check_returncode()
    data = json.loads(r.stdout)
    video = next(s for s in data["streams"] if s["codec_type"] == "video")
    tracks = [s for s in data["streams"] if s["codec_type"] == "audio"]
    return float(data["format"]["duration"]), video, tracks


def audio_faults(path, video, tracks, narrated, clip_audio=False):
    """Check the encoded track that will actually ship, including files reused from another lane."""
    if not tracks:
        return ["narrated, but the audio is missing"] if narrated else ["the clip plays its own sound, but the audio is missing"] if clip_audio else []
    if len(tracks) != 1:
        return ["ambiguous audio: expected one final mix"]
    audio = tracks[0]
    start, vstart = (float(s.get("start_time", 0)) for s in (audio, video))
    end, vend = start + float(audio["duration"]), vstart + float(video["duration"])
    if not all(map(math.isfinite, (start, vstart, end, vend))):
        return ["invalid stream timing"]
    why = []
    if abs(start - vstart) > AV_TOLERANCE or abs(end - vend) > AV_TOLERANCE:
        why.append(f"audio {start:.2f}–{end:.2f} s vs picture {vstart:.2f}–{vend:.2f} s")
    filters = (f"silencedetect=n=-50dB:d={MAX_SILENCE},"
               "astats=reset=0:measure_perchannel=none:measure_overall=RMS_level+Number_of_samples,"
               "ebur128=peak=true:framelog=verbose")
    r = _run(["ffmpeg", "-nostdin", "-hide_banner", "-nostats", "-xerror", "-i", str(path), "-map", "0:a:0",
              "-af", filters, "-f", "null", "-"])
    if r.returncode:
        return why + ["full audio decode failed"]
    log = r.stderr.decode("utf-8", "replace")

    def metric(label):
        matches = re.findall(r"^.*?" + re.escape(label) + r"\s*(-?inf|-?[0-9.]+)\b", log, re.M)
        if not matches:
            raise ValueError(f"missing audio measurement: {label}")
        return float(matches[-1])

    seconds = metric("Number of samples:") / int(audio["sample_rate"])
    if seconds <= 0 or abs(seconds - (end - start)) > AV_TOLERANCE:
        why.append(f"decoded {seconds:.2f} s of audio, expected {end - start:.2f} s")
    peak = metric("Peak:")
    if peak >= 0:
        why.append(f"audio true peak {peak:.1f} dBTP reaches full scale")
    if narrated or clip_audio:
        db, loudness = metric("RMS level dB:"), metric("I:")
        if db <= SPEECH_DB:
            why.append(f"{'narrated' if narrated else 'the clip plays its own sound'}, but the audio is {db:.0f} dB (speech is above {SPEECH_DB:.0f})")
        elif not MIN_LUFS <= loudness <= MAX_LUFS:
            why.append(f"narration mix outside range at {loudness:.1f} LUFS")
        for t in re.findall(r"silence_start:\s*(-?[0-9.]+)", log):
            why.append(f"narration silent for at least {MAX_SILENCE:g} s at {float(t):.2f} s")
    return why


def frames(path, fps=FPS):
    """The video as gray frames of SW x SH at `fps`, a list of bytes."""
    r = _run(["ffmpeg", "-v", "error", "-i", str(path), "-an", "-vf", f"fps={fps},scale={SW}:{SH}:flags=area,format=gray", "-f", "rawvideo", "-"], 300)
    raw, n = r.stdout, SW * SH
    return [raw[i:i + n] for i in range(0, len(raw) - n + 1, n)]


def strips(path, fps=2):
    """([top strip frames], [bottom strip frames]) at 1/4 resolution, gray, `fps` a second: the rows Instagram and YouTube draw over."""
    out = []
    for y, h in ((0, TOP_PX), (FRAME_H - BOTTOM_PX, BOTTOM_PX)):
        w, hh = FRAME_W // 4, h // 4
        r = _run(["ffmpeg", "-v", "error", "-i", str(path), "-an", "-vf", f"fps={fps},crop={FRAME_W}:{h}:0:{y},scale={w}:{hh}:flags=area,format=gray",
                  "-f", "rawvideo", "-"], 300)
        n = w * hh
        out.append([r.stdout[i:i + n] for i in range(0, len(r.stdout) - n + 1, n)])
    return out


def _diff(a, b):
    """Mean absolute luma difference of two frames, on every fourth pixel."""
    a, b = a[::4], b[::4]
    return sum(abs(x - y) for x, y in zip(a, b)) / max(1, len(a))


def _empty(fr):
    s = sorted(fr)
    return s[int(len(s) * .98) - 1] - s[int(len(s) * .02)] <= EMPTY_SPREAD


def frozen(fr, a, b):
    """The longest stretch, in seconds, inside a..b in which the frames do not move (FROZEN): a clip that stopped is a still."""
    run = best = 0
    for i in range(max(1, int(a * FPS)), min(len(fr), int(b * FPS))):
        run = run + 1 if _diff(fr[i - 1], fr[i]) < FROZEN else 0
        best = max(best, run)
    return best / FPS


def _layout_constants():
    """The build's own layout constants against the overlay rows: the wordmark's top, the caption band's and the credit's bottom."""
    from . import newsshort as N
    out = []
    if N.WORDMARK_TOP < TOP_PX:
        out.append(f"layout: wordmark at y {N.WORDMARK_TOP}, inside the top {TOP_PX} px that Instagram and YouTube cover")
    for name in ("CAP_BOTTOM", "SAFE_BOTTOM"):
        if getattr(N, name) > FRAME_H - BOTTOM_PX:
            out.append(f"layout: {name} {getattr(N, name)}, inside the bottom {BOTTOM_PX} px that Instagram and YouTube cover")
    return out


def _beats(info, duration):
    """[(t0, t1)] of the build's beat plan when it describes this file, else None."""
    bt = (info or {}).get("beats")
    try:
        plan = [(float(b[0]), float(b[1])) for b in bt or []]
    except (TypeError, ValueError, IndexError):
        return None
    if not plan or abs(plan[-1][1] - duration) > 1.0:
        return None
    return plan


def check(path, info=None):
    """The reasons a video may not be posted, [] when it may. `info` is the build's record (autoshort.build): beats, beat_keys, narrated, silent_build,
    layout. A file whose info has no beat plan is judged on its frames alone."""
    info = info or {}
    if not shutil.which("ffmpeg") or not shutil.which("ffprobe"):
        return ["ffmpeg or ffprobe missing: the video cannot be checked"]
    try:
        return _check(path, info)
    except Exception as e:  # noqa: BLE001  a file the gate cannot read is no pass
        return [f"the gate could not read the video: {type(e).__name__} {str(e)[:100]}"]


def _check(path, info):
    why = []
    duration, video, tracks = probe(path)
    if not MIN_SECONDS <= duration <= MAX_SECONDS:
        why.append(f"length {duration:.1f} s, outside {MIN_SECONDS:g} to {MAX_SECONDS:g} s")
    if duration <= 0:
        return why or ["the video has no length"]
    fr = frames(path)
    if not fr:
        return why + ["no frames could be read"]
    plan = _beats(info, duration)
    keys = info.get("beat_keys")
    keys = keys if plan and keys and len(keys) == len(plan) else None
    # stills: how long one picture stays
    if plan:
        for k, (a, b) in enumerate(plan):
            if keys is not None and str(keys[k]).startswith("clip:"):
                still = frozen(fr, a, b)
                if still > MAX_HOLD:
                    why.append(f"the footage stands still for {still:.1f} s (beat {k + 1}), more than {MAX_HOLD:g} s")
                continue
            if b - a > MAX_HOLD:
                why.append(f"one picture holds {b - a:.1f} s (beat {k + 1}, {a:.1f} to {b:.1f} s), more than {MAX_HOLD:g} s")
    else:
        cuts = [0.0] + [i / FPS for i in range(1, len(fr)) if _diff(fr[i - 1], fr[i]) >= CUT] + [len(fr) / FPS]
        held = max((b - a for a, b in zip(cuts, cuts[1:])), default=0)
        if held > MAX_HOLD:
            why.append(f"no cut for {held:.1f} s: one picture holds longer than {MAX_HOLD:g} s")
    # repeats: neighbouring beats showing one picture
    if plan:
        mids = [min(len(fr) - 1, int((a + b) / 2 * FPS)) for a, b in plan]
        for k in range(1, len(plan)):
            same_key = keys is not None and keys[k] == keys[k - 1]
            same_look = _diff(fr[mids[k - 1]], fr[mids[k]]) < SAME_PICTURE
            if same_key or same_look:
                why.append(f"beats {k} and {k + 1} show the same picture")
    # sound
    narrated = info.get("narrated")
    why.extend(audio_faults(path, video, tracks, narrated, bool(info.get("clip_audio"))))
    if narrated is False and info.get("layout") == "newsshort" and not info.get("silent_build"):
        why.append("silent, but not built by the silent design (build_silent)")
    # empty frames
    run = 0
    end = len(fr) - max(1, int(0.25 * FPS))  # the last frame is deliberate: the final quarter second is not judged
    for i, f in enumerate(fr[:end] + [None]):
        if f is not None and _empty(f):
            run += 1
            continue
        if run * (1 / FPS) > EMPTY_SECONDS + 1e-6:
            why.append(f"an empty frame for {run / FPS:.1f} s (at {(i - run) / FPS:.1f} s)")
        run = 0
    # overlays
    if info.get("layout") in ("newsshort", "clipshort"):
        why += _layout_constants()
    top, bottom = strips(path)
    for name, rows in (("top", top), ("bottom", bottom)):
        if len(rows) < 4:
            continue
        need = int(len(rows) * 0.8)
        hits = sum(1 for col in zip(*rows) if sum(1 for v in col if v >= OVERLAY_LUMA) >= need)
        if hits >= OVERLAY_PIXELS:
            why.append(f"a bright shape stays in the {name} {TOP_PX if name == 'top' else BOTTOM_PX} px through the whole video (a wordmark or text under the platform's overlay)")
    return why


# ---- the lanes' side -------------------------------------------------------------------------------------------------------------

def _events():
    return desk._load(desk.STATE / "videogate.json", {}).get("events", [])


def _record(lane, post, reasons, outcome):
    ev = _events() + [{"at": desk.now().isoformat(timespec="seconds"), "lane": lane, "post": post, "outcome": outcome, "reasons": [r[:160] for r in reasons][:6]}]
    desk._save(desk.STATE / "videogate.json", {"events": ev[-KEEP_EVENTS:]})


def guard(lane, post_id, path, info, rebuild=None, record=True):
    """The file as it may be posted: (path, info), or raises Refused. A failed file is forgotten (the registry entry of the story goes), `rebuild()`
    -> (path, info) renders the story once more, and a second failure sets the story aside. One printed line a refusal; with `record` the refusal
    and the rebuild are kept in state/videogate.json for the health report."""
    why = check(path, info)
    if not why:
        return path, info
    line = "; ".join(why)[:300]
    print(f"videogate: {lane} {post_id}: refused: {line}")
    if post_id:
        from . import autoshort
        autoshort.unregister(post_id)
    if rebuild is None:
        if record:
            _record(lane, post_id, why, "set_aside")
        raise Refused(why)
    try:
        path2, info2 = rebuild()
        why2 = check(path2, info2)
    except Exception as e:  # noqa: BLE001  a rebuild that fails is the same as one that fails the gate
        path2, info2, why2 = path, info, [f"rebuild failed: {str(e)[-120:]}"]
    if not why2:
        print(f"videogate: {lane} {post_id}: rebuilt once, now passes")
        if record:
            _record(lane, post_id, why, "rebuilt")
        return path2, info2
    print(f"videogate: {lane} {post_id}: still refused after one rebuild, set aside: {'; '.join(why2)[:300]}")
    if record:
        _record(lane, post_id, why2, "set_aside")
    raise Refused(why2)


def health(now=None):
    """[(key, message)] for the health check: the stories the gate set aside in the last day, with their reasons."""
    now = now or desk.now()
    rows = [e for e in _events() if e.get("outcome") == "set_aside" and now - datetime.fromisoformat(e["at"]) < timedelta(hours=HEALTH_HOURS)]
    if not rows:
        return []
    last = rows[-1]
    return [("videogate", f"The video gate set aside {len(rows)} video(s) in 24 hours; latest {last['lane']} {last['post']}: {'; '.join(last['reasons'])[:200]}")]
