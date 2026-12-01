"""Narrator audition: render one BoardRead news read with shortlisted ElevenLabs Voice Library voices, into tts-samples/.
Run by .github/workflows/tts-samples.yml (manual). Standard library only; the key is read from the environment and never printed.
Writes manifest.json beside the MP3s so every file carries its voice id, model and settings."""
import json
import os
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

OUT = Path("tts-samples")
API = "https://api.elevenlabs.io"

# Story: queue/2026-12-01-1915-1 (The Information, Bloomberg). Numbers written for speech so no model guesses them.
SCRIPT = (
    "OpenAI is on pace to burn forty-five billion dollars in cash this year. "
    "That's according to The Information, citing people familiar with the company's finances. "
    "The spending is aimed at keeping up with rivals such as Anthropic. "
    "And the pace stays heavy. The same people say OpenAI is on track to burn about forty billion dollars "
    "in twenty twenty-seven. Bloomberg also reported the figures. "
    "Taken together, that is roughly eighty-five billion dollars over two years. "
    "This is BoardRead, written by AI from named newsrooms."
)

# Voice Library voices only: the default premade voices are heard in thousands of videos. Shortlist from ElevenLabs'
# own library pages (news-anchor, professional-narrator, authoritative, informative, newscaster, presenter), 2026-12-01.
# accent/gender are the page's; the run looks each one up in the library and records usage and clone counts.
CANDIDATES = [
    ("XjLkpWUlnhS8i7gGz3lZ", "David Castlemore - Newsreader", "us", "male"),
    ("u4HtmbcjVZVpiJLQ2GZn", "A Top Narrator VO PRO", "us", "male"),
    ("kqVT88a5QfII1HNAEPTJ", "Declan Sage", "us", "male"),
    ("NYC9WEgkq1u4jiqBseQ9", "Russell - Dramatic British TV", "uk", "male"),
    ("j9jfwdrw7BRfcR43Qohk", "Frederick Surrey", "uk", "male"),
    ("4CrZuIW9am7gYAxgo2Af", "Shelley", "uk", "female"),
    ("bEQZ9YaOV2S541UYBwBn", "The Field Reporter", "uk", "female"),
    ("vJ9dXWXAHY6EAFD2U9Mj", "The Morning News Veteran", "us", "female"),
    ("GplsSlEJFQ7WURzi1r8V", "The Professional News Anchor", "us", "female"),
    ("iBo5PWT1qLiEyqhM7TrG", "Liberty", "mid-atlantic", "female"),
]
SEARCH_TERMS = ("news", "newsreader", "anchor", "broadcaster", "broadcast", "presenter", "journalist", "reporter", "documentary",
                "newscaster", "radio", "correspondent")
LIBRARY_FIELDS = ("name", "voice_id", "category", "accent", "gender", "age", "use_case", "descriptive", "usage_character_count_1y",
                  "usage_character_count_7d", "cloned_by_count", "free_users_allowed", "rate", "fiat_rate", "notice_period",
                  "is_added_by_user", "featured", "description")

# Anchor delivery: steadier than the default, little style exaggeration, normal speed.
V2_SETTINGS = {"stability": 0.55, "similarity_boost": 0.8, "style": 0.1, "use_speaker_boost": True, "speed": 1.0}
V4_SETTINGS = {"stability": 0.6, "similarity": 0.8}
MODELS = [("eleven_v4", "v4"), ("eleven_multilingual_v2", "v2")]  # v2 only where v4 failed for that voice


def call(method, path, key, body=None, query=None, want_json=True):
    url = API + path + ("?" + urllib.parse.urlencode(query, doseq=True) if query else "")
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url, data=data, method=method, headers={
        "xi-api-key": key, "Content-Type": "application/json", "Accept": "application/json" if want_json else "audio/mpeg"})
    try:
        with urllib.request.urlopen(req, timeout=180) as r:
            raw = r.read()
            return r.status, (json.loads(raw) if want_json else raw)
    except urllib.error.HTTPError as e:
        text = e.read().decode("utf-8", "replace")[:600]
        try:
            return e.code, json.loads(text)
        except ValueError:
            return e.code, {"raw": text}
    except urllib.error.URLError as e:
        return 0, {"raw": str(e.reason)[:200]}


def detail(body):
    d = body.get("detail", body) if isinstance(body, dict) else body
    return json.dumps(d)[:400]


def slug(s):
    return re.sub(r"[^a-z0-9]+", "-", (s or "unknown").lower()).strip("-") or "unknown"


def accent_tag(a):
    a = (a or "").lower()
    if "brit" in a or a in {"uk", "english"}:
        return "uk"
    if "americ" in a or a == "us":
        return "us"
    return slug(a)


def main():
    key = os.environ.get("ELEVENLABS_API_KEY", "")
    if not key:
        print("ELEVENLABS: missing key (ELEVENLABS_API_KEY is empty)")
        return 1
    OUT.mkdir(exist_ok=True)
    report = {"script": SCRIPT, "chars": len(SCRIPT), "story": "queue/2026-12-01-1915-1", "renders": []}

    st, sub = call("GET", "/v1/user/subscription", key)
    if st == 200:
        report["subscription"] = {k: sub.get(k) for k in ("tier", "status", "character_count", "character_limit", "next_character_count_reset_unix")}
        print("subscription:", json.dumps(report["subscription"]))
    else:
        report["subscription"] = {"http": st, "detail": detail(sub)}
        print(f"subscription: HTTP {st} {detail(sub)}")

    # what the library itself ranks highest for news and narration: the names most likely to be overused
    top = []
    for uc in ("news", "narrative_story", "informative_educational"):
        st, sh = call("GET", "/v1/shared-voices", key, query={"page_size": 30, "language": "en", "use_cases": uc,
                                                               "sort": "usage_character_count_1y"})
        if st != 200:
            print(f"library top ({uc}): HTTP {st} {detail(sh)}")
            continue
        top += [dict({k: v.get(k) for k in LIBRARY_FIELDS}, rank_use_case=uc, rank=i + 1) for i, v in enumerate(sh.get("voices", []))]
    (OUT / "library-top.json").write_text(json.dumps(top, indent=2))
    print(f"library top voices listed: {len(top)}")

    # broadcast-style library voices beyond the top lists, with usage, so the less common ones can be chosen
    pool = {v["voice_id"]: v for v in top}
    for term in SEARCH_TERMS:
        for accent in ("american", "british"):
            st, sh = call("GET", "/v1/shared-voices", key, query={"page_size": 100, "language": "en", "search": term,
                                                                   "accent": accent, "sort": "usage_character_count_1y"})
            if st != 200:
                print(f"library search {term}/{accent}: HTTP {st} {detail(sh)}")
                continue
            for v in sh.get("voices", []):
                pool.setdefault(v["voice_id"], dict({k: v.get(k) for k in LIBRARY_FIELDS}, found_by=f"{term}/{accent}"))
    (OUT / "library-pool.json").write_text(json.dumps(sorted(pool.values(), key=lambda v: -(v.get("usage_character_count_1y") or 0)), indent=2))
    print(f"library pool: {len(pool)} voices")
    asked = [x.strip() for x in os.environ.get("VOICES", "").split(",") if x.strip()]
    asked = [x for x in asked if x == "discover" or re.fullmatch(r"[A-Za-z0-9]{10,40}", x)]  # ids go into a URL path
    if asked == ["discover"]:
        (OUT / "manifest.json").write_text(json.dumps(report, indent=2))
        return 0
    chosen = [(vid, (pool.get(vid) or {}).get("name") or vid, accent_tag((pool.get(vid) or {}).get("accent")),
               slug((pool.get(vid) or {}).get("gender"))) for vid in asked] if asked else CANDIDATES

    picks = []
    for vid, name, accent, gender in chosen:
        meta = pool.get(vid)
        st = 200
        if not meta:
            st, sh = call("GET", "/v1/shared-voices", key, query={"page_size": 30, "search": name.split(" - ")[0].split(" (")[0]})
        if st == 200 and not meta:
            meta = next(({k: v.get(k) for k in LIBRARY_FIELDS} for v in sh.get("voices", []) if v.get("voice_id") == vid), None)
        print(f"candidate {name} ({vid}): " + (json.dumps({k: (meta or {}).get(k) for k in (
            "category", "accent", "gender", "usage_character_count_1y", "cloned_by_count", "free_users_allowed", "rate")})
            if meta else f"not found by search (HTTP {st})"))
        picks.append({"name": name, "voice_id": vid, "source": "library", "accent": accent, "gender": gender, "library": meta})
    report["candidates"] = picks

    stop = None
    for model, short in MODELS:
        for p in picks:
            if stop:
                break
            if model != "eleven_v4" and p.get("v4_ok"):
                continue
            if model == "eleven_v4":
                settings = V4_SETTINGS
                body = {"inputs": [{"text": SCRIPT, "voice_id": p["voice_id"]}], "model_id": model, "settings": settings}
                st, audio = call("POST", "/v1/text-to-dialogue", key, body=body, query={"output_format": "mp3_44100_128"}, want_json=False)
                if st == 422 or st == 400:  # settings this model does not take: one retry with its defaults
                    settings = None
                    body.pop("settings")
                    st, audio = call("POST", "/v1/text-to-dialogue", key, body=body, query={"output_format": "mp3_44100_128"}, want_json=False)
            else:
                settings = V2_SETTINGS
                body = {"text": SCRIPT, "model_id": model, "voice_settings": settings}
                st, audio = call("POST", f"/v1/text-to-speech/{p['voice_id']}", key, body=body,
                                 query={"output_format": "mp3_44100_128"}, want_json=False)
            name = f"elevenlabs-{short}-{slug(p['name'].split(' - ')[0])}-{p['accent']}-{p['gender']}.mp3"
            row = {"file": name, "voice": p["name"], "voice_id": p["voice_id"], "source": p["source"], "model": model,
                   "settings": settings, "http": st}
            if st == 200 and isinstance(audio, bytes) and len(audio) > 10000:
                (OUT / name).write_bytes(audio)
                row["bytes"] = len(audio)
                p["v4_ok"] = p.get("v4_ok") or model == "eleven_v4"
                print(f"ok   {name} {len(audio)} bytes")
            else:
                row["detail"] = detail(audio)
                print(f"FAIL {name} HTTP {st} {row['detail']}")
                if "quota" in row["detail"].lower() or "invalid_api_key" in row["detail"]:
                    stop = f"HTTP {st} {row['detail']}"
            report["renders"].append(row)
    if stop:
        report["stopped"] = stop
        print("ELEVENLABS stopped:", stop)
    (OUT / "manifest.json").write_text(json.dumps(report, indent=2))
    made = sum(1 for r in report["renders"] if r.get("bytes"))
    print(f"rendered {made} of {len(report['renders'])}")
    return 0 if made else 1


if __name__ == "__main__":
    sys.exit(main())
