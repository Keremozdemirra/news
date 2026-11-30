"""Photo and logo provenance: what a post stores about where a picture came from, and the checks that read it back.

photo_meta {creator, licence, file, file_page, title, source} is written when the post is built, from the Commons
file the photo was cut from, so the audit can compare it with the credit line that is drawn on the card. A post whose
photo has no complete meta, a licence outside the allowed list, or a drawn credit that is not the meta's own is held.

logo_meta {name, file, licence, source, source_url} does the same for a company mark: a logo goes on a card only with
a public-domain source or a press-kit entry stored, and never on a story the desk treats as critical for the company.
"""
import json
import re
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
