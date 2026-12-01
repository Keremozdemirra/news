"""Public numbers of news channels' recent uploads, for the voiced brief's quality-bar comparison: title, length, views, age.
YouTube Data API v3, read-only key YT_API_KEY from the environment (a GitHub secret); never printed or written. Writes
yt-benchmark/channels.json. channels.list, playlistItems.list and videos.list cost 1 quota unit a call."""
import json
import os
import re
import sys
import urllib.parse
import urllib.request
from pathlib import Path

HANDLES = [h for h in (os.environ.get("HANDLES") or "Reuters TheEconomist markets BBCNews SkyNews").split() if re.fullmatch(r"[A-Za-z0-9_.-]{2,40}", h)]
API = "https://www.googleapis.com/youtube/v3/"


def get(path, **q):
    q["key"] = os.environ["YT_API_KEY"]
    try:
        with urllib.request.urlopen(API + path + "?" + urllib.parse.urlencode(q), timeout=30) as r:
            return json.loads(r.read())
    except urllib.error.HTTPError as e:  # the status only: the URL carries the key
        raise SystemExit(f"{path}: HTTP {e.code}") from None


def seconds(iso):
    m = re.fullmatch(r"PT(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?", iso or "")
    return sum(int(x or 0) * k for x, k in zip(m.groups(), (3600, 60, 1))) if m else 0


def main():
    if not os.environ.get("YT_API_KEY"):
        print("YT_API_KEY missing")
        return 1
    out = []
    for h in HANDLES:
        ch = (get("channels", part="snippet,statistics,contentDetails", forHandle=h).get("items") or [None])[0]
        if not ch:
            continue
        ids = [i["contentDetails"]["videoId"] for i in get("playlistItems", part="contentDetails", maxResults=30,
               playlistId=ch["contentDetails"]["relatedPlaylists"]["uploads"]).get("items", [])]
        vids = get("videos", part="snippet,statistics,contentDetails", id=",".join(ids)).get("items", [])
        rows = [{"title": v["snippet"]["title"], "published": v["snippet"]["publishedAt"], "seconds": seconds(v["contentDetails"]["duration"]),
                 "views": int(v["statistics"].get("viewCount", 0)), "likes": int(v["statistics"].get("likeCount", 0))} for v in vids]
        out.append({"handle": h, "title": ch["snippet"]["title"], "subscribers": ch["statistics"].get("subscriberCount"),
                    "videos": ch["statistics"].get("videoCount"), "recent": rows})
        print(h, len(rows), "recent uploads")
    Path("yt-benchmark").mkdir(exist_ok=True)
    Path("yt-benchmark/channels.json").write_text(json.dumps(out, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
