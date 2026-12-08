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
import re
import shutil
import tempfile
from datetime import datetime, timedelta
from pathlib import Path

from . import desk
from . import focus as FO
from . import newsshort as N
from . import voicedbrief as VB

MAX_PICTURES = 8
DECODE_W = 128  # wide enough for the small faces of a group photo (measured on the 7 Dec pictures: 64 px saw none of the ballroom's)
HEAD_MIN_AREA, OTHER_MIN_AREA = 0.012, 0.0015  # blob area as a share of the decode: the main head, and any other head-like blob
NUMBER = re.compile(r"(\$|€|£)?\s?(\d[\d,]*(?:\.\d+)?)\s?(thousand|million|billion|trillion|percent|%)?", re.I)
SUFFIX = {"thousand": "K", "million": "M", "billion": "B", "trillion": "T"}
PERSON_FILE = re.compile(r"\b(?:Dr|Mr|Mrs|Ms|Prof|Sen|Rep|Gen|Adm|Gov)\.?\s|portrait|headshot|official photo", re.I)
MOVES = ["push", "drift_r", "pull", "drift_l"]


def cfg(name, default):
    return desk.CONFIG.get("growth", {}).get(name, default)


def narrated_today():
    """Distinct stories with a voiced video made today. The Short and the trial Reel of a story share one video, so one voice counts once:
    a Short's record is keyed by the story id, a trial Reel's names its story."""
    from . import shorts
    day = f"{desk.now():%Y-%m-%d}"
    ids = {k for k, v in shorts._state().get("attempted", {}).items() if v.get("narrated") and (v.get("at") or "").startswith(day)}
    ids |= {r["post"] for r in desk._load(desk.STATE / "trial-reels.json", {}).get("reels", []) if r.get("narrated") and (r.get("attempted") or "").startswith(day)}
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

def register(post_id, relpath, info, lane="trial"):
    """Record a built video of a story (a path under media/) so the other lane posts it instead of rendering again."""
    reg = desk._load(desk.STATE / "built-videos.json", {})
    reg[post_id] = {"file": relpath, "lane": lane, "at": desk.now().isoformat(timespec="seconds"),
                    "info": {k: info.get(k) for k in ("structure", "layout", "seconds", "narrated", "voice", "voice_plan", "credits", "credit") if info.get(k) is not None}}
    cutoff = (desk.now() - timedelta(days=3)).isoformat(timespec="seconds")
    desk._save(desk.STATE / "built-videos.json", {k: v for k, v in reg.items() if v.get("at", "") >= cutoff})


def uploaded_shorts(max_age_hours=36):
    """[post id] of the stories whose video went to YouTube as a Short (newest first) and whose file is still on disk: the trial lane posts
    each of these as a trial Reel first, the same mp4, with no second render or voice."""
    reg = desk._load(desk.STATE / "built-videos.json", {})
    rows = [(r["at"], pid) for pid, r in reg.items() if r.get("lane") == "short" and (desk.MEDIA / r["file"]).exists()
            and desk.now() - datetime.fromisoformat(r["at"]) <= timedelta(hours=max_age_hours)]
    return [pid for _, pid in sorted(rows, reverse=True)]


def shared(post_id, max_age_hours=36):
    """(path, info) of a video already built for this story that is still on disk and recent, or None."""
    rec = desk._load(desk.STATE / "built-videos.json", {}).get(post_id)
    if not rec:
        return None
    path = desk.MEDIA / rec["file"]
    if not path.exists() or desk.now() - datetime.fromisoformat(rec["at"]) > timedelta(hours=max_age_hours):
        return None
    return path, dict(rec.get("info") or {})


def voice_id():
    """The Short's voice: growth.shorts_voice_id when set, else the newsreader the owner picked (voicedbrief.VOICE_ID)."""
    return (cfg("shorts_voice_id", "") or "").strip() or VB.VOICE_ID


# ---- script ------------------------------------------------------------------------------------------------------------------

def sentences_of(text):
    out = [s.strip() for s in re.split(r"(?<=[.!?])\s+(?=[A-Z\"'$0-9])", (text or "").strip()) if s.strip()]
    return [s if s[-1] in ".!?" else s + "." for s in out]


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
        sents = [head if head[-1] in ".!?" else head + "."]
        sents += [s if s[-1] in ".!?" else s + "." for s in spoken.sentences(" ".join(shorts.facts(post, 3)))] if shorts.facts(post, 3) else []
    outlets = shorts.outlets_line(post)
    if outlets and not any(o.lower() in " ".join(sents).lower() for o in (post.get("sources") or [])[:1]) and len(post.get("sources") or []) <= 2:
        sents.append(f"{outlets} reported the story.")
    return sents[:8]


def callout_for(sentence):
    """(big, small) for a number the sentence speaks, or None: "$300 million" -> "$300M", "5%" -> "5%", a year stays as it is."""
    for m in NUMBER.finditer(sentence):
        cur, num, unit = m.group(1) or "", m.group(2), (m.group(3) or "").lower()
        digits = re.sub(r"\D", "", num)
        if not digits or (not cur and not unit and not re.fullmatch(r"(?:19|20)\d\d", digits) and len(digits) < 3):
            continue
        if unit in ("%", "percent"):
            return f"{num}%", ""
        if unit in SUFFIX:
            return f"{cur}{num}{SUFFIX[unit]}", ""
        if cur or re.fullmatch(r"(?:19|20)\d\d", digits):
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
        if bw < 0.05 * w or fill < 0.35:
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


def label_for(kind, post, file_name):
    """The name line a picture may carry: the named person for a person's picture; the venue the post names for a place picture; the company
    only when the file's own title names it (a SpaceX building, not the Times building filed under the same story). Otherwise none: the shot
    carries only its File photo label, never a name the picture does not show."""
    if kind == "person":
        return {"who": post.get("person", "")}
    venue, company = (post.get("venue") or "").strip(), (post.get("company") or "").strip()
    if kind == "place" and venue:
        return {"place": venue}
    if company and company.lower() in file_name.lower():
        return {"place": company}
    return {}


def gather(post, tmp, fetch=True, story_day=None):
    """Up to MAX_PICTURES picture dicts for newsshort, in the order they should be shown: the named person first, then places, then more
    of the person. Every one passed newsshort.fetch_photo's licence read; none is a repeat."""
    from . import covers
    from . import entities as E
    from . import shorts
    tmp = Path(tmp)
    story_day = story_day or (post.get("created") or desk.now().isoformat())[:10]
    taken, pics = set(), []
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
        fx, fy = FO.for_post(dict(post, person=post.get("person") if kind == "person" else ""), path)[0]
        pic = dict(path=path, credit=credit, fx=fx, fy=fy, face=kind == "person", move=MOVES[len(pics) % 4], z=1.0, amt=0.1 if kind == "person" else 0.12,
                   file=N.file_label(meta.get("DateTimeOriginal", {}).get("value", ""), story_day), name=file_, kind=kind)
        pic.update(label_for(kind, post, file_))
        if kind == "person" and post.get("person_role"):
            pic["role"] = post["person_role"]
        if kind == "person":
            mark_faces(pic, True)
        elif PERSON_FILE.search(file_) or prominent_face(path):  # a photograph of a person filed for a place or company (a namesake: "Dr Nancy Grace Roman with ...")
            print(f"autoshort: {file_}: a photograph of a person under a place or company subject, left out")
            continue
        pics.append(pic)
        if len(pics) >= MAX_PICTURES:
            break
    # the named person first, a place next, then alternate: the hook is a face, the cut a place, and a face is never twice in a row
    people = [p for p in pics if p["kind"] == "person"]
    places = [p for p in pics if p["kind"] != "person"]
    order = []
    while people or places:
        if people:
            order.append(people.pop(0))
        if places:
            order.append(places.pop(0))
    return order


QUOTED = re.compile(r"[\"\u201c]([^\"\u201d]{20,140})[\"\u201d]")


def card_plan(sentences, n_pics, who=""):
    """{sentence index: ("figure"|"quote", big, small)}: code-drawn beats for a story with fewer pictures than lines to cover. A sentence that
    speaks a number gets a figure card (never the hook); a sentence that holds a quotation gets a quote card. Each at most once."""
    if n_pics >= len(sentences):
        return {}
    out, fig = {}, False
    for i, text in enumerate(sentences):
        if i == 0:
            continue
        if n_pics < 2 and i < len(sentences) - 2:   # a card with no picture left after it would hold for the rest of the Short: the photo holds instead
            continue
        q = QUOTED.search(text)
        if q and "quote" not in {v[0] for v in out.values()}:
            out[i] = ("quote", q.group(1).strip(), f"\u2014 {who}" if who else "")
        elif not fig and callout_for(text):
            out[i] = ("figure", callout_for(text)[0], "")
            fig = True
    return out


def shots_for(sentences, n_pics, cards=None):
    """sentences -> newsshort's [(text, [shot, ...])]. `cards` {sentence: picture index}: code-drawn beats at those lines. Pictures go in order, one
    beat each, and are never revisited: with spare pictures the longer lines get a second or third beat; with too few, one picture simply holds
    across the next lines (newsshort.merge_runs makes that one beat with a slow move, never a re-cut and never a second framing). A number a
    sentence speaks becomes the stat card on its first shot when no figure card carries it (one per Short, never the hook)."""
    cards = cards or {}
    n_lines = len(sentences)
    spare = n_pics - (n_lines - len(cards))
    extra = {}
    for i in sorted((i for i in range(n_lines) if i not in cards), key=lambda i: -len(sentences[i].split())):
        if spare <= 0:
            break
        add = min(shot_count(sentences[i]) - 1, spare)
        extra[i] = add
        spare -= add
    out, nxt, cur, card = [], 0, None, bool(cards)
    for i, text in enumerate(sentences):
        shots = []
        if i in cards:
            cur = cards[i]
            shots.append(dict(pic=cur, callout=None))
        else:
            for _ in range(1 + extra.get(i, 0)):
                if nxt < n_pics:
                    cur = nxt
                    nxt += 1
                    shots.append(dict(pic=cur, callout=None))
            if not shots:
                shots.append(dict(pic=cur if cur is not None else 0, callout=None))   # held: the same picture, one beat
        if i > 0 and not card and not shots[0].get("callout"):
            c = callout_for(text)
            if c:
                shots[0]["callout"] = c
                card = True
        out.append((text, shots))
    return out


def spec_for(post, pics, sentences, cards=None):
    return dict(id=post["id"], headline=post["headlines"][0], topic=post.get("topic", ""), sources=post.get("sources") or [], pics=pics,
                sentences=[dict(text=t, shots=sh) for t, sh in shots_for(sentences, len([p for p in pics if not p.get("card")]), cards)])


def build(post, out_mp4, fetch=True, clip=None, structure="story", avoid=None, info=None, narrate=None, voice_id_=None, script=None,
          speak_fn=None, write=None):
    """Render a queued post as a newsshort Short. Returns (path, credit) like shorts.build; raises shorts.PostRefused when the post has
    no usable picture at all or no copy. Voiced when voice_wanted(), else the same look silent (captions from the script or the published copy)."""
    from . import shorts
    from . import voice
    if not shutil.which("ffmpeg"):
        raise RuntimeError("ffmpeg not found")
    out_mp4 = Path(out_mp4)
    out_mp4.parent.mkdir(parents=True, exist_ok=True)
    sentences = script_for(post, script, write)
    if len(sentences) < 2:
        raise shorts.PostRefused("not enough published copy for a Short")
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        pics = gather(post, tmp, fetch)
        if not pics:
            raise shorts.PostRefused("no picture of the story's subject under CC0, CC BY or public domain")
        plan = {}
        if speak_fn is not None:
            voiced = False
        elif narrate is not None:
            voiced = narrate
        else:
            voiced, plan = voice_for(post, len(pics))
        key = voice.api_key() if voiced else ""
        cards = {}
        for i, (kind, big, small) in card_plan(sentences, len(pics), post.get("person") or "").items():
            try:
                png = N.draw_card(tmp, kind, big, small, f"card{i}")
            except Exception as e:  # noqa: BLE001  a card that cannot be drawn is a line the picture simply holds
                print(f"autoshort: card not drawn: {str(e)[:120]}")
                continue
            pics.append(dict(path=png, credit="", fx=.5, fy=.5, face=False, move="push", z=1.0, amt=0.05, card=True, kind="card", solo=True))
            cards[i] = len(pics) - 1
        spec = spec_for(post, pics, sentences, cards)
        spec["voiced"] = voiced  # a silent Short does not carry the "Voice: AI" credit
        N.VOICE_ID = voice_id_ or voice_id()
        try:
            built = N.build(spec, out_mp4, key, tmp=tmp / "work", speak_fn=speak_fn or (N.speak if voiced else N.silent_speak))
        except Exception as e:  # noqa: BLE001  a refused or failed voice never costs the Short: the same look, silent
            if not voiced:
                raise
            print(f"autoshort: voice failed, silent Short: {str(e)[:160]}")
            voiced = spec["voiced"] = False
            built = N.build(spec, out_mp4, "", tmp=tmp / "work2", speak_fn=N.silent_speak)
    used = [spec["pics"][b[2]] for b in built["beats"]]
    credits = list(dict.fromkeys(N.credit_with_edit(p["credit"], p.get("edited")) for p in used if p.get("credit")))
    if info is not None:
        info.update(structure=structure, layout="newsshort", seconds=built["seconds"], narrated=voiced, **({"voice": N.VOICE_ID} if voiced else {}),
                    pictures=len({b[2] for b in built["beats"]}), voice_plan=plan, beats=built["beats"], sentences=sentences, credits=credits,
                    files=[{"file": p.get("name", ""), "kind": p.get("kind", ""), "solo": bool(p.get("solo")), "group": bool(p.get("group"))} for p in used])
    return out_mp4, " | ".join(credits)
