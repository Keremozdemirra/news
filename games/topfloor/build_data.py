#!/usr/bin/env python3
"""Build the daily Topfloor puzzle: assets/data/today.json.

Seven prompts per UTC day, deterministic from the date:
  six from the committed answer lists (assets/data/lists/, built by build_lists.py) + one "company in today's
  BoardRead", which is the only part that asks Wikidata at build time.
Rarity comes from Wikipedia sitelink counts, as percentiles inside each prompt
(statement count breaks ties). No player data is involved; this is an offline
familiarity score, not a measured player rarity.

Usage: python3 build_data.py [--date YYYY-MM-DD] [--queue ../../queue] [--out assets/data/today.json]
Standard library only. Wikidata responses are cached in .cache/ for 24 h.
"""
import argparse, datetime as dt, hashlib, json, random, re, ssl, sys, time, unicodedata
import urllib.parse, urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
UA = {"User-Agent": "BoardreadGames/0.1 (prototype; https://boardread.news)", "Accept": "application/json"}
SPARQL = "https://query.wikidata.org/sparql"
API = "https://www.wikidata.org/w/api.php"
LAUNCH = dt.date(2026, 11, 26)  # puzzle No. 1

# python.org builds ship without system roots; macOS keeps them in /etc/ssl/cert.pem
try:
    CTX = ssl.create_default_context(cafile="/etc/ssl/cert.pem")
except Exception:
    CTX = ssl.create_default_context()

EXTRAS = json.loads((HERE / "extras.json").read_text())
from names import variants, spaced, core, norm, LEGAL, STOP, GENERIC, FUZZ_MIN
from build_lists import POOL

MIN_WIKI = 40       # drop a pool prompt thinner than this
MIN_BOARDREAD = 6   # drop the BoardRead prompt thinner than this
TIER_CUTS = [0.10, 0.30, 0.60, 0.85]  # share of entries more familiar than this one, per tier edge
KNOWN = 3           # sitelinks from which an entry is ranked, as in build_lists.py
# Kerem on his phone, 1 Dec 2026, at "Name a software company from Canada": "sorular zor zaten, her cevap nis". A question
# is asked only when its FAME_N best known answers are names a general reader has met, and fame is measured, not judged:
# the number of Wikipedia language editions that write about the FAME_N-th best known answer (Wikidata sitelinks, the
# lists as built 29 Nov 2026). Software from Canada scores 22 and is out; car makers from Germany 73, banks from the
# United Kingdom 33. The cuts are ours, set on that table and checked by a cold play of ten days.
FAME_N = 8
LEVELS = [("easy", 50), ("medium", 35), ("harder", 25)]     # the floor of each level; under the last, never asked
SLOTS = [("easy", 3), ("medium", 2), ("harder", 1)]         # questions 1-3, 4-5, 6; the seventh is the news question
MAX_PLACES = 2      # questions a day that name a country
COUNTRY_KNOWN = 12  # a country prompt needs this many answers ten Wikipedias write about, or nobody can start
PLACE = {"US": "the United States", "GB": "the United Kingdom", "NL": "the Netherlands", "PH": "the Philippines", "AE": "the United Arab Emirates",
         "CZ": "the Czech Republic", "CN": "China", "KR": "South Korea", "RU": "Russia", "TR": "Turkey", "DO": "the Dominican Republic"}
TIERS = [
    {"id": "lobby", "name": "Lobby", "pts": 10},
    {"id": "mezzanine", "name": "Mezzanine", "pts": 30},
    {"id": "corner", "name": "Corner Office", "pts": 60},
    {"id": "penthouse", "name": "Penthouse", "pts": 85},
    {"id": "helipad", "name": "Helipad", "pts": 100},
]

def http(url, retries=3):
    for i in range(retries):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=120, context=CTX) as r:
                return json.load(r)
        except Exception as e:
            if i == retries - 1:
                raise
            time.sleep(3 * (i + 1))


def sparql(query, cache_key):
    cdir = HERE / ".cache"
    cdir.mkdir(exist_ok=True)
    f = cdir / f"{cache_key}.json"
    if f.exists() and time.time() - f.stat().st_mtime < 86400:
        return json.loads(f.read_text())
    data = http(SPARQL + "?format=json&query=" + urllib.parse.quote(query))["results"]["bindings"]
    f.write_text(json.dumps(data))
    return data


def fame(rows):
    """How well known the FAME_N-th best known answer is: the Wikipedias that write about it. 0 for a shorter list."""
    sl = sorted((r[1] for r in rows), reverse=True)
    return sl[FAME_N - 1] if len(sl) >= FAME_N else 0


def level(f):
    return next((name for name, floor in LEVELS if f >= floor), None)


def load_list(pid):
    f = HERE / "assets" / "data" / "lists" / f"{pid}.json"
    return json.loads(f.read_text()) if f.exists() else None


def cut(d, cc):
    """One country's answers out of a list, ranked among themselves: the best known bank of Turkey is a Lobby answer
    there, whatever it is on the world's list. js/lists.worker.js does the same on the player's device."""
    rows = [list(d["entries"][i]) for i in d.get("cc", {}).get(cc, [])]
    known = sum(r[1] >= KNOWN for r in rows) or 1
    for i, r in enumerate(rows):
        r[2] = sum(i / known >= c for c in TIER_CUTS) if r[1] >= KNOWN else 4
    return rows


def pack(rows, extra=None):
    """The BoardRead prompt, in the same shape as a list: most familiar first, one key owns one entry."""
    order = sorted(rows, key=lambda r: (-r["sl"], -r["st"], r["label"]))
    n, seen, entries = len(order), {}, []
    for i, r in enumerate(order):
        tier = sum(i / n >= c for c in TIER_CUTS)
        names = [r["label"], *r["aliases"]]
        ks = [k for nm in names for k in variants(nm) if k not in seen]
        ks = list(dict.fromkeys(ks))
        if not ks:
            continue
        for k in ks:
            seen[k] = len(entries)
        cores = list(dict.fromkeys(c for nm in names for sp in spaced(nm) if (c := core(sp, "boardread"))))
        entries.append([r["label"], r["sl"], tier, ks, cores, (extra or {}).get(r["id"], "")])
    for e in entries:
        e[4] = [c for c in e[4] if c not in seen]
    return entries


def pick_rare(entries, seed="", k=2):
    # The example shown to the player comes from the highest tier on the list. Everything in that tier is
    # equally obscure, so the day picks among the entries that read as a name (no initials, no catalogue rows).
    top = max(e[2] for e in entries)
    pool = [e for e in entries if e[2] == top]
    plain = [e for e in pool if re.fullmatch(r"[A-Z][a-z]+(?: [A-Z][a-z]+){0,2}", e[0]) and 5 <= len(e[0]) <= 24] or pool
    plain = sorted(plain, key=lambda e: (-e[1], e[0]))
    best = [e for e in plain if e[1] == plain[0][1]]
    random.Random(int(hashlib.sha256(f"rare|{seed}".encode()).hexdigest(), 16)).shuffle(best)
    return [e[0] for e in best[:k]]


try:        # the best known members of each category's own class, written by build_lists.py --examples
    EXAMPLES = json.loads((HERE / "examples.json").read_text())
except (OSError, ValueError):
    EXAMPLES = {}


def pick_easy(entries, pid, k=2, cc=""):
    hide, like = set(EXTRAS.get(pid, {}).get("noexample", [])), EXTRAS.get(pid, {}).get("noexample_like")
    ok = lambda x: x not in hide and not (like and re.search(like, x, re.I))
    have = {e[0] for e in entries}
    own = [x for x in EXAMPLES.get(pid, {}).get(cc, []) if x in have and ok(x)]
    return (own + [e[0] for e in entries if ok(e[0]) and e[0] not in own])[:k]


def load_shown(path):
    """The ids of the articles that have a page on the site, from the site build; None when no list was given.

    A post's status says what the desk did with it, not whether a reader can open it: on 30 Nov 2026 a published
    article held back from the site for an empty body was cited by Tickerflip, and its link was a 404."""
    try:
        return set(json.loads(Path(path).read_text())) if path else None
    except (OSError, ValueError):
        sys.exit(f"the list of shown articles at {path} cannot be read")


def boardread_names(queue: Path, date: dt.date, shown=None):
    """Companies named in published or queued posts created on `date` (held posts are not public)."""
    found = {}
    for f in sorted(queue.glob("*/post.json")):
        try:
            d = json.loads(f.read_text())
        except Exception:
            continue
        if not str(d.get("created", "")).startswith(date.isoformat()) or d.get("status") == "held":
            continue
        if shown is not None and d.get("id") not in shown:
            continue
        head = (d.get("headlines") or [""])[0]
        for name in [d.get("company"), *(d.get("logo_names") or [])]:
            if name and norm(name) not in found:
                found[norm(name)] = (name, head)
    return found


def wd_lookup(names):
    """name -> {id,label,aliases,sl,st} when the top hit matches the name and is a business."""
    cand = {}
    for name in names:
        r = http(API + "?action=wbsearchentities&language=en&type=item&limit=5&format=json&search=" + urllib.parse.quote(name))
        for hit in r.get("search", []):
            labels = [hit.get("label", ""), hit.get("match", {}).get("text", "")]
            if norm(name) in {norm(x) for x in labels}:
                cand[name] = hit["id"]
                break
    if not cand:
        return {}
    ids = " ".join("wd:" + q for q in set(cand.values()))
    biz = {b["x"]["value"].rsplit("/", 1)[1] for b in sparql(
        f"SELECT ?x WHERE {{ VALUES ?x {{ {ids} }} ?x wdt:P31/wdt:P279* wd:Q4830453 }}",
        "biz-" + hashlib.md5(ids.encode()).hexdigest()[:10])}
    out = {}
    for name, q in cand.items():
        if q not in biz:
            continue
        e = http(API + f"?action=wbgetentities&ids={q}&props=labels|aliases|sitelinks&languages=en|mul&format=json")["entities"][q]
        sl = len(e.get("sitelinks", {}))
        als = [a["value"] for a in e.get("aliases", {}).get("en", [])]
        # an item may carry its name under "mul" (one name for every language) or under no language asked for; on 10 Dec 2026 one such
        # company stopped the whole day's puzzle for hours
        label = next((e["labels"][x]["value"] for x in ("en", "mul") if x in (e.get("labels") or {})), name)
        # statement count is not fetched here; sitelinks alone rank this small set
        out[name] = {"id": q, "label": label, "aliases": als, "sl": sl, "st": 0}
    return out


def load_avoid(path):
    """{key: the last day it was used} from the site's history, inside this game's window. No file, nothing to avoid."""
    try:
        return dict(json.loads(Path(path).read_text())) if path else {}
    except (OSError, ValueError):
        return {}


def keys_of(data):
    return [p["id"] for p in data["prompts"] if p["id"] != "boardread"]


def build(date: dt.date, queue: Path, avoid=None, shown=None):
    avoid = avoid or {}
    rng = random.Random(int(hashlib.sha256(f"topfloor|{date.isoformat()}".encode()).hexdigest(), 16))
    order = POOL[:]
    rng.shuffle(order)
    # the categories longest unseen come first, so one returns only after every other has had its day: with P of them
    # and six a day, never sooner than P // 6 days
    order.sort(key=lambda p: avoid.get(p[0], ""))
    prompts, report, lists = [], [], {}
    def from_list(pid):
        d = lists[pid] = lists.get(pid) or load_list(pid)
        if not d or d["n"] < MIN_WIKI:
            report.append(f"dropped {pid}: no list or too thin")
            return None
        e = d["entries"]
        return {"id": pid, "text": d["text"], "src": d["src"], "n": d["n"], "fame": fame(e), "level": level(fame(e)), "rare": pick_rare(e, f"{date}|{pid}"), "easy": pick_easy(e, pid),
                "list": f"assets/data/lists/{pid}.json", "generic": GENERIC.get(pid, "").split()}
    def from_country(pid, cc):
        d = lists[pid] = lists.get(pid) or load_list(pid)
        rows = cut(d, cc) if d else []
        if len(rows) < MIN_WIKI or sum(r[1] >= 10 for r in rows) < COUNTRY_KNOWN:
            return None
        where = PLACE.get(cc) or d.get("cn", {}).get(cc, cc)
        return {"id": f"{pid}:{cc}", "fame": fame(rows), "level": level(fame(rows)), "text": f"{d['text']} {'in' if pid == 'airport' else 'from'} {where}", "src": d["src"], "n": len(rows),
                "rare": pick_rare(rows, f"{date}|{pid}|{cc}"), "easy": pick_easy(rows, pid, cc=cc), "list": f"assets/data/lists/{pid}.json", "cc": cc, "where": where,
                "generic": GENERIC.get(pid, "").split()}
    # Easy first: three questions anybody can start on, two in the middle, the harder ones last. A category comes back
    # only after the others of its level had their day, whichever form it took (whole, or one country of it).
    def last(pid):
        return max([avoid.get(pid, "")] + [d for k, d in avoid.items() if k.startswith(pid + ":")])
    offer = {lv: [] for lv, _ in LEVELS}
    for pid, text, qid in order:
        d = lists[pid] = lists.get(pid) or load_list(pid)
        if not d or d["n"] < MIN_WIKI:
            report.append(f"dropped {pid}: no list or too thin")
            continue
        lv = level(fame(d["entries"]))
        if lv:
            offer[lv].append((pid, None))
        else:
            report.append(f"dropped {pid}: its {FAME_N}th best known answer is in {fame(d['entries'])} Wikipedias")
        for cc in sorted(d.get("cc", {})):
            lv = level(fame(cut(d, cc)))
            if lv and f"{pid}:{cc}" not in avoid:
                offer[lv].append((pid, cc))
    taken, places = set(), 0

    def deal(lv, want, place_first=False):
        nonlocal places
        rows = offer[lv][:]
        rng.shuffle(rows)
        rows.sort(key=lambda r: (last(r[0]), r[1] is not None))     # longest unseen first; of two as old, the whole category
        if place_first:
            rows.sort(key=lambda r: r[1] is None)
        got = 0
        for pid, cc in rows:
            if got == want:
                break
            if pid in taken or (cc and places == MAX_PLACES):
                continue
            q = from_country(pid, cc) if cc else from_list(pid)
            if q:
                prompts.append(q); taken.add(pid); got += 1; places += bool(cc)
                report.append(f"{lv}: {q['id']}, {q['n']} answers, fame {q['fame']}")
        return got
    for lv, want in SLOTS:
        if deal(lv, want) < want:
            report.append(f"{lv}: short of {want}")

    # today's BoardRead: widen the window one day at a time until there are enough companies
    names, span = {}, 0
    while len(names) < MIN_BOARDREAD and span < 4:
        names = {}
        for d in range(span + 1):
            names.update(boardread_names(queue, date - dt.timedelta(days=d), shown))
        span += 1
    try:
        looked = wd_lookup([n for n, _ in names.values()])
    except Exception as e:  # noqa: BLE001  this prompt is one of many: without it the day gets one more list, not yesterday's puzzle
        looked = {}
        report.append(f"today's companies not looked up: {type(e).__name__}: {str(e)[:120]}")
    rows, heads = [], {}
    for k, (name, head) in names.items():
        w = looked.get(name)
        if w:
            rows.append({**w, "aliases": [*w["aliases"], name]})
            heads[w["id"]] = head
    if len(rows) >= MIN_BOARDREAD:
        entries = pack(rows, heads)
        prompts.append({"id": "boardread", "text": "Name a company in today’s BoardRead", "src": "boardread",
                        "n": len(entries), "rare": pick_rare(entries, f"{date}|boardread"), "easy": [e[0] for e in entries[:2]],
                        "generic": [], "entries": entries})
        report.append(f"kept boardread: {len(entries)} companies (window {span} d)")
    else:
        report.append(f"dropped boardread: {len(rows)} companies")
        # no news question today: one more list closes the round. A country where one is left, so the few whole
        # categories of the harder level are not asked twice as often
        if not deal("harder", 1, True) and not deal("medium", 1, True):
            deal("easy", 1)
    # BoardRead closes the round when present
    prompts.sort(key=lambda p: p["id"] == "boardread")
    # the practice building draws from every list, today's or not
    have = {p["id"]: p for p in prompts}
    pool = [x for x in (have.get(pid) or from_list(pid) for pid, _, _ in POOL) if x]
    return {"v": 2, "date": date.isoformat(), "no": (date - LAUNCH).days + 1,
            "match": {"legal": LEGAL, "stop": sorted(STOP), "fuzz": FUZZ_MIN, "cuts": TIER_CUTS, "known": KNOWN},
            "built": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
            "seconds": 25, "tiers": TIERS, "prompts": prompts, "pool": pool,
            "credit": "Answer lists: Wikidata (CC0), the class, its subclasses and its industry, plus chains added by hand. Rarity: Wikipedia sitelink percentile per prompt."}, report


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--date", default=dt.datetime.now(dt.timezone.utc).date().isoformat())
    ap.add_argument("--queue", default=str(HERE.parent.parent / "queue"))
    ap.add_argument("--out", default=str(HERE / "assets/data/today.json"))
    ap.add_argument("--avoid", help="JSON {category: last day used}")
    ap.add_argument("--shown", help="JSON list of the article ids that have a page on the site: no other article is used")
    ap.add_argument("--keys", help="print the history keys of this puzzle file and stop")
    a = ap.parse_args()
    if a.keys:
        print(json.dumps(keys_of(json.loads(Path(a.keys).read_text()))))
        return
    data, report = build(dt.date.fromisoformat(a.date), Path(a.queue), load_avoid(a.avoid), load_shown(a.shown))
    if len(data["prompts"]) < 7:
        print("\n".join(report), file=sys.stderr)
        sys.exit(f"only {len(data['prompts'])} prompts built, need 7")
    out = Path(a.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")))
    print("\n".join(report))
    print(f"wrote {out} ({out.stat().st_size // 1024} KB), puzzle No. {data['no']}")


if __name__ == "__main__":
    main()
