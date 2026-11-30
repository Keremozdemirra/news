"""Offline photo pool (E045): fetch candidates from the Commons API, prefilter them, and build the reviewed pool.

Stages (each reads and writes <work>/ so a run can stop and resume):
  candidates  search Commons per beat query, keep free-licence landscape photos, save <work>/candidates.json
  thumbs      download small thumbnails and cut contact sheets for the visual review
  build       read <work>/keep.json (the file titles a person kept after looking), download 1400 px copies,
              write WebP into aidaily/photopool/ and aidaily/photopool/manifest.json

The licence gate is entities.photo_ok: CC0, public domain, CC BY; never ShareAlike, NonCommercial, NoDerivatives,
agency or AI-made pictures. The User-Agent carries no contact data."""
import json
import re
import sys
import time
import urllib.parse
import urllib.request
import zlib
from itertools import zip_longest
from io import BytesIO
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from aidaily import entities  # noqa: E402

API = "https://commons.wikimedia.org/w/api.php"
UA = {"User-Agent": "PhotoPoolBuilder/1.0 (offline curation script for a news desk)"}
POOL = Path(__file__).resolve().parent.parent / "aidaily" / "photopool"
QUALITY = 56
WIDTH = 1080  # a card is 1080 wide; larger copies of 350+ photos do not fit the 40 MB budget
SKIP_TITLE = re.compile(r"logo|flag of|coat of arms|\bmap\b|diagram|portrait|poster|screenshot|banner|sticker|advert|"
                        r"billboard|infographic|chart|graph|\bcover\b|signature|stamp|painting|drawing|illustration|"
                        r"\bcartoon|wikimania|conference|meeting|summit|\bmeme\b|statue of|bust of|mugshot|selfie", re.I)
SKIP_CAT = re.compile(r"portrait|selfie|faces|people (?:by|of)|screenshot|logos?\b|ai[- ]generated|computer-generated|"
                      r"posters?|cartoon|paintings|drawings|diagrams|maps of", re.I)


def get(url, raw=False):
    for attempt in range(10):
        try:
            req = urllib.request.Request(url, headers=UA)
            with urllib.request.urlopen(req, timeout=40, context=entities.CTX) as r:
                body = r.read()
            return body if raw else json.loads(body)
        except Exception as e:  # noqa: BLE001  429 and timeouts: wait and retry
            if attempt == 9:
                raise
            time.sleep(20 * (attempt + 1))


def search(query, limit=50, thumb=480, offset=0):
    q = urllib.parse.urlencode({
        "action": "query", "format": "json", "generator": "search", "gsrsearch": query + " filetype:bitmap",
        "gsrnamespace": 6, "gsrlimit": limit, "gsroffset": offset, "prop": "imageinfo", "iiprop": "url|size|mime|extmetadata|metadata",
        "iiurlwidth": thumb})
    pages = get(f"{API}?{q}").get("query", {}).get("pages", {})
    return sorted(pages.values(), key=lambda p: p.get("index", 0))


def keep(page):
    """The candidate record, or None when the prefilter drops the file."""
    info = (page.get("imageinfo") or [{}])[0]
    title = page["title"][5:]
    if not info or info.get("mime") != "image/jpeg" or not title.lower().endswith((".jpg", ".jpeg")):
        return None
    w, h = info.get("width") or 0, info.get("height") or 0
    if w < WIDTH or not h or not 1.25 <= w / h <= 2.4 or SKIP_TITLE.search(title):
        return None
    ok, credit = entities.photo_ok(info)
    if not ok:
        return None
    meta = info.get("extmetadata", {})
    cats = meta.get("Categories", {}).get("value", "")
    if SKIP_CAT.search(cats) or (meta.get("Restrictions", {}).get("value") or "").strip():
        return None
    creator = entities.creator(entities.strip_label(re.sub(r"<[^>]+>", "", meta.get("Artist", {}).get("value", "")))) \
        or "Wikimedia Commons"
    desc = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", meta.get("ImageDescription", {}).get("value", ""))).strip()
    return {"title": title, "creator": creator, "licence": meta["LicenseShortName"]["value"].strip(),
            "file_page": entities.file_page(title), "width": w, "height": h, "thumb": info.get("thumburl", ""),
            "desc": desc[:200], "quality": bool(re.search(r"Featured pictures|Quality images", cats))}


# A search page is two thirds ShareAlike, which the desk cannot use; the licence and quality categories are where the
# usable photos are (CC0 about 4 in 5 pass the gate, CC BY 4.0 about 1 in 3)
VARIANTS = (('incategory:"CC-Zero"', (0,)), ('incategory:"CC-BY-4.0"', (0, 50)),
            ('incategory:"Quality images"', (0,)), ('incategory:"Featured pictures on Wikimedia Commons"', (0,)))


def candidates(work, queries, out_name="candidates.json", skip=()):
    path = work / out_name
    out = json.loads(path.read_text()) if path.exists() else {}
    seen = {c["title"] for v in out.values() for c in v} | set(skip)
    done = {c["query"] for v in out.values() for c in v}
    for beat, qs in queries.items():
        for q in qs:
            if q in done:
                continue
            got = []
            for cat, offsets in VARIANTS:
                for off in offsets:
                    for k in map(keep, search(f"{q} {cat}", offset=off)):
                        if k and k["title"] not in seen:
                            seen.add(k["title"])
                            k["query"] = q
                            got.append(k)
                    time.sleep(1.0)
            out.setdefault(beat, []).extend(got)
            print(f"{beat:10} {q[:50]:50} +{len(got)}", flush=True)
            path.write_text(json.dumps(out, indent=1))
    return out


def sheets(work, beat, per=40, cols=8, cell=(245, 185), series=3, cap=400, tag="r1"):
    """Contact sheets of one beat's candidates not shown before, each cell numbered by its place in
    <work>/shown-<beat>-<tag>.json, for the visual review."""
    from PIL import Image, ImageDraw
    shown = {t for f in work.glob(f"shown-{beat}-*.json") for t in json.loads(f.read_text())}
    by_query = {}
    for f in sorted(work.glob("cand*.json")):
        for c in json.loads(f.read_text()).get(beat, []):
            if c["title"] not in shown and c["title"] not in {x["title"] for x in by_query.get(c["query"], [])}:
                by_query.setdefault(c["query"], []).append(c)
    # one from each query in turn, so the first sheets show the whole range of the beat, not one search's first page
    rounds = [c for grp in zip_longest(*by_query.values()) for c in grp if c]
    cands, count = [], {}
    for c in rounds[:cap]:
        # a bulk upload ("Lower Manhattan Skyline 2025 001..090") shows its first few only
        stem = re.sub(r"[\d_ ()-]+\.\w+$|\d+", "", c["title"])[:25]
        count[stem] = count.get(stem, 0) + 1
        if count[stem] <= series:
            cands.append(c)
    (work / "thumbs").mkdir(exist_ok=True)
    (work / f"shown-{beat}-{tag}.json").write_text(json.dumps([c["title"] for c in cands]))
    (work / f"s2-{beat}-{tag}.json").write_text(json.dumps(cands, indent=1))
    for n in range(0, len(cands), per):
        chunk = cands[n:n + per]
        rows = -(-len(chunk) // cols)
        sheet = Image.new("RGB", (cols * cell[0], rows * (cell[1] + 14)), "white")
        d = ImageDraw.Draw(sheet)
        for i, c in enumerate(chunk):
            t = work / "thumbs" / (re.sub(r"[^A-Za-z0-9]+", "_", c["title"])[:90] + ".jpg")
            if not t.exists():
                t.write_bytes(get(c["thumb"], raw=True))
                time.sleep(0.4)
            im = Image.open(t).convert("RGB")
            im.thumbnail(cell)
            x, y = (i % cols) * cell[0], (i // cols) * (cell[1] + 14)
            sheet.paste(im, (x, y + 14))
            d.text((x + 2, y + 1), f"{n + i} {c['title'][:36]}", fill="black")
        sheet.save(work / f"sh-{beat}-{tag}-{n // per:02d}.jpg", quality=80)
    return len(cands)


def build(work, keep_file="keep.json", beats_file="beats.json"):
    """Download, downscale and write the pool for the titles in <work>/keep.json ({beat: [{"title", "alt"}]})."""
    from PIL import Image
    keep_ = json.loads((work / keep_file).read_text())
    beats = json.loads((work / beats_file).read_text())
    cands = {}
    for f in work.glob("cand*.json"):
        for v in json.loads(f.read_text()).values():
            for c in v:
                cands[c["title"]] = c
    retired = set(json.loads((POOL.parent / "scenes.json").read_text()).get("retired", []))
    photos = []
    for beat, rows in keep_.items():
        (POOL / beat).mkdir(parents=True, exist_ok=True)
        for row in rows:
            if row["title"] in retired:  # scenes.json "retired": no path may pick the file
                continue
            c = cands[row["title"]]
            slug = re.sub(r"[^a-z0-9]+", "-", c["title"].rsplit(".", 1)[0].lower()).strip("-")[:60]
            # the hash keeps two long titles that share a first 60 letters apart
            out = POOL / beat / f"{slug}-{zlib.crc32(c['title'].encode()):08x}.jpg"
            if out.exists() and Image.open(out).width != WIDTH:  # settings changed: shrink the copy we have
                im = Image.open(out).convert("RGB")
                im.resize((WIDTH, round(im.height * WIDTH / im.width)), Image.LANCZOS).save(
                    out, "JPEG", quality=QUALITY, optimize=True, progressive=True)
            if not out.exists():
                # Commons serves thumbnails only at its standard steps; 1920 or 1280, then our own 1400
                step = 1920 if c["width"] >= 1920 else 1280
                url = re.sub(r"/\d+px-", f"/{step}px-", c["thumb"])
                im = Image.open(BytesIO(get(url, raw=True))).convert("RGB")
                im = im.resize((WIDTH, round(im.height * WIDTH / im.width)), Image.LANCZOS)
                im.save(out, "JPEG", quality=QUALITY, optimize=True, progressive=True)  # EXIF (GPS, camera) is left out
                time.sleep(0.5)
            photos.append({"file": c["title"], "path": f"{beat}/{out.name}", "beat": beat,
                           "kind": "hq" if beat == "hq" else "scene", "alt": row["alt"],
                           **({"company": row["company"]} if row.get("company") else {}),
                           "photo_meta": {"creator": c["creator"], "licence": c["licence"],
                                          "file_page": c["file_page"], "title": c["title"]}})
    listed = {p["path"] for p in photos}
    for f in POOL.rglob("*.jpg"):
        if str(f.relative_to(POOL)) not in listed:
            f.unlink()
    (POOL / "manifest.json").write_text(json.dumps({"version": 1, "width": WIDTH, "beats": {k: v for k, v in beats.items() if k != "hq"},
                                                    "photos": photos}, indent=1, ensure_ascii=False))
    return photos


if __name__ == "__main__":
    print(__doc__)
