"""A queued post as a voiced, picture-led Short, with no hand script: aidaily/newsshort.py fed from the post itself.

The beats come from the post's spoken script (spoken.write, the desk's own gate) or, when the model or its gate gives none, from the
published dek and body (platforms.why_it_matters) with the outlets named at the end. The pictures come from the desk's own picker
(covers.cover_photo, called again with each picture already taken passed over: the named person, the company, the place the headline
names, the company's leader, a vetted place view), every one re-read through newsshort.fetch_photo (licence, wire/handout/composite
refusal, derivative parents, reviewed Flickr owner). Each picture appears in one contiguous run: newsshort.resolve_unclear holds the
picture on screen in another framing when nothing unused is left, so a Short never waits on a picture it does not have.

A picture of a person goes into a named shot only when nobody else's face can be in the frame. With no face library on the Linux runner,
a skin-tone head finder (focus.py's blobs at 128 px) marks the head and every other head-like blob; a picture with others is given those boxes and
newsshort.shift_clear moves the window clear of them or the picture is swapped; a picture with no head found is used only when its file
name says portrait/official/headshot; any other is left out of the named shots (it can still not be used at all). The finder is a
heuristic: it misses faces it cannot see as skin. Where it fails the picture is dropped or held, never a different person named.
"""
import difflib
import re
import shutil
import tempfile
from datetime import datetime, timedelta
from pathlib import Path

from . import bigstory
from . import desk
from . import entities
from . import focus as FO
from . import narration
from . import newsshort as N
from . import voicedbrief as VB

MAX_PICTURES = 10
DECODE_W = 128  # wide enough for the small faces of a group photo (measured on the 7 Dec pictures: 64 px saw none of the ballroom's)
HEAD_MIN_AREA, OTHER_MIN_AREA = 0.012, 0.0015  # blob area as a share of the decode: the main head, and any other head-like blob
NUMBER = re.compile(r"(\$|€|£)?\s?(\d[\d,]*(?:\.\d+)?)\s?(thousand|million|billion|trillion|percent|%)?", re.I)
SUFFIX = {"thousand": "K", "million": "M", "billion": "B", "trillion": "T"}
PERSON_FILE = re.compile(r"\b(?:Dr|Mr|Mrs|Ms|Prof|Sen|Rep|Gen|Adm|Gov)\.?\s|portrait|headshot|official photo", re.I)


def cfg(name, default):
    return desk.CONFIG.get("growth", {}).get(name, default)


def narrated_today():
    """Distinct stories with a video voiced on the ElevenLabs plan today (narration.py's voice is free and not counted). The Short and the trial Reel of a story share one video, so one voice counts once:
    a Short's record is keyed by the story id, a trial Reel's names its story."""
    from . import shorts
    day = f"{desk.now():%Y-%m-%d}"
    ids = {k for k, v in shorts._state().get("attempted", {}).items() if v.get("narrated") and v.get("voice") != narration.VOICE and (v.get("at") or "").startswith(day)}
    ids |= {r["post"] for r in desk._load(desk.STATE / "trial-reels.json", {}).get("reels", []) if r.get("narrated") and r.get("voice") != narration.VOICE and (r.get("attempted") or "").startswith(day)}
    return len(ids)


def voice_for(post, n_pics):
    """(voiced, plan): the gate (switch, key, credits) first, then the selector (voiceplan.decide). The plan is the record kept with the video."""
    from . import voiceplan
    if not voice_wanted():
        return False, {"voiced": False, "why": "voice gate: off, no key, the day's voices used or no credits"}
    plan = voiceplan.decide(post, n_pics, narrated_today())
    return plan["voiced"], plan


def voice_wanted():
    """Narration is on (growth.shorts_voice), the key is in the environment (or this Mac's keychain), today's narrated videos are under
    growth.shorts_voice_per_day, and the month's characters have room (voice.credits_ok). The key is read, never written or logged.
    When the credits are what fails, state/voice.json says so (the health check reports it) and the video is made in the same look, silent."""
    from . import voice
    if not voice.on():
        return False
    if narrated_today() >= int(cfg("shorts_voice_per_day", 1)):
        return False
    key = voice.api_key()
    if not key:
        return False
    if voice.credits_ok(key):
        return True
    desk._save(desk.STATE / "voice.json", {"exhausted_at": desk.now().isoformat(timespec="seconds")})
    return False


# ---- one video for both lanes ---------------------------------------------------------------------------------------------------

# The design stamp of a built video: a hash of the source files that decide how it looks. A file built under another stamp is never posted
# again by the other lane: on 2026-12-09 a Short rendered before the beats and silent-design fixes went out a second time as an Instagram
# Reel, one photo for 20 seconds, silent. The stamp used to be a string raised by hand; nobody raised it when the look changed. These are
# the modules the build draws with: newsshort (layout, beats, captions), this file (the plan), briefmotion (camera, canvas, screenshots),
# cardvideo (layer rendering), focus and cutout (head finding, mattes). Raw bytes, so any edit to them (a comment too) makes the old files
# stale: a rebuild costs one render, a stale file costs a post. templates and video are left out: the build uses only their escape and CSS helpers.
DESIGN_FILES = ("newsshort.py", "autoshort.py", "clipshort.py", "briefmotion.py", "cardvideo.py", "focus.py", "cutout.py",
                "footage.py", "people.py")   # what may stand for a story (stands_for): a video built under another rule is built again


def design_stamp(root=None, files=DESIGN_FILES):
    """"d-" and ten hex digits of the SHA-256 over the named source files (name and bytes, in order). A missing file counts as its own name only."""
    import hashlib
    root = Path(root) if root else Path(__file__).resolve().parent
    h = hashlib.sha256()
    for name in files:
        h.update(name.encode() + b"\0")
        try:
            h.update((root / name).read_bytes())
        except OSError:
            h.update(b"missing")
    return "d-" + h.hexdigest()[:10]


VIDEO_DESIGN = design_stamp()  # once, at import: one process never changes its mind about its own look


# what the video gate (videogate.py) needs to judge a shared file again: the beat plan, what each beat shows, and how it was built
REGISTER_KEYS = ("structure", "layout", "seconds", "narrated", "voice", "voice_plan", "credits", "credit", "beats", "beat_keys", "silent_build",
                 "footage_seconds", "footage", "clip_audio", "window", "transcript", "label", "sound", "files")
CLIP_KEY = "photo:clip.jpg"  # beat_keys of a beat that plays the story's own footage (story_clip's still is clip.jpg)


def footage_seconds(info):
    """Seconds of the story's own moving footage in a built video, from its info: the build's own count, else its beats and beat keys."""
    if info.get("footage_seconds") is not None:
        return float(info["footage_seconds"])
    return round(sum(b[1] - b[0] for b, k in zip(info.get("beats") or [], info.get("beat_keys") or []) if k == CLIP_KEY), 2)


def footage_known(post_id):
    """True when this process already knows footage of the story's own event: a video-desk clip that confirms it, or a search that found
    one this run (shorts.event_clip). No network."""
    from . import shorts, videodesk
    return bool(videodesk.pick({"id": post_id}) or shorts._CLIPS.get(post_id))


_STALE_SAID = set()


def register(post_id, relpath, info, lane="trial"):
    """Record a built video of a story (a path under media/) so the other lane posts it instead of rendering again."""
    reg = desk._load(desk.STATE / "built-videos.json", {})
    reg[post_id] = {"file": relpath, "lane": lane, "at": desk.now().isoformat(timespec="seconds"), "design": VIDEO_DESIGN,
                    "info": {k: info.get(k) for k in REGISTER_KEYS if info.get(k) is not None}}
    cutoff = (desk.now() - timedelta(days=3)).isoformat(timespec="seconds")
    desk._save(desk.STATE / "built-videos.json", {k: v for k, v in reg.items() if v.get("at", "") >= cutoff})


def unregister(post_id):
    """Forget a built video: the gate refused it, so neither lane posts that file again."""
    reg = desk._load(desk.STATE / "built-videos.json", {})
    if reg.pop(post_id, None) is not None:
        desk._save(desk.STATE / "built-videos.json", reg)
        return True
    return False


REFUSED_HOURS = 24


def refuse(post_id, why):
    """The judge saw a fault in this story's video: neither the Short nor the trial Reel is made of the story for a day, and the file is
    forgotten. No second build is tried: what the judge names cannot be sorted safely into "only the map" and "something else"."""
    f = desk.STATE / "refused-videos.json"
    cutoff = (desk.now() - timedelta(hours=REFUSED_HOURS)).isoformat(timespec="seconds")
    rows = {k: v for k, v in desk._load(f, {}).items() if v.get("at", "") >= cutoff}
    desk._save(f, {**rows, post_id: {"at": desk.now().isoformat(timespec="seconds"), "why": str(why)[:200]}})
    unregister(post_id)
    from . import trialreel
    st = trialreel._state()
    if (st.get("pending") or {}).get("post") == post_id:   # now, not at the next send: after a day the refusal ends, the file may not come back
        print(f"trial: the waiting Reel of {post_id} is dropped, its story's video was refused")
        st["pending"] = None
        trialreel._save(st)


def refused(post_id):
    """Why the judge refused a video of this story in the last day, or ""."""
    v = desk._load(desk.STATE / "refused-videos.json", {}).get(post_id)
    return (v.get("why") or "refused") if v and desk.now() - datetime.fromisoformat(v["at"]) < timedelta(hours=REFUSED_HOURS) else ""


def uploaded_shorts(max_age_hours=36):
    """[post id] of the stories whose video went to YouTube as a Short (newest first) and whose file is still on disk: the trial lane posts
    each of these as a trial Reel first, the same mp4, with no second render or voice."""
    reg = desk._load(desk.STATE / "built-videos.json", {})
    rows = [(r["at"], pid) for pid, r in reg.items() if r.get("lane") == "short" and r.get("design") == VIDEO_DESIGN and (desk.MEDIA / r["file"]).exists()
            and desk.now() - datetime.fromisoformat(r["at"]) <= timedelta(hours=max_age_hours)]
    return [pid for _, pid in sorted(rows, reverse=True)]


def shared(post_id, max_age_hours=36):
    """(path, info) of a video already built for this story under the current design that is still on disk and recent, or None."""
    rec = desk._load(desk.STATE / "built-videos.json", {}).get(post_id)
    if not rec or rec.get("design") != VIDEO_DESIGN:
        return None
    path = desk.MEDIA / rec["file"]
    if not path.exists() or desk.now() - datetime.fromisoformat(rec["at"]) > timedelta(hours=max_age_hours):
        return None
    info = dict(rec.get("info") or {})
    if not footage_seconds(info) and footage_known(post_id):
        # 14 Dec 2026: a video built on photos before the desk found the story's own clip would have been posted as is in the other lane
        if post_id not in _STALE_SAID:
            _STALE_SAID.add(post_id)
            print(f"autoshort: {post_id}: its built video has no footage and the story's own clip is here now: it is built again")
        return None
    return path, info


def voice_id():
    """The Short's voice: growth.shorts_voice_id when set, else the newsreader the owner picked (voicedbrief.VOICE_ID)."""
    return (cfg("shorts_voice_id", "") or "").strip() or VB.VOICE_ID


# ---- script ------------------------------------------------------------------------------------------------------------------

def sentences_of(text):
    # "Senator Adam B. Schiff and ..." was cut at the initial and the beat read "Schiff and ..." (10 Dec 2026): the desk's own splitter knows better
    from .copy import sentences
    out = [s.strip() for s in sentences(text)]
    return [_ended(s) for s in out]


def _ended(s):
    # a quote that closes on its own stop takes no second one: the Eisenkot Short read '"national rupture and division.".' (11 Dec 2026)
    s = re.sub(r"([.!?])([\"'\u201d\u2019)]+)[.]+$", r"\1\2", s)
    return s if re.search(r"[.!?][\"'\u201d\u2019)]*$", s) else s + "."


def script_for(post, script=None, write=None):
    """The sentences to speak: the given script, the spoken script the desk's gate passed, or the published copy. Returns a list."""
    from . import shorts
    from . import spoken
    text = script
    if not text:
        try:
            text, problems = (write or spoken.write)(post)
            if problems:
                text = ""
        except Exception as e:  # noqa: BLE001  no model, no script: the published copy is the script
            print(f"autoshort: no spoken script, using the published copy: {str(e)[:120]}")
            text = ""
    sents = sentences_of(text)
    if not sents:
        head = post["headlines"][0].strip()
        sents = [_ended(head)]
        for sent in spoken.sentences(" ".join([post.get("dek") or "", post.get("body") or ""])):
            sent = sent.strip()
            if 4 <= len(sent.split()) and len(sent) <= 220 and _overlap(sent, head) < 0.8 and all(_overlap(sent, x) < 0.8 for x in sents):
                sents.append(_ended(sent))
            if len(sents) >= 5:
                break
    # no "X reported the story." at the end (20 of 32 Shorts closed on it, 21 Dec 2026): the description names the outlets
    return sents[:8]


def callout_for(sentence):
    """(big, small) for a number the sentence speaks, or None: "$300 million" -> "$300M", "5%" -> "5%"; a year is none."""
    for m in NUMBER.finditer(sentence):
        cur, num, unit = m.group(1) or "", m.group(2), (m.group(3) or "").lower()
        digits = re.sub(r"\D", "", num)
        if not digits or (not cur and not unit and not re.fullmatch(r"(?:19|20)\d\d", digits) and len(digits) < 3):
            continue
        if unit in ("%", "percent"):
            return f"{num}%", ""
        if unit in SUFFIX:
            return f"{cur}{num}{SUFFIX[unit]}", ""
        short = re.match(r"(bn|tn|m|k)\b", sentence[m.end():]) if cur and not unit else None
        if short:  # "a £45m move" stood on the card as "£45"
            return f"{cur}{num}{ {'bn': 'B', 'tn': 'T', 'm': 'M', 'k': 'K'}[short.group(1)]}", ""
        if re.fullmatch(r"(?:19|20)\d\d", digits) and not cur:
            continue  # a year is a date, not a figure: "2028" stood in large type across a portrait (11 Dec 2026)
        if cur:
            return f"{cur}{num}", ""
    return None


def shot_count(sentence):
    n = len(sentence.split())
    return 1 if n <= 8 else 2 if n <= 17 else 3


# ---- pictures ----------------------------------------------------------------------------------------------------------------

def head_boxes(path):
    """(main head box or None, [other head-like boxes]) of the photo as fractions (x0, y0, x1, y1), from focus.py's skin-tone blobs on
    a 64 px decode. A box runs from above the blob (hair) to a head's height below its top; margins are generous on purpose."""
    size = FO.jpeg_size(path)
    if not size:
        return None, []
    w = DECODE_W
    h = max(8, round(w * size[1] / size[0]))
    raw = FO._decode(path, w, h)
    if raw is None:
        return None, []
    found = []
    for pts in FO.blobs(FO.skin_mask(raw, w, h)):
        area = len(pts) / (w * h)
        if area < OTHER_MIN_AREA:
            continue
        xs, ys = [p[0] for p in pts], [p[1] for p in pts]
        x0, x1, y0, y1 = min(xs), max(xs), min(ys), max(ys)
        fill = len(pts) / ((x1 - x0 + 1) * (y1 - y0 + 1))
        bw = x1 - x0 + 1
        if bw < 0.05 * w or fill < 0.35 or FO.backdrop_strip(x0, x1, y0, y1, w):
            continue
        head_h = min(1.15 * bw, y1 - y0 + 1)
        box = (max(0.0, (x0 - 0.25 * bw) / w), max(0.0, (y0 - 0.45 * head_h) / h), min(1.0, (x1 + 1 + 0.25 * bw) / w), min(1.0, (y0 + head_h + 0.2 * head_h) / h))
        found.append((area * (1.2 - (y0 + y1) / 2 / h) * (fill + 0.3), area, box))
    if not found:
        return None, []
    found.sort(reverse=True)
    main = found[0][2] if found[0][1] >= HEAD_MIN_AREA else None
    rest = [b for _, _, b in found[1:]] if main else [b for _, _, b in found]
    if main:  # glasses, a beard or a collar split one face into several blobs, and a neck or hand sits below it: only blobs clear of the
        mw, mh = main[2] - main[0], main[3] - main[1]  # main head's own neighbourhood are other people's faces
        zone = (main[0] - 0.3 * mw, main[1] - 0.3 * mh, main[2] + 0.3 * mw, main[3] + 1.2 * mh)
        rest = [b for b in rest if not N.overlaps(zone, b)]
    return main, rest


def prominent_face(path):
    """True when a picture that is not of a person nevertheless shows a face at a size that reads as its subject (two women at a stock exchange in
    2014 under "London Stock Exchange"): a skin-toned blob of face proportions that takes 3-12% of the picture. Warm backdrops (a shop front, a
    trolley screen) make blobs that are too big or the wrong shape, and small crowds fall under the size: neither counts."""
    size = FO.jpeg_size(path)
    if not size:
        return False
    w = DECODE_W
    h = max(8, round(w * size[1] / size[0]))
    raw = FO._decode(path, w, h)
    if raw is None:
        return False
    for pts in FO.blobs(FO.skin_mask(raw, w, h)):
        xs, ys = [q[0] for q in pts], [q[1] for q in pts]
        bw, bh = max(xs) - min(xs) + 1, max(ys) - min(ys) + 1
        if 0.03 <= len(pts) / (w * h) <= 0.12 and 0.12 <= bw / w <= 0.6 and 0.8 <= bh / bw <= 1.6 and len(pts) / (bw * bh) >= 0.5:
            return True
    return False


def mark_faces(pic, named):
    """Fill head/others/solo/group on a picture of a named person. Returns the picture."""
    if not named:
        return pic
    main, others = head_boxes(pic["path"])
    official = bool(FO.FACE_NAME.search(pic.get("name", "")))
    if others and (main or official):
        pic.update(group=True, head=main, others=others) if main else pic.update(group=True)
    elif main:
        pic.update(solo=True)
    elif official:
        pic.update(solo=True)
    return pic


# a title before a full name ("Ukrainian President Volodymyr Zelenskyy"): read in lower case, so it is the role and not part of the name
TITLE_WORD = re.compile(r"\b(?:Vice President|President|Prime Minister|Minister|Chancellor|Senator|Governor|Secretary|Mayor|Judge|Justice|Premier|Speaker)(?= [A-Z][a-z]+ [A-Z][a-z])")


def label_for(kind, post, file_name, people=()):
    """The name line a picture may carry: the named person for a person's picture; the venue the post names for a place picture; the company
    only when the file's own title names it (a SpaceX building, not the Times building filed under the same story). Otherwise none: the shot
    carries only its File photo label, never a name the picture does not show."""
    from . import entities
    if kind == "person":
        # the post's photo may be of another person the story names: the name comes from the picture's own file, never from the record alone
        # (Zelenskyy's portrait carried "Marco Rubio, US Secretary of State", 10 Dec 2026). `people`: the other names in the text
        names = [n for n in (post.get("person", ""), *people) if n and entities.file_names(n, file_name)]
        return {"who": names[0]} if names else {}
    venue, company = (post.get("venue") or "").strip(), (post.get("company") or "").strip()
    if kind == "place" and venue:
        return {"place": venue}
    if company and company.lower() in file_name.lower():
        return {"place": company}
    return {}


NAME = re.compile(r"((?:[a-z]+ ){0,3})([A-Z][a-z]+(?:[-'][A-Z][a-z]+)? (?:[A-Z][a-z]+(?:[-'][A-Z][a-z]+)?)(?: [A-Z][a-z]+)?)")
NOT_PERSON = re.compile(r"\b(?:Stock|Exchange|Bank|Party|Court|Council|Commission|Union|Street|House|Office|Department|Ministry|Times|Post|Journal|News|Group|"
                        r"Holdings|Capital|Fund|Treasury|Parliament|Senate|Congress|Reserve|Airlines?|Airways|Motors|Systems|Technologies)\b")
ROLE_WORDS = {"party", "shadow", "prime", "minister", "chancellor", "president", "senator", "governor", "secretary", "chief", "executive", "chair", "chairman",
              "leader", "mayor", "judge", "justice", "director", "ceo", "attorney", "general", "treasurer", "premier", "speaker"}


def named_people(text, limit=4):
    """[(name, role)] of the people a text names in full ("Kemi Badenoch", "Andrew Griffith"), with the role words just before the name
    ("shadow chancellor"): the picker's current-role rule reads them. Organisations and places are dropped by shape and by Wikidata (is_human)."""
    from . import entities as E
    out, seen = [], set()
    for m in NAME.finditer(TITLE_WORD.sub(lambda t: t.group(0).lower(), text or "")):
        name, before = m.group(2).strip(), m.group(1).strip().split()
        if NOT_PERSON.search(name) or name.lower() in seen or len(name.split()) > 3:
            continue
        if not E.is_human(name):
            continue
        seen.add(name.lower())
        role = " ".join(w for w in before[-3:] if w.lower() in ROLE_WORDS)
        out.append((name, role))
        if len(out) >= limit:
            break
    return out


def is_country(name):
    """True for a sovereign state, by Wikidata; an unanswered lookup is False."""
    from . import entities as E
    try:
        return bool({c.get("mainsnak", {}).get("datavalue", {}).get("value", {}).get("id") for c in E._entity(name)[1].get("P31", [])} & {"Q6256", "Q3624078"})
    except Exception:  # noqa: BLE001
        return False


def surname_only(name, text):
    """None when `name` is not a bare surname; else the well-known person the text means by it ("Trump" is Donald Trump), or "" when
    that is not clear. A surname looked up as a place found Trump Tower's files, and a Short about a Senate vote opened on two
    glasses at the Trump Grill (9 Dec 2026)."""
    from . import entities as E, people
    if " " in name.strip():
        return None
    known = [n for sides in people.GROUPS.values() for names in sides.values() for n in names if people.norm(n).split()[-1] == people.norm(name)]
    if known:
        full = known[0]
        return full if len(known) == 1 and not E.namesake(full.split()[0], full.split()[-1], text, name_words=full.split()) else ""
    try:
        kinds = {c.get("mainsnak", {}).get("datavalue", {}).get("value", {}).get("id") for c in E._entity(name)[1].get("P31", [])}
    except Exception:  # noqa: BLE001  no answer: the name is left out, as a failed is_human lookup does
        return ""
    return "" if kinds & {"Q101352", "Q5"} else None  # a family name or a person


def anchor_of(pic, sentences):
    """The first sentence that says the picture's subject (a person's surname, a company or institution's name), or None."""
    key = pic.get("anchor_name") or ""
    if not key:
        return None
    needle = key.split()[-1].lower() if pic.get("kind") == "person" else key.lower()
    for i, text in enumerate(sentences):
        if needle in text.lower():
            return i
    return None


def aim(post, person, file_, path):
    """Where the crop points in one picture. The post's own file name and hand-set focus speak for its cover photo only: on 10 Dec 2026 the
    "(cropped)" of Jensen Huang's portrait had the Nvidia sign searched for a face, one was found in the trees, and the sign left the frame."""
    own = file_ == post.get("photo_file")
    return FO.for_post(dict(post, person=person or "", photo_file=file_ if person else "", focus=post.get("focus") if own else None), path)[0]


# words every country has one of: looked up alone, "Navy" gave the Admiralty in London for a US Navy captain and "House" a living room in
# Brazil for the US House (11 Dec 2026)
GENERIC = {"navy", "army", "air force", "marines", "marine corps", "coast guard", "police", "treasury", "parliament", "cabinet", "senate", "house",
           "supreme court", "democrat", "democrats", "republican", "republicans", "labour", "conservatives"}


def recent_places(post_id):
    """The place and company photographs of the videos built in the last days (the register's three): every Congress story opened on the same
    first Capitol photographs of a fixed list."""
    reg = desk._load(desk.STATE / "built-videos.json", {})
    return {f["file"] for pid, r in reg.items() if pid != post_id for f in (r.get("info") or {}).get("files") or []
            if f.get("file") and f.get("kind") not in ("person", "footage")}


def gather(post, tmp, fetch=True, story_day=None, texts=()):
    """Up to MAX_PICTURES picture dicts for newsshort, in the order they should be shown: the named person first, then places, then more
    of the person. Every one passed newsshort.fetch_photo's licence read; none is a repeat."""
    from . import covers
    from . import entities as E
    from . import photoeye
    from . import shorts
    tmp = Path(tmp)
    story_day = story_day or (post.get("created") or desk.now().isoformat())[:10]
    taken, pics = set(), []
    shown = recent_places(post.get("id"))
    # every person the script or the dek names in full gets their own licensed portrait (the desk's picker: current role, the face of that
    # name, no wire copy), and the company or institution named gets its premises; then the story's own subject lookups fill what is left
    people = named = named_people(" ".join([*texts, post.get("dek") or ""]))
    wanted = [("person", (n, True, r or None), n, 1) for n, r in people]
    if post.get("person") and post["person"].lower() not in {w[2].lower() for w in wanted}:
        wanted.insert(0, ("person", (post["person"], True, post.get("person_role") or None), post["person"], 1))
    for org in dict.fromkeys([post.get("company") or "", *(post.get("orgs") or []), post.get("venue") or ""]):
        if org and org.lower() not in GENERIC and org.lower() not in {w[2].lower() for w in wanted}:
            wanted.append(("company", (org, False, None), org, 2))   # the first and the second-best picture of the company or place
    # the other named entities (the city, the institution, the regulator): a picture each before any code-drawn card
    from . import entities as E2
    have = {w[2].lower() for w in wanted} | {n.lower() for n, _ in people}
    outlets = [s.lower() for s in post.get("sources") or []]  # who reported it is not what it is about: "NPR" opened a Senate vote on a shelf of radios
    for line in [*[t for t in texts if "reported the story" not in t], post.get("dek") or ""]:
        for nm in E2.headline_names(line, skip=have):
            if nm.lower() in outlets:
                continue
            if nm.lower() not in have and not any(nm.lower() in h or h in nm.lower() for h in have) and len(wanted) < 12:
                have.add(nm.lower())
                if nm.lower() in GENERIC:
                    continue
                if is_country(nm):   # a country's name finds whatever is called after it: "Ukraine" opened a war story on a football stadium
                    continue
                who = surname_only(nm, " ".join([post["headlines"][0], *texts, post.get("dek") or ""]))
                if who:
                    wanted.append(("person", (who, True, None), who, 1))
                elif who is None:
                    wanted.append(("company", (nm, False, None, "venue"), nm, 1))
    head_text = post["headlines"][0] + " " + (post.get("company") or "")
    # scarce pictures: a second portrait of each named person (a different photograph) before any code-drawn card
    plan_rounds = list(wanted) + [("person", sub, lab, 1) for k, sub, lab, c in wanted if k == "person"]
    for kind, subject, label, count in plan_rounds:
        if kind == "person" and (kind, subject, label, count) not in wanted and len(pics) >= 6:
            continue
        got_n = 0
        for _try in range(count + 2):
            if len(pics) >= MAX_PICTURES or got_n >= count:
                break
            try:
                allow = head_text + " " + " ".join(texts)
                found = E.fresh_photo([subject], taken | shown, fetch=fetch, allow=allow) if kind != "person" and shown else None
                if not found or not found[2]:  # every picture of the subject was shown lately: one of them again
                    found = E.fresh_photo([subject], set(taken), fetch=fetch, allow=allow)
            except Exception as e:  # noqa: BLE001
                print(f"autoshort: {label}: {str(e)[:100]}")
                break
            if not found or not found[2]:
                break
            file_ = found[2]
            taken.add(file_)
            try:
                path, credit = N.fetch_photo(file_, tmp / f"pic{len(pics)}.jpg")
            except Exception as e:  # noqa: BLE001
                print(f"autoshort: {file_}: {str(e)[:100]}")
                continue
            if kind != "person" and (PERSON_FILE.search(file_) or prominent_face(path)):
                print(f"autoshort: {file_}: a photograph of a person under a place or company subject, left out")
                continue
            # covers.cover_photo has the story's own pictures looked at; these side subjects are found here, on a name alone
            if kind != "person" and photoeye.refuses(path, file_, dict(post, headline=post["headlines"][0], venue=label)):
                continue
            meta = E._commons_info(file_).get("extmetadata", {})
            fx, fy = aim(post, label if kind == "person" else "", file_, path)
            pic = dict(path=path, credit=credit, fx=fx, fy=fy, face=kind == "person", z=1.0,
                       file=N.file_label(meta.get("DateTimeOriginal", {}).get("value", ""), story_day), name=file_, kind=kind, anchor_name=label)
            if kind == "person":
                pic["who"] = label
                if subject[2]:
                    pic["role"] = subject[2][:1].upper() + subject[2][1:]
                mark_faces(pic, True)
            else:
                pic.update(place=label)
            pics.append(pic)
            got_n += 1
    for _ in range(MAX_PICTURES + 4):
        try:
            got = covers.cover_photo(post, None, fetch=fetch, avoid=set(taken))
        except Exception as e:  # noqa: BLE001  one failed lookup ends the search, never the Short
            print(f"autoshort: picture lookup stopped: {str(e)[:120]}")
            break
        if not got:
            break
        _, _, file_, kind = got[:4]
        if file_ in taken:
            break
        taken.add(file_)
        try:
            path, credit = N.fetch_photo(file_, tmp / f"pic{len(pics)}.jpg")
        except Exception as e:  # noqa: BLE001  a refused licence or a failed download: the next picture
            print(f"autoshort: {file_}: {str(e)[:100]}")
            continue
        meta = E._commons_info(file_).get("extmetadata", {})
        fx, fy = aim(post, post.get("person") if kind == "person" else "", file_, path)
        pic = dict(path=path, credit=credit, fx=fx, fy=fy, face=kind == "person", z=1.0,
                   file=N.file_label(meta.get("DateTimeOriginal", {}).get("value", ""), story_day), name=file_, kind=kind)
        pic.update(label_for(kind, post, file_, [n for n, _ in named]))
        pic.setdefault("anchor_name", pic.get("who") or post.get("company") or "")
        if kind == "person" and post.get("person_role") and pic.get("who") == post.get("person"):
            pic["role"] = post["person_role"]
        if kind == "person":
            mark_faces(pic, True)
        elif PERSON_FILE.search(file_) or prominent_face(path):  # a photograph of a person filed for a place or company (a namesake: "Dr Nancy Grace Roman with ...")
            print(f"autoshort: {file_}: a photograph of a person under a place or company subject, left out")
            continue
        pics.append(pic)
        if len(pics) >= MAX_PICTURES:
            break
    if not pics and fetch and bigstory.is_big(post):  # a big story: the person it names, then a place it names, even shown lately
        got = bigstory.picture(post, post["headlines"][0])
        if got:
            _, _, file_, kind = got
            try:
                path, credit = N.fetch_photo(file_, tmp / "pic0.jpg")
                meta = E2._commons_info(file_).get("extmetadata", {})
                fx, fy = aim(post, post.get("person") if kind == "person" else "", file_, path)
                pic = dict(path=path, credit=credit, fx=fx, fy=fy, face=kind == "person", z=1.0,
                           file=N.file_label(meta.get("DateTimeOriginal", {}).get("value", ""), story_day), name=file_, kind=kind)
                pic.update(label_for(kind, post, file_, [n for n, _ in named]))
                pic.setdefault("anchor_name", pic.get("who") or post.get("company") or "")
                if kind == "person":
                    mark_faces(pic, True)
                pics.append(pic)
            except Exception as e:  # noqa: BLE001
                print(f"autoshort: {file_}: {str(e)[:100]}")
    # the named person first, a place next, then alternate: the hook is a face, the cut a place, and a face is never twice in a row
    people = [p for p in pics if p["kind"] == "person"]
    places = [p for p in pics if p["kind"] != "person"]
    order = []
    while people or places:
        if people:
            order.append(people.pop(0))
        if places:
            order.append(places.pop(0))
    clip = story_clip(post, tmp) if fetch else None
    return ([clip] + order[:MAX_PICTURES - 1]) if clip else order


CLIP_SECONDS = 24  # enough moving picture for the clip to come back two or three times without repeating a frame


def checked_clip(post, c):
    """The clip when its own words name this story (footage.stands_for), else None: the last look before it is played, whatever found it."""
    from . import footage as F
    if not c:
        return None
    ok, why = F.clip_stands_for(post, c)
    if not ok:
        print(f"autoshort: {post.get('id', '')}: clip {c.get('id')} left out: {why}")
    return c if ok else None


def same_person(a, b):
    """Two spellings of one person's name. The family name alone is not enough: Mark Kelly is not John Kelly."""
    from . import entities as E
    from . import footage as F
    from . import people
    x, y = ([people.surname_key(w) for w in F.not_possessive(E._fold(n)).replace(".", " ").replace("-", " ").split()] for n in (a, b))
    if not x or not y:
        return False
    if x[-1] == y[-1]:
        return len(x) == 1 or len(y) == 1 or x[0] == y[0]
    # one family name in two transliterations, under the same first name: Eisenkot and Eizenkot, Zelensky and Zelenskyy
    return (len(x) > 1 and len(y) > 1 and x[0] == y[0] and min(len(x[-1]), len(y[-1])) >= 7
            and difflib.SequenceMatcher(None, x[-1], y[-1]).ratio() >= 0.85)


def portrait_of(file_, people):
    """Which of these people the Commons file shows, by its own record: its title, what it "depicts", its description and categories, or
    because it is the lead picture of the person's own Wikidata entry; "" when nothing there says so. A lookup that fails says nothing."""
    from . import entities as E
    from . import footage as F
    title = re.sub(r"[_\-]+", " ", file_ or "")
    for n in dict.fromkeys(p for p in people if p):
        n_ = E._fold(n).replace("-", " ")
        said = E._fold(title).split()
        if len(n_.split()) > 1 and any(same_person(" ".join(said[i:i + k]), n) for k in (2, 3) for i in range(len(said) - k + 1)):
            return n
        if any(F.names_person(k, title) and not same_person(k, n) for k in F.known_people()):
            continue   # the title says somebody else of that family name: Jensen Huang is not Alice Huang
        first, last, _ = E.split_name(n_)
        if E.namesake(first, last, E._fold(title), name_words=n_.split()):
            continue
        if E.photo_is_of(file_, n) or E.file_names(n, title):
            return n
        try:
            meta = E._commons_info(file_).get("extmetadata", {})
            told = " ".join(re.sub(r"<[^>]+>", " ", str(meta.get(k, {}).get("value", ""))) for k in ("ImageDescription", "Categories", "ObjectName"))
            if F.names_person(n, told) and not named_people(re.sub(r"\.\w{3,4}$", "", title), 1):
                return n
            own = [x["mainsnak"]["datavalue"]["value"] for x in E._entity(n)[1].get("P18", []) if "datavalue" in x.get("mainsnak", {})]
            if any(o.replace("_", " ") == file_.replace("_", " ") for o in own):
                return n
        except Exception:  # noqa: BLE001  no answer is no evidence
            continue
    return ""


def checked_pictures(post, pics, tmp):
    """The pictures that may stand for this story, the last look before rendering, whatever found them. A portrait whose own record does not
    say it shows the person, and a place or company picture whose file names somebody else, fall away. `opens` marks what may open the video: a story about a person opens on that
    person, on somebody its headline names, or on a picture of no person. With faces of other people only, a plain ground opens it."""
    from . import footage as F
    main, mine = F.main_people(post), F.people_of(post)
    out = []
    for p in pics:
        name = re.sub(r"[_\-]+", " ", p.get("name") or "")
        who, why = "", ""
        if p.get("clip"):
            pass   # checked_clip read its words
        elif p.get("kind") == "person":
            who = portrait_of(p.get("name"), [p["who"]] if p.get("who") else mine)
            if who:
                p = dict(p, who=who, anchor_name=who)
            else:
                why = f"nothing in its record says it shows {p.get('who') or 'a person of the story'}"
        else:
            other = next((n for n in F.known_people() if F.names_person(n, name) and not any(same_person(n, m) for m in mine)), "")
            if other:
                why = f"its file names {other}"
        if why:
            print(f"autoshort: {post.get('id', '')}: picture {p.get('name')} left out: {why}")
            continue
        out.append(dict(p, opens=not who or not main or any(same_person(who, m) for m in mine)))
    if out and not any(p["opens"] for p in out):
        ground = make_card(tmp, "keypoint", "", "")
        out.insert(0, {**{k: v for k, v in ground.items() if k not in ("type_text", "kicker")}, "kind": "ground", "opens": True})
    return out


def story_clip(post, tmp):
    """The story's own moving footage as a picture dict (path: a still of it; clip: the segment), or None. Only a clip found by
    searching for this story (broll.discover: its subject in the clip's title, two more headline words), never the library's
    generic B-roll: footage of something else is no better than a photo (owner, 11 Dec 2026)."""
    from . import broll, videodesk
    try:
        # a video-desk clip that confirmed this story is its footage: that exact clip, no second search (videodesk.load_picks)
        c = checked_clip(post, videodesk.pick(post))
        if c:
            broll.record(c)
        else:
            c = checked_clip(post, discover(post))
        if not c:
            print(f"autoshort: {post.get('id', '')}: no story footage: the video desk confirms no clip and the search found none")
            return None
        if c.get("age") != "event":
            # an older clip is footage of another day (a 2025 bill signing under a 2026 stopgap story, 13 Dec 2026) and the
            # Short draws no "Archive video" tag on it: only the event's own week of footage plays as the story's own
            print(f"autoshort: story footage {c['id']} is archive ({c.get('date')}), photos carry the Short")
            return None
        seg = broll.fetch(c, Path(tmp) / "clip.mp4", min(CLIP_SECONDS, broll.usable(c)))
        still = Path(tmp) / "clip.jpg"
        N.run(["ffmpeg", "-y", "-loglevel", "error", "-ss", "1", "-i", str(seg), "-frames:v", "1", "-q:v", "2", str(still)])
    except Exception as e:  # noqa: BLE001  no footage is a normal outcome: the photos carry the Short
        print(f"autoshort: story footage: {str(e)[:140]}")
        return None
    from . import footage as F
    print(f"autoshort: story footage {c['id']} ({c['source']}, {c['date']})")
    # the clip is the story's own, not archive B-roll: its credit drops the library's "Archive footage" label
    return dict(path=still, clip=dict(path=seg, seconds=F.probe(str(seg))[0], id=c["id"]),
                credit=broll.credit(c).removeprefix(broll.LABEL + ". "),
                fx=0.5, fy=0.45, face=False, z=1.0, file="", name=c["id"], kind="footage", anchor_name=post.get("company") or post.get("person") or "",
                footage=dict(id=c["id"], source=c["source"], page=c["page"], licence=c["licence"], desk=bool(c.get("desk"))))


QUOTED = re.compile(r"[\"\u201c]([^\"\u201d]{20,140})[\"\u201d]")
SECONDS_PER_WORD = 0.4  # reading pace of the voice and of the silent captions (about 2.5 words a second)
MAX_BEAT = 4.2          # seconds: no picture is held longer than about this (owner, 8 Dec 2026)
HOOK_SPLIT = 2.4        # a hook sentence longer than this is two beats: the picture changes inside its first two seconds


def est_seconds(text):
    return len(text.split()) * SECONDS_PER_WORD + 0.3


def beats_needed(i, text):
    """How many beats a line needs so that none runs past MAX_BEAT; a hook of two seconds or more is always two."""
    n = max(1, -(-int(est_seconds(text) * 100) // int(MAX_BEAT * 100)))
    return max(n, 2) if i == 0 and est_seconds(text) >= HOOK_SPLIT else n


def _overlap(a, b):
    wa, wb = set(re.findall(r"[a-z0-9$%]+", a.lower())), set(re.findall(r"[a-z0-9$%]+", b.lower()))
    return len(wa & wb) / max(1, min(len(wa), len(wb)))


CHANGE = re.compile(r"from\s+((?:[$\u20ac\u00a3])?\d[\d,.]*\s?(?:%|percent|million|billion|trillion|bn|m)?)\s+to\s+((?:[$\u20ac\u00a3])?\d[\d,.]*\s?(?:%|percent|million|billion|trillion|bn|m)?)", re.I)
CHANGE_UP = re.compile(r"\bto\s+((?:[$\u20ac\u00a3])?\d[\d,.]*\s?(?:%|percent|million|billion|trillion|bn|m)?)\s+from\s+((?:[$\u20ac\u00a3])?\d[\d,.]*\s?(?:%|percent|million|billion|trillion|bn|m)?)", re.I)


def change_of(sentence):
    """(before, after) as the sentence writes them when it states a change between two numbers ("from 4.6% to 4.85%", "to 4.85% from 4.6%"), or
    None. A bar is drawn only where the story carries both numbers."""
    m = CHANGE.search(sentence)
    a, b = (m.group(1), m.group(2)) if m else (None, None)
    if not m:
        m = CHANGE_UP.search(sentence)
        a, b = (m.group(2), m.group(1)) if m else (None, None)
    if not m:
        return None
    a, b = a.strip().rstrip(".,").replace("percent", "%").replace(" %", "%"), b.strip().rstrip(".,").replace("percent", "%").replace(" %", "%")
    na, nb = N._number(a), N._number(b)
    if all(re.fullmatch(r"(?:19|20)\d\d", x) for x in (a, b)):
        return None  # "from 2010 to 2025" is a period, not a change
    return (a, b) if na and nb and na != nb else None


GEO_CLASSES = {"Q486972", "Q56061", "Q6256", "Q3624078", "Q82794", "Q515", "Q1549591"}  # settlement, administrative entity, country, sovereign state, region, city


def place_coords(name):
    """(lat, lon, label) of a named city, region or country from Wikidata (P625), or None: a map pin only where the story names a real place with
    coordinates. An institution or company named after a place is not one."""
    from . import entities as E
    try:
        label, claims = E._entity(name)
        pos = [c["mainsnak"]["datavalue"]["value"] for c in claims.get("P625", []) if "datavalue" in c.get("mainsnak", {})]
        if not pos or not (set(E._claim_ids(claims, "P31")) | E._ancestors(E._claim_ids(claims, "P31"))) & GEO_CLASSES:
            return None
        return float(pos[0]["latitude"]), float(pos[0]["longitude"]), label or name
    except Exception:  # noqa: BLE001
        return None


# A first clause stands alone only when what follows its comma starts a new clause. Any other comma may sit inside a number ("HK$1,000"), a
# list, a name's description or a lead-in, and the cut left "She said", "Jimmy Lai", "In a Sunday X post" and "More than 9" on cards (28 Dec 2026).
CLAUSE_CUT = re.compile(r";|,\s+(?=(?:but|while|although|though|because|according to|saying|and (?:he|she|it|they|the|its)|as|after|before|when|amid|with)\b)")
LEAD_IN = re.compile(r"^(?:in|on|at|as|after|before|since|with|under|across|speaking|following|while|although|though|when|if|amid)\b", re.I)
# a card stands without the line before it, so it cannot open on a verb or point back at that line ("That's the call for 2027")
DANGLING = re.compile(r"^(?:that|this|is|are|was|were|has|have|had|will|would|can|could|also|and|but|or|which|who)\b", re.I)
POINT_LIMIT = 170  # the card's type shrinks to fit; a longer line gets no card rather than half a sentence


def key_point(sentence):
    """The words a key-point card may carry: the sentence, or its first clause where that says something alone. None when neither does."""
    whole = sentence.strip().rstrip(".")
    cut = CLAUSE_CUT.search(whole)
    head = whole[:cut.start()].strip() if cut else whole
    point = head if len(head.split()) >= 5 and not LEAD_IN.match(head) else whole
    return point if point and len(point) <= POINT_LIMIT and not DANGLING.match(point) else None


SAID = r"(?:said|says|wrote|writes|told (?:reporters|journalists|[A-Z]\w+(?: News| TV)?)|added|declared|warned|vowed|insisted|argued)"
RELAYED = re.compile(r"\b(?:according to|reportedly|reported|claims? that|quoted|recalled|told (?:him|her|them))\b", re.I)


def direct_quote(sentence, post):
    """The words for a quote card, or None. A card says "this person said this", so it needs all of: the story's own person as the
    one speaking; the words introduced or closed by their name and a verb of saying, nothing in between that makes it a report of
    somebody else; four words or more (shorter marks are labels or scare quotes); and the same words in the published copy."""
    who = (post.get("person") or "").strip()
    if not who or RELAYED.search(sentence):
        return None
    name = rf"(?:{re.escape(who)}|{re.escape(who.split()[-1])})"
    words = r"[\"\u201c](?P<q>[^\"\u201c\u201d]{12,140})[\"\u201d]"
    lead = rf"^(?:(?!\b{SAID}\b|\bthat\b)[^\"\u201c])*?\b{name}\b(?:,[^,\"\u201c]{{0,60}},)?\s+{SAID}(?:\s+(?:on \w+|in [A-Z]\w+|on X))?\s*[,:]?\s*{words}"
    tail = rf"^{words},?\s+(?:{name}\s+{SAID}|{SAID}\s+{name})\b"
    m = re.search(lead, sentence.strip()) or re.search(tail, sentence.strip())
    if not m or len(m.group("q").split()) < 4:
        return None
    flat = lambda t: " ".join(re.sub(r"[^\w ]", " ", t.lower()).split())
    copy_ = " ".join(str(post.get(k) or "") for k in ("headlines", "dek", "body", "caption", "context"))
    return m.group("q").strip().rstrip(",") if flat(m.group("q")) in flat(copy_) else None


def what_counts(sentence):
    """The words that say what a figure is, for under it on the card: the sentence, or its clause with the number when it is long."""
    text = sentence.strip().rstrip(".")
    if len(text) > 90:
        text = next((c.strip() for c in re.split(r"[;:]|, (?:and|but|while|as|which)\b", text) if re.search(r"\d", c)), text)
    return text


def card_candidates(sentences, post):
    """[(anchor sentence, kind, big, small)]: the code-drawn beats this story can have. A figure card for a number a line speaks (never the hook),
    a quote card for a quotation, and key-point cards: the dek's own sentences (key_point), set where the script says them."""
    who = post.get("person") or ""
    out, fig, quote = [], False, False
    for i, text in enumerate(sentences):
        if i == 0:
            continue
        ch = change_of(text)
        if ch and not fig:  # a bar for a number change, in place of the plain figure of the same line
            out.append((i, "bars", (*ch, *(("PREVIOUS", "REVISED") if re.search(r"revis", text, re.I) else ("BEFORE", "NOW"))), what_counts(text)))
            fig = True
            continue
        said = direct_quote(text, post) if not quote else None
        if said:
            out.append((i, "quote", said, who))
            quote = True
        elif not fig and callout_for(text):
            out.append((i, "figure", callout_for(text)[0], what_counts(text)))
            fig = True
    from . import spoken
    for sent in spoken.sentences(post.get("dek") or ""):
        point = key_point(sent)
        if point is None:
            continue
        best = max(range(len(sentences)), key=lambda i: _overlap(point, sentences[i])) if sentences else None
        if best is not None and _overlap(point, sentences[best]) >= 0.5 and best != 0:
            out.append((best, "keypoint", point, ""))
    mp = post.get("_map")
    if mp:
        out.append((mp[3], "map", mp[:3], ""))
    have = {c[0] for c in out if c[1] == "keypoint"}
    for i, sent in enumerate(sentences):  # every other line can carry a key-point card too, when the dek gave too few
        if i == 0 or i in have or len(sent.split()) < 6:
            continue
        point = key_point(sent)
        if point is None:
            continue
        out.append((i, "keypoint", point, ""))
    return out


PRONOUN = re.compile(r"^\W*(?:he|she|his|her|they|their)\b", re.I)


def keep_faces_to_their_lines(taken, slots, sentences, post, pics):
    """In place: another person's face shows only on a line that names them and does not open on "he" or "she". Eisenkot stood on "He also urges
    Israel to hit Iran", said of Netanyahu (Dec 2026). The beat takes the story's own person or a place instead, never a guess at who "he" is."""
    main = (post.get("person") or "").strip()
    if not main:
        return

    from . import entities as E

    def who(k):
        p = pics[k] if k < len(pics) else {}
        return (p.get("who") or p.get("anchor_name") or "") if p.get("kind") == "person" else ""

    def wrong(idx):
        name = who(taken[idx]["pic"])
        text = sentences[slots[idx][0]]
        return bool(name) and not same_person(name, main) and (not E.surname_named(name, text) or bool(PRONOUN.match(text)))
    safe = [k for k in range(len(pics)) if not who(k) or same_person(who(k), main)]
    for idx in range(len(slots)):
        if not wrong(idx) or not safe:
            continue
        near = {taken[j]["pic"] for j in (idx - 1, idx + 1) if 0 <= j < len(slots)}
        uses = {k: sum(t["pic"] == k for t in taken) for k in safe}
        taken[idx] = {"pic": min(safe, key=lambda k: (k in near, uses[k], k))}


def plan_beats(sentences, post, pics):
    """(shots, cards): newsshort's [(text, [shot, ...])] and the [(kind, big, small)] cards to draw (their picture indices follow the pictures').
    Every line gets as many beats as keep each under MAX_BEAT (the hook at least two). A picture goes at the line that says its subject (a person's
    surname, an institution's name); the hero picture opens; the rest go in order, then code-drawn cards where pictures run out; a picture is
    never used twice, and only when cards run out too does the last item hold (newsshort.merge_runs makes that one beat)."""
    n = len(pics)
    need = [beats_needed(i, t) for i, t in enumerate(sentences)]
    total = sum(need)
    secs = [est_seconds(t) for t in sentences]
    candidates = sorted(card_candidates(sentences, post), key=lambda c: ({"bars": 0, "figure": 0, "map": 1, "quote": 1, "keypoint": 2}[c[1]], c[0]))
    deficit = max(0, total - n)
    # cards are the last resort: at most about 30% of the beats. With too few pictures the beats are not made shorter than the pictures can fill:
    # the available visuals are spread over the whole running time, each picture holding longer under its slow camera move.
    allowed = min(deficit, len(candidates), 6, int(total * 0.3))
    beats = max(1, min(total, n + allowed))
    if beats < total:
        need = [1] * len(sentences)
        extra = max(0, beats - len(sentences))
        for _ in range(extra):
            k = max(range(len(sentences)), key=lambda i: secs[i] / need[i])
            need[k] += 1
        total = sum(need)
        deficit = max(0, total - n)
        allowed = min(deficit, len(candidates), 6, int(total * 0.3))
    chosen = candidates[:allowed]
    cards = [(k, big, small) for _, k, big, small in chosen]
    anchors = [(anchor_of(pic, sentences), i) for i, pic in enumerate(pics)]
    items = [{"pic": i, "anchor": a} for a, i in anchors] + [{"pic": n + j, "anchor": c[0], "card": True} for j, c in enumerate(chosen)]
    slots = [(i, k) for i, nb in enumerate(need) for k in range(nb)]
    first_of = {}
    for idx, (i, k) in enumerate(slots):
        first_of.setdefault(i, idx)
    taken = [None] * len(slots)
    # the hero opens the Short: a picture anchored at the hook, else the first picture
    may = [it for it in items if not it.get("card") and pics[it["pic"]].get("opens", True)]
    hero = next((it for it in may if it["anchor"] == 0), None) or next(iter(may), None)
    if len(items) < len(slots):
        # too few visuals for the lines (so few pictures that the beats were stretched): spread them evenly over the running time in the order the
        # story names them, the hero first and a picture last (a card never holds to the end), each holding until the next arrives
        seq = ([hero] if hero else []) + sorted((x for x in items if x is not hero), key=lambda x: (x["anchor"] is None, x["anchor"] or 0, bool(x.get("card"))))
        if seq and seq[-1].get("card"):
            last_pic = max((i for i, x in enumerate(seq) if not x.get("card")), default=None)
            if last_pic is not None:
                seq[-1], seq[last_pic] = seq[last_pic], seq[-1]
        cards_ = [x for x in seq if x.get("card")]
        pics_ = [x for x in seq if not x.get("card")]
        n_slots = len(slots)
        card_slots = []
        for c in cards_:   # a card takes exactly one slot, never the first or last: a picture comes before and after it
            want = first_of.get(c["anchor"], n_slots // 2) if c.get("anchor") is not None else n_slots // 2
            want = max(1, min(n_slots - 2, want)) if n_slots >= 3 else 0
            while want in card_slots or (want - 1) in card_slots or (want + 1) in card_slots:
                want += 1
                if want > n_slots - 2:
                    break
            if want <= n_slots - 2 and want not in card_slots and n_slots >= 3:
                card_slots.append(want)
                taken[want] = c
        free = [i for i in range(n_slots) if i not in card_slots]
        for k, it in enumerate(pics_):
            taken[free[min(len(free) - 1, k * len(free) // max(1, len(pics_)))]] = it
        items = []   # all placed; the remaining slots hold the previous item
    else:
        if hero is not None and slots:
            taken[0] = hero
        if need[0] >= 2 and len(slots) > 1:  # the hook changes picture inside its first two seconds: its second beat is the next picture, even if it is
            second = next((x for x in sorted((x for x in items if not x.get("card") and x is not hero), key=lambda x: (x["anchor"] is None, x["anchor"] or 0))), None)
            if second is not None:  # anchored later: the name is then said over a card or another picture, not over this one a second time
                taken[1] = second
        for it in sorted((x for x in items if x["anchor"] is not None and x is not hero and x is not taken[1]), key=lambda x: x["anchor"]):
            for idx in range(first_of[it["anchor"]], len(slots)):
                if taken[idx] is None:
                    taken[idx] = it
                    break
    placed = {id(x) for x in taken if x}
    rest = [x for x in items if id(x) not in placed]
    rest.sort(key=lambda x: (bool(x.get("card")), x["pic"]))      # pictures first, cards after
    for idx in range(len(slots)):
        if taken[idx] is None and rest:
            taken[idx] = rest.pop(0)
    last = None
    for idx in range(len(slots)):
        if taken[idx] is None:
            if last is not None and last.get("card"):   # after a card the next picture arrives at once: a card is never what holds
                nxt = next((taken[j] for j in range(idx + 1, len(slots)) if taken[j] is not None and not taken[j].get("card")), None)
                taken[idx] = nxt or last
            else:
                taken[idx] = last or {"pic": 0}                      # nothing left: the picture on screen holds
        last = taken[idx]
    keep_faces_to_their_lines(taken, slots, sentences, post, pics)
    out, figure_done = [], any(c[0] == "figure" for c in cards)
    for i, text in enumerate(sentences):
        shots = [dict(pic=taken[idx]["pic"], callout=None) for idx, (si, _) in enumerate(slots) if si == i]
        if i > 0 and not figure_done and not any(taken[idx].get("card") for idx, (si, _) in enumerate(slots) if si == i):
            c = callout_for(text)
            if c:
                shots[0]["callout"] = c
                figure_done = True
        out.append((text, shots))
    if pics and pics[0].get("clip") and (pics[0].get("footage") or {}).get("desk"):
        # the video desk's clip is the news (13 Dec 2026): it plays on every other beat from the first, each return playing on from where it
        # left off, not once for the hook and then photographs. A card beat, and a beat that carries a callout, stay.
        k = 0
        for _, shots in out:
            for sh in shots:
                if k % 2 == 0 and sh["pic"] < n and not sh.get("callout"):
                    sh["pic"] = 0
                k += 1
    return out, cards


def shots_for(sentences, n_pics, cards=None):
    """Kept for tests of the simple case: no anchors and no cards beyond `cards` {sentence: picture index}."""
    pics = [{"anchor_name": ""} for _ in range(n_pics)]
    shots, _ = plan_beats(sentences, {"headlines": [""], "dek": ""}, pics)
    return shots


def spec_for(post, pics, sentences, plan=None):
    shots = plan if plan is not None else plan_beats(sentences, post, [p for p in pics if not p.get("card")])[0]
    return dict(id=post["id"], headline=post["headlines"][0], topic=post.get("topic", ""), sources=post.get("sources") or [], pics=pics,
                sentences=[dict(text=t, shots=sh) for t, sh in shots])


# names that stand for an institution, not the place Wikidata knows them by: a Reel about the US Pentagon pinned Brussels' Pentagon (11 Dec 2026)
NOT_A_PLACE = {"pentagon", "the pentagon", "kremlin", "the kremlin", "white house", "the white house", "downing street", "wall street", "capitol", "the capitol",
               "capitol hill", "fleet street", "silicon valley", "the hague", "davos", "brussels", "washington"}


def of_an_institution(name, line):
    """True when the place only says whose an institution is ("Bank of England"). A city that opens a longer name ("London Stock Exchange") is where it is."""
    m = re.search(r"([A-Z]\w+) (?:of|for) (?:the )?" + re.escape(name) + r"\b", line)
    return bool(m) and m.group(1) not in ("City", "State", "Port", "Province", "Republic", "Kingdom", "Island", "Isle", "Gulf", "Strait", "Bay", "Coast")


def map_for(post, sentences):
    """(lat, lon, label, sentence index) for the first real place the script names, or None. The story's own company and
    organisations are never a place: "Meta" is also a department of Colombia, and its map stopped the same Short six times (25 and 26 Dec 2026)."""
    from . import entities as E
    own = {str(x).strip().lower() for x in (post.get("company"), *(post.get("orgs") or [])) if x}

    def is_own(nm):
        """The whole name or its beginning ("Meta" of "Meta Platforms"), but a country stays one ("Iran" beside "Iran Air")."""
        nm = nm.lower()
        return nm in own or not E.PLACES.fullmatch(nm) and any(o.startswith(nm + " ") for o in own)
    # only a place the headline names: a map of China stood in a Fed story whose dek compared the two (28 Dec 2026)
    headline = {n.lower() for n in E.headline_names(post["headlines"][0])} if post.get("headlines") else None
    seen = set()
    for i, line in enumerate(sentences):
        for nm in E.headline_names(line):   # (no skip list: it would hide "London" behind "London Stock Exchange")
            if (headline is not None and nm.lower() not in headline) or nm in seen or nm.lower() in NOT_A_PLACE | GENERIC or is_own(nm) or of_an_institution(nm, line) or "reported the story" in line:
                continue
            seen.add(nm)
            got = place_coords(nm)
            if got and nm.lower() in got[2].lower():  # the entity found is the place named, not something else that answers to the word
                return (*got, i)
            if len(seen) >= 8:
                return None
    return None


def make_card(tmp, kind, big, small):
    """A picture-slot dict for a code-drawn beat. figure: the number counts up (newsshort.figure_beat); keypoint and quote: designed type on the
    charcoal ground (newsshort.type_layer) with a kicker. The ground is drawn once per Short."""
    bg = Path(tmp) / "cardbg.png"
    if not bg.exists():
        N.card_background(tmp)
    pic = dict(path=bg, credit="", fx=.5, fy=.5, face=False, z=1.0, card=True, kind="card", solo=True)
    if kind == "figure":
        pic.update(figure=big, small=small)
    elif kind == "bars":
        pic.update(bars=big, small=small)
    elif kind == "map":
        pic.update(map=big, credit=N.MAP_CREDIT)
    elif kind == "quote":
        pic.update(type_text="\u201c" + big + "\u201d", kicker=small.upper(), quote=True)
    else:
        pic.update(type_text=big, kicker="")
    return pic


def silent_beats(post, pics, sentences, tmp):
    """The reading-first silent design (owner, 8 Dec 2026): the headline card, 3-5 text beats (one complete sentence or fact each, set large to be read),
    a figure and a quote card where the story has them, and the end card. Appends the cards it draws to `pics`. Returns the beat list for
    newsshort.build_silent. A different picture per beat; a beat with no picture left is type on black."""
    real = [i for i, pc in enumerate(pics) if not pc.get("card")]
    anchors = {i: anchor_of(pics[i], sentences) for i in real}
    used = set()

    def add_card(kind, big, small, name):
        pics.append(make_card(tmp, kind, big, small))
        return len(pics) - 1

    black = add_card("keypoint", "", "", "ground")
    may = [i for i in real if pics[i].get("opens", True)]
    hero = next((i for i in may if anchors[i] == 0), may[0] if may else black)
    used.add(hero)
    beats = [dict(kind="headline", pic=hero)]
    facts = [(i, t) for i, t in enumerate(sentences) if i > 0 and "reported the story" not in t and len(t.split()) >= 4]
    facts = sorted(sorted(facts, key=lambda f: len(f[1].split()) > 20)[:5])  # a fact of 20 words or fewer is read at the owner's pace in 5 s: those first
    if len(facts) < 3:  # a short script: the dek's and the report's other sentences make up the reading beats (never the same fact twice)
        from . import spoken
        have = [t for _, t in facts] + [sentences[0]]
        for sent in spoken.sentences(" ".join([post.get("dek") or "", post.get("body") or ""])):
            sent = sent.strip()
            if len(sent.split()) >= 4 and len(sent) <= 220 and all(_overlap(sent, h) < 0.7 for h in have):
                facts.append((max([i for i, _ in facts] + [0]), sent if sent[-1] in ".!?" else sent + "."))
                have.append(sent)
            if len(facts) >= 4:
                break
    cards = {c[1]: c for c in card_candidates(sentences, post) if c[1] in ("bars", "figure", "map", "quote")}
    for n, (i, text) in enumerate(facts, start=1):
        spare = [j for j in real if j not in used]
        pick = next((j for j in spare if anchors[j] == i), None)
        if pick is None:
            pick = next((j for j in spare if anchors[j] is None or anchors[j] > i), None)
        if pick is None:
            pick = next(iter(spare), None)
        if pick is not None:
            used.add(pick)
        beats.append(dict(kind="text", pic=pick if pick is not None else black, text=text, step=f"{n} / {len(facts)}",
                          kicker=""))
        for kind in ("bars", "figure", "map", "quote"):
            c = cards.get(kind)
            if c and c[0] == i:
                beats.append(dict(kind="card", pic=add_card(kind, c[2], c[3], f"scard-{kind}")))
    end = N.end_card(tmp)
    pics.append(dict(path=end, credit="", fx=.5, fy=.5, face=False, z=1.0, card=True, kind="card", solo=True))
    beats.append(dict(kind="end", pic=len(pics) - 1))
    return beats


def beat_keys(pics, beats, silent=None):
    """What each beat shows, one string a beat: the picture's file, or the words of a code-drawn card. Two neighbours with one key are one picture
    shown twice (videogate). `silent` is the silent design's beat list (its text beats carry their own words), in the order of `beats`."""
    out = []
    for i, (_, _, idx) in enumerate(beats):
        pic = pics[idx]
        sb = silent[i] if silent and i < len(silent) else {}
        if sb.get("kind") == "end":
            out.append("card:end")
        elif pic.get("card"):
            what = pic.get("figure") or pic.get("bars") or pic.get("map") or pic.get("type_text") or sb.get("text") or ""
            out.append("card:" + (what if isinstance(what, str) else repr(what)))
        else:
            out.append("photo:" + Path(str(pic.get("path", idx))).name)
    return out


# no Short goes out silent (owner, 11 Dec 2026: "sessiz short olmayacak"): a story whose voice is not ready yet waits for the
# narrate workflow (twice an hour) and keeps its place; the silent design stays for local previews and its tests only
SILENT_OK = False


_FOUND = {}


def discover(post):
    """broll.discover once per story and process: the clip-sound try and the picture gathering after it ask the same question."""
    from . import broll
    key = (post.get("id") or id(post), broll.discover)  # the function in the key: a test's stand-in is never answered from the real one's memory
    if key not in _FOUND:
        _FOUND[key] = broll.discover(post)
    return _FOUND[key]


def footage_of(post):
    """The story's own clip in broll shape (the video desk's pick, else a clip found for the story), or None. Archive footage of
    another day is not the story's own (story_clip)."""
    from . import videodesk
    try:
        c = checked_clip(post, videodesk.pick(post)) or checked_clip(post, discover(post))
    except Exception as e:  # noqa: BLE001  no footage is a normal outcome
        print(f"autoshort: {post.get('id', '')}: footage search failed: {str(e)[:140]}")
        return None
    return c if c and c.get("age") == "event" else None


def clip_with_sound(post, out_mp4, info=None, build_fn=None):
    """(path, credit) when the story's clip carries the video with its own sound; (None, reason) when the story has a clip whose sound
    cannot (the lane then plays the clip silent in the reading design, and the reason is logged and kept); (None, None) with no clip."""
    from . import clipshort
    clip = footage_of(post)
    if not clip:
        return None, None
    try:
        return (build_fn or clipshort.build)(post, clip, out_mp4, info=info)
    except clipshort.NotTheStory as e:
        from . import broll, videodesk
        videodesk._PICKS.pop(post.get("id"), None)
        videodesk.miss(post.get("id"), clip["id"])
        _FOUND[(post.get("id") or id(post), broll.discover)] = None
        print(f"autoshort: {post.get('id', '')}: {clip['id']} is dropped: {str(e)[:160]}")
        return None, None
    except clipshort.Unusable as e:
        why = str(e)[:200]
    except Exception as e:  # noqa: BLE001  a failed render of the spoken clip is a reason, not a lost Short
        why = f"the clip-sound build failed: {type(e).__name__}: {str(e)[:160]}"
    print(f"autoshort: {post.get('id', '')}: story footage {clip['id']} plays silent in the reading design, no narrator: {why}")
    return None, why


class NoVoice(RuntimeError):
    """The story has no voice yet. Not a refusal: the lanes try the next story and come back to this one once its narration is spoken."""


@entities.photo_clock()
def build(post, out_mp4, fetch=True, clip=None, structure="story", avoid=None, info=None, narrate=None, voice_id_=None, script=None,
          speak_fn=None, write=None):
    """Render a queued post as a newsshort Short. Returns (path, credit) like shorts.build; raises shorts.PostRefused when the post has
    no usable picture at all or no copy. The voice: ElevenLabs for the stories voice_for() picks, else the story's own narration when one is ready
    (narration.py, the "Curious" voice), else the silent design (captions from the script or the published copy)."""
    from . import shorts
    from . import voice
    if not shutil.which("ffmpeg"):
        raise RuntimeError("ffmpeg not found")
    out_mp4 = Path(out_mp4)
    out_mp4.parent.mkdir(parents=True, exist_ok=True)
    sound = None
    if fetch and speak_fn is None and script is None:
        # the story's own clip, spoken: its sound is the audio, its words the captions (Kerem, 15 Dec 2026). A clip whose sound
        # cannot carry it is played silent in the reading design: a video of the story never gets the narrator over it
        made = clip_with_sound(post, out_mp4, info)
        if made[0] is not None:
            return made
        sound = made[1]
    own = narration.ready(post) if sound is None and speak_fn is None and script is None and narrate is not False else None
    sentences = own["sentences"] if own else script_for(post, script, write)  # both voices read the one script: a failed request has its stand-in
    if len(sentences) < 2:
        raise shorts.PostRefused("not enough published copy for a Short")
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        pics = checked_pictures(post, gather(post, tmp, fetch, texts=sentences), tmp)
        # a story whose card has no picture never opens on the plain ground either (owner, 2 Dec 2026: no post without a visual)
        if not pics or (pics[0].get("kind") == "ground" and any(b.startswith("no visual:") for b in desk.social_blocks(post))):
            raise shorts.PostRefused("no picture of the story's subject under CC0, CC BY or public domain")
        plan, silent_path, silent_spec = {}, False, None
        if speak_fn is not None or sound is not None:
            voiced = False
        elif narrate is not None:
            voiced = narrate
        else:
            voiced, plan = voice_for(post, len(pics))
        key = voice.api_key() if voiced else ""
        N.VOICE_ID = voice_id_ or voice_id()
        post = dict(post, _map=map_for(post, sentences))
        tries = [(speak_fn or N.speak, N.VOICE_ID)] if voiced or speak_fn is not None else []
        tries += [(narration.speaker(own), narration.VOICE)] if own else []
        built, photos = None, list(pics)
        for n, (say, who) in enumerate(tries):
            shots, card_list = plan_beats(sentences, post, photos)
            pics = photos + [make_card(tmp, kind, big, small) for kind, big, small in card_list]
            spec = spec_for(post, pics, sentences, shots)
            spec["voiced"] = voiced = speak_fn is None  # a silent Short does not carry the "Voice: AI" credit
            try:
                built = N.build(spec, out_mp4, key, tmp=tmp / f"work{n}", speak_fn=say)
                break
            except Exception as e:  # noqa: BLE001  a refused or failed voice never costs the Short: the next voice, then the silent design
                if speak_fn is not None:
                    raise
                print(f"autoshort: voice {who} failed: {str(e)[:160]}")
        if built is None:
            if not SILENT_OK and sound is None:
                raise NoVoice(f"{post.get('id', '')}: no voice ready (no narration yet and no paid voice for it)")
            voiced, who = False, ""
            spec = spec_for(post, photos, sentences, [(t, []) for t in sentences])
            spec["voiced"] = False
            spec["beats"] = silent_beats(post, spec["pics"], sentences, tmp)
            built = N.build_silent(spec, out_mp4, tmp / "silent")
            silent_path, silent_spec = True, spec["beats"]
        keys = beat_keys(spec["pics"], built["beats"], silent_spec)  # while the temp files still exist
    used = [spec["pics"][b[2]] for b in built["beats"]]
    moving = round(sum(b[1] - b[0] for b in built["beats"] if spec["pics"][b[2]].get("clip")), 2)
    clip_pic = next((p for p in spec["pics"] if p.get("clip")), None)
    if clip_pic is not None:
        print(f"autoshort: {post.get('id', '')}: story footage {clip_pic['clip'].get('id', '')} plays {moving:.1f} of {built['seconds']:.1f} s")
    else:
        print(f"autoshort: {post.get('id', '')}: no story footage in this video ({built['seconds']:.1f} s of photos and cards)")
    credits = list(dict.fromkeys(N.credit_with_edit(p["credit"], p.get("edited")) for p in used if p.get("credit")))
    if info is not None:
        info.update(structure=structure, layout="newsshort", seconds=built["seconds"], narrated=voiced, **({"voice": who} if voiced else {}),
                    pictures=len({b[2] for b in built["beats"]}), voice_plan=plan, footage_seconds=moving,
                    footage=(clip_pic.get("footage") or {}).get("id", "") if clip_pic is not None else "", beats=built["beats"], beat_keys=keys, silent_build=silent_path, sentences=sentences, credits=credits,
                    **({"sound": sound} if sound else {}),
                    files=[{"file": p.get("name", ""), "kind": p.get("kind", ""), "solo": bool(p.get("solo")), "group": bool(p.get("group"))} for p in used])
    return out_mp4, " | ".join(credits)
