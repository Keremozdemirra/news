"""Photo and logo provenance: what a post stores about where a picture came from, and the checks that read it back.

photo_meta {creator, licence, file, file_page, title, source} is written when the post is built, from the Commons
file the photo was cut from, so the audit can compare it with the credit line that is drawn on the card. A post whose
photo has no complete meta, a licence outside the allowed list, or a drawn credit that is not the meta's own is held.

logo_meta {name, file, licence, source, source_url} does the same for a company mark: a logo goes on a card only with
a public-domain source or a press-kit entry stored, and never on a story the desk treats as critical for the company.
"""
import datetime
import hashlib
import json
import re
import unicodedata
from pathlib import Path

from . import entities

DESK = Path(__file__).resolve().parent.parent / "desk.json"
OVERRIDE = {}  # tests set a switch here; the file is read otherwise


def on(name):
    """A switch under desk.json "growth" ("photo_meta", "logo_gate"). A missing key reads as off, like desk.growth."""
    if name in OVERRIDE:
        return OVERRIDE[name]
    try:
        return bool(json.loads(DESK.read_text()).get("growth", {}).get(name))
    except (OSError, ValueError):
        return False

SOURCE = "wikimedia-commons"
# the licences a photo may carry: the same list the fetch gate uses (entities.OK_LICENCES), kept in one place
ALLOWED = entities.OK_LICENCES
# no attribution is owed under these, so a file whose author field is empty may be credited to the archive
NO_ATTRIBUTION = re.compile(r"^(CC0(?: 1\.0)?|Public domain)$", re.I)
ARCHIVE_CREATOR = "Wikimedia Commons"
_TAIL = ", via Wikimedia Commons"


def parse_credit(credit):
    """(creator, licence) of "Photo: <creator>, <licence>, via Wikimedia Commons", or ("", "") for any other shape."""
    c = entities.clean_credit((credit or "").strip())
    if not c.startswith("Photo: ") or not c.endswith(_TAIL):
        return "", ""
    creator, sep, lic = c[len("Photo: "):-len(_TAIL)].rpartition(", ")
    return (creator.strip(), lic.strip()) if sep else ("", "")


def render(meta):
    """The credit line a meta stands for; identical to what entities.photo_ok draws."""
    return f"Photo: {meta['creator']}, {meta['licence']}{_TAIL}"


def title_of(filename):
    return re.sub(r"\.\w{2,5}$", "", (filename or "").replace("_", " ")).strip()


def build(filename, credit):
    """The photo_meta for a Commons file and the credit drawn for it, or None when the credit has no creator and
    licence to record (a credit that is not a Commons credit is not provenance)."""
    creator, lic = parse_credit(credit)
    if not filename or not creator or not lic:
        return None
    return {"creator": creator, "licence": lic, "file": filename, "file_page": entities.file_page(filename),
            "title": title_of(filename), "source": SOURCE}


def problems(meta, filename, credit, label="photo"):
    """What is wrong with one photo's provenance; [] when the meta is complete, allowed and is the drawn credit's own."""
    if not isinstance(meta, dict):
        return [f"{label} {filename!r} has no photo_meta"]
    out = []
    missing = [k for k in ("creator", "licence", "file", "file_page", "title") if not (meta.get(k) or "").strip()]
    if missing:
        out.append(f"{label} {filename!r} photo_meta lacks {', '.join(missing)}")
    lic = (meta.get("licence") or "").strip()
    if lic and not ALLOWED.match(lic):
        out.append(f"{label} {filename!r} carries licence {lic!r}, which is not on the allowed list")
    if meta.get("creator") == ARCHIVE_CREATOR and not NO_ATTRIBUTION.match(lic):
        out.append(f"{label} {filename!r} has no named creator, which {lic!r} requires")
    if meta.get("file") and meta["file"] != filename:
        out.append(f"{label} photo_meta is for {meta['file']!r}, the card shows {filename!r}")
    if meta.get("file_page") and filename and meta["file_page"] != entities.file_page(filename):
        out.append(f"{label} {filename!r} photo_meta points at another file page")
    if not missing and entities.clean_credit(credit or "") != render(meta):
        out.append(f"{label} {filename!r} credit differs from photo_meta: drawn {credit!r}")
    return out


def check_post(post):
    """Provenance problems of the post's photo and of each photo its card shows."""
    out = []
    if post.get("photo_file"):
        out += problems(post.get("photo_meta"), post["photo_file"], post.get("credit"))
    for ph in post.get("photos") or []:
        if ph.get("file"):
            out += problems(ph.get("meta"), ph["file"], ph.get("credit"), label="card photo")
    return out


# --- what Commons says about the file that is drawn ------------------------------------------------------------------
#
# photo_meta used to be parsed from the credit string, so the audit compared the string with itself (2026-12-02: 12 of 217
# records credited another photographer or licence than their file's, and five published story frames printed CC BY-SA
# under a record that said CC0). The truth is Commons' own extmetadata for the file the card draws, read when the card is
# built and again before it is published, and the record must equal it.

LIVE = None          # tests and scripts set True/False; None reads the run: live in the desk's own jobs (github.enabled()), not in a test
LOOKUP = None        # a replacement for the Commons call (filename -> imageinfo dict); tests and replays set it
TRUTH_FROM = "2026-12-03"   # a post created from this day on that has a photo must carry a Commons check, or its photo drops
STALE_HOURS = 72     # a Commons check older than this that could not be renewed no longer counts
_TRUTH = {}          # filename -> answer, one lookup per file and run


def live():
    if LIVE is not None:
        return LIVE
    # github.enabled() rather than the variables here: a module that names a credential is frozen against the fixer (tests/test_fixer.py)
    from . import github
    return github.enabled()


def reset_truth():
    _TRUTH.clear()


def _now():
    return datetime.datetime.now(datetime.timezone.utc)


def truth(filename):
    """Commons' answer now for one file, or None when Commons cannot be reached (no answer is not an answer):
    {file, ok, why, creator, licence, credit, sha1, checked_at}. `ok` is entities.photo_verdict's: a free licence, no
    ShareAlike, NonCommercial or NoDerivatives, no agency, not made by AI. `creator` and `licence` are Commons' own
    whether or not the file passes. A file that is not on Commons is {"ok": False, "why": "not on Commons"}.
    One lookup per file and run."""
    if not filename:
        return None
    if filename in _TRUTH:
        return _TRUTH[filename]
    try:
        info = (LOOKUP or entities._commons_info)(filename)
    except (KeyError, IndexError):
        got = {"file": filename, "ok": False, "why": "not on Commons", "creator": "", "licence": "", "credit": "", "sha1": ""}
    except Exception:  # noqa: BLE001  unreachable, rate limited, malformed: unknown, not a verdict; asked again next time
        return None
    else:
        ok, credit, why, who, lic = entities.photo_verdict(info)
        got = {"file": filename, "ok": ok, "why": why, "creator": who, "licence": lic, "credit": credit,
               "sha1": (info.get("sha1") or "")}
    got["checked_at"] = _now().isoformat(timespec="seconds")
    _TRUTH[filename] = got
    return got


def _files(post):
    """[(label, file, credit, meta)] of every photo the card draws: the post's own and each of a two-photo card."""
    out = []
    if post.get("photo_file"):
        out.append(("photo", post["photo_file"], post.get("credit"), post.get("photo_meta")))
    for ph in post.get("photos") or []:
        if ph.get("file") and ph["file"] != post.get("photo_file"):
            out.append(("card photo", ph["file"], ph.get("credit"), ph.get("meta")))
    return out


def sha256(path):
    try:
        return hashlib.sha256(Path(path).read_bytes()).hexdigest()
    except OSError:
        return ""


def refresh_truth(post, img_dir=None):
    """Read Commons again for every photo the post draws and keep the answers on the record as post["photo_truth"]
    ({at, files: {file: answer}, drawn_sha256}); the audit reads them, not the credit string. Does nothing offline
    (live() false) and keeps the earlier answer when Commons cannot be reached. `img_dir`: the post's media folder, to read
    the drawn photo.jpg again. Returns True when every file was answered now."""
    files = _files(post)
    if not files or not live():
        return False
    got, every = {}, True
    for _, f, _, _ in files:
        t = truth(f)
        if t is None:
            every = False
        else:
            got[f] = t
    old = post.get("photo_truth") or {}
    if got:
        post["photo_truth"] = {"at": _now().isoformat(timespec="seconds"), "files": {**(old.get("files") or {}), **got},
                               "drawn_sha256": old.get("drawn_sha256", "")}
        if not every:
            post["photo_truth"]["at"] = old.get("at") or post["photo_truth"]["at"]
    if img_dir is not None and (Path(img_dir) / "photo.jpg").exists() and post.get("photo_truth"):
        post["photo_truth"]["drawn_sha256"] = sha256(Path(img_dir) / "photo.jpg")
    return every


def truth_problems(post, now=None):
    """What is wrong with the post's photos when read against Commons (post["photo_truth"], refresh_truth): a licence the
    desk may not draw under text (ShareAlike, NonCommercial, NoDerivatives, an agency, US-only, AI-made), a credit whose
    creator or licence is not Commons' for that file, a file replaced on Commons since the card was cut, a drawn
    image that is no longer the one that was cut. A post made from TRUTH_FROM with a photo and no Commons check at all has
    a problem too, in a live run; older posts and offline runs are not asked."""
    files = _files(post)
    if not files:
        return []
    tr = post.get("photo_truth") or {}
    out, now = [], now or _now()
    if not tr:
        if live() and (post.get("created") or "") >= TRUTH_FROM:
            return [f"{label} {f!r} was never checked against Commons" for label, f, _, _ in files]
        return []
    try:
        age = (now - datetime.datetime.fromisoformat(tr["at"])).total_seconds() / 3600
    except (KeyError, ValueError):
        age = 0
    for label, f, credit, meta in files:
        t = (tr.get("files") or {}).get(f)
        if not t:
            out.append(f"{label} {f!r} has no Commons check")
            continue
        if age > STALE_HOURS and live():
            out.append(f"{label} {f!r} could not be checked against Commons for {int(age)} hours")
            continue
        if not t.get("ok"):
            out.append(f"{label} {f!r} may not be drawn: {t.get('why')} (Commons: {t.get('creator') or '?'}, {t.get('licence') or '?'})")
            continue
        drawn = parse_credit(credit)
        if drawn != (t["creator"], t["licence"]):
            out.append(f"{label} {f!r} is credited {credit!r}, Commons says {t['credit']!r}")
        if isinstance(meta, dict) and meta.get("commons_sha1") and t.get("sha1") and meta["commons_sha1"] != t["sha1"]:
            out.append(f"{label} {f!r} was replaced on Commons after the card was cut")
    stored = (post.get("photo_meta") or {}).get("drawn_sha256")
    if stored and tr.get("drawn_sha256") and stored != tr["drawn_sha256"]:
        out.append(f"the photo drawn for {post.get('photo_file')!r} is not the image that was cut and checked")
    return out


def dhash(data):
    """A 64-bit difference hash of an image's bytes (9x8 grey, decoded by ffmpeg like focus does; Pillow is the build's
    alone, see test_game_feel): two crops and re-encodings of one photo are a few bits apart, two photos are not. None when
    the bytes are not an image or ffmpeg is missing."""
    import tempfile
    from . import focus
    with tempfile.TemporaryDirectory() as d:
        f = Path(d) / "x"
        f.write_bytes(data)
        raw = focus._decode(f, 9, 8)
    if raw is None:
        return None
    px = [0.299 * raw[i] + 0.587 * raw[i + 1] + 0.114 * raw[i + 2] for i in range(0, len(raw), 3)]
    bits = 0
    for y in range(8):
        for x in range(8):
            bits = (bits << 1) | (px[y * 9 + x] > px[y * 9 + x + 1])
    return bits


def distance(a, b):
    return bin(a ^ b).count("1")


def build_verified(filename, credit, source=None, drawn=None):
    """photo_meta for a file from Commons' own record of it (truth), not from the credit string: {creator, licence, file,
    file_page, title, source} plus verified_at, commons_sha1, source_sha256 (the downloaded image the card was cut from)
    and drawn_sha256 (the photo.jpg the site shows). Offline, or with Commons silent, it is build(): the parsed credit."""
    t = truth(filename) if live() else None
    if not t or not t.get("creator") or not t.get("licence"):
        return build(filename, credit)
    meta = {"creator": t["creator"], "licence": t["licence"], "file": filename, "file_page": entities.file_page(filename),
            "title": title_of(filename), "source": SOURCE, "verified_at": t["checked_at"], "commons_sha1": t["sha1"]}
    src = Path(source) if source else entities.CACHE / entities.cache_name(filename)
    if src.exists():
        meta["source_sha256"] = sha256(src)
    if drawn and Path(drawn).exists():
        meta["drawn_sha256"] = sha256(drawn)
    return meta


def seal(post, img_dir=None):
    """At build: the photo_meta of the post and of each photo of its card, from Commons, and the Commons check kept on
    the record (post["photo_truth"]) for the audit."""
    refresh_truth(post, img_dir)
    drawn = Path(img_dir) / "photo.jpg" if img_dir else None
    meta = build_verified(post.get("credit_file") or post.get("photo_file"), post.get("credit"), drawn=drawn)
    if meta:
        post["photo_meta"] = meta
    for ph in post.get("photos") or []:
        ph["meta"] = build_verified(ph.get("file"), ph.get("credit"))
    if post.get("photo_truth") and meta and meta.get("drawn_sha256"):
        post["photo_truth"]["drawn_sha256"] = meta["drawn_sha256"]


# --- alt text ------------------------------------------------------------------------------------------------------

_ALTS = {}


def _known_alts():
    """{Commons file: {alt, ...}} of every hand-written description the desk holds (scenes.json, the offline photo pool)."""
    if _ALTS:
        return _ALTS
    out = {}

    def walk(x):
        if isinstance(x, dict):
            if x.get("file") and x.get("alt"):
                out.setdefault(x["file"], set()).add(x["alt"])
            for v in x.values():
                walk(v)
        elif isinstance(x, list):
            for v in x:
                walk(v)
    for path in (Path(__file__).with_name("scenes.json"), Path(__file__).with_name("photopool") / "manifest.json"):
        try:
            walk(json.loads(path.read_text()))
        except (OSError, ValueError):
            pass
    _ALTS.update(out)
    return _ALTS


def alt_belongs(alt, filename):
    """The alt text was written for this Commons file: a scene's own description (scenes.json, photo pool) or an archive
    photo of a leader whose name the file carries. A description picked for an earlier photo is not (audit 2026-12-02:
    "A bulk carrier at a grain terminal" under a steel mill, "Electric car charging points" under Ford's headquarters)."""
    if not alt or not filename:
        return False
    if alt in _known_alts().get(filename, ()):
        return True
    m = re.match(r"Archive photo of (.+?), chief executive of ", alt)
    return bool(m and m.group(1).split()[-1].lower() in filename.lower())


def own_alt(post):
    """The stored photo_alt when it describes the photo now on the post, else "". A post written since 2026-12-02 says which
    file its alt was written for (photo_alt_file); an older one is checked against the descriptions the desk holds."""
    alt, file_ = (post.get("photo_alt") or "").strip(), post.get("photo_file") or ""
    if not alt or not file_:
        return ""
    if post.get("photo_alt_file"):
        return alt if post["photo_alt_file"] == file_ else ""
    return alt if alt_belongs(alt, file_) else ""


def photo_description(post):
    """What the photo on the card shows, for a screen reader: its own description when one belongs to it, a portrait line
    for a named person whose surname the file carries, else "Archive photo" with the story's company or venue when the file
    names it. Never the file name itself (28 Dec 2026: a page read out a Commons title in Chinese and pinyin). "" with no photo."""
    if not post.get("photo_file"):
        return ""
    if a := own_alt(post):
        return a
    person = (post.get("person") or "").strip()
    if person and person.split()[-1].lower() in post["photo_file"].lower():
        return f"Archive portrait of {person}"
    for name in (post.get("company"), post.get("venue"), *(post.get("orgs") or [])):
        if name and re.search(rf"\b{re.escape(name)}\b", post["photo_file"].replace("_", " "), re.I):
            return f"Archive photo: {name}"
    return "Archive photo"


def platform_description(post):
    """What the photo shows, for the alt text of a platform image: only a description written in English for this very
    photo (own_alt) or the portrait line for the story's named person. Never the file-title fallback of photo_description:
    on 2 Dec 2026 28 of 81 recent posts would have gone out as "Archive photo: <Commons file name>", five of them in
    Russian or Slovene (Bluesky 3n3mtsbpa622q). "" with no photo or when nothing trustworthy is known."""
    if not post.get("photo_file"):
        return ""
    got = own_alt(post)
    if not got:
        person = (post.get("person") or "").strip()
        if person and person.split()[-1].lower() in post["photo_file"].lower():
            got = f"Archive portrait of {person}"
    # Latin script only: a description in another script is a pasted foreign title, not English
    if any(ch.isalpha() and not unicodedata.name(ch, "").startswith("LATIN") for ch in got):
        return ""
    return got


def alt_problems(post):
    """A stored alt that describes another photo than the one on the post."""
    if post.get("photo_alt") and post.get("photo_file") and not own_alt(post):
        return [f"photo_alt {post['photo_alt']!r} was written for another photo than {post['photo_file']!r}"]
    return []


# --- logos -------------------------------------------------------------------------------------------------------

LOGO_SOURCES = ("public-domain", "free-licence", "press-kit")
# a story about the company's own trouble never carries its mark: a logo beside "sues", "fraud" or "lays off" reads
# as the company speaking, or as an endorsement of the allegation
CRITICAL = re.compile(
    r"\b(sues?|sued|suing|lawsuits?|class action|indict\w*|convicted|sentenced|"
    r"fraud\w*|scam\w*|embezzl\w*|bribe\w*|money laundering|insider trading|"
    r"lay(?:s|ing)? off|laid off|layoffs?|job cuts?|cuts? \d[\d,]* jobs|redundanc\w+|"
    r"dies?|died|death|deaths|killed|fatal\w*|bankrupt\w*|insolven\w*)\b", re.I)


def critical(text):
    m = CRITICAL.search(text or "")
    return m.group(0) if m else ""


# What a face must never stand beside: everything CRITICAL holds, entities.NEGATIVE (probe, breach, fine, arrest, recall,
# scandal, plunge, ban ...) and the verbs a headline uses for trouble. "OpenAI faces FTC probe" returned Sam Altman's
# portrait (audit 2026-12-02): a face beside bad news reads as an accusation of the person. The logo rule keeps the
# narrower CRITICAL (the audit holds a queued post on it, so widening it would hold strong stories already queued, and
# "fine-tuned", "fine margins", "Microsoft Recall" would strip honest logos); templates.assets and leaders use this one,
# which only ever takes a face off a card that is drawn from now on.
FACE_NEGATIVE = re.compile(
    r"\b(faces?|facing|cyber-?attacks?|ransomware|leaks?|leaked|burn(?:s|ing)?|fires?|fired|firing|ousted|resigns?|steps? down|"
    r"suspend\w*|sanction\w*|antitrust|shut(?:s|ting)? down|shutdowns?|halts?|halted|raid\w*|warrants?|subpoena\w*|"
    r"charges?|indict\w*|plea|guilty|accus\w+|allegations?|alleged|blame\w*|crisis|cuts?|slash\w*|writes? off|write-?offs?|"
    r"downgrad\w+|default\w*|sink|sinks|sank|slides?|slid|falls?|fell|drops?|dropped|hit by|knocks?|knocked|"
    r"probes?|probed|investigat\w+|breach\w*|hack(?:s|ed|ers?|ing)?|arrest\w*|recalls?|recalled|fined|(?:fines?|penalt\w+) of|"
    r"penalt\w+|outages?|threat\w*|warns? of|dispute|clash\w*|backlash|controvers\w+|apolog\w+|withdraws?|withdrawn|pulls?|cancel\w*|"
    r"delays?|delayed|blocks?|blocked|rejects?|rejected|loses?|lost|fails?|failed|failure|flaw|vulnerab\w+|exploit\w*)\b", re.I)


FINE_ADJ = re.compile(r"\bfines?(?=[- ](?:tun\w*|margins?|print|detail\w*|dining|art|tooth|grain\w*)\b)", re.I)


def negative(text):
    """The word that makes a headline bad news for the people and companies in it, or "". Faces and badges are kept off it."""
    # "fine" is trouble only as a penalty: "fine-tuned model", "fine margins" are not
    t = FINE_ADJ.sub("", text or "")
    m = CRITICAL.search(t) or entities.NEGATIVE.search(t) or FACE_NEGATIVE.search(t)
    return m.group(0) if m else ""


def logo_problems(post):
    """A logo needs a stored public-domain or press-kit source, and the story must not be critical."""
    names = [n for n in post.get("logo_names") or [] if n]
    if not names:
        return []
    out = []
    hit = critical(" ".join(post.get("headlines") or []))
    if hit:
        out.append(f"logo on a critical story ({hit!r}): the company is named in text only")
    metas = {m.get("name"): m for m in post.get("logo_meta") or [] if isinstance(m, dict)}
    for n in names:
        m = metas.get(n)
        if not m:
            out.append(f"logo {n!r} has no stored source")
        elif m.get("source") not in LOGO_SOURCES or not (m.get("source_url") or "").startswith("https://"):
            out.append(f"logo {n!r} source {m.get('source')!r} is not a public-domain or press-kit source with a page")
        elif m["source"] == "public-domain" and not NO_ATTRIBUTION.match((m.get("licence") or "").strip()):
            out.append(f"logo {n!r} is marked public domain but its licence is {m.get('licence')!r}")
        elif m["source"] == "free-licence" and not entities.FREE_LOGO_LICENCE.match((m.get("licence") or "").strip()):
            out.append(f"logo {n!r} is marked free-licence but its licence is {m.get('licence')!r}")
    return out
