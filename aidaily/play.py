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
import re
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
SKIP = shutil.ignore_patterns(".cache", "__pycache__", "*.py", "DESIGN.md", "lockup.html", "extras.json", "examples.json", ".DS_Store", "frames", "png")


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
SHOWN = {}      # set by build(): "ids" and "heads" of the articles that have a page on the site; empty means not known
BEHIND = {}     # slug -> the date of the puzzle this build serves, for a game with no puzzle for today
# what a game's puzzle script learned upstream, handed from one build to the next through the site (CI keeps no cache)
CARRY = {"face-the-figure": "lookups.json"}


def renamed(x):
    """A kept puzzle or archive entry in the name the site carries now. The owner made it BoardRead on 1 Dec 2026; a
    puzzle stays the whole day and a finished one for months, so the files of before said Boardread on the page."""
    if isinstance(x, str):
        return x.replace("Boardread", "BoardRead")
    if isinstance(x, list):
        return [renamed(v) for v in x]
    return {k: renamed(v) for k, v in x.items()} if isinstance(x, dict) else x


def on_site(url):
    """True when an article address of ours leads to a page this build writes (or when the build does not know)."""
    m = re.search(r"/s/([\w-]+)/?$", url or "")
    return "ids" not in SHOWN or bool(m and m.group(1) in SHOWN["ids"])


def tidy(slug, puzzle, past=False):
    """A puzzle the site already published, as it may stay up: renamed, and without any article that has no page now
    (held back, withdrawn, taken down). None when today's cannot stand without that article and must be dealt again;
    a finished day (past) is never dealt again, it only loses the links.

    Tickerflip's extra words keep their place when their article goes: a player's finished extras are stored by number."""
    p = renamed(puzzle)
    if "ids" not in SHOWN or not isinstance(p, dict):
        return p
    heads = SHOWN["heads"]
    if slug == "tickerflip":
        arts = [a for a in p.get("articles", []) if on_site(a.get("url"))]
        if p.get("articles") and not arts and not past:
            return None
        p["articles"] = arts
        p["more"] = [dict(m, articles=[a for a in m.get("articles", []) if on_site(a.get("url"))]) for m in p.get("more", [])]
    elif slug == "face-the-figure":
        gone = lambda f: isinstance(f, dict) and f.get("src", {}).get("name") == "BoardRead" and f.get("headline") not in heads
        if not past and any(gone(r.get(s)) for r in p.get("rounds", []) for s in ("a", "b")):
            return None
        if not past and "pool" in p:
            p["pool"] = [f for f in p["pool"] if not gone(f)]
    elif slug == "topfloor" and not past:
        for q in p.get("prompts", []):
            if q.get("src") == "boardread":
                q["entries"] = [e for e in q.get("entries", []) if len(e) < 6 or e[5] in heads]
                names = {e[0] for e in q["entries"]}
                q.update(n=len(q["entries"]), rare=[x for x in q.get("rare", []) if x in names], easy=[x for x in q.get("easy", []) if x in names])
    return p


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
                     else " BoardRead's articles of the day" if src == "boardread" else "")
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
            + f'<div class="prose">{"".join(parts)}<p class="playfoot"><a href="{S.BASE}/play/archive/">All past puzzles</a> · <a href="{S.BASE}/play/">Play today\'s</a></p></div>')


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
    days = renamed({d: g for d, g in archive.get("days", {}).items() if d < today and g})
    for g in days.values():      # an article taken off the site since is not linked from a finished day either
        if isinstance(g.get("tickerflip"), dict):
            g["tickerflip"]["articles"] = [a for a in g["tickerflip"].get("articles", []) if on_site(a.get("url"))]
    (out / "play" / "archive.json").write_text(json.dumps({"v": 1, "days": days}, ensure_ascii=False, separators=(",", ":")))
    S.put(out, "/play/archive/", S.page("Past puzzles · BoardRead", archive_index_body(days), "Answers and sources of BoardRead's past daily puzzles.",
                                        "/play/archive/", active="play", styles=("views", "play")))
    sm.append((S.SITE + "/play/archive/", f"{max(days)}T23:59:59Z" if days else None))
    for day, games in days.items():
        S.put(out, f"/play/archive/{day}/", S.page(f"Puzzles of {day_title(day)} · BoardRead", archive_day_body(day, games),
                                                   f"Answers and sources of BoardRead's puzzles of {day_title(day)}.", f"/play/archive/{day}/",
                                                   active="play", styles=("views", "play")))
        sm.append((f"{S.SITE}/play/archive/{day}/", f"{day}T23:59:59Z"))
    return len(days)


CATCH_UP = 7        # days a finished puzzle stays playable: yesterday and the six before it


def keep_days(out, today):
    """Keep each game's last CATCH_UP finished puzzles playable at /play/<slug>/assets/data/days/<date>.json (the games
    load one with ?day=). The files are carried from build to build by reading them back from the live site, listed in
    /play/days.json; the puzzle the live site still serves from a finished day joins them. Returns {slug: [dates]}."""
    first = (dt.date.fromisoformat(today) - dt.timedelta(days=CATCH_UP)).isoformat()
    listed, kept = read_state("days.json"), {}
    for slug, _, _, _ in live():
        folder = out / "play" / slug / "assets" / "data" / "days"
        have = {}
        live_one = LIVE.get(slug)
        if isinstance(live_one, dict) and first <= str(live_one.get("date", "")) < today:
            have[live_one["date"]] = json.dumps(tidy(slug, live_one, past=True), ensure_ascii=False, separators=(",", ":"))
        for day in listed.get(slug, []) if isinstance(listed.get(slug), list) else []:
            if not (isinstance(day, str) and first <= day < today) or day in have:
                continue
            try:
                import urllib.request
                req = urllib.request.Request(f"{S.SITE}/play/{slug}/assets/data/days/{day}.json", headers={"User-Agent": "BoardreadSiteBuild/1"})
                with urllib.request.urlopen(req, timeout=20) as f:
                    text = f.read().decode("utf-8")
                if json.loads(text).get("date") == day:
                    have[day] = json.dumps(tidy(slug, json.loads(text), past=True), ensure_ascii=False, separators=(",", ":"))
            except Exception as e:      # noqa: BLE001  a day that cannot be carried over is dropped, the build goes on
                print(f"play: {slug} catch-up day {day} not carried over ({type(e).__name__})")
        if have:
            folder.mkdir(parents=True, exist_ok=True)
            for day, text in have.items():
                (folder / f"{day}.json").write_text(text)
        kept[slug] = sorted(have, reverse=True)
    (out / "play" / "days.json").write_text(json.dumps(kept, separators=(",", ":")))
    return kept


def catch_up_body(kept):
    """The last week's puzzles, a row per day with a link per game."""
    names = {slug: title for slug, title, _, _ in GAMES}
    rows = []
    for day in sorted({d for days in kept.values() for d in days}, reverse=True):
        links = " · ".join(f'<a href="{S.BASE}/play/{slug}/?day={day}">{S.E(names[slug])}</a>' for slug in names if day in kept.get(slug, []))
        rows.append(f'<li><b>{day_title(day)}</b><br>{links}</li>')
    body = (f'<ul class="playdays">{"".join(rows)}</ul>' if rows
            else "<p>A day's puzzles can be played here for a week after the day is over. The first ones appear after today's close at midnight UTC.</p>")
    return (S.pagehead("Catch up", "Missed a day? The last seven days of puzzles, free to play.")
            + f'<div class="prose"><p>A catch-up play counts for your statistics in each game. It does not count for a streak.</p>{body}'
              f'<p class="playfoot"><a href="{S.BASE}/play/archive/">Answers of past days</a> · <a href="{S.BASE}/play/">Play today\'s</a></p></div>')


TEASER = 1200       # the teaser picture is a square: Telegram, Threads and Bluesky all show a square whole
LINE = {"topfloor": "Seven questions. The rarer your answer, the higher the lift goes.", "tickerflip": "One word from today's news. Six guesses.",
        "face-the-figure": "Higher or lower? Each figure meets the next."}
FTF_KIND = {"usd": "Annual revenue · USD", "eur": "Annual revenue · EUR", "gbp": "Annual revenue · GBP", "people": "People", "founded": "Year founded"}


def can_draw():
    """Pillow and the share font are both here, so this build draws the teasers and dates the share images. The brief
    asks before it shows a teaser, since it is built without knowing whether the games' copy has drawn one yet."""
    import importlib.util
    return importlib.util.find_spec("PIL") is not None and SHARE_FONT.exists()


def teaser(slug, dest):
    """Draw the day's teaser for the games post: what the game's first screen shows anyone who opens it, and nothing
    else. Tickerflip: the empty board, as many letters wide as the word. Face the Figure: the first pair, the first
    figure open and the second sealed. Topfloor: the first question. Build-time only, with Pillow, like dated_share;
    without Pillow or the font there is no teaser and the games post falls back to its plain form. True when drawn."""
    try:
        puzzle = json.loads((dest / "assets" / "data" / "today.json").read_text())
        when = dt.date.fromisoformat(puzzle["date"])
        from PIL import Image, ImageDraw, ImageFont
        from . import templates as T
        W, M = TEASER, 96
        rgb = lambda h: tuple(int(h[i:i + 2], 16) for i in (1, 3, 5))  # noqa: E731
        # post design v3 (templates.py): the field, ink, one grey for secondary text, the hairline. The share font is the one
        # Franklin file Pillow has, so the title is set in it where the web cards use Newsreader.
        BG, INK, SOFT, RULE, EMPTY, ON_INK = rgb(T.FIELD), rgb(T.BLACK), rgb(T.GREY), rgb(T.LINE), rgb(T.GREY), (255, 255, 255)
        im = Image.new("RGB", (W, W), BG)
        d = ImageDraw.Draw(im)
        font = lambda size: ImageFont.truetype(str(SHARE_FONT), size)

        def caps(text, x, y, size=24, fill=SOFT, track=0.0):
            f = font(size)
            for ch in text:
                d.text((x, y), ch, font=f, fill=fill)
                x += f.getlength(ch) + track
            return x

        def wrap(text, f, width):
            lines, cur = [], ""
            for word in text.split():
                if cur and f.getlength(f"{cur} {word}") > width:
                    lines.append(cur); cur = word
                else:
                    cur = f"{cur} {word}".strip()
            return lines + [cur] if cur else lines

        def para(text, y, size, fill=INK, width=W - 2 * M, x=M, gap=1.14, most=4):
            f = font(size)
            for line in wrap(text, f, width)[:most]:
                d.text((x, y), line, font=f, fill=fill); y += int(size * gap)
            return y
        FOOT = W - 190          # the footer rule; nothing above it may reach it (Topfloor's ladder once ran through the line under it)
        title = next(t for s_, t, _, _ in GAMES if s_ == slug)
        d.rectangle([M, M, M + 218, M + 52], fill=INK)                  # the wordmark's tab
        d.text((M + 20, M + 8), "boardread.", font=font(30), fill=ON_INK)
        caps(f"No. {puzzle['no']} · {when:%a} {when.day} {when:%b %Y}", M + 246, M + 12)
        d.text((M, M + 88), title, font=font(92), fill=INK)
        d.line([(M, M + 216), (W - M, M + 216)], fill=INK, width=4)
        top = M + 276
        if slug == "tickerflip":
            n, rows, gap = int(puzzle["len"]), int(puzzle.get("tries", 6)), 14
            cell = min((W - 2 * M - gap * (n - 1)) // n, (W - top - 250 - gap * (rows - 1)) // rows)
            x0 = (W - (cell * n + gap * (n - 1))) // 2
            for r in range(rows):
                for c in range(n):
                    x, y = x0 + c * (cell + gap), top + r * (cell + gap)
                    d.rectangle([x, y, x + cell, y + cell], outline=EMPTY, width=3)
        elif slug == "face-the-figure":
            r = puzzle["rounds"][0]
            a, b = r["a"], r["b"]
            caps(FTF_KIND.get(r["kind"], r.get("what", "")), M, top)
            q = (f"Was {b['subject']} founded later or earlier than {a['subject']}?" if r["kind"] == "founded"
                 else f"Is {b['subject']} higher or lower than {a['subject']}?")
            y = para(q, top + 52, 64) + 56
            mid = W // 2
            d.line([(M, y), (W - M, y)], fill=INK, width=3)
            d.line([(mid, y), (mid, y + 300)], fill=RULE, width=2)
            for x, f_, sealed in ((M, a, False), (mid + 40, b, True)):
                para(f_["subject"], y + 36, 40, width=mid - M - 60, x=x, most=2)
                if sealed:
                    for k in range(0, 300, 24):          # a dashed box, the sealed figure
                        d.line([(x + k, y + 170), (x + min(k + 12, 300), y + 170)], fill=INK, width=3)
                        d.line([(x + k, y + 270), (x + min(k + 12, 300), y + 270)], fill=INK, width=3)
                    for k in range(0, 100, 24):
                        d.line([(x, y + 170 + k), (x, y + 170 + min(k + 12, 100))], fill=INK, width=3)
                        d.line([(x + 300, y + 170 + k), (x + 300, y + 170 + min(k + 12, 100))], fill=INK, width=3)
                    d.text((x + 132, y + 184), "?", font=font(64), fill=INK)
                else:
                    d.text((x, y + 176), figure_text(f_), font=font(72), fill=INK)
        elif slug == "topfloor":
            caps(f"Question 1 of {len(puzzle['prompts'])}", M, top)
            # the five floors an answer can reach, the rarest on top, as the game names them. The question, the answer box and the
            # ladder are measured against the room above the footer: the question shrinks, then the ladder's rows, until they fit
            tiers = [t["name"] for t in puzzle.get("tiers", [])][::-1][:5]
            room = FOOT - 28
            text_ = puzzle["prompts"][0]["text"]
            fit = None
            for size in (84, 76, 68, 60, 54, 48, 42):
                lines = wrap(text_, font(size), W - 2 * M)
                if len(lines) > 3 and size > 42:
                    continue
                for pitch in (58, 52, 46, 42):
                    qy = top + 52 + len(lines) * int(size * 1.14) + 40
                    end = qy + 120 + 40 + len(tiers) * pitch
                    if end <= room:
                        fit = (size, lines, pitch, qy)
                        break
                if fit:
                    break
            if not fit:  # an absurdly long question: the ladder goes, the question and the box stay
                size = 42
                lines = wrap(text_, font(size), W - 2 * M)[:4]
                fit = (size, lines, 0, top + 52 + len(lines) * int(size * 1.14) + 40)
            size, lines, pitch, qy = fit
            y = top + 52
            for line in lines:
                d.text((M, y), line, font=font(size), fill=INK)
                y += int(size * 1.14)
            d.rectangle([M, qy, W - M, qy + 120], outline=INK, width=4)
            y = qy + 120 + 40
            for k, name in enumerate(tiers if pitch else []):
                wide = (W - 2 * M) * (len(tiers) - k) // len(tiers)
                d.line([(M, y + 32), (M + wide, y + 32)], fill=INK if k == 0 else RULE, width=3)
                caps(name, M, y, size=22, fill=INK if k == 0 else SOFT)
                y += pitch
        else:
            return False
        d.line([(M, FOOT), (W - M, FOOT)], fill=RULE, width=2)
        para(LINE[slug], FOOT + 26, 30, fill=SOFT, most=2)
        caps(f"boardread.news/play/{slug}", M, W - M - 22, size=24, fill=INK)
        im.save(dest / "assets" / "teaser.jpg", "JPEG", quality=88, optimize=True)
        return True
    except Exception as e:  # noqa: BLE001  a day without a teaser is a day with the plain games post
        print(f"play: {slug} teaser not drawn ({type(e).__name__})")
        return False


def copy_games(out):
    """Copy every live game to /play/<slug>/ and refresh its daily puzzle; returns the slugs copied."""
    done = []
    BEHIND.clear()
    history = read_history()
    today = dt.datetime.now(dt.timezone.utc).date().isoformat()
    for slug, _, _, _ in live():
        dest = out / "play" / slug
        shutil.copytree(GAMES_DIR / slug, dest, ignore=SKIP)
        script = GAMES_DIR / slug / "build_data.py"
        if script.exists() and os.environ.get("DESK_SITE_OFFLINE") != "1":
            today_json = dest / "assets" / "data" / "today.json"
            committed = today_json.read_text()
            more = []
            if slug in CARRY:
                carry = dest / "assets" / "data" / CARRY[slug]
                carry.write_text(json.dumps(read_state(f"{slug}/assets/data/{CARRY[slug]}"), ensure_ascii=False, separators=(",", ":")))
                more = ["--lookups", str(carry)]
            kept = published_today(slug, today_json)       # the committed copy shows the format this code writes
            stands = tidy(slug, json.loads(kept)) if kept is not None else None
            if kept is not None and stands is None:
                print(f"play: {slug}: today's puzzle rests on an article that has no page any more, dealing a new one")
            if stands is not None:                          # today's puzzle is already out: no new deal, no upstream calls
                today_json.write_text(json.dumps(stands, ensure_ascii=False, separators=(",", ":")))
            else:
                tmp, avoid = dest / "assets" / "data" / "today.new.json", dest / "assets" / "data" / "avoid.json"
                avoid.write_text(json.dumps(avoid_of(history, slug, today)))
                shown = dest / "assets" / "data" / "shown.json"
                if "ids" in SHOWN:
                    shown.write_text(json.dumps(sorted(SHOWN["ids"])))
                    more += ["--shown", str(shown)]
                try:
                    r = subprocess.run([sys.executable, str(script), "--out", str(tmp), "--avoid", str(avoid), *more], capture_output=True, text=True, timeout=240)
                    ok, why = r.returncode == 0 and tmp.exists(), (r.stderr or r.stdout).strip()[-200:]
                except subprocess.TimeoutExpired:           # a slow upstream must not take the whole site build down
                    ok, why = False, "the puzzle script ran over 240 s"
                if ok:
                    tmp.replace(today_json)
                else:
                    tmp.unlink(missing_ok=True)
                    stale_puzzle(slug, today_json, committed, today, why)
                avoid.unlink(missing_ok=True)
                shown.unlink(missing_ok=True)
            record(history, slug, today_json)
        dated_share(slug, dest)
        secure(dest / "index.html")
        stamp(dest)
        teaser(slug, dest)
        done.append(slug)
    (out / "play" / "history.json").write_text(json.dumps(history, ensure_ascii=False, separators=(",", ":")))
    return done


def stamp(dest):
    """One version on every script and stylesheet address of a game, taken from their contents.

    The game's modules import each other by name and the host lets a browser keep each for ten minutes, so right after
    a deploy a reader could run the new game script against the old shared module: an import that is not there, and a
    page with no Play button. With the version in the address, a page gets all of one build or all of the next."""
    import hashlib
    files = sorted([*dest.glob("js/*.js"), *dest.glob("css/*.css")])
    v = hashlib.sha256(b"".join(f.read_bytes() for f in files)).hexdigest()[:10]
    for f in dest.glob("js/*.js"):
        f.write_text(re.sub(r'"(\./[\w.-]+\.js)"', rf'"\1?v={v}"', f.read_text()))
    page = dest / "index.html"
    page.write_text(re.sub(r'(src|href)="((?:js|css)/[\w.-]+\.(?:js|css))"', rf'\1="\2?v={v}"', page.read_text()))
    return v


def stale_puzzle(slug, today_json, committed, today, why):
    """No puzzle could be made for today: the page keeps the last one the site published (the committed one when there
    is none) and says whose day it is (again.js, behind()); the build log carries an error line, never a quiet note.

    Until 1 Dec 2026 this fell back to the committed puzzle with one log line, and Face the Figure served 27 November's
    for days without a word on the page."""
    last = LIVE.get(slug)
    try:
        if same_day_same_puzzle(json.loads(committed), last, last.get("date")):     # the live one, in this code's format
            today_json.write_text(json.dumps(tidy(slug, last, past=True), ensure_ascii=False, separators=(",", ":")))
    except (AttributeError, ValueError):
        pass
    try:
        served = json.loads(today_json.read_text()).get("date")
    except ValueError:
        served = None
    BEHIND[slug] = served
    print(f"::error title=No puzzle for today::play: {slug} has no puzzle for {today}; the page serves the one of {served} and says so. {why}")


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
        from . import templates as T
        im = Image.open(card).convert("RGB")
        if im.size != (1200, 630):
            return False
        font = ImageFont.truetype(str(SHARE_FONT), 24)
        # under the card's ink line, in the card's grey, plain case: the system has no tracked capitals
        ImageDraw.Draw(im).text((72, 502), f"No. {puzzle['no']} · {when:%a} {when.day} {when:%b %Y}", font=font,
                                fill=tuple(int(T.GREY[i:i + 2], 16) for i in (1, 3, 5)))
        im.save(card, "JPEG", quality=90, optimize=True)
    except Exception as e:  # noqa: BLE001  a share image without a date is still a share image
        print(f"play: {slug} share image left undated ({type(e).__name__})")
        return False
    html = page.read_text()
    page.write_text(html.replace("/assets/share.jpg\"", f"/assets/share.jpg?d={puzzle['date']}\""))
    return True


def todo(slug):
    """What a game's entry says before it is played: a game with no puzzle for today is not offered as today's."""
    return "Today's is not out yet" if slug in BEHIND else "Play today"


def hub_body():
    """The games as three entries in the site's own type: a rule, the name, one line, and where to go."""
    rows = []
    for slug, title, blurb, is_live in GAMES:
        if is_live and (GAMES_DIR / slug / "index.html").exists():
            rows.append(f'<li><a class="game" data-game="{slug}" href="{S.BASE}/play/{slug}/"><span class="gt" data-name>{S.E(title)}</span>'
                        f'<span class="gd">{S.E(blurb)}</span><span class="gm" data-state data-todo="{todo(slug)}">{todo(slug)}</span></a></li>')
        else:
            rows.append(f'<li><div class="game soon"><span class="gt">{S.E(title)}</span><span class="gm">Coming soon</span></div></li>')
    # Done, the day streak and the next game are filled in by assets/play.js from this device's own record (br:play)
    return (S.pagehead("Play", "A new puzzle every day.")
            + f'<p class="playline" data-play-line hidden></p><ul class="games">{"".join(rows)}</ul>'
            + f'<p class="playmore"><a href="{S.BASE}/quiz/">Today\'s quiz</a> · <a href="{S.BASE}/quiz/week/">The week quiz</a> · '
              f'<a href="{S.BASE}/play/catch-up/">Missed a day? Catch up on the last seven</a> · '
              f'<a href="{S.BASE}/play/archive/">Past puzzles and their answers</a></p>'
            + f'<script defer src="{S.BASE}/assets/play.js?v={S.ASSET_V}"></script>')


def game_share_html(slug):
    """The game's link-preview card (1200x630) in post design v3: the grey field, the wordmark's tab, the name and its line on
    the left, one picture of the game on the right standing on the ink line. The puzzle's number and date are drawn under the
    line later (dated_share) at 72,504, so the left column stays clear of that line. Never a word, figure or answer."""
    from . import templates as T
    fonts = S.ASSETS / "fonts"
    face = "".join(f"@font-face{{font-family:'Libre Franklin';font-weight:{w};src:url('file://{fonts / f'LibreFranklin-{w}.woff2'}') format('woff2')}}" for w in (400, 600, 800))
    face += (f"@font-face{{font-family:'Newsreader';font-weight:400 700;src:url('file://{fonts / 'Newsreader-var.woff2'}') format('woff2');"
             f"unicode-range:{T.NEWSREADER_RANGE}}}")
    title, blurb = next((t, b) for s_, t, b, _ in GAMES if s_ == slug)
    # the board in the system's own terms (no colour but a photo's, a logo's or a market move's): a right tile is ink, a
    # near one mid grey, a wrong or empty one an outline
    tile = {"g": T.BLACK, "a": "#8f8f8f", "x": "transparent", "r": "transparent"}
    if slug == "tickerflip":
        grid = ["xaxxg", "gxagx", "ggggg"]
        art = '<div class="art" style="left:728px;top:244px;display:grid;grid-template-columns:repeat(5,72px);gap:10px">' + "".join(
            f'<i style="height:72px;background:{tile[c]};box-shadow:inset 0 0 0 2px {T.BLACK if c == "g" else "#8f8f8f"}"></i>' for row in grid for c in row) + "</div>"
    elif slug == "face-the-figure":
        art = (f'<div class="art" style="left:728px;top:200px"><div class="serif" style="font-size:190px;font-weight:600;letter-spacing:-.03em;line-height:1">7'
               f'<span style="font-size:64px;color:{T.GREY};letter-spacing:-.02em">/8</span></div>'
               f'<div style="display:flex;gap:8px;margin-top:40px">' + "".join(
                   f'<i style="width:44px;height:44px;background:{tile["r" if i == 2 else "g"]};box-shadow:inset 0 0 0 2px {T.BLACK}"></i>' for i in range(8)) + "</div></div>")
    else:
        # the lift's tower in line: floors of windows up to the helipad, cut off by the ink line as the game's own is by its foot
        wins = "".join(f'<rect x="{x}" y="{y}" width="20" height="20"/>' for y in range(374, 640, 26) for x in (68, 96, 134, 162))
        art = (f'<svg class="art" style="left:790px;top:0;overflow:hidden" width="270" height="480" viewBox="-10 0 270 480" fill="none" '
               f'stroke="{T.BLACK}" stroke-width="2">'
               f'<line x1="168" y1="160" x2="168" y2="288"/><line x1="160" y1="178" x2="176" y2="178"/><line x1="160" y1="198" x2="176" y2="198"/>'
               f'<circle cx="86" cy="262" r="15"/><path d="M80 252v20M92 252v20M80 262h12" stroke-width="2"/>'
               f'<line x1="56" y1="288" x2="176" y2="288" stroke-width="4"/><path d="M78 288l10 24h60l10-24"/><rect x="90" y="312" width="68" height="24"/>'
               f'<rect x="76" y="336" width="96" height="24"/><rect x="58" y="360" width="132" height="280"/><line x1="124" y1="360" x2="124" y2="640"/>'
               f'<g stroke-width="1.5">{wins}</g>'
               f'<text x="0" y="388" fill="{T.BLACK}" stroke="none" font-size="22" font-weight="800" font-family="Libre Franklin">100</text>'
               f'<text x="-6" y="270" fill="{T.GREY}" stroke="none" font-size="20" font-family="Libre Franklin">Helipad</text></svg>')
    return f"""<!doctype html><meta charset="utf-8"><style>{face}
*{{box-sizing:border-box;margin:0}}body{{position:relative;width:{S.OG_W}px;height:{S.OG_H}px;background:{T.FIELD};color:{T.BLACK};font-family:{T.SANS};overflow:hidden}}
.tab{{position:absolute;left:72px;top:60px;height:44px;padding:0 18px;background:{T.BLACK};color:{T.WHITE};font:800 24px/44px {T.SANS};letter-spacing:{T.TRACK}}}
.serif{{font-family:{T.SERIF}}}
h1{{position:absolute;left:72px;top:136px;width:600px;font:600 {104 if len(title) < 12 else 96}px/1 {T.SERIF};letter-spacing:{T.HEAD_TRACK}}}
.l{{position:absolute;left:72px;top:{352 if slug == "face-the-figure" else 272}px;width:540px;font:500 34px/1.25 {T.SERIF};color:{T.GREY};letter-spacing:{T.HEAD_TRACK}}}
.ln{{position:absolute;left:0;right:0;top:480px;height:3px;background:{T.BLACK}}}
.u{{position:absolute;left:72px;top:548px;font:600 24px/1 {T.SANS};color:{T.GREY}}}.art{{position:absolute}}</style>
<body><div class="tab">boardread.</div><h1>{S.E(title)}</h1><p class="l">{T.t(blurb)}</p>{art}<div class="ln"></div><div class="u">boardread.news/play</div></body>"""


def game_share(slug, dest):
    """Draw games/<slug>/assets/share.jpg from game_share_html with the browser the covers use, so the committed card is a
    render, not a hand-edited picture. True when written."""
    from . import render
    png = Path(dest).with_suffix(".png")
    try:
        render.shoot(game_share_html(slug), png, S.OG_W, S.OG_H)
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(png), "-q:v", "2", str(dest)], check=True, capture_output=True, timeout=60)
    except (OSError, subprocess.SubprocessError):
        return False
    finally:
        png.unlink(missing_ok=True)
    return Path(dest).exists()


def hub_card_html(day, nos):
    """The /play/ link preview (E113): the three games with today's puzzle numbers, never a word, figure or answer."""
    from . import templates as T
    fonts = S.ASSETS / "fonts"
    face = "".join(f"@font-face{{font-family:'Libre Franklin';font-weight:{w};src:url('file://{fonts / f'LibreFranklin-{w}.woff2'}') format('woff2')}}" for w in (400, 600, 800))
    face += (f"@font-face{{font-family:'Newsreader';font-weight:400 700;src:url('file://{fonts / 'Newsreader-var.woff2'}') format('woff2');"
             f"unicode-range:{T.NEWSREADER_RANGE}}}")
    rows = "".join(f'<div class="g"><span class="n">{S.E(t)}</span><span class="no">No. {nos[slug]}</span></div>'
                   for slug, t, _, _ in GAMES if slug in nos)
    return f"""<!doctype html><meta charset="utf-8"><style>{face}
*{{box-sizing:border-box;margin:0}}body{{width:{S.OG_W}px;height:{S.OG_H}px;background:{T.FIELD};color:{T.BLACK};font-family:{T.SANS};padding:60px 72px 48px;display:flex;flex-direction:column;justify-content:space-between;overflow:hidden}}
.tab{{display:inline-block;height:44px;padding:0 18px;background:{T.BLACK};color:{T.WHITE};font:800 24px/44px {T.SANS};letter-spacing:{T.TRACK}}}
h1{{font:600 80px/1 {T.SERIF};letter-spacing:{T.HEAD_TRACK};margin-top:28px}}.d{{font-weight:600;font-size:26px;color:{T.GREY};margin-top:12px}}
.top{{margin-bottom:-12px}}.rows{{margin:0 -72px;padding:0 72px;border-top:3px solid {T.BLACK}}}
.g{{display:flex;justify-content:space-between;align-items:baseline;border-bottom:1px solid {T.LINE};padding:14px 0 10px;font:600 40px/1.1 {T.SERIF};letter-spacing:{T.HEAD_TRACK}}}
.g:last-child{{border-bottom:0}}.no{{font:600 28px/1 {T.SANS};color:{T.GREY}}}
.u{{font:600 24px/1 {T.SANS};color:{T.GREY};margin-top:10px}}</style>
<body><div class="top"><div class="tab">boardread.</div><h1>{T.t("Today's games")}</h1><div class="d">{day:%A} {day.day} {day:%B %Y}</div></div><div class="rows">{rows}</div><div class="u">boardread.news/play</div></body>"""


def hub_card(out):
    """og/play-<date>.jpg from the puzzles this build serves; its site path, or None (no puzzles, no Chrome)."""
    nos, day = {}, None
    for slug, _, _, _ in live():
        try:
            p = json.loads((out / "play" / slug / "assets" / "data" / "today.json").read_text())
            nos[slug], day = int(p["no"]), max(day or dt.date.min, dt.date.fromisoformat(p["date"]))
        except (OSError, ValueError, KeyError):
            continue
    if not nos:
        return None
    from . import render
    dest = out / "og" / f"play-{day}.jpg"
    dest.parent.mkdir(exist_ok=True)
    png = dest.with_suffix(".png")
    try:
        render.shoot(hub_card_html(day, nos), png, S.OG_W, S.OG_H)
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(png), "-q:v", "3", str(dest)], check=True, capture_output=True, timeout=60)
    except (OSError, subprocess.SubprocessError):
        return None
    finally:
        png.unlink(missing_ok=True)
    return f"{S.BASE}/og/play-{day}.jpg" if dest.exists() else None


def build(out, shown, sm, pages=None):
    """Called by sitepages.build once 'play' is in SHIPPED. shown is the news the site lists; pages is every article with
    a page, sport included (the first build with the rule got the news alone, took a sport article for one without a
    page and dealt Tickerflip's word of 1 Dec 2026 again at 14:49 UTC)."""
    pages = shown if pages is None else pages
    latest = S.iso(shown[0]["published"]) if shown else None
    SHOWN.clear()
    SHOWN.update(ids={p["id"] for p in pages}, heads={h for p in pages for h in ([p["headlines"]] if isinstance(p.get("headlines"), str) else p.get("headlines") or [])})
    games = copy_games(out)
    card = hub_card(out)  # dated, so a share preview fetches the new day's card
    S.put(out, "/play/", S.page("Play · BoardRead", hub_body(), "Daily puzzles from BoardRead.", "/play/", image=card,
                                active="play", styles=("views", "play")))
    sm.append((S.SITE + "/play/", latest))
    for slug in games:
        sm.append((f"{S.SITE}/play/{slug}/", latest))
    today = dt.datetime.now(dt.timezone.utc).date().isoformat()
    build_archive(out, sm, today)
    S.put(out, "/play/catch-up/", S.page("Catch up · BoardRead", catch_up_body(keep_days(out, today)), "The last seven days of BoardRead's puzzles, free to play.",
                                         "/play/catch-up/", active="play", styles=("views", "play")))
    sm.append((S.SITE + "/play/catch-up/", None))
    # the end screens link to the article that leads the day: one small file, rewritten with every build
    top = (S.by_score(S.window(shown)) or shown)[:1]
    if top:
        (out / "play" / "top.json").write_text(json.dumps({"h": top[0]["headlines"][0], "url": S.href(top[0])}, ensure_ascii=False))
