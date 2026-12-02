"""Scorecard checks B: photos, faces and licensing (criteria 2a-2f and 3e), card edge margins (3a) and Markets-close dating (3d).

CHECKS = {criterion id: fn(ctx) -> (met, evidence)}. ctx has posts (list of post dicts), root (the repository), live (network reads
allowed only when True) and now (aware UTC). Read-only and deterministic; offline they measure what the records and the code can
prove, and say what only a live Commons read or a rendered card can.
"""
import json
import re
import subprocess
import sys
import tempfile
from datetime import datetime, timedelta
from pathlib import Path

LIVE_STATUSES = ("published", "web")


def _imports(ctx):
    root = str(ctx.root)
    if root not in sys.path:
        sys.path.insert(0, root)
    from aidaily import entities, gate, leaders, photofit, photometa
    return entities, gate, leaders, photofit, photometa


def _live_photo_posts(ctx):
    return [p for p in ctx.posts if p.get("status") in LIVE_STATUSES and p.get("photo_file") and p.get("kind") not in ("story", "data")
            and not p.get("photo_dropped")]


def _head(p):
    return (p.get("headlines") or [""])[0]


def _ids(rows, n=12):
    rows = list(rows)
    return ", ".join(rows[:n]) + (f" (+{len(rows) - n} more)" if len(rows) > n else "")


def _commons(ctx, posts):
    """{file: truth} for the photos of `posts`, read from Commons (one lookup per file), or None offline."""
    entities, gate, leaders, photofit, photometa = _imports(ctx)
    if not ctx.live:
        return None
    before = photometa.LIVE
    photometa.LIVE = True
    photometa.reset_truth()
    out = {}
    try:
        for p in posts:
            for _, f, _, _ in photometa._files(p):
                if f not in out:
                    out[f] = photometa.truth(f)
    finally:
        photometa.LIVE = before  # the runner may check other criteria in this process
        photometa.reset_truth()
    return out


def check_2a(ctx):
    """No live image carries a ShareAlike, NonCommercial, NoDerivatives or agency photo."""
    entities, gate, leaders, photofit, photometa = _imports(ctx)
    posts = _live_photo_posts(ctx)
    credit_bad = [p["id"] for p in posts if re.search(r"BY-SA|BY-NC|BY-ND|\bOGL\b", p.get("credit") or "")
                  or any(re.search(r"BY-SA|BY-NC|BY-ND", ph.get("credit") or "") for ph in p.get("photos") or [])]
    stored = [p["id"] for p in posts if any(not t.get("ok") for t in ((p.get("photo_truth") or {}).get("files") or {}).values())]
    truth = _commons(ctx, posts)
    if truth is None:
        bad = sorted(set(credit_bad) | set(stored))
        return False, (f"offline: {len(bad)} posts show a banned licence in their own record ({_ids(bad)}); Commons itself is read only with "
                       f"--live (scripts/verify_photos.py lists the files) and the printed credit of published frames needs the media branch")
    bad = sorted({p["id"] for p in posts for _, f, _, _ in photometa._files(p) if truth.get(f) and not truth[f]["ok"]} | set(credit_bad))
    unknown = sorted({f for f, t in truth.items() if t is None})
    why = f"; {len(unknown)} files could not be read from Commons" if unknown else ""
    return (not bad and not unknown), f"{len(posts)} live photo posts, {len(bad)} draw a file Commons says may not be used: {_ids(bad)}{why}"


def check_2b(ctx):
    """Stored credit equals a fresh Commons lookup of the file actually drawn, on every live post."""
    entities, gate, leaders, photofit, photometa = _imports(ctx)
    posts = _live_photo_posts(ctx)
    truth = _commons(ctx, posts)
    no_meta = [p["id"] for p in posts if not (p.get("photo_meta") or {}).get("commons_sha1")]
    other_file = [p["id"] for p in posts if p.get("credit_file") and p["credit_file"] != p["photo_file"]]
    if truth is None:
        return False, (f"offline: {len(no_meta)} of {len(posts)} live photo posts have no Commons-verified photo_meta ({_ids(no_meta, 6)}); "
                       f"{len(other_file)} credit another file ({_ids(other_file, 6)}); the comparison with Commons itself needs --live")
    diff = []
    for p in posts:
        for _, f, credit, _ in photometa._files(p):
            t = truth.get(f)
            if t is None or not t["ok"] or photometa.parse_credit(credit) != (t["creator"], t["licence"]):
                diff.append(p["id"])
                break
    diff = sorted(set(diff) | set(other_file))
    return not diff, f"{len(posts)} live photo posts, {len(diff)} differ from Commons or credit another file: {_ids(diff)}"


def check_2c(ctx):
    """Every face belongs to a person named in the cover headline (or on the card); no namesake of the same surname in the text."""
    entities, gate, leaders, photofit, photometa = _imports(ctx)
    bad = []
    for p in _live_photo_posts(ctx):
        text = ". ".join([_head(p), p.get("dek") or "", p.get("body") or ""])
        if p.get("leader"):
            bad.append(f"{p['id']} (leader's face with no name on the card)")
            continue
        face = p.get("person") if p.get("photo_kind") == "person" else ""
        if p.get("photo_kind") == "person" and not face:
            face = ""  # a portrait named by its file: judged by the cover text below
            if not entities.person_named(p["photo_file"], p.get("cover") or _head(p)):
                bad.append(f"{p['id']} (file {p['photo_file'][:30]!r} names nobody in the headline)")
            continue
        if not face:
            for ph in p.get("photos") or []:
                if ph.get("name") and ph["name"] != "Place" and not entities.surname_named(ph["name"], _head(p)):
                    bad.append(f"{p['id']} (card shows {ph['name']})")
            continue
        first, last, _ = entities.split_name(face)
        if not entities.surname_named(face, p.get("cover") or _head(p)):
            bad.append(f"{p['id']} ({face} not in the cover headline)")
        elif len(face.split()) >= 2 and entities.namesake(first, last, text, name_words=face.split()):
            bad.append(f"{p['id']} (namesake {entities.namesake(first, last, text, name_words=face.split())})")
    return not bad, f"{len(_live_photo_posts(ctx))} live photo posts, {len(bad)} faces not tied to the cover headline: {_ids(bad, 8)}"


def check_2d(ctx):
    """The leader and namesake regression set returns no portrait."""
    entities, gate, leaders, photofit, photometa = _imports(ctx)
    data = json.loads((ctx.root / "tests" / "fixtures" / "leader_headlines.json").read_text())
    wrong = [h for h, co in data["negative"] + data["surname"] if leaders.for_story({"headline": h, "company": co})[0]]
    lost = [h for h, co, who in data["positive"] if leaders.for_story({"headline": h, "company": co})[0] != who]
    jr = entities.namesake("Donald", "Trump", "Donald Trump Jr. said the family trust")
    n = len(data["negative"]) + len(data["surname"]) + len(data["positive"])
    ok = not wrong and not lost and bool(jr) and n >= 24
    return ok, f"{n} headlines: {len(wrong)} still show a portrait {wrong[:3]}, {len(lost)} lost their leader {lost[:3]}, Jr/Sr namesake {'found' if jr else 'MISSED'}"


def _legacy_badges(p):
    """The logo names the renderer drew on a card made before the badge rule of 2026-12-03: the subject first, then any other
    logo the story carried, at most two (templates.card_logos, feedlayouts._badge)."""
    names = [n for n in p.get("logo_names") or [] if n]
    co = (p.get("company") or "").lower().strip()
    if not names or not co or co not in {n.lower() for n in names}:
        return []
    # one badge per company: "Samsung" and "Samsung Electronics" were one (feedlayouts._badge keeps the first word's first)
    out, seen = [], set()
    for n in sorted(names, key=lambda n: n.lower() != co):
        if n.lower().split()[0] not in seen:
            seen.add(n.lower().split()[0])
            out.append(n)
    return out[:2]


def check_2e(ctx):
    """The logo badge on cover and slide 2 equals post.company, or is absent."""
    bad = []
    for p in ctx.posts:
        if p.get("status") not in LIVE_STATUSES or p.get("kind") in ("story", "data"):
            continue
        co = (p.get("company") or "").lower().strip()
        # a card drawn from 2026-12-03 carries only the company's own badge (templates.card_logos); an older one carried what the story had
        names = [n for n in p.get("logo_names") or [] if n.lower().strip() == co] if (p.get("created") or "") >= "2026-12-03" else _legacy_badges(p)
        extra = [n for n in names if n.lower().strip() != co and n.lower().split()[0] != co.split()[0]]
        if extra:
            bad.append(f"{p['id']} ({'+'.join(extra)} on {p.get('company')})")
    return not bad, f"{len(bad)} live cards carry a badge that is not their company: {_ids(bad, 8)}"


def check_2f(ctx):
    """Every photo shares a whole-word name with the story, or the card is typographic (vetted scenes and sport grounds excepted)."""
    entities, gate, leaders, photofit, photometa = _imports(ctx)
    bad, scenes = [], 0
    posts = _live_photo_posts(ctx)
    for p in posts:
        pf, kind = p["photo_file"], p.get("photo_kind")
        text = _head(p) + ". " + (p.get("dek") or "")
        if kind == "scene":
            scenes += 1
            if entities.foreign_names(pf, text + " " + (p.get("company") or "")):
                bad.append(f"{p['id']} (scene {pf[:28]!r} names a place the story does not)")
            continue
        if kind == "person" or p.get("leader") or p.get("topic") == "Sport":
            continue
        own = p.get("venue") or ""
        words = lambda t: set(re.findall(r"[a-z0-9]+", re.sub(r"[^\x00-\x7f]", "", (t or "").lower())))
        if own and words(own) and words(own) <= words(pf) and kind in ("place", "company"):
            continue
        known = [p.get("company") or "", own, p.get("person") or "", *(p.get("orgs") or []), *(p.get("logo_names") or [])]
        if not photofit.depicts(pf, text, known):
            bad.append(f"{p['id']} ({pf[:34]!r} on {_head(p)[:40]!r})")
    return not bad, (f"{len(posts)} live photos ({scenes} vetted scenes, exempt as labelled stand-ins), "
                     f"{len(bad)} share no whole-word name with their story: {_ids(bad, 8)}")


def _contrast(fg, bg):
    def lum(h):
        c = [int(h.lstrip('#')[i:i + 2], 16) / 255 for i in (0, 2, 4)]
        c = [x / 12.92 if x <= 0.03928 else ((x + 0.055) / 1.055) ** 2.4 for x in c]
        return 0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2]
    a, b = sorted((lum(fg), lum(bg)), reverse=True)
    return (a + 0.05) / (b + 0.05)


def _media_photo(root, post_id):
    r = subprocess.run(["git", "-C", str(root), "show", f"origin/media:{post_id}/photo.jpg"], capture_output=True)
    return r.stdout if r.returncode == 0 and r.stdout else None


def check_3e(ctx):
    """No headline or kicker over a detected face; kicker contrast at least 4.5:1."""
    entities, gate, leaders, photofit, photometa = _imports(ctx)
    from aidaily import feedlayouts, templates
    ratio = _contrast(templates.ACCENT, templates.COVER_BG)
    cover, legacy, over, unmeasured = 0, 0, [], []
    for p in ctx.posts:
        if p.get("status") not in LIVE_STATUSES or p.get("layout") != "photo" or not p.get("photo_file"):
            continue
        if p.get("render_version") == 2:
            cover += 1  # the dark cover sets its type under the photo, on ink; gate.photo_text_problems tests the boxes
            continue
        legacy += 1
        data = _media_photo(ctx.root, p["id"])
        if data is None:
            unmeasured.append(p["id"])
            continue
        with tempfile.TemporaryDirectory() as d:
            f = Path(d) / "photo.jpg"
            f.write_bytes(data)
            # the earlier layouts set the headline in the lower 40% of the full-bleed 1080x1350 card
            share = gate.skin_under(f.as_uri(), (72, 760, 1008, 1250), 1080, 1350, 0, {"person": p.get("person"), "photo_file": p["photo_file"]})
        if share > gate.SKIN_UNDER_TEXT:
            over.append(f"{p['id']} ({share:.0%} skin under the headline)")
    ok = not over and not unmeasured and ratio >= 4.5
    return ok, (f"kicker contrast {ratio:.1f}:1; {cover} live cards on the dark cover (type under the photo), {legacy} on the earlier layouts: "
                f"{len(over)} with type over a face by the skin test {_ids(over, 6)}, {len(unmeasured)} not measurable offline "
                f"(no photo.jpg on origin/media: {_ids(unmeasured, 4)}); a rendered-card face-box test of every live card needs Chrome")


def _git_blob(root, ref):
    r = subprocess.run(["git", "-C", str(root), "show", ref], capture_output=True)
    return r.stdout if r.returncode == 0 and r.stdout else None


def _recent(ctx, days):
    cut = (ctx.now - timedelta(days=days)).isoformat()
    return [p for p in ctx.posts if p.get("status") == "published" and (p.get("published") or p.get("created") or "") > cut]


def check_3a(ctx):
    """No ink within 72 px of the sides or the bottom on any slide, story or reel cover published in the last 7 days (a photo
    running to the edge excepted): a pixel scan of the live JPGs on origin/media. With --live the layouts the desk draws today
    are also rendered and scanned (tests/margin_pages.py), which says whether the code still makes the defect."""
    root = str(ctx.root)
    if root not in sys.path:
        sys.path.insert(0, root)
    from aidaily import gate
    posts = sorted(_recent(ctx, 7), key=lambda q: q.get("published") or "", reverse=True)  # the newest first in the evidence
    jobs = []
    for p in posts:
        files = [(c, "feed") for c in p.get("cards") or []]
        if (p.get("video") or {}).get("cover"):
            files.append((p["video"]["cover"], "story"))
        if p.get("story"):
            files.append((p["story"], "story"))
        jobs += [(p["id"], name, fmt) for name, fmt in files]
    with tempfile.TemporaryDirectory() as tmp:
        def one(job):
            pid, name, fmt = job
            data = _git_blob(ctx.root, f"origin/media:{pid}/{name}")
            if data is None:
                return None
            f = Path(tmp) / f"{pid}-{name}"
            f.write_bytes(data)
            got = gate.edge_ink(f, fmt)
            return f"{pid}/{name} ({got[0].split(': ')[1][:48]})" if got else ""
        from concurrent.futures import ThreadPoolExecutor
        with ThreadPoolExecutor(6) as ex:
            results = list(ex.map(one, jobs))
    seen = sum(r is not None for r in results)
    missing = len(results) - seen
    bad = [r for r in results if r]
    code = ""
    if ctx.live:
        sys.path.insert(0, str(ctx.root / "tests"))
        import margin_pages
        from concurrent.futures import ThreadPoolExecutor
        from aidaily import render
        with tempfile.TemporaryDirectory() as tmp:
            pages = margin_pages.pages(tmp, quick=True)

            def one(item):
                label, html, fmt = item
                f = Path(tmp) / f"{abs(hash(label))}.png"
                w, h = gate.size(fmt)
                render.shoot(html, f, w, h)
                return label, gate.edge_ink(f, fmt)
            with ThreadPoolExecutor(4) as ex:
                broken = [label for label, got in ex.map(one, pages) if got]
        code = f"; today's layouts: {len(pages)} rendered, {len(broken)} with ink in the margins {_ids(broken, 4)}"
        bad += [f"layout {b}" for b in broken]
    elif not posts:
        return False, "no post published in the last 7 days to measure"
    ok = not bad and seen > 0
    named = lambda xs, n: f" ({_ids(xs, n)})" if xs else ""  # noqa: E731
    return ok, (f"{seen} live images of {len(posts)} posts published in 7 days scanned ({missing} not on origin/media), {len(bad)} with ink "
                f"within 72 px of an edge{named(bad, 5)}{code or '; a render of today\'s layouts needs --live (tests/test_margins.py does it in CI)'}")


_ROW = re.compile(r"^(?P<name>[^:]+): (?P<value>[^,(]+?)(?: \((?P<date>\d{1,2} [A-Z][a-z]{2})\))?, (?P<move>.+)$")
_HEAD = re.compile(r"^Markets close, (?P<day>\d{1,2} [A-Z][a-z]{2} \d{4})")


def _day(text, year):
    return datetime.strptime(f"{text} {year}", "%d %b %Y").date()


def check_3d(ctx):
    """Every Markets-close row of the last 7 days is dated within one business day of the heading or labelled with its true
    date (and no older than the close allows), and no series is charted again with an unchanged last point inside 7 days."""
    root = str(ctx.root)
    if root not in sys.path:
        sys.path.insert(0, root)
    from aidaily import desk, markets
    data = [p for p in ctx.posts if p.get("status") in ("published", "queued") and str(p.get("id", "")).endswith(("-data", "-chart"))]
    window = [p for p in data if (p.get("published") or p.get("created") or "") > (ctx.now - timedelta(days=7)).isoformat()]
    stale, unlabelled, rows = [], [], 0
    for p in window:
        head = _HEAD.match((p.get("caption") or "").split("\n")[0])
        if not head:
            continue
        today = datetime.strptime(head["day"], "%d %b %Y").date()
        for line in (p.get("caption") or "").split("\n"):
            m = _ROW.match(line)
            if not m or m["name"] in ("Source", "Chart") or "since" in m["move"] or m["move"].lstrip().startswith(("today", "set")):
                continue  # not a data row, or the ECB deposit rate's standing row
            rows += 1
            if not m["date"]:
                unlabelled.append(f"{p['id']} {m['name']}")
                continue
            d = _day(m["date"], today.year)
            d = d.replace(year=d.year - 1) if d > today else d
            if (today - d).days > desk.CLOSE_MAX_DAYS and markets.business_days_old(d, today) > 1:
                stale.append(f"{p['id']} {m['name']} {m['date']} under {today:%-d %b}")
    # the same last point charted twice within 7 days: compare each chart with the ones before it
    charts = []
    for p in sorted(data, key=lambda q: q.get("published") or q.get("created") or ""):
        k = p.get("series")
        if k not in markets.SERIES:
            continue
        last = p.get("chart_last")
        if last:
            point = (last["date"], last["value"])
        elif p.get("alts"):
            hit = re.search(r"to (\S+) \u00b7 (\d{1,2} \w{3} \d{4})\.?$", p["alts"][0])
            point = (datetime.strptime(hit[2], "%d %b %Y").date().isoformat(), None) if hit else None
        else:
            prior = [q for q in markets.load(live=False).get("series", {}).get(k, []) if q[0] <= (p.get("published") or p.get("created") or "")[:10]]
            point = (prior[-1][0], prior[-1][1]) if prior else None
        charts.append((p, k, point, (p.get("published") or p.get("created") or "")))
    repeats = []
    for i, (p, k, point, at) in enumerate(charts):
        for q, k2, point2, at2 in charts[:i]:
            if (k == k2 and point and point2 and point[0] == point2[0] and point2[1] in (None, point[1])
                    and datetime.fromisoformat(at) - datetime.fromisoformat(at2) < timedelta(days=7)
                    and datetime.fromisoformat(at) > ctx.now - timedelta(days=7)):
                repeats.append(f"{p['id']} repeats {q['id']} ({markets.SERIES[k][0]}, last point {point[0]})")
    ok = not stale and not unlabelled and not repeats and bool(window)
    note = "" if window else "; no data post in the last 7 days to measure (the weekday carousel is the evidence)"
    named = lambda xs, n: f" ({_ids(xs, n)})" if xs else ""  # noqa: E731
    return ok, (f"{len(window)} data posts in 7 days, {rows} close rows: {len(stale)} older than the close allows{named(stale, 4)}, "
                f"{len(unlabelled)} without a date{named(unlabelled, 3)}; {len(repeats)} chart repeats{named(repeats, 3)}{note}; "
                f"the guard itself (desk._chart_pick, CLOSE_MAX_DAYS={desk.CLOSE_MAX_DAYS}) is covered by tests/test_chart_repeat.py")


CHECKS = {"3a": check_3a, "3d": check_3d, "2a": check_2a, "2b": check_2b, "2c": check_2c, "2d": check_2d, "2e": check_2e, "2f": check_2f, "3e": check_3e}
