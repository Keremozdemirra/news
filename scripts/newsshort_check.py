#!/usr/bin/env python3
"""Check a rendered Short against its script: transcribe the MP4 with whisper-cli, diff the words with the script, and write
`<slug>-transcript.txt` and a contact sheet of one frame every two seconds beside it.

  python3 scripts/newsshort_check.py OUT_DIR [MODEL.bin]

The model defaults to ~/agents/models/whisper/ggml-large-v3-turbo.bin. whisper sometimes drops the start of a last sentence after a
pause in a full-file run, so the last eight seconds are transcribed on their own as well and reported separately.
"""
import difflib
import json
import re
import subprocess
import sys
from pathlib import Path

CLI = "/opt/homebrew/bin/whisper-cli"
MODEL = Path.home() / "agents/models/whisper/ggml-large-v3-turbo.bin"


def norm(text):
    t = text.lower().replace("’", "'")
    t = re.sub(r"[^a-z0-9$' ]+", " ", t)
    for a, b in (("u s ", "us "), ("kiev", "kyiv"), ("re election", "reelection"), ("re-election", "reelection")):
        t = t.replace(a, b)
    return t.split()


def whisper(wav, model):
    r = subprocess.run([CLI, "-m", str(model), "-l", "en", "-nt", "-f", str(wav)], capture_output=True, text=True)
    return " ".join(r.stdout.split())


def wav_of(mp4, wav, start=None):
    cmd = ["ffmpeg", "-y", "-loglevel", "error"] + (["-ss", str(start)] if start else []) + ["-i", str(mp4), "-ar", "16000", "-ac", "1", str(wav)]
    subprocess.run(cmd, check=True)
    return wav


def diffs(script, heard):
    a, b = norm(script), norm(heard)
    return [f"{op}: script '{' '.join(a[i1:i2])}' / heard '{' '.join(b[j1:j2])}'"
            for op, i1, i2, j1, j2 in difflib.SequenceMatcher(None, a, b).get_opcodes() if op != "equal"]


def sheet(mp4, out, step=2.0):
    from PIL import Image, ImageDraw
    dur = float(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(mp4)], capture_output=True, text=True).stdout)
    frames = []
    for i in range(int((dur - 0.1) // step) + 1):
        f = Path(out).with_suffix(f".{i:02d}.png")
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-ss", f"{i * step + 0.05:.2f}", "-i", str(mp4), "-frames:v", "1", str(f)], check=True)
        frames.append(f)
    cols, tw, th = 8, 216, 384
    img = Image.new("RGB", (cols * tw, ((len(frames) + cols - 1) // cols) * (th + 18)), "#222")
    for k, f in enumerate(frames):
        x, y = (k % cols) * tw, (k // cols) * (th + 18)
        img.paste(Image.open(f).convert("RGB").resize((tw - 4, th)), (x + 2, y + 2))
        ImageDraw.Draw(img).text((x + 4, y + th + 3), f"{k * step:.0f} s", fill="white")
        f.unlink()
    img.save(out, quality=88)


def main(argv):
    folder = Path(argv[0])
    model = Path(argv[1]) if len(argv) > 1 else MODEL
    for mp4 in sorted(folder.glob("[1-9]-*.mp4")):
        script = " ".join(json.loads((folder / f"{mp4.stem}.json").read_text())["sentences"])
        wav = folder / f"{mp4.stem}.wav"
        heard = whisper(wav_of(mp4, wav), model)
        last_sentence = re.split(r"(?<=[.!?])\s+", script)[-1]
        tail = whisper(wav_of(mp4, wav, start=max(0, float(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(mp4)],
                                                                          capture_output=True, text=True).stdout) - 8)), model)
        wav.unlink()
        d = diffs(script, heard)
        t = diffs(last_sentence, tail.split(".")[-2] + "." if "." in tail else tail)
        text = (f"{mp4.name} ({model.name})\nheard: {heard}\nscript: {script}\nfull-file mismatches ({len(d)}):\n" + "\n".join(f" - {x}" for x in d)
                + f"\nlast sentence, last 8 s alone: heard '{tail}'; mismatches ({len(t)}): " + "; ".join(t) + "\n")
        (folder / f"{mp4.stem}-transcript.txt").write_text(text)
        sheet(mp4, folder / f"{mp4.stem}-frames.jpg")
        print(text)


if __name__ == "__main__":
    main(sys.argv[1:])
