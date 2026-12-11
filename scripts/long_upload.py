"""Upload one long BoardRead video with the Shorts credential (youtube.upload only): videos.insert, resumable, the same
protocol as aidaily/shorts.upload, then thumbnails.set. python scripts/long_upload.py video.mp4 yt_meta.json thumbnail.jpg
Prints the video id; prints only error codes, never tokens."""
import json, os, sys, urllib.error, urllib.parse, urllib.request
from pathlib import Path

UPLOAD_URL = "https://www.googleapis.com/upload/youtube/v3/videos"
THUMB_URL = "https://www.googleapis.com/upload/youtube/v3/thumbnails/set"
TOKEN_URL = "https://oauth2.googleapis.com/token"


def http(method, url, headers=None, body=None, timeout=120):
    req = urllib.request.Request(url, data=body, method=method, headers=headers or {})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, dict(r.headers), r.read()
    except urllib.error.HTTPError as e:
        return e.code, dict(e.headers or {}), e.read()


def reason(raw):
    try:
        err = json.loads(raw).get("error", {})
        return (err.get("errors") or [{}])[0].get("reason") or err.get("message", "")[:200]
    except (ValueError, AttributeError):
        return (raw or b"")[:200].decode(errors="replace")


def token():
    e = os.environ
    body = urllib.parse.urlencode({"client_id": e["YT_CLIENT_ID"], "client_secret": e["YT_CLIENT_SECRET"],
                                   "refresh_token": e["YT_REFRESH_TOKEN"], "grant_type": "refresh_token"}).encode()
    code, _, raw = http("POST", TOKEN_URL, {"Content-Type": "application/x-www-form-urlencoded"}, body)
    data = json.loads(raw or b"{}")
    if code != 200 or not data.get("access_token"):
        sys.exit(f"token refresh refused ({code}): {data.get('error', '?')}")
    return data["access_token"]


def header(h, name):
    return next((v for k, v in h.items() if k.lower() == name.lower()), None)


def upload(path, meta, tok, tries=4):
    data = Path(path).read_bytes(); size = len(data); auth = {"Authorization": f"Bearer {tok}"}
    qs = urllib.parse.urlencode({"uploadType": "resumable", "part": "snippet,status"})
    code, h, raw = http("POST", f"{UPLOAD_URL}?{qs}", {**auth, "Content-Type": "application/json; charset=UTF-8",
                        "X-Upload-Content-Length": str(size), "X-Upload-Content-Type": "video/mp4"}, json.dumps(meta).encode())
    session = header(h, "Location")
    if code != 200 or not session:
        sys.exit(f"upload session refused ({code}): {reason(raw)}")
    start = 0
    for _ in range(tries):
        chunk = data[start:]; hd = {**auth, "Content-Type": "video/mp4", "Content-Length": str(len(chunk))}
        if start:
            hd["Content-Range"] = f"bytes {start}-{size - 1}/{size}"
        try:
            code, h, raw = http("PUT", session, hd, chunk, timeout=1800)
        except (urllib.error.URLError, OSError):
            code, h, raw = 0, {}, b""
        if code in (200, 201):
            return json.loads(raw)["id"]
        if code and code < 500 and code != 308:
            sys.exit(f"upload refused ({code}): {reason(raw)}")
        code, h, raw = http("PUT", session, {**auth, "Content-Length": "0", "Content-Range": f"bytes */{size}"}, b"")
        if code in (200, 201):
            return json.loads(raw)["id"]
        rng = header(h, "Range"); start = int(rng.rsplit("-", 1)[1]) + 1 if code == 308 and rng else 0
    sys.exit("upload did not finish after retries")


if __name__ == "__main__":
    video, meta, thumb = sys.argv[1:4]
    tok = token(); vid = os.environ.get("THUMB_ONLY") or upload(video, json.load(open(meta)), tok)
    print("video id", vid, flush=True)
    code, _, raw = http("POST", f"{THUMB_URL}?videoId={vid}", {"Authorization": f"Bearer {tok}", "Content-Type": "image/jpeg"},
                        Path(thumb).read_bytes())
    print("thumbnail", code, "" if code == 200 else (raw or b"")[:2000].decode(errors="replace"))  # the API error body: reason, message, domain; no tokens
