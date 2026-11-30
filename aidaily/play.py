"""The /play/ hub and the games under it.

Each game is a static folder in games/<slug>/ with its own index.html. Adding a finished game is one line in GAMES
below (set live=True once games/<slug>/ is on main); a line with live=False shows as "Coming soon" and copies nothing.
A game with a build_data.py gets its puzzle from that script at site build: it writes assets/data/today.json into the
built copy, and when it fails (no network, upstream down) the committed copy of the last puzzle is served instead.
The first puzzle published for a UTC day is kept by every later build of that day (same_day_same_puzzle).
What each day dealt is kept in /play/history.json, read back from the live site by the next build, so a word, a pair
or a category does not come back inside its window (WINDOW).
Yesterday's puzzle, still on the live site when the first build of a day runs, is filed in /play/archive.json and gets
a page of its own under /play/archive/<date>/: the answers and their sources, never the current day's.
"""
import base64
import datetime as dt
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

from . import site as S

GAMES_DIR = Path(__file__).resolve().parent.parent / "games"
# slug, title, one line, live
GAMES = [
    ("topfloor", "Topfloor", "Seven questions. The rarer your answer, the higher the lift goes.", True),
    ("tickerflip", "Tickerflip", "One word from today's news. Six guesses.", True),
    ("face-the-figure", "Face the Figure", "Higher or lower? Each figure meets the next.", True),
]
# "frames" and "png" are the lossless renders and older frame sets under a game's art/: sources, never served
SKIP = shutil.ignore_patterns(".cache", "__pycache__", "*.py", "DESIGN.md", "lockup.html", "extras.json", ".DS_Store", "frames", "png")


def live():
    return [g for g in GAMES if g[3] and (GAMES_DIR / g[0] / "index.html").exists()]


def same_day_same_puzzle(fresh, live, today):
    """True when the puzzle already on the site is today's and has the shape this code writes (fresh: any puzzle
    in the current format, the committed one will do).

    The site is rebuilt many times a day and the queue grows between builds, so a fresh build would deal another word
    and another chain at noon than at nine. The first puzzle published for a UTC day stays for that day. A change of
    format (another version, another set of fields) is the one thing that replaces it."""
    return (isinstance(live, dict) and isinstance(fresh, dict) and live.get("date") == today
            and live.get("v") == fresh.get("v") and set(live) == set(fresh))


def published_today(slug, fresh_path):
    """The text of the puzzle the live site serves for this game, when it must be kept; None to publish the fresh one."""
    if os.environ.get("PLAY_REDEAL") in ("1", slug):          # a deliberate new deal, by hand
        return None
    try:
        import datetime as dt, json, urllib.request
        fresh = json.loads(Path(fresh_path).read_text())
        req = urllib.request.Request(f"{S.SITE}/play/{slug}/assets/data/today.json", headers={"User-Agent": "BoardreadSiteBuild/1", "Cache-Control": "no-cache"})
        with urllib.request.urlopen(req, timeout=20) as f:
            text = f.read().decode("utf-8")
        today = dt.datetime.now(dt.timezone.utc).date().isoformat()
        LIVE[slug] = json.loads(text)                   # the archive files it once its day is over
        return text if same_day_same_puzzle(fresh, LIVE[slug], today) else None
    except Exception as e:          # first day, site unreachable, not JSON: the fresh puzzle is the day's puzzle
        print(f"play: {slug} live puzzle not read ({type(e).__name__}), publishing the fresh one")
        return None


# days before a puzzle may come back: a Topfloor category, a Tickerflip word, a Face the Figure pair
WINDOW = {"topfloor": 30, "tickerflip": 90, "face-the-figure": 60}
KEEP_DAYS = 120


def read_history():
    """{slug: {day: [keys]}} as the live site has it."""
    return {k: v for k, v in read_state("history.json").items() if isinstance(v, dict)}


def avoid_of(history, slug, today):
    """{key: the last day it was dealt} for the days inside the game's window, today left out."""
    first = (dt.date.fromisoformat(today) - dt.timedelta(days=WINDOW.get(slug, 30))).isoformat()
    out = {}
    for day, keys in sorted(history.get(slug, {}).items()):
        if first <= day < today:
            out.update({k: day for k in keys})
    return out


def record(history, slug, puzzle_path):
    """Write the keys of the puzzle just published into the history, under the puzzle's own date."""
    try:
        day = json.loads(Path(puzzle_path).read_text())["date"]
        r = subprocess.run([sys.executable, str(GAMES_DIR / slug / "build_data.py"), "--keys", str(puzzle_path)], capture_output=True, text=True, timeout=60)
        keys = json.loads(r.stdout)
    except Exception as e:      # noqa: BLE001  a day missing from the history costs one possible repeat, not the build
        print(f"play: {slug} not written to the history ({type(e).__name__})")
        return
    days = history.setdefault(slug, {})
    days[day] = keys
    for old in sorted(days)[:-KEEP_DAYS]:
        del days[old]


LIVE = {}       # slug -> the puzzle the live site served when this build looked


def read_state(name):
    """A JSON file of /play/ as the live site has it; the committed games/<name> when the site cannot be read."""
    if os.environ.get("DESK_SITE_OFFLINE") != "1":
        import urllib.request
        why = "not a dictionary"
        for _ in range(3):
            try:
                req = urllib.request.Request(f"{S.SITE}/play/{name}", headers={"User-Agent": "BoardreadSiteBuild/1", "Cache-Control": "no-cache"})
                with urllib.request.urlopen(req, timeout=20) as f:
                    h = json.loads(f.read().decode("utf-8"))
                if isinstance(h, dict):
                    return h
            except Exception as e:      # noqa: BLE001
                why = type(e).__name__
        print(f"play: live {name} not read ({why}), starting from the committed one")
    try:
        return json.loads((GAMES_DIR / name).read_text())
    except (OSError, ValueError):
        return {}


MONEY = {"usd": "$", "eur": "€", "gbp": "£"}


def figure_text(f):
    """A Face the Figure value as the game prints it: $4.70 bn, 42,000 people, 1858, 2.9%."""
    v, k = f.get("value", 0), f.get("kind")
    if k == "founded":
        return str(int(v))
    if k == "pct":
        return f"{v:g}%"
    if k == "people":
        return f"{int(v):,} people"
    for size, unit in ((1e12, "tn"), (1e9, "bn"), (1e6, "m")):
        if v >= size:
            return f"{MONEY.get(k, '')}{v / size:.2f} {unit}"
    return f"{MONEY.get(k, '')}{int(v):,}"


def archive_entry(slug, puzzle):
    """What a finished day's page says about one game: the answers and where each came from. None when the file is
    not a puzzle of that game."""
    try:
        if slug == "tickerflip":
            return {"no": puzzle["no"], "word": base64.b64decode(puzzle["a"]).decode()[::-1].upper(), "clue": puzzle.get("clue", ""),
                    "articles": [{"h": a["h"], "src": a.get("src", ""), "url": a["url"]} for a in puzzle.get("articles", [])]}
        if slug == "topfloor":
            return {"no": puzzle["no"], "prompts": [{"text": p["text"], "n": p.get("n", 0), "easy": p.get("easy", [])[:2], "rare": p.get("rare", [])[:2],
                                                     "src": p.get("src", "")} for p in puzzle["prompts"]]}
        if slug == "face-the-figure":
            side = lambda f: {"s": f["subject"], "v": figure_text(f), "claim": f.get("claim", ""), "src": f["src"]["name"], "url": f["src"]["url"]}
            return {"no": puzzle["no"], "rounds": [{"what": r.get("what", ""), "a": side(r["a"]), "b": side(r["b"]), "answer": r["answer"]} for r in puzzle["rounds"]]}
    except (KeyError, TypeError, ValueError):
        pass
    return None


def file_past_days(archive, today):
    """Add every live puzzle whose day is over to the archive; returns the archive. Today's answers never go in."""
    days = archive.setdefault("days", {})
    for slug, puzzle in LIVE.items():
        day = puzzle.get("date") if isinstance(puzzle, dict) else None
        if day and day < today and slug not in days.get(day, {}):
            entry = archive_entry(slug, puzzle)
            if entry:
                days.setdefault(day, {})[slug] = entry
    return archive


def day_title(day):
    d = dt.date.fromisoformat(day)
    return f"{d:%A}, {d.day} {d:%B %Y}"


def archive_day_body(day, games):
    """One finished day as plain text: each game's answers and sources."""
    E, parts = S.E, []
    t = games.get("topfloor")
    if t:
        rows = []
        for p in t["prompts"]:
            src = p.get("src", "")
            where = (f' <a href="https://www.wikidata.org/wiki/{E(src.split(":", 1)[1])}" rel="noopener">Wikidata</a>' if src.startswith("wikidata:")
                     else " Boardread's articles of the day" if src == "boardread" else "")
            eg = (f' Best known: {E(", ".join(p["easy"]))}.' if p.get("easy") else "") + (f' Among the rarest: {E(", ".join(p["rare"]))}.' if p.get("rare") else "")
            rows.append(f'<li><b>{E(p["text"])}</b>. {p["n"]:,} answers on file.{eg} Source:{where or " the answer list"}.</li>')
        parts.append(f'<h2>Topfloor No. {t["no"]}</h2><p>Seven questions; the rarer the answer, the higher the lift went.</p><ol>{"".join(rows)}</ol>')
    w = games.get("tickerflip")
    if w:
        arts = "".join(f'<li><a href="{E(a["url"])}">{E(a["h"])}</a>{" (" + E(a["src"]) + ")" if a.get("src") else ""}</li>' for a in w["articles"])
        parts.append(f'<h2>Tickerflip No. {w["no"]}</h2><p>The word was <b>{E(w["word"])}</b>, {E(w.get("clue") or "a word from the news")}.</p>'
                     + (f'<p>It came from:</p><ul>{arts}</ul>' if arts else ""))
    f = games.get("face-the-figure")
    if f:
        def side(x):
            return f'{E(x["s"])}: <b>{E(x["v"])}</b> (<a href="{E(x["url"])}" rel="noopener">{E(x["src"])}</a>)'
        rows = "".join(f'<li>{E(r["what"])}. {side(r["a"])}; {side(r["b"])}. {E(r["b"]["s"])} was {E(r["answer"])}.</li>' for r in f["rounds"])
        parts.append(f'<h2>Face the Figure No. {f["no"]}</h2><p>Each figure against the next: higher or lower.</p><ol>{rows}</ol>')
    return (S.pagehead(f"Puzzles of {day_title(day)}", "The answers and where they came from.")
            + f'<div class="prose">{"".join(parts)}<p><a href="{S.BASE}/play/archive/">All past puzzles</a> · <a href="{S.BASE}/play/">Play today\'s</a></p></div>')


def archive_index_body(days):
    """Every finished day, newest first."""
    rows = []
    for day in sorted(days, reverse=True):
        g = days[day]
        bits = [f'Tickerflip: {S.E(g["tickerflip"]["word"])}' if "tickerflip" in g else "", "Topfloor" if "topfloor" in g else "", "Face the Figure" if "face-the-figure" in g else ""]
        rows.append(f'<li><a href="{S.BASE}/play/archive/{day}/">{day_title(day)}</a> <span class="when">{" · ".join(b for b in bits if b)}</span></li>')
    body = f'<ul>{"".join(rows)}</ul>' if rows else "<p>A day's answers and sources appear here once the day is over. The first page comes after today's puzzles close at midnight UTC.</p>"
    return S.pagehead("Past puzzles", "The answers and sources of every finished day, newest first.") + f'<div class="prose days">{body}</div>'


def build_archive(out, sm, today):
    """Write /play/archive.json, the index and one page per finished day; returns the number of days."""
    archive = file_past_days(read_state("archive.json"), today)
    days = {d: g for d, g in archive.get("days", {}).items() if d < today and g}
    (out / "play" / "archive.json").write_text(json.dumps({"v": 1, "days": days}, ensure_ascii=False, separators=(",", ":")))
    S.put(out, "/play/archive/", S.page("Past puzzles · boardread.", archive_index_body(days), "Answers and sources of Boardread's past daily puzzles.",
                                        "/play/archive/", active="play", styles=("views", "play")))
    sm.append((S.SITE + "/play/archive/", f"{max(days)}T23:59:59Z" if days else None))
    for day, games in days.items():
        S.put(out, f"/play/archive/{day}/", S.page(f"Puzzles of {day_title(day)} · boardread.", archive_day_body(day, games),
                                                   f"Answers and sources of Boardread's puzzles of {day_title(day)}.", f"/play/archive/{day}/",
                                                   active="play", styles=("views", "play")))
        sm.append((f"{S.SITE}/play/archive/{day}/", f"{day}T23:59:59Z"))
    return len(days)


def copy_games(out):
    """Copy every live game to /play/<slug>/ and refresh its daily puzzle; returns the slugs copied."""
    done = []
    history = read_history()
    today = dt.datetime.now(dt.timezone.utc).date().isoformat()
    for slug, _, _, _ in live():
        dest = out / "play" / slug
        shutil.copytree(GAMES_DIR / slug, dest, ignore=SKIP)
        script = GAMES_DIR / slug / "build_data.py"
        if script.exists() and os.environ.get("DESK_SITE_OFFLINE") != "1":
            today_json = dest / "assets" / "data" / "today.json"
            kept = published_today(slug, today_json)       # the committed copy shows the format this code writes
            if kept is not None:
                today_json.write_text(kept)                 # today's puzzle is already out: no new deal, no upstream calls
            else:
                tmp, avoid = dest / "assets" / "data" / "today.new.json", dest / "assets" / "data" / "avoid.json"
                avoid.write_text(json.dumps(avoid_of(history, slug, today)))
                try:
                    r = subprocess.run([sys.executable, str(script), "--out", str(tmp), "--avoid", str(avoid)], capture_output=True, text=True, timeout=240)
                    ok, why = r.returncode == 0 and tmp.exists(), (r.stderr or r.stdout).strip()[-200:]
                except subprocess.TimeoutExpired:           # a slow upstream must not take the whole site build down
                    ok, why = False, "the puzzle script ran over 240 s"
                if ok:
                    tmp.replace(today_json)
                else:
                    tmp.unlink(missing_ok=True)
                    print(f"play: {slug} puzzle not refreshed, serving the committed one: {why}")
                avoid.unlink(missing_ok=True)
            record(history, slug, today_json)
        dated_share(slug, dest)
        secure(dest / "index.html")
        done.append(slug)
    (out / "play" / "history.json").write_text(json.dumps(history, ensure_ascii=False, separators=(",", ":")))
    return done


def secure(page):
    """The site's Content-Security-Policy and referrer policy in a game page's head, as on every other page."""
    html = page.read_text()
    if "Content-Security-Policy" not in html:
        page.write_text(html.replace('<meta charset="utf-8">', '<meta charset="utf-8">\n' + S.SECURITY_META, 1))


SHARE_FONT = GAMES_DIR / "_fonts" / "LibreFranklin-600.ttf"


def dated_share(slug, dest):
    """Draw the puzzle's number and date on the game's share image, and point the page's preview tags at a URL that
    changes with the day, so X, WhatsApp and Telegram fetch the new picture. Build-time only: Pillow is imported here
    and nowhere else; without it the committed, undated card is served as it is. Returns True when the date was drawn."""
    card, page = dest / "assets" / "share.jpg", dest / "index.html"
    try:
        puzzle = json.loads((dest / "assets" / "data" / "today.json").read_text())
        when = dt.date.fromisoformat(puzzle["date"])
        from PIL import Image, ImageDraw, ImageFont
        im = Image.open(card).convert("RGB")
        if im.size != (1200, 630):
            return False
        font, draw, x = ImageFont.truetype(str(SHARE_FONT), 20), ImageDraw.Draw(im), 72.0
        for ch in f"No. {puzzle['no']} · {when:%a} {when.day} {when:%b %Y}".upper():      # set letter by letter: tracked caps, as on the card
            draw.text((x, 504), ch, font=font, fill=(90, 90, 90))
            x += font.getlength(ch) + 2.4
        im.save(card, "JPEG", quality=90, optimize=True)
    except Exception as e:  # noqa: BLE001  a share image without a date is still a share image
        print(f"play: {slug} share image left undated ({type(e).__name__})")
        return False
    html = page.read_text()
    page.write_text(html.replace("/assets/share.jpg\"", f"/assets/share.jpg?d={puzzle['date']}\""))
    return True


def hub_body():
    """The games as three entries in the site's own type: a rule, the name, one line, and where to go."""
    rows = []
    for slug, title, blurb, is_live in GAMES:
        if is_live and (GAMES_DIR / slug / "index.html").exists():
            rows.append(f'<li><a class="game" data-game="{slug}" href="{S.BASE}/play/{slug}/"><span class="gt" data-name>{S.E(title)}</span>'
                        f'<span class="gd">{S.E(blurb)}</span><span class="gm" data-state data-todo="Play today">Play today</span></a></li>')
        else:
            rows.append(f'<li><div class="game soon"><span class="gt">{S.E(title)}</span><span class="gm">Coming soon</span></div></li>')
    # Done, the day streak and the next game are filled in by assets/play.js from this device's own record (br:play)
    return (S.pagehead("Play", "A new puzzle every day.")
            + f'<p class="playline" data-play-line hidden></p><ul class="games">{"".join(rows)}</ul>'
            + f'<p class="playmore"><a href="{S.BASE}/play/archive/">Past puzzles and their answers</a></p>'
            + f'<script defer src="{S.BASE}/assets/play.js?v={S.ASSET_V}"></script>')


def build(out, shown, sm):
    """Called by sitepages.build once 'play' is in SHIPPED."""
    latest = S.iso(shown[0]["published"]) if shown else None
    S.put(out, "/play/", S.page("Play · boardread.", hub_body(), "Daily puzzles from Boardread.", "/play/",
                                active="play", styles=("views", "play")))
    sm.append((S.SITE + "/play/", latest))
    for slug in copy_games(out):
        sm.append((f"{S.SITE}/play/{slug}/", latest))
    build_archive(out, sm, dt.datetime.now(dt.timezone.utc).date().isoformat())
    # the end screens link to the article that leads the day: one small file, rewritten with every build
    top = (S.by_score(S.window(shown)) or shown)[:1]
    if top:
        (out / "play" / "top.json").write_text(json.dumps({"h": top[0]["headlines"][0], "url": S.href(top[0])}, ensure_ascii=False))
