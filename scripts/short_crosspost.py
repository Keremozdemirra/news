"""The hand-made Shorts lane (.github/workflows/short-crosspost.yml): a vertical video that long-upload already put on
YouTube goes once to Instagram, Threads, Bluesky and Telegram. `prepare IN OUT` checks everything, makes the file to be
fetched and prints the captions; `send IN OUT` claims each platform in state/short-crossposts.json, commits the claim,
then sends. A claim whose send failed or is unclear stays: the owner looks at the account and removes the entry by hand."""
import hashlib
import html
import json
import os
import re
import shutil
import subprocess
import sys
import urllib.request
from datetime import timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from aidaily import desk, instagram, metaguard, platforms, trialreel  # noqa: E402

LEDGER = "short-crossposts.json"
NAMES = ("instagram", "threads", "bluesky", "telegram")

# Caption limits, read 2026-12-29. Instagram: 2200 characters, 30 hashtags, 20 mentions (developers.facebook.com/docs/
# instagram-platform/instagram-graph-api/reference/ig-user/media). Threads: 500, 5 links (.../docs/threads/posts).
# Bluesky: 300 graphemes, 3000 bytes (atproto lexicon app.bsky.feed.post). Telegram: 1024 (core.telegram.org/bots/api
# #sendvideo). Each is counted here the stricter way: code points are never fewer than graphemes, UTF-8 bytes never
# fewer than characters.
LIMITS = {"instagram": 2200, "threads": 500, "bluesky": 300, "telegram": 1024}
SOCIAL_KEYS = {"instagram": ("caption",), "threads": ("threads",), "bluesky": ("bluesky",), "telegram": ("telegram", "caption")}

# Video: Instagram Reels takes H.264 or HEVC 4:2:0, AAC up to 48 kHz in 1-2 channels, 23-60 fps, up to 1920 columns,
# from 3 s, up to 300 MB (same ig-user/media page); Threads up to 5 minutes and 1 GB; Bluesky up to 300 MB (lexicon
# app.bsky.embed.video). 180 s is this lane's own ceiling: it is for Shorts.
MIN_SECONDS, MAX_SECONDS, MAX_BYTES = 3, 180, 300_000_000
# jsDelivr serves up to 20 MB a file and Telegram fetches up to 20 MB by URL: a larger video is encoded again for the
# picture only, the sound is copied packet for packet
FETCH_BYTES = 19_000_000

VOICE = re.compile(r"\b(?:synthetic|AI|AI[- ]generated|artificial)[ -]voice|\bvoice (?:is|was) (?:synthetic|AI\b|AI[- ]generated)", re.I)
WRITTEN = re.compile(r"\b(?:written|generated|made|created) (?:by|with) AI\b", re.I)
CREDIT = re.compile(r"\bCC[ -]?(?:BY|0)\b|public domain|Wikimedia|\bfootage\b|\bfile pictures?\b|\barchive (?:photo|footage|picture|photograph)"
                    r"|\AThe pictures|\APictures\b|\APhotos?\b|\AVideo:|\bcourtesy\b|\bendorse", re.I)
URL = re.compile(r"https?://\S+")  # whole: a Wikimedia address holds brackets
LINK = re.compile(r"https?://\S*[^\s.,;:!?]")  # for a clickable link: without the full stop after it


def _ledger():
    return desk._load(desk.STATE / LEDGER, {"videos": {}})


def _paragraphs(text):
    return [p.strip() for p in re.split(r"\n\s*\n", text or "") if p.strip()]


def _no_tags(paragraph):
    return "\n".join(x for x in paragraph.split("\n") if not x.lstrip().startswith("#")).strip()


def parts(description):
    """(lede, credit paragraphs, disclosure paragraphs) of a YouTube description."""
    ps = [p for p in (_no_tags(p) for p in _paragraphs(description)) if p]
    lede, credits, disclosure = "", [], []
    for i, p in enumerate(ps):
        lines = p.split("\n")
        said = [x for x in lines if VOICE.search(x) or WRITTEN.search(x)]
        rest = "\n".join(x for x in lines if x not in said)
        if said:
            if CREDIT.search(rest):  # the voice line closes a block of credits: each goes to its own place
                credits.append(rest)
                disclosure.append("\n".join(said))
            else:
                disclosure.append(p)
        elif i == 0:
            lede = p
        elif not p.startswith("Sources") and CREDIT.search(p):
            credits.append(p)
    return lede, credits, disclosure


def _compact(credits, link):
    """The credit lines without addresses and without repeats; the addresses are under the YouTube video."""
    seen, out = set(), []
    for p in credits:
        lines = []
        for line in p.split("\n"):
            line = " ".join(URL.sub("", line).split()).rstrip(" :")
            if line and line not in seen and line != "Licences":
                seen.add(line)
                lines.append(line)
        if lines:
            out.append("\n".join(lines))
    return out + [f"Full credits and links: {link}"]


def _words(text, room):
    """text cut at a word, with an ellipsis, to at most room bytes; "" when not even one word fits."""
    words = text.split()
    cut = text
    while words and len(cut.encode()) > room:
        words.pop()
        cut = " ".join(words).rstrip(",;:-") + "…" if words else ""
    return cut if words else ""


def size(name, text):
    return len(text.encode()) if name == "threads" else len(text)


def build_caption(name, title, description, link):
    """Title, as much of the first paragraph as fits in whole sentences, the footage credits and the disclosure. The
    disclosure is never cut. The credits go in as written where they fit, else without their addresses, else as the
    address of the YouTube video, which carries them in full."""
    lede, credits, disclosure = parts(description)
    tiers = [credits, _compact(credits, link), [f"Footage and photo credits: {link}"]] if credits else [[]]
    sentences = platforms._sentences(" ".join(lede.split()))

    def join(head, body, cred):
        return "\n\n".join(x for x in (head, " ".join(body), *cred, *disclosure) if x)

    for body in (sentences[:1], []):
        for cred in tiers:
            if size(name, join(title, body, cred)) <= LIMITS[name]:
                n = len(body)
                while body and n < len(sentences) and size(name, join(title, sentences[:n + 1], cred)) <= LIMITS[name]:
                    n += 1
                return join(title, sentences[:n] if body else [], cred)
    head = _words(title, LIMITS[name] - size(name, join("", [], tiers[-1])) - 2)
    return join(head, [], tiers[-1]) if head else ""


def caption_problem(name, text, meta, link):
    """Why this caption may not go out, or ""."""
    description = meta["snippet"].get("description", "")
    _, credits, disclosure = parts(description)
    if not text:
        return "title, credits and disclosure do not fit: write it in social.json"
    if size(name, text) > LIMITS[name]:
        return f"{size(name, text)} long, over the limit of {LIMITS[name]}"
    needed = [r for r in (VOICE, WRITTEN) if any(r.search(p) for p in disclosure)]
    if (meta.get("status") or {}).get("containsSyntheticMedia") and not needed:
        return "the video is marked synthetic and no disclosure was found in its YouTube description"
    if not all(r.search(text) for r in needed):
        return "the AI or synthetic-voice disclosure of the YouTube description is not in the caption"
    if credits and link not in text and not CREDIT.search(text):
        return "the footage credits of the YouTube description are not in the caption"
    if name == "instagram" and (len(re.findall(r"(?<!\w)#\w", text)) > 30 or len(re.findall(r"(?<!\w)@\w", text)) > 20):
        return "more than 30 hashtags or 20 mentions"
    if name == "threads" and len(URL.findall(text)) > 5:
        return "more than 5 links"
    return ""


def captions(folder, meta, video_id, names):
    social_file = Path(folder) / "social.json"
    social = json.loads(social_file.read_text()) if social_file.is_file() else {}
    link = f"https://youtu.be/{video_id}"
    out = {}
    for name in names:
        own = next((social[k].strip() for k in SOCIAL_KEYS[name] if isinstance(social.get(k), str) and social[k].strip()), "")
        if name == "telegram" and own and not social.get("telegram") and size(name, own) > LIMITS[name]:
            own = ""  # the general caption is too long for Telegram: build one
        out[name] = own or build_caption(name, meta["snippet"]["title"], meta["snippet"].get("description", ""), link)
        problem = caption_problem(name, out[name], meta, link)
        if problem:
            sys.exit(f"refused: {name} caption: {problem}")
    return out


def blocked(name):
    """Why this platform takes nothing right now, or "". Nothing is claimed then: run again later."""
    now = desk.now()
    if desk.paused():
        return "the desk is paused"
    video = desk.CONFIG.get("video") or {}
    on = video.get("instagram") if name == "instagram" else (video.get("platforms") or {}).get(name)
    if not (video.get("on") and on and desk.growth("short_crosspost")) or \
       (name != "instagram" and not (desk.CONFIG.get("platforms") or {}).get(name)):
        return "switched off in desk.json"
    if name == "instagram":
        until = desk.cooldown_until()
        if until:
            return f"Instagram cool-down until {until:%Y-%m-%d %H:%M} UTC"
        if metaguard.ig_over_cap():
            return f"Instagram API publishes of the last 24 hours are at the cap ({metaguard.ig_total_stop()})"
        from aidaily import reel
        stamps = [desk.last_ig_action(), desk._stamp(reel._state().get("published") or "")]
        stamps += [desk._stamp(r.get("attempted") or "") for r in trialreel._state().get("reels", [])]
        last = max((s for s in stamps if s), default=None)
        gap = timedelta(minutes=desk.CONFIG.get("ig_gap_minutes", 20))
    else:
        until = desk.platform_cooldown(name)
        if until:
            return f"cool-down until {until:%Y-%m-%d %H:%M} UTC"
        # the desk's own number per 24 hours, counted over this lane's sends: news posts fill theirs every day
        cap = (desk.CONFIG.get("platform_daily_max") or {}).get(name)
        if cap is not None and sum(s > now - timedelta(hours=24) for s in desk.short_crosspost_stamps(name)) >= cap:
            return f"{cap} hand-made Shorts went out in the last 24 hours (desk.json platform_daily_max)"
        last = desk._last_sent(name)
        gap = timedelta(minutes=desk.CONFIG.get("social_spacing_minutes", 0))
    if last and now - last < gap:
        return f"spacing, not before {last + gap:%H:%M} UTC"
    return ""


def probe(path):
    out = subprocess.run(["ffprobe", "-v", "error", "-show_entries",
                          "format=duration:stream=codec_type,codec_name,width,height,pix_fmt,r_frame_rate,sample_rate,channels",
                          "-of", "json", str(path)], check=True, capture_output=True, text=True, timeout=60).stdout
    return json.loads(out)


def video_problem(info, nbytes):
    video = next((s for s in info.get("streams", []) if s.get("codec_type") == "video"), None)
    audio = next((s for s in info.get("streams", []) if s.get("codec_type") == "audio"), None)
    if not video:
        return "no video stream"
    if not audio:
        return "no audio stream"
    w, h = video.get("width", 0), video.get("height", 0)
    if not w or w * 16 != h * 9 or w > 1920:
        return f"{w}x{h} is not a 9:16 vertical video of at most 1920 columns"
    if video.get("codec_name") not in ("h264", "hevc") or video.get("pix_fmt") != "yuv420p":
        return f"video must be H.264 or HEVC 4:2:0, not {video.get('codec_name')} {video.get('pix_fmt')}"
    num, den = (int(x) for x in video.get("r_frame_rate", "0/1").split("/"))
    if not den or not 23 <= num / den <= 60:
        return f"frame rate {video.get('r_frame_rate')} is outside 23-60"
    if audio.get("codec_name") != "aac" or int(audio.get("sample_rate", 0)) > 48000 or audio.get("channels", 0) not in (1, 2):
        return "audio must be AAC, up to 48 kHz, mono or stereo"
    seconds = float(info.get("format", {}).get("duration", 0))
    if not MIN_SECONDS <= seconds <= MAX_SECONDS:
        return f"{seconds:.1f} s is outside {MIN_SECONDS}-{MAX_SECONDS} s"
    if nbytes > MAX_BYTES:
        return f"{nbytes} bytes, over {MAX_BYTES}"
    return ""


def _sound(path):
    return subprocess.run(["ffmpeg", "-v", "error", "-i", str(path), "-map", "0:a:0", "-c", "copy", "-f", "md5", "-"],
                          check=True, capture_output=True, text=True, timeout=120).stdout.strip()


def deliver(src, dest, seconds):
    """The file Instagram, Threads and Telegram fetch: moov first, no edit lists, the sound copied."""
    src, dest = Path(src), Path(dest)
    if src.stat().st_size <= FETCH_BYTES:
        picture = ["-c:v", "copy"]
    else:
        rate = int(FETCH_BYTES * 8 * 0.92 / seconds) - 256_000
        picture = ["-c:v", "libx264", "-profile:v", "high", "-preset", "medium", "-pix_fmt", "yuv420p", "-b:v", str(rate),
                   "-maxrate", str(rate), "-bufsize", str(rate), "-g", "60", "-flags", "+cgop"]
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", str(src), "-map", "0:v:0", "-map", "0:a:0", *picture, "-c:a", "copy",
                    "-movflags", "+faststart", "-use_editlist", "0", str(dest)], check=True, capture_output=True, timeout=600)
    if dest.stat().st_size > 20_000_000:
        sys.exit(f"refused: the file to be fetched is {dest.stat().st_size} bytes, over 20 MB")
    if _sound(src) != _sound(dest):
        sys.exit("refused: the sound of the file to be fetched is not the sound of video.mp4")


def check(folder, sha256, names):
    """Every check that needs no network. Returns (meta, record, captions, platforms still to send)."""
    folder = Path(folder)
    missing = [f for f in ("video.mp4", "yt_meta.json", "thumbnail.jpg") if not (folder / f).is_file() or not (folder / f).stat().st_size]
    if missing:
        sys.exit(f"missing from the draft release: {', '.join(missing)}")
    got = hashlib.sha256((folder / "video.mp4").read_bytes()).hexdigest()
    if got != sha256.lower():
        sys.exit(f"video.mp4 is not the file named: its sha256 is {got}")
    meta = json.loads((folder / "yt_meta.json").read_text())
    record = desk._load(desk.STATE / "long-uploads.json", {"attempted": {}})["attempted"].get(got)
    if not record or not record.get("video_id"):
        sys.exit("refused: state/long-uploads.json does not record this file as uploaded to YouTube")
    if record.get("title") != meta["snippet"]["title"]:
        sys.exit("refused: the title in yt_meta.json is not the title this file was uploaded with")
    if (meta.get("status") or {}).get("privacyStatus") != "public":
        sys.exit("refused: yt_meta.json does not say the YouTube video is public")
    done = _ledger()["videos"].get(got, {}).get("platforms", {})
    for name in [n for n in names if n in done]:
        print(f"{name}: already {'sent' if done[name].get('id') else 'claimed, result unknown or failed: check the account'}, not sent again")
    todo = [n for n in names if n not in done]
    if not todo:
        sys.exit("refused: this video was already sent, or a send was started, on every platform named")
    return meta, record, captions(folder, meta, record["video_id"], todo), todo


def prepare(folder, out, sha256, names, dry_run):
    folder, out = Path(folder), Path(out)
    meta, record, texts, todo = check(folder, sha256, names)
    info = probe(folder / "video.mp4")
    problem = video_problem(info, (folder / "video.mp4").stat().st_size)
    if problem:
        sys.exit(f"refused: {problem}")
    out.mkdir(parents=True, exist_ok=True)
    deliver(folder / "video.mp4", out / "reel.mp4", float(info["format"]["duration"]))
    shutil.copyfile(folder / "thumbnail.jpg", out / "card.jpg")
    print(f"video.mp4: {(folder / 'video.mp4').stat().st_size} bytes, {float(info['format']['duration']):.1f} s; "
          f"file to be fetched: {(out / 'reel.mp4').stat().st_size} bytes, same sound; YouTube https://youtu.be/{record['video_id']}")
    ready = []
    for name in todo:
        why = blocked(name)
        label = _ai_label(name, meta)
        print(f"\n--- {name}: {'not now, ' + why if why else 'would be sent'}{'; AI label on' if label else ''} "
              f"({size(name, texts[name])}/{LIMITS[name]}) ---\n{texts[name]}")
        if not why:
            ready.append(name)
    if dry_run:
        print("\ndry run: nothing sent, claimed or pushed")
    elif ready:
        (out / "media_id").write_text(f"{desk.now():%Y-%m-%d-%H%M}-cross-{sha256[:8].lower()}\n")


def _ai_label(name, meta):
    """The platforms' own "AI info" switch, under the desk's growth.meta_ai_label, for a video marked synthetic."""
    return bool(name in ("instagram", "threads") and desk.growth("meta_ai_label")
                and (meta.get("status") or {}).get("containsSyntheticMedia"))


def _commit(message):
    subprocess.run([str(desk.HERE / "scripts" / "commit.sh"), message], check=True)


def _fetchable(url):
    with urllib.request.urlopen(urllib.request.Request(url, method="HEAD"), timeout=60) as r:
        return r.status == 200


def _link_facets(text):
    return [{"index": {"byteStart": len(text[:m.start()].encode()), "byteEnd": len(text[:m.end()].encode())},
             "features": [{"$type": "app.bsky.richtext.facet#link", "uri": m.group()}]} for m in LINK.finditer(text)]


def _client(name):
    return instagram.Client() if name == "instagram" else platforms.CLIENTS[name]()


def _post(client, name, post, video, text, label):
    if name == "instagram":
        media, link = trialreel._reel(client, video["url"], text, share_to_feed=True, trial="", cover_url=video["cover"],
                                      ai_generated=label)
        got = {"id": media, "url": link}
        if getattr(client, "ai_label_refused", ""):
            got["ai_label_error"] = client.ai_label_refused
        return got
    if name == "threads":
        return client.post_video(post, video, text=text, made_with_ai=label)
    if name == "bluesky":
        return client.post_video(post, video, text=text, facets=_link_facets(text))
    return client.post_video(post, video, caption=html.escape(text, quote=False))


def send(folder, out, sha256, names, clients=_client, commit=_commit, fetchable=_fetchable):
    """One platform at a time: checked, claimed, committed, sent, recorded. A failure stays claimed and the next
    platform still goes. Returns the platforms that failed."""
    sha = sha256.lower()
    meta, record, texts, todo = check(folder, sha, names)
    mid = (Path(out) / "media_id").read_text().strip()
    height = next(s["height"] for s in probe(Path(out) / "reel.mp4")["streams"] if s["codec_type"] == "video")
    video = {"url": desk.video_url(mid, "reel.mp4"), "cover": desk.media_url(mid, "card.jpg"), "height": height}
    if not fetchable(video["url"]) or not fetchable(video["cover"]):
        sys.exit("the video or its cover cannot be fetched from the media branch: nothing claimed, run again")
    post = {"id": mid, "headlines": [meta["snippet"]["title"]]}
    failed = []
    for name in todo:
        why = blocked(name)
        if why:
            print(f"::warning::{name}: not now ({why}); not claimed")
            continue
        try:
            client = clients(name)
        except (platforms.Missing, instagram.IGError) as e:
            print(f"::warning::{name}: not connected ({e}); not claimed")
            continue
        ledger = _ledger()  # read again: the last commit may have brought main's copy in
        row = ledger["videos"].setdefault(sha, {"video_id": record["video_id"], "release": record.get("release"),
                                                "title": record["title"], "platforms": {}})
        if name in row["platforms"]:
            continue
        row["platforms"][name] = {"attempted": desk.now().isoformat(timespec="seconds")}
        desk._save(desk.STATE / LEDGER, ledger)
        commit(f"desk: short crosspost claimed, {name} {mid}")  # a claim that cannot be pushed stops the run here
        try:
            got = _post(client, name, post, video, texts[name], _ai_label(name, meta))
            result = {**got, "at": desk.now().isoformat(timespec="seconds")}
            print(f"{name}: posted {got.get('url', '')}")
        except Exception as e:  # noqa: BLE001
            text = str(e)
            result = {"error": text[:300]}
            if name == "instagram":
                desk.note_block(e)
            elif platforms.AUTH.search(text) or platforms.BLOCKED.search(text):
                desk.platform_pause(name, text, auth=bool(platforms.AUTH.search(text)))
            failed.append(name)
            print(f"::error::{name}: failed or unclear, stays claimed, not retried; check the account: {text[:200]}")
        ledger = _ledger()
        ledger["videos"][sha]["platforms"][name].update(result)
        desk._save(desk.STATE / LEDGER, ledger)
        commit(f"desk: short crosspost {'failed' if name in failed else 'sent'}, {name} {mid}")
    return failed


def main(argv, env=os.environ):
    step, folder, out = argv
    sha, release = env.get("SHA256", ""), env.get("RELEASE", "")
    if not re.fullmatch(r"[0-9a-fA-F]{64}", sha):
        sys.exit("sha256 must be 64 hex digits")
    if not re.fullmatch(r"long-upload-[a-z0-9-]+", release):
        sys.exit("bad release tag")
    names = list(dict.fromkeys(env.get("PLATFORMS", "").split())) or list(NAMES)
    if set(names) - set(NAMES):
        sys.exit(f"unknown platform: {' '.join(sorted(set(names) - set(NAMES)))}")
    if step == "prepare":
        prepare(folder, out, sha, names, env.get("DRY_RUN", "true") != "false")
    elif step == "send":
        if env.get("DRY_RUN", "true") != "false":
            sys.exit("dry run: nothing is sent")
        failed = send(folder, out, sha, names)
        if failed:
            sys.exit(f"failed: {' '.join(failed)}")
    else:
        sys.exit(f"unknown step {step}")


if __name__ == "__main__":
    main(sys.argv[1:])
