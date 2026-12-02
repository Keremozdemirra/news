"""Photo and logo provenance: what a post stores about where a picture came from, and the checks that read it back.

photo_meta {creator, licence, file, file_page, title, source} is written when the post is built, from the Commons
file the photo was cut from, so the audit can compare it with the credit line that is drawn on the card. A post whose
photo has no complete meta, a licence outside the allowed list, or a drawn credit that is not the meta's own is held.

logo_meta {name, file, licence, source, source_url} does the same for a company mark: a logo goes on a card only with
a public-domain source or a press-kit entry stored, and never on a story the desk treats as critical for the company.
"""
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
    for a named person whose surname the file carries, else the file's title behind an "Archive photo" label. "" with no photo."""
    if not post.get("photo_file"):
        return ""
    if a := own_alt(post):
        return a
    person = (post.get("person") or "").strip()
    if person and person.split()[-1].lower() in post["photo_file"].lower():
        return f"Archive portrait of {person}"
    t = Path(post["photo_file"]).stem.replace("_", " ")
    t = re.sub(r"\([^)]*\)", " ", t)
    t = re.sub(r"\b\d{4}-\d{2}-\d{2}\b|\b\d{5,}\b|\b\d{8}\b|\b(19|20)\d{2}\b", " ", t)
    t = re.sub(r"\s+", " ", t).strip(" -,.")
    return f"Archive photo: {t}" if t else ""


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

LOGO_SOURCES = ("public-domain", "press-kit")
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
    return out
