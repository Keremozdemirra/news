"""YouTube Shorts: one top story as a 9:16 video, uploaded to the channel, switched by growth.shorts.

The Short is the video card's Reel shape carried further: the story's own licensed photo moves full-bleed behind
the card text (cardvideo.py), then the same picture carries one or two sentences from the published dek and body,
the outlets the story was reported from, and an end frame with the site. Every word on screen was already published
and checked on the story page: the video adds no new claim. When a vetted archive clip fits the headline
(broll.py), it plays behind the text instead, labelled "Archive footage from before this event". No generated imagery,
the description carries "Written by AI from the sources listed" (growth.shorts_ai_line, Kerem 2026-11-27) and
containsSyntheticMedia is set as the conservative disclosure; photo and footage are real.

Candidates are the stories the desk already picked for the social channels: on the site (status published or web),
on a topic the social channels carry, at or above social_min_score, with a photo under CC0, CC BY or public domain.

Upload is YouTube Data API v3 videos.insert with the resumable protocol, OAuth scope youtube.upload only, an access
token minted per run from a refresh token held in GitHub secrets (scripts/youtube_token.py stores it). Quota checked
2026-11-27 at developers.google.com/youtube/v3/docs/videos/insert: videos.insert costs 1 unit in its own "Video
Uploads" bucket of 100 calls a day; the cap here is a few a day and never more than HARD_CAP.

A post is marked attempted before its upload starts, the way every send here works: a run killed mid-upload can
never upload the same story twice. State lives in state/shorts.json.
"""
import json
import os
import re
import shutil
import subprocess
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta
from pathlib import Path

from . import bigstory
from . import cardvideo as CV
from . import desk
from . import ownshort
from . import platforms as P
from . import templates as T
from . import video as V

UPLOAD_URL = "https://www.googleapis.com/upload/youtube/v3/videos"
TOKEN_URL = "https://oauth2.googleapis.com/token"
SCOPE = "https://www.googleapis.com/auth/youtube.upload"
NEWS_CATEGORY = "25"  # News & Politics
HARD_CAP = 10  # a day, whatever desk.json says: a tenth of the upload bucket
TITLE_MAX, DESCRIPTION_MAX = 100, 5000  # characters, bytes (videos resource, snippet.title / snippet.description)

HEAD_SECONDS, SOURCES_SECONDS, END_SECONDS = 5.5, 3.0, 2.5
FADE_IN, FADE_OUT, RISE = 0.35, 0.3, 24
PUSH = 0.12  # over the whole Short, so the move is slower per second than the 8 s card's
FACT_MAX_CHARS = 220


def cfg(name, default):
    return desk.CONFIG.get("growth", {}).get(name, default)


def _dt(s):
    return datetime.fromisoformat(s)


def _state():
    return desk._load(desk.STATE / "shorts.json", {})


def _save(state):
    desk._save(desk.STATE / "shorts.json", state)


# content

def facts(post, count=2):
    """Up to `count` sentences from the published dek and body that add to the headline, short enough to read."""
    return [s for s in P.why_it_matters(post, count + 2) if len(s) <= FACT_MAX_CHARS][:count]


def outlets_line(post):
    """Four names at most, and how many more: the card's meta line counts every newsroom ("Reported by 6 newsrooms"),
    so a bare list of four read as a different count (ZbncuosURdw, 2026-11-30)."""
    every = [n for n in (post.get("sources") or []) if n]
    names, rest = every[:4], len(every) - 4
    if not names:
        return ""
    if rest > 0:
        return ", ".join(names) + f" and {rest} more"
    return names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1]


def beats(post):
    """(name, seconds) in order. A fact holds about as long as it takes to read twice."""
    out = [("head", HEAD_SECONDS)]
    for i, f in enumerate(facts(post)):
        out.append((f"fact{i}", min(max(len(f.split()) / 2.8 + 1.2, 3.5), 6.5)))
    if outlets_line(post):
        out.append(("sources", SOURCES_SECONDS))
    out.append(("end", END_SECONDS))
    return out


def story_from(post, photo, credit):
    """The story dict templates.card() reads, rebuilt from the published post (as scripts/rerender.py does)."""
    return {"title": post["headlines"][0], "headline": post["headlines"][0], "dek": post.get("dek", ""),
            "topic": post.get("topic", ""), "category": (post.get("categories") or ["news"])[0],
            "published": post.get("published") or post.get("created") or desk.now().isoformat(),
            "source": (post.get("sources") or [""])[0], "outlets": post.get("sources") or [],
            "timeline": [0] * max(len(post.get("sources") or []), 1), "person": post.get("person") or "",
            "focus": post.get("focus"), "score": post.get("score"),
            "_assets": {"logo": "", "backer": "", "logos": [], "logo_names": [], "ticker": None,
                        "photo": Path(photo).resolve().as_uri(), "credit": credit, "file": post.get("photo_file", ""),
                        "kind": post.get("photo_kind") or "photo", "alt": ""}}


def source_photo(post, dest, fetch=True):
    """(path, credit) of the story's photo at a size that fills 1920 px of height. The licence is read again from
    Commons at build time; offline, the media branch's 1400 px copy and the post's recorded credit are used."""
    dest = Path(dest)
    if fetch and post.get("photo_file"):
        from . import entities as E
        try:
            info = E._commons_info(post["photo_file"], width=2400)
            ok, credit = E.photo_ok(info)
            if not ok:
                raise ValueError("photo licence no longer reusable")
            dest.write_bytes(E._get(info.get("thumburl") or info["url"], raw=True))
            return dest, credit
        except (urllib.error.URLError, OSError, KeyError, IndexError):
            pass  # Commons unreachable: fall back to the copy already published with the post
    local = desk.MEDIA / post["id"] / "photo.jpg"
    if not local.exists():
        raise FileNotFoundError(f"{post['id']}: no photo file")
    shutil.copy(local, dest)
    return dest, post.get("credit", "")


def text_layer(story, text, weight=500, size=60):
    """The card's headline slot set with other text: same position, same safe zone, same base and credit."""
    s = dict(story, headline=text, title=text)
    html_ = T.card(s, motion=True, height=CV.HEIGHT["reel"])
    # the fonts load 400, 500, 700 and 800: a weight in between is synthesised and looks heavier than the headline
    css = (f".c-grad,.c-chips,.c-foot,.c-meta{{visibility:hidden}}"
           f".c-head{{font-weight:{weight}!important;font-size:{size}px!important;letter-spacing:-0.01em!important;"
           f"line-height:1.16!important}}")  # !important: the card sets these inline
    return html_.replace("</body>", f"<style>{css}</style></body>")


def end_frame(brand=T.BRAND):
    """The end frame: the wordmark, a grey line, the site in white Franklin and what is there, in the band no player UI covers."""
    return T._reel_shell(
        f'<div style="flex:1;background:{T.FIELD};position:relative;padding:0 150px 180px 120px;display:flex;flex-direction:column;justify-content:center">'
        f'<span class="mark tall" style="align-self:flex-start">{T.e(brand["name"])}</span>'
        f'<div style="margin:64px -78px 0 0;height:2px;background:{T.HAIR_STRONG}"></div>'
        f'<div class="hd" style="margin-top:40px;font-size:92px;font-weight:800;line-height:1.05;letter-spacing:{T.HEAD_TRACK};white-space:nowrap">{T.e(desk.brand_domain())}</div>'
        f'<div class="hd" style="margin-top:20px;font-size:56px;font-weight:500;line-height:1.1;color:{T.GREY};letter-spacing:{T.HEAD_TRACK}">'
        'Full story and sources</div></div>')


def overlay(idx, t_in, t_out, rise=RISE, fade_in=FADE_IN):
    """Input idx faded in at t_in (rising `rise` px, easing out) and out at t_out (None: stays)."""
    f = f"format=rgba,fade=t=in:st={t_in:.2f}:d={fade_in}:alpha=1"
    if t_out is not None:
        f += f",fade=t=out:st={t_out - FADE_OUT:.2f}:d={FADE_OUT}:alpha=1"
    p = f"min(max((t-{t_in:.2f})/{fade_in},0),1)"
    return f, (f"{rise}*pow(1-{p},3)" if rise else "0")


def choose_footage(post, seconds, fetch=True):
    """An archive clip that fits the headline and runs long enough, with its licence read again, or None."""
    if not fetch or not (desk.CONFIG.get("video") or {}).get("footage"):
        return None
    from . import broll
    # a clip shorter than the Short opens it and hands over to the moving photo; a clip a Short or a feed video
    # used in the last day goes last (broll.MAX_SAME_DAY)
    cut = desk.now() - timedelta(hours=24)
    used = [v["footage"] for v in _state().get("attempted", {}).values()
            if v.get("footage") and v.get("at") and _dt(v["at"]) > cut]
    used += [p["video"]["footage"]["id"] for p, _ in desk.posts()
             if (p.get("video") or {}).get("footage") and (desk._stamp(p.get("created", "")) or cut) > cut]
    clip = broll.best(post, used=used, min_seconds=min(seconds, 8), seed=post["id"])  # the story's own clip first, B-roll after
    if not clip:
        return None
    ok, why = broll.still_ok(clip)
    if not ok:
        print(f"shorts: footage {clip['id']} skipped: {why}")
        return None
    return clip


def narrator(folder, narrate=None, voice_id=None, post=None):
    """A voice.Narrator when narration is on (growth.shorts_voice, or narrate=True for a sample) and a key is set;
    else None, and the Short stays silent."""
    from . import voice
    if not (voice.on() if narrate is None else narrate):
        return None
    if narrate is None:  # the plan's monthly credit: shorts_voice_per_day narrated Shorts a day, the rest silent
        day = f"{desk.now():%Y-%m-%d}"
        done = sum(1 for v in _state().get("attempted", {}).values() if v.get("narrated") and v.get("voice") != "curious" and (v.get("at") or "").startswith(day))  # our own voice costs no credit
        if done >= int(cfg("shorts_voice_per_day", 1)):
            return None
    key = voice.api_key()
    if not key:
        print("shorts: narration on but no ElevenLabs key; silent Short")
        return None
    if voice_id:  # a sample with a named voice: no plan check, no rotation
        return voice.Narrator(folder, key, voice_id)
    if not voice.credits_ok(key):
        return None
    last = next((v.get("voice") for v in sorted(_state().get("attempted", {}).values(), key=lambda v: v.get("at", ""),
                                                 reverse=True) if v.get("voice")), None)
    name, vid = voice.choose_voice(post or {}, last)
    return voice.Narrator(folder, key, vid, name=name)


class PostRefused(ValueError):
    """This story cannot be this Short (no fitting photo, licence, too little copy). Unlike a render or tool failure it
    says nothing about the structure: run() sets the story aside for the day and tries the next one, and does not count
    it toward structure_blocked (three of these in the first 20 minutes of 30 Nov blocked "story" for all 24 hours)."""


def build(post, out_mp4, fetch=True, clip=None, structure="story", avoid=None, info=None, narrate=None, voice_id=None,
          script=None):
    """Render a post-based Short in `structure` (shortforms.py). Returns (path, credit); raises when the post cannot
    be one or a tool fails. With a clip (choose_footage) the archive footage replaces the moving photo and its credit
    replaces the photo's. The text goes where the picture leaves room (reelcard layouts); `avoid` is the last Short's
    layout. info, when given, receives the structure, layout and length used."""
    from . import reelcard as RC
    from . import shortforms as SF
    if not shutil.which("ffmpeg"):
        raise RuntimeError("ffmpeg not found")
    if not post.get("photo_file") or not V.photo_ok({"credit": post.get("credit", "")}):
        raise PostRefused("no photo under CC0, CC BY or public domain")
    out_mp4 = Path(out_mp4)
    out_mp4.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        photo, credit = source_photo(post, tmp / "photo.jpg", fetch)
        if not V.photo_ok({"credit": credit}):
            raise PostRefused("photo licence does not allow an edited video")
        story = story_from(post, photo, credit)
        why = CV.eligible(story)
        if why:
            raise PostRefused(why)
        clip = clip if clip is not None else choose_footage(post, SF.MAX_SECONDS, fetch)
        footage = None
        if clip:
            from . import broll
            try:
                footage = broll.fetch(clip, tmp / "clip.mp4", min(broll.usable(clip), SF.MAX_SECONDS))
                story, credit = CV.with_footage(story, clip), broll.credit(clip)
            except Exception as e:  # noqa: BLE001  no footage this time: the photo moves instead
                print(f"shorts: footage {clip['id']} not fetched, photo instead: {str(e)[:160]}")
        if not footage and not CV.photo_fits(story) and fetch:
            # the card's photo is a stand-in: the same licensed subject search the covers use (person, company, venue,
            # a vetted place view) before the Short is given up as photo-less (Prabowo, Kim, Pakistan, 2026-11-30)
            from . import covers
            got = covers.cover_photo(post, story, fetch=fetch)
            if got:
                photo, credit, file_, kind = got[0], got[1], got[2], got[3]
                story = story_from(dict(post, photo_file=file_, photo_kind=kind), photo, credit)
        layout = CV.reel_layout(story, post["id"], footage=bool(footage), avoid=avoid)
        plan = None
        for name in dict.fromkeys([structure, "story"]):
            plan = SF.post_timeline(name, post, story, layout, facts(post, 3), outlets_line(post))
            if plan:
                structure = name
                break
        if not plan:
            raise PostRefused("not enough published copy for a 20-second Short")
        # narration: a spoken script (spoken.py), never the screen text read out; a script that fails its gate, or a
        # refused voice, leaves the Short silent
        nar, voice_cues = narrator(tmp, narrate, voice_id, post), None
        if nar:
            try:
                from . import spoken
                text, problems = (script, []) if script else spoken.write(post)
                if problems:
                    raise ValueError("script failed its gate: " + "; ".join(problems)[:200])
                f, secs, timed = nar.say_timed(text)
                # the screen follows the voice: each spoken sentence appears as it is said (word timings from
                # ElevenLabs), the headline holds while the first one is spoken
                plan = SF.narrated_timeline(story, layout, timed, secs + 0.15)
                voice_cues = [(0.15, f)]
            except Exception as e:  # noqa: BLE001
                print(f"shorts: narration skipped, silent Short: {str(e)[:200]}")
                nar = None
        own_kind, plain_plan = None, plan
        if cfg("shorts_own_element", True):
            plan, own_kind = ownshort.add(plan, post, layout)
        if layout == "plain":
            # every video carries a photo or footage (Kerem, 2026-11-29): no Short of type on black
            raise PostRefused("no photo or footage of the story: no Short")
        fx, fy = CV.reel_focus(story)[:2] if not footage else (0.5, 0.5)
        cover_html = None
        if desk.growth("hook_covers") and narrate is not False:
            from . import covers
            try:
                # E124: Shorts alternate frame-0 variants A (the full claim) and B (key word + short claim)
                n = sum(1 for v in _state().get("attempted", {}).values() if v.get("hook_cover"))
                cover_html = covers.make_cover(post, story, photo, variant="B" if n % 2 else "A",
                                               series=SF.SERIES.get(structure, ""))
            except Exception as e:  # noqa: BLE001  a cover failure costs the cover, never the Short
                print(f"shorts: no cover: {str(e)[:160]}")
        # a frame that fails the visual gate costs the Short: set on black it would show no picture (the plain band is
        # empty), and every video carries a photo or footage (Kerem, 2026-11-29)
        if plan[1] > SF.MAX_SECONDS:  # under 45 s, always (algorithms-2026-11-30.md action 5)
            raise ValueError(f"Short would run {plan[1]:.1f} s, over {SF.MAX_SECONDS:.0f}")
        try:
            CV.build_sequence(out_mp4, CV.with_cover(plan[0], cover_html, plan[1]), plan[1], RC.GEO[layout]["band"], photo=photo,
                              focus_xy=(fx, fy), footage=footage, voice=voice_cues)
        except CV.GateFail as e:
            if not own_kind:
                raise
            # the added panel is an extra; when its beat fails the gate (8 Dec: the timeline's foot over the photo credit, every
            # Short of the day refused) the Short goes out without it
            print(f"shorts: {own_kind} panel dropped, it failed the gate: {str(e)[-160:]}")
            plan, own_kind = plain_plan, None
            CV.build_sequence(out_mp4, CV.with_cover(plan[0], cover_html, plan[1]), plan[1], RC.GEO[layout]["band"], photo=photo,
                              focus_xy=(fx, fy), footage=footage, voice=voice_cues)
        total = plan[1]
    if info is not None:
        info.update(structure=structure, layout=layout, seconds=total, narrated=bool(nar), element=own_kind, hook_cover=(covers.LAST_KIND[0] or True) if cover_html else False,
                    **({"voice": nar.name} if nar and nar.name else {}))
    return out_mp4, credit


def build_plain(job, out_mp4, narrate=None, voice_id=None, info=None):
    """Render a Short with no photo (the brief and the number of the day). Returns (path, "")."""
    from . import shortforms as SF
    if job["structure"] == "lasttime":
        from . import lasttime
        return lasttime.build_short(job, out_mp4), ""

    def make(say):
        if job["structure"] == "brief":
            return SF.brief_timeline(job["posts"], outlets_line, job["markets"], say=say)[1]
        return SF.data_timeline(job["m"], job["series"], job["why"], say=say)[3]
    with tempfile.TemporaryDirectory() as tmp:
        # no spoken script exists yet for the brief and the number of the day; reading the screen text out sounded
        # generated (Kerem, 2026-11-27), so they stay silent
        nar, plan = None, make(None)
        if not plan:
            raise ValueError("too short")
        pages, total = plan
        CV.build_sequence(out_mp4, pages, total, (0, 0), voice=nar.cues(plan.cues) if nar else None)
    if info is not None:
        info["narrated"] = bool(nar)
    return Path(out_mp4), ""


def entities_clean(credit):
    from . import entities
    return entities.clean_credit(credit)


# metadata

def _clean(s):
    return re.sub(r"[<>]", "", s or "").strip()


TITLE_RANGE = (24, 100)  # the title gate; the top is YouTube's own limit (support.google.com/youtube/answer/57407)


def title(post):
    """The whole headline, never shortened: it is the sentence that was checked against the sources. Every rule for a safe cut had a gap:
    "Netanyahu says he ordered Iran strike before Eisenkot took office" went up without its last four words (21 Dec 2026), and a list
    of source words misses "Pentagon officials told CNN". Of 1,126 headlines of Nov and Dec 2026 two pass 80 characters, none 100."""
    return post["headlines"][0].strip()


def final_title(t):
    """The title as it is sent. One YouTube would refuse is held, not repaired: a cut or a dropped sign changes what it says
    ("inflation <2%" would read "inflation 2%")."""
    t = (t or "").strip()
    if len(t) > TITLE_MAX or re.search("[<>]", t):
        raise ValueError(f"title held: {len(t)} characters" + (", < or > in it" if re.search("[<>]", t) else ""))
    return t


def title_problems(t, source=""):
    """Why a Short title fails the gate, or []: TITLE_RANGE characters, a named subject (a name or a number), cut at a
    word (no ellipsis, no dangling joining word)."""
    out = []
    if not TITLE_RANGE[0] <= len(t) <= TITLE_RANGE[1]:
        out.append(f"title has {len(t)} characters, not {TITLE_RANGE[0]}-{TITLE_RANGE[1]}")
    if re.search("[<>]", t):
        out.append("title has < or >, which YouTube refuses")
    if t.endswith(("…", "...")) or re.search(r"\b(?:and|or|of|to|the|a|an|in|on|for|with|by|as|at|from|than)$", t, re.I):
        out.append("title is cut mid-phrase")
    from . import spoken
    # a name, not a number alone (E126: the hits in the teardown led with someone or something people know)
    if not (spoken.names(t) or re.match(r"[A-Z][a-z]+\b", t)):
        out.append("title names no subject")
    # a word in capitals in the story's own headline is its name there (GPS, BYD), not emphasis
    named = set(re.findall(r"\b[A-Z]{3,}\b", source or ""))
    shout = [w for w in re.findall(r"\b[A-Z]{3,}\b", t) if w not in ACRONYMS and w not in named]
    if shout:
        out.append("title shouts: " + ", ".join(shout))
    return out


# all-caps words a title may carry: names written that way, not emphasis (E126)
ACRONYMS = {"USA", "CEO", "CFO", "IPO", "GDP", "ECB", "IMF", "NATO", "OPEC", "SEC", "FBI", "CIA", "NASA", "BYD", "TSMC",
            "AMD", "IBM", "HSBC", "UBS", "BBC", "CNN", "WHO", "WTO", "OECD", "EPA", "FDA", "FTC", "DOJ", "NBA", "NFL", "FIFA",
            "UEFA", "BMW", "SAP", "LVMH", "UAW", "OPM", "ESG", "CBAM", "API", "GPU", "CPU", "EV", "EVS", "LNG", "AGM", "ETF"}


def short_title(post):
    """The headline when it passes the title gate, else "" (the Short is not made)."""
    t = title(post)
    return "" if title_problems(t, post["headlines"][0]) else t


def hashtags(post):
    """#Shorts, the topic and, when the story names one, the company or person: YouTube shows up to three
    description hashtags above the title (support.google.com/youtube/answer/6390658)."""
    topic = re.sub(r"[^A-Za-z0-9]", "", (desk.CONFIG.get("bluesky_topic_tags") or {}).get(post.get("topic") or "", "")
                   or post.get("topic") or "")
    # accents fold first, as desk._tag does: "Pedro Sánchez" is #PedroSanchez, not #PedroSnchez
    import unicodedata
    name = unicodedata.normalize("NFKD", post.get("company") or post.get("person") or "").encode("ascii", "ignore").decode()
    who = re.sub(r"[^A-Za-z0-9]", "", "".join(w[:1].upper() + w[1:] for w in name.split()))
    return " ".join(x for x in ("#Shorts", f"#{topic}" if topic else "", f"#{who}" if 2 < len(who) < 30 else "") if x)


def description(post, credit, narrated=False):
    """The news sentence first (it is what shows under the Short), then who reported it, then the link to the full
    story and sources, then the photo credit and the hashtags; the AI line closes it (_fit_description)."""
    news = _clean(post.get("dek")) or _clean(post["headlines"][0])
    lines = [news]
    if outlets_line(post):
        lines.append(f"Reported by {outlets_line(post)}.")
    lines += ["", f"Full story and sources: {desk.story_url(post['id'], 'youtube')}"]
    if credit:
        from . import entities
        credit = entities.clean_credit(credit)
        edited = re.search(r"\bCC BY\b", credit) and not credit.endswith("Edited")
        lines += ["", _clean(credit) + (". Edited" if edited else "")]
        lic = re.search(r"\bCC BY \d(?:\.\d)?", credit)
        if lic and entities.licence_url(lic.group(0)):
            lines.append(f"Licence: {entities.licence_url(lic.group(0))}")
    if narrated:  # said here and by YouTube's own label, not on the picture (owner, 10 Dec 2026)
        lines += ["", "Voice: AI."]
    if desk.lane(post):  # the series name, fixed for four weeks (algorithms-2026-11-30.md action 4)
        lines += ["", f"BoardRead · {desk.lane(post)}"]
    lines += ["", hashtags(post)]
    return _fit_description("\n".join(lines).strip())


def _fit_description(text):
    """Within DESCRIPTION_MAX bytes, then the AI line as the quiet last line (Kerem, 2026-11-27): the body gives way, never the line."""
    tail = f"\n\n{AI_LINE}" if cfg("shorts_ai_line", False) else ""
    while len((text + tail).encode("utf-8")) > DESCRIPTION_MAX:
        text = text[:-50]
    return text + tail


# Kerem's decision, 2026-11-27: YouTube descriptions say it, in these words (growth.shorts_ai_line)
AI_LINE = "Written by AI from the sources listed."


def metadata(post, credit, narrated=False):
    """The videos resource for insert. containsSyntheticMedia is set although the pictures are real: the text is
    written by AI, and the flag is the conservative choice (YouTube says it does not limit reach,
    support.google.com/youtube/answer/14328491)."""
    return {"snippet": {"title": final_title(title(post)), "description": description(post, credit, narrated), "categoryId": NEWS_CATEGORY,
                        "tags": tags(post), "defaultLanguage": "en", "defaultAudioLanguage": "en"},
            "status": _status()}


TAGS_MAX, TAGS_CHARS = 12, 450  # YouTube takes 500 characters of tags in all, a tag with a space counting its quotes


def tags(post):
    """Topic tags from what the story names: the person, the company, the place, the other organisations, the topic,
    the series, then the plain news tags, to at most TAGS_MAX (owner, 12 Dec 2026: 8 to 12 topic tags, filled by the
    uploader, never by hand). Each once, case folded."""
    names = [post.get("person"), post.get("company"), post.get("venue"), *(post.get("orgs") or [])[:4],
             post.get("topic"), desk.lane(post), post.get("series"), "news", "business news", "world news", "BoardRead"]
    out, seen = [], set()
    for x in names:
        x = re.sub(r"[<>,]", "", str(x or "")).strip()[:60]
        if len(x) < 2 or x.lower() in seen:
            continue
        cost = len(x) + (2 if " " in x else 0) + 1
        if len(out) >= TAGS_MAX or sum(len(t) + (2 if " " in t else 0) + 1 for t in out) + cost > TAGS_CHARS:
            break
        out.append(x)
        seen.add(x.lower())
    return out


def _status():
    return {"privacyStatus": cfg("shorts_privacy", "public"), "selfDeclaredMadeForKids": False,
            "containsSyntheticMedia": True, "embeddable": True}


def _resource(title_, lines):
    text = _fit_description("\n".join(lines).strip())
    return {"snippet": {"title": final_title(title_), "description": text, "categoryId": NEWS_CATEGORY,
                        "tags": ["business news", "news", "markets"], "defaultLanguage": "en", "defaultAudioLanguage": "en"},
            "status": _status()}


def home_url():
    url = desk.CONFIG["site_url"] + "/"
    return url + ("?utm_source=youtube&utm_medium=social" if desk.growth("utm") else "")


def metadata_job(job, credit=""):
    """The videos resource for any Short: the post's own, or the brief's and the number of the day's."""
    if job["structure"] == "lasttime":
        from . import lasttime
        return lasttime.metadata(job)
    if job["structure"] == "brief":
        from . import shortforms as SF
        title_, _ = SF.brief_timeline(job["posts"], outlets_line, job["markets"])
        lines = [f"Full stories and sources: {home_url()}", ""]
        for i, p in enumerate(job["posts"][:3], start=1):
            lines += [f"{i}. {_clean(p['headlines'][0])}", f"   Reported by {outlets_line(p)}. {desk.story_url(p['id'], 'youtube')}"]
        return _resource(f"{title_}: {title(job['posts'][0])}", lines + ["", "#Shorts #BusinessNews #Markets"])
    if job["structure"] == "data":
        from . import shortforms as SF
        title_, caption, src, _ = SF.data_timeline(job["m"], job["series"], job["why"])
        url = desk.CONFIG["site_url"] + "/numbers/" + ("?utm_source=youtube&utm_medium=social" if desk.growth("utm") else "")
        return _resource(title_, [f"More numbers: {url}", "", caption, f"{src}. Chart drawn by BoardRead from the published series.",
                                  "", "#Shorts #Markets #Economy"])
    if job["structure"] == "replay":
        from . import replay
        return replay.metadata(job, credit)
    return metadata(job["post"], credit, bool(job.get("narrated")))


# choice

def per_day():
    return max(0, min(int(cfg("shorts_per_day", 2)), HARD_CAP))


def _norm(headline):
    return re.sub(r"[^a-z0-9]+", " ", headline.casefold()).strip()


def used_stories(st):
    """Post ids and normalised headlines already told in any Short, single or inside a brief: a story is never in two
    Shorts (the Falklands tribunal went out as a single and again as 1 of 3 in the brief, 2026-11-28)."""
    ids, heads = set(), set()
    for k, v in (st.get("attempted") or {}).items():
        ids.add(k)
        ids.update(v.get("stories") or [])
        heads.add(_norm(v.get("headline", "")))
        heads.update(_norm(h) for h in v.get("story_headlines") or [])
    return ids, heads


def _only_no_visual(post):
    """True when the one thing keeping a post off the platforms is that its cover shows no picture (a desk clip is the picture), and the
    judge has not failed it for good. The Reel lane (trialreel.candidates) still uses this narrower test."""
    q = post.get("qa") or {}
    return all(r.startswith("no visual:") for r in desk.social_blocks(post)) and not (q.get("verdict") == "fail" and q.get("final"))


def has_subject(post):
    """True when the story names something a licensed picture can be of: a person, a company, a venue or a place in the headline."""
    from . import entities as E
    return bool(post.get("person") or post.get("company") or post.get("venue") or E.PLACES.search(post["headlines"][0]))


HOME = {"us", "u.s", "u.s.", "usa", "united states", "america"}  # in most headlines, so it says nothing about which story this is


def _places(post):
    from . import entities as E
    return {m.group(0).lower() for m in E.PLACES.finditer(post["headlines"][0])} - HOME


# words too common in headlines to show that two of them tell the same event
COMMON = {"about", "after", "against", "amid", "before", "could", "from", "government", "minister", "over", "president", "report",
          "says", "their", "they", "trump", "which", "will", "with", "would", "first", "more", "than", "year", "years"}
# a cyber-attack is not one of these, and neither is the word "missile" alone
BLOODY = re.compile(r"\b(?:(?<!cyber[- ])attack\w*|strikes? on|air ?strikes?|bomb\w*|invad\w*|invasion|war|killed|kills|dies|dead|death)\b", re.I)


def _words(post, but):
    return {w for w in re.findall(r"[a-z][a-z'-]{3,}", post["headlines"][0].lower()) if w not in COMMON and w not in but}


def same_event(post, newer):
    """True when the newer story tells what became of this one. A person or a place alone is not enough: Trump, China or Israel have
    several unrelated stories a day. The same person or the same place needs a second shared sign (a shared place, two words of the
    headline), or the newer story is an attack, war or death at that place."""
    a, b = _places(post), _places(newer)
    shared, person = a & b, bool(post.get("person") and newer.get("person") == post.get("person"))
    if not (shared or person):
        return False
    named = {w for name in [*a, *b, (post.get("person") or "").lower()] for w in name.split()}
    words = len(_words(post, named) & _words(newer, named)) >= 2
    if person and (shared or words):
        return True
    return bool(shared) and (len(shared) > 1 or words or bool(BLOODY.search(newer["headlines"][0])))


def overtaken(post):
    """The newer, higher-scored story on the site that tells what became of this one, or None. 28 Dec 2026: a Short built before the
    strike on Cuba went out two hours after the site reported it, saying the US "is conducting exercises near Cuba"."""
    when = post.get("published") or ""
    for q, _ in desk.posts():
        if (q.get("status") in ("published", "web") and q.get("headlines") and not q.get("kind") and q.get("id") != post.get("id")
                and (q.get("published") or "") > when and (q.get("score") or 0) > (post.get("score") or 0) and same_event(post, q)):
            return q
    return None


MISSING_REPORT = "copy check: no report under the dek"


def _desk_candidate(post, clip):
    """Only an event clip matched by videodesk.to_clip can stand in for a missing report."""
    q = post.get("qa") or {}
    if not clip or (q.get("verdict") == "fail" and q.get("final")):
        return None
    blocks = [r for r in desk.social_blocks(post) if not r.startswith("no visual:")]
    if not blocks:
        return post
    if (blocks == [MISSING_REPORT] and clip.get("desk") and clip.get("age") == "event"
            and clip.get("id") and post["headlines"][0] in (clip.get("for") or [])):
        return dict(post, _report_clip=clip["id"])
    return None


def _check_report_clip(post, info):
    # A failed fetch, shared build or gate rebuild can leave the final cut on photos alone.
    if post and (required := post.get("_report_clip")):
        if info.get("footage") != required or not (info.get("footage_seconds") or 0) > 0:
            raise ValueError(f"{MISSING_REPORT}, missing primary footage {required}")


def candidates():
    """Posts that may become a Short now, best first."""
    from . import autoshort as AS
    st = _state()
    tried, seen = used_stories(st)
    since = desk.now() - timedelta(hours=max_age(st))
    floor = score_floor(st)
    refused = (st.get("refused") or {}).get(f"{desk.now():%Y-%m-%d}") or {}
    rows = []
    for p, _ in desk.posts():
        if p.get("status") not in ("published", "web") or p.get("kind") in desk.NO_CROSSPOST:
            continue
        # a story a video-desk clip confirms needs no photo and stays fresh as long as the clip does (the desk's window is 24 hours): the
        # clip is its picture (videodesk.py, step 2b; 13 Dec 2026: the Carney trade-deal story was 16 hours old, had no photo, so the site
        # filed it under "no visual: the cover shows no picture", and the Prime Minister had posted his own video of the signing)
        from . import videodesk
        desk_clip = videodesk.pick(p)
        on_desk = bool(desk_clip)
        # A card without a picture does not decide the Short: the build finds its own licensed pictures and makes none without one. Until
        # 28 Dec 2026 such a story was dropped here, and on 26 and 27 Dec nearly every story was (SoftBank, Russia's missiles on Kyiv).
        own_search = bigstory.has_place(p) or (_only_no_visual(p) and has_subject(p))

        def drop(why, p=p, on_desk=on_desk):
            # a story the video desk holds footage of never leaves the Short lane without saying why (15 Dec 2026)
            if on_desk:
                print(f"shorts: {p['id']} has its own clip but is no candidate: {why}")
        if not desk.video_allowed(p):
            eligible = _desk_candidate(p, desk_clip) or (p if own_search and _only_no_visual(p) else None)
            if not eligible:
                drop("not allowed on video: " + "; ".join(desk.social_blocks(p))[:160])
                continue
            p = eligible
        if why := AS.refused(p["id"]):
            drop(f"its video was refused by the judge: {why[:120]}")
            continue
        if p["id"] in refused:
            drop(f"set aside today: {refused[p['id']][:120]}")
            continue
        # footage of the story's own event lowers the bar by growth.shorts_footage_floor_margin (15 Dec 2026: three desk-confirmed stories at
        # 8.06 to 8.71 stayed out under the 8.8 floor and the Short went out on photos; the Reel lane, which has no floor, posted one of them)
        bar = floor - float(cfg("shorts_footage_floor_margin", 1.0)) if on_desk else floor
        if p["id"] in tried or _norm(p["headlines"][0]) in seen or (p.get("score") or 0) < bar:
            drop("already in a Short" if p["id"] in tried or _norm(p["headlines"][0]) in seen else f"score {p.get('score')} under {bar:g}")
            continue
        when = _dt(p.get("published")) if p.get("published") else None
        if not when or when < (min(since, desk.now() - timedelta(hours=videodesk.WINDOW_HOURS)) if on_desk else since):
            drop(f"published {p.get('published')}, older than the window")
            continue
        if not facts(p) or not (on_desk or own_search or (p.get("photo_file") and V.photo_ok({"credit": p.get("credit", "")}))):
            drop("no facts to tell")
            continue
        # a picture of the story or a clip, or a story big enough to carry its type (Kerem, 2026-11-29)
        # (or a named person or company: build() then looks for their own licensed photo, and makes no Short without one)
        if not on_desk and not own_search and not desk.visual_of(p) and p.get("visual") != "exempt" and not (p.get("person") or p.get("company")):
            continue
        # something of our own on every Short (YouTube's originality rule): a chart, a timeline or the newsrooms' own facts,
        # drawn by ownshort.py (E042). The earlier figure-and-baseline gate (original()) stacked on top of it and left
        # no candidate at all on 2026-11-30, so it is off by default (growth.shorts_original_gate)
        if cfg("shorts_original_gate", False) and not original(p):
            continue
        # (a preference since 2026-11-30, not a filter: see the reordering below)
        # E063: a Short should say what the story means for someone (the checked so_what line). It ranks first below;
        # without one a story can still be the Short, since YouTube's cadence comes first (2026-11-30)
        newer = overtaken(p)
        if newer:
            print(f"shorts: {p['id']} is overtaken by {newer['id']}: {newer['headlines'][0][:80]}")
            continue
        rows.append(p)
    # E128: strategy, governance and personnel news stays out of the Short slot unless a household name leads it
    from . import videodesk
    for p in rows:
        if personnel(p) and recognised(p) < 2 and videodesk.pick(p):
            print(f"shorts: {p['id']} has its own clip but is no candidate: personnel news with no household name leading it")
    rows = [p for p in rows if not (personnel(p) and recognised(p) < 2)]
    rows.sort(key=lambda p: ((p.get("score") or 0) + (LANE_BONUS if favoured(p) else 0) + RECOGNISED_BONUS * recognised(p)
                             + (EFFECT_BONUS if EFFECT.search(consequence(p)) else 0)
                             + (CONSEQUENCE_BONUS if has_consequence(p) and consequence(p) else 0), p.get("published", "")), reverse=True)
    # the element we made (ownshort, E042) decides among the top three, never whether there is a Short: only about 40%
    # of stories have one, and YouTube's cadence comes first (2026-11-30)
    if cfg("shorts_own_element", True):
        top = rows[:OWN_POOL]
        with_el = [p for p in top if ownshort.element(p)]
        rows = with_el + [p for p in top if p not in with_el] + rows[OWN_POOL:]
    # footage first (Kerem, 13 Dec 2026): among the top few, a story with real footage of its own event this week goes first.
    # Official sources cover about 2 in 30 stories, so the clip has to choose the story, not the other way round
    # a story a video-desk clip confirms (videodesk.py, step 2b) goes first wherever it stands: the clip is the news
    from . import videodesk
    confirmed = [p for p in rows if videodesk.pick(p)]
    top = [p for p in rows[:FOOTAGE_POOL] if p not in confirmed]
    with_clip = confirmed + [p for p in top if event_clip(p)]
    rows = with_clip + [p for p in top if p not in with_clip] + [p for p in rows[FOOTAGE_POOL:] if p not in confirmed]
    # a big story just in goes first, whatever the order above (owner, 11 Dec 2026); then footage of the story, then power news
    return sorted(rows, key=rank)


def rank(post):
    """The order of preference among stories that may all be a Short: urgent, with footage of its own event, then power, war, government and
    security before company and product news. An order only: nothing is dropped and no check changes."""
    from . import videodesk
    # footage stays above the grade (owner, 13 Dec 2026): a confirmed desk clip, or footage of the event this run already found
    return (not urgent(post), not (videodesk.pick(post) or _CLIPS.get(post["id"])), grade(post), tier(post), grade(post) > 0 and not known(post), -(post.get("score") or 0), -newsrooms(post))


# YouTube Studio, 30 Nov to 27 Dec 2026: 15 of the channel's 17 Shorts above 1,000 views were about leaders, wars, governments or state
# security (2 about Nvidia); product and company items mostly stopped under 420. 46% of viewers are 65 or older. The topic alone does
# not count: a budget, an appointment or a hearing is Politics too, and loses to company news.
WAR = re.compile(r"\b(?:wars?|air ?strikes?|strikes? on|strikes (?!(?:a |an )?(?:[\w-]+ )?(?:deal|agreement|pact|partnership))|missiles?|drones?|"
                 r"troops|invad\w*|invasion|ceasefire|coup|attack\w*|bomb\w*|killed|shot down|warship\w*|nuclear|cyber ?attack\w*|hack\w*|"
                 r"spy|spies|espionage|coup|ousted|assassinat\w*|protest\w*|riots?|clash\w*|rall(?:y|ies) (?:over|against)|"
                 r"(?:president|prime minister) (?:resigns|quits|steps down)|(?:resigns|quits|steps down) as (?:president|prime minister))\b", re.I)
ACTION = re.compile(r"\b(?:threaten\w*|warns?|orders?|resign\w*|quits?|steps? down|ousted|arrest\w*|detain\w*|indict\w*|charged|"
                    r"sanction\w*|expel\w*|seiz\w*|veto\w*|tariffs?|fined|fines|signs? (?:[\w-]+ ){0,4}(?:bill|law|order)|fires|fired|impeach\w*|will run|to run for|runs? for|"
                    r"cuts? (?:diplomatic )?ties|breaks? off|blocks?|deport\w*|bans )\b", re.I)
# who an older American viewer knows at once (83.5% of the audience is 45 or older, 40.6% in the US): a foreign regulator or a
# distant government's rule is not that
KNOWN = re.compile(r"\b(?:Trump|Vance|US|U\.S\.|America\w*|White House|Pentagon|Congress|Senate|Supreme Court|Appeals court|Justice Department|"
                   r"FBI|CIA|Fed|Putin|Russia\w*|Kremlin|Xi|China|Chinese|Iran\w*|Israel\w*|Netanyahu|Ukrain\w*|Zelensk\w*|North Korea\w*|"
                   r"Kim Jong Un|NATO|EU|Pope|Cuba\w*|Canada\w*|Carney|Mexico)\b")


AMERICAN = re.compile(r"\b(?:Trump|Vance|US|U\.S\.|America\w*|White House|Congress|Senate|Pentagon|Supreme Court|Appeals court|"
                      r"Justice Department|FBI|Fed)\b")
# what an older American viewer has money of their own in; the programmes count by their name, taxes, tariffs and prices with a US action
PROGRAMMES = re.compile(r"\b(?:SNAP|food stamps|Social Security|Medicare|Medicaid|Trump Accounts?)\b")
MONEY_AT_HOME = re.compile(r"\b(?:tax(?:es)?|tariffs?|prices?)\b", re.I)
WARLIKE = re.compile(r"\b(?:missiles?|drones?|troops|warship\w*|strikes? (?!(?:a |an )?(?:[\w-]+ )?(?:deal|agreement|pact|partnership)))", re.I)


def stake(post):
    head_ = post["headlines"][0]
    return bool(PROGRAMMES.search(head_) or (MONEY_AT_HOME.search(head_) and AMERICAN.search(head_) and ACTION.search(head_)))


def tier(post):
    """Inside the first grade: war and attacks, then the viewer's own money, then other US action, then a rule or act abroad."""
    head_ = post["headlines"][0]
    if grade(post):
        return 0
    if BLOODY.search(head_) or WARLIKE.search(head_):
        return 0
    if stake(post):
        return 1
    return 2 if AMERICAN.search(head_) else 3


def known(post):
    from . import people
    head_ = post["headlines"][0]
    listed = {n for sides in people.GROUPS.values() for names in sides.values() for n in names}
    return bool(KNOWN.search(head_)) or (post.get("person") or "") in listed or any(n.split()[-1] in head_ for n in listed)


PROCEDURE = re.compile(r"\b(?:budgets?|appoint\w*|nominat\w*|names? (?:\w+ ){0,3}(?:cardinals?|envoy|ambassador|chief|head|director)|"
                       r"new cardinals|hearings?|testif\w*|confirmation|committee|bill advances|advances? .{0,30}bill|stopgap|start date|"
                       r"sets? (?:\w+ ){0,3}(?:date|start)|into force|consultation|reviews? rules?)\b", re.I)


def grade(post):
    """0: a war or attack, or a leader or government doing something concrete to someone. 2: procedure, budgets, appointments and
    hearings without conflict. 1: everything else, company and product news among it."""
    head_ = post["headlines"][0]
    if WAR.search(head_) or stake(post) or (known(post) and ACTION.search(head_)):
        return 0
    return 2 if PROCEDURE.search(head_) else 1


def newsrooms(post):
    return len({row[0] for row in post.get("coverage") or []})


FOOTAGE_POOL = 6  # each look is several source searches; six keeps a run under about two minutes
_CLIPS = {}


BUILD_SECONDS = 360  # one build with its picture search, judge and upload (runs of 27 and 28 Dec 2026: 6 to 7 minutes)


def time_left():
    """Seconds until the publish job has to be at its last steps (DESK_JOB_END, publish.yml); no end outside it."""
    end = os.environ.get("DESK_JOB_END")
    return float(end) - time.time() if end else float("inf")


def event_clip(post):
    """True when broll.discover finds footage of this story's own event (age 'event', 7 days). Only on the live Short step,
    which sets SHORTS_FOOTAGE_FIRST=1 (publish.yml): the search goes to the network, and tests and previews must not."""
    from . import videodesk
    if os.environ.get("SHORTS_FOOTAGE_FIRST") != "1" or videodesk.is_quiet() or time_left() < BUILD_SECONDS:
        return False
    if videodesk.pick(post):  # a video-desk clip confirms this story: no search
        return True
    if post["id"] not in _CLIPS:
        from . import broll
        try:
            c = broll.discover(post)
        except Exception:  # noqa: BLE001  no footage is a normal outcome
            c = None
        _CLIPS[post["id"]] = bool(c and c.get("age") == "event")
    return _CLIPS[post["id"]]


# Owner, 11 Dec 2026: an important story should not wait for the next window or the three-hour spacing. Fresh and scoring at least
# growth.shorts_urgent_score on the voice selector's scale (7.8 was about one story a day over 4 to 11 Dec), it goes now: outside the
# windows, after URGENT_SPACING minutes from the last Short, and up to URGENT_EXTRA over the day's count.
URGENT_SPACING, URGENT_EXTRA = 60, 2


def urgent(post):
    from . import voiceplan
    when = _dt(post.get("published")) if post.get("published") else None
    if not when or when < desk.now() - timedelta(hours=float(cfg("shorts_urgent_hours", 3))):
        return False
    return voiceplan.score(post, 6)[0] >= float(cfg("shorts_urgent_score", 7.8))


OWN_POOL = 3  # the element breaks ties among this many best candidates


LANE_BONUS = 1.0  # a weighting, not a filter: tech, AI and policy stories with a business consequence go first
BASELINE = re.compile(r"\b(?:from|up from|down from|compared with|versus|vs\.?|than|a year earlier|year on year|"
                      r"last (?:year|month|quarter)|record|highest|lowest|since)\b[^.]*\d|\d[^.]*\b(?:from|than|versus|vs\.?)\b[^.]*\d", re.I)
FIGURE = re.compile(r"[$€£]?\d[\d.,]*\s?(?:%|percent|billion|million|trillion|bn|m\b)", re.I)
CONSEQUENCE = re.compile(r"\b(?:prices?|costs?|jobs?|layoffs?|shares?|stocks?|revenue|profits?|sales|fines?|tariffs?|"
                         r"investors?|customers?|users?|market|billion|million|deal|ban)\b", re.I)


CONSEQUENCE_BONUS = 2.0  # E063 as a strong preference: a story with its what-it-means line comes first
RECOGNISED_BONUS, EFFECT_BONUS = 1.0, 1.0  # E122, E128 (yt-shorts-teardown-2026-11-30.md rules 1 and 7)
EFFECT = re.compile(r"\b(?:prices?|pay|paid|costs?|cheaper|dearer|fees?|bills?|jobs?|layoffs?|wages?|salar(?:y|ies)|"
                    r"products?|phones?|cars?|flights?|fares?|rents?|mortgages?|savings)\b", re.I)
PERSONNEL = re.compile(r"\b(?:appoints?|appointed|names? .{0,30}(?:as|chief|head|ceo)|steps? down|resigns?|successor|"
                       r"board|governance|strategy|reshuffle|chairman|chairwoman|chief executive)\b", re.I)


COMPANY_ONLY = {"board", "governance", "strategy"}  # in politics these words name policy: a Pentagon cyber strategy is news


def personnel(post):
    """True for the strategy, governance and personnel news E128 keeps out of the Short slot. A government's strategy is not
    (24 Dec 2026: "Pentagon releases cyber strategy", 9.38, was the day's only candidate and fell to this rule)."""
    hits = {m.lower() for m in PERSONNEL.findall(post["headlines"][0])}
    return bool(hits - COMPANY_ONLY if post.get("topic") == "Politics" else hits)


def quiet(st=None):
    """True once no Short went out for growth.shorts_quiet_hours. On 24 and 25 Dec 2026 half the usual stories came in, none
    passed 8.8 with a picture, and the channel was silent for 36 hours. A quiet spell lowers the bar to growth.shorts_quiet_floor
    and lets a story be growth.shorts_quiet_age_hours old. Every other check stays as it is."""
    last = max((v.get("at", "") for v in (st or _state()).get("attempted", {}).values()), default="")
    return bool(last) and _dt(last) < desk.now() - timedelta(hours=float(cfg("shorts_quiet_hours", 10)))


def score_floor(st=None):
    floor = float(desk.CONFIG.get("social_min_score", 0) or 0)
    return min(floor, float(cfg("shorts_quiet_floor", floor))) if quiet(st) else floor


def max_age(st=None):
    hours = float(cfg("shorts_max_age_hours", 12))
    return max(hours, float(cfg("shorts_quiet_age_hours", hours))) if quiet(st) else hours


def recognised(post):
    """2 for a household name leading the story (a listed head of government, central banker or official, or a
    well-known company in the headline's first words), 1 for one named anywhere in the headline, 0 otherwise (E122)."""
    from . import entities as E
    from . import people
    head_ = post["headlines"][0]
    lead = " ".join(head_.split()[:4])
    listed = {people.norm(n) for sides in people.GROUPS.values() for names in sides.values() for n in names}
    who = post.get("person") or ""
    if (who and people.norm(who) in listed and people.norm(who).split()[-1] in people.norm(lead)) or E.BRANDS.search(lead):
        return 2
    if (who and people.norm(who) in listed) or E.BRANDS.search(head_):
        return 1
    return 0


def has_consequence(post):
    """E063: the checked "what it means" line (copy.check_so_what), or the switch is off."""
    return not cfg("shorts_need_consequence", True) or bool(consequence(post))


def consequence(post):
    """The checked what-it-means line: kept on the post as "consequence" while the public so_what display stays off
    (Kerem, 2026-11-26), or the displayed so_what when it is on."""
    return (post.get("consequence") or post.get("so_what") or "").strip()


def original(post):
    """True when the Short can carry something of our own: primary-source facts (enrich), a figure set against its
    baseline, or two figures to compare."""
    if post.get("context"):
        return True
    text = " ".join([post["headlines"][0], post.get("dek", ""), post.get("body", "")])
    return bool(BASELINE.search(text)) or len(set(FIGURE.findall(text))) >= 2


# YouTube Studio, 28 days to 13 Dec 2026: the Shorts that held viewers were a change of power or a breach (Eisenkot
# becomes Israel's PM: 91% of the Short watched on average; hackers breach the US Air Force: 70%; Canada's spy agency:
# 62%), while a company's routine move lost two thirds of its viewers at 0:03 (Nvidia compliance roles: 35%)
STAKES = re.compile(r"\b(?:becomes|elected|wins|ousted|resigns?|quits|fired|sworn in|coup|impeach\w*|breach\w*|hack\w*|"
                    r"spy|spies|espionage|attack\w*|strikes?|war|ceasefire|invad\w*|sanction\w*|arrest\w*|indict\w*|"
                    r"launch(?:es)? a foreign)\b", re.I)


def favoured(post):
    """Tech, AI, policy or world news with a consequence or a change of power, a breach or a conflict (lane research of
    2026-11-30; YouTube retention of 13 Dec 2026, STAKES)."""
    lane_ = desk.lane(post)
    head_ = post["headlines"][0] + " " + post.get("dek", "")
    return ((lane_ == "Tech & security" or post.get("topic") in ("AI", "Tech", "Politics", "World"))
            and bool(CONSEQUENCE.search(head_) or STAKES.search(head_)))


def brief_pool():
    """(posts, markets): up to three of the last 12 hours' social stories for the brief, markets ones when there are
    three, else the top three of any topic."""
    since = desk.now() - timedelta(hours=12)
    floor = float(desk.CONFIG.get("social_min_score", 0) or 0)
    told_ids, told = used_stories(_state())
    rows, seen = [], set(told)
    for p, _ in desk.posts():
        if p.get("status") not in ("published", "web") or p.get("kind") in desk.NO_CROSSPOST or not desk.video_allowed(p) or p["id"] in told_ids:
            continue
        when = _dt(p["published"]) if p.get("published") else None
        if not when or when < since or (p.get("score") or 0) < floor or _norm(p["headlines"][0]) in seen:
            continue
        seen.add(_norm(p["headlines"][0]))
        rows.append(p)
    rows.sort(key=lambda p: (p.get("score") or 0, p.get("published", "")), reverse=True)
    mk = [p for p in rows if p.get("topic") in ("Markets", "Economy", "Business")]
    return (mk[:3], True) if len(mk) >= 3 else (rows[:3], False)


def _light_story(post):
    return story_from(post, Path("photo.jpg"), post.get("credit", ""))


def plan_jobs(st=None):
    """The Shorts this run may make, in the order to try them: every structure (shortforms.ORDER) that has the
    material, the last Short's at the end, a structure that failed three times today left out, and the plain
    single-story Short of the top candidate last of all. The brief and the number of the day run once a day each."""
    from . import shortforms as SF
    st = st or _state()
    day = f"{desk.now():%Y-%m-%d}"
    avail = {}
    from . import narration
    cands = sorted(narration.ready_first(candidates()), key=lambda p: (not bigstory.has_place(p), rank(p)))
    if cands:
        from . import autoshort
        print("shorts: next stories: " + ", ".join(f"{p['id']}{' (footage)' if autoshort.footage_known(p['id']) else ''}" for p in cands[:4]))
        p = cands[0]
        for name in SF.post_structures(p, _light_story(p), facts(p, 3)):
            avail[name] = {"structure": name, "key": p["id"], "post": p}
    # the number of the day and the brief are type and charts with no photo: off since 2026-11-29 ("every post in
    # video form carries video or a photo"); shorts_photo_less brings them back only if Kerem allows it
    if st.get("data_day") != day and cfg("shorts_photo_less", False):
        from . import markets as M
        m = M.load(live=False)
        pick = SF.data_pick(m, used=set(st.get("data_used", [])), today=desk.now().date()) if m else None
        if pick:
            key, why = pick
            d = m["series"][key][-1][0]
            avail["data"] = {"structure": "data", "key": f"data-{key}-{d}", "m": m, "series": key, "why": why}
    if st.get("brief_day") != day and cfg("shorts_photo_less", False):
        posts, markets = brief_pool()
        if len(posts) == 3:
            avail["brief"] = {"structure": "brief", "key": f"brief-{day}", "posts": posts, "markets": markets}
    jobs = [avail[n] for n in SF.ranked(avail, st.get("last_structure")) if not structure_blocked(st, n)]
    if desk.growth("last_time_short") and not structure_blocked(st, "lasttime"):
        from . import lasttime  # a chart Short, off by default: type on a drawn chart, no photo (growth.last_time_short)
        job = lasttime.short_job(st)
        if job:
            jobs.insert(0, job)
    if not structure_blocked(st, "replay"):  # the day's Checked Short (replay.py), tried first when the switch is on
        from . import replay
        job = replay.plan(st)
        if job:
            jobs.insert(0, job)
    big = cands[0] if cands and bigstory.has_place(cands[0]) else None  # the day's biggest story is made first of all
    if cands and not any(j.get("post") and (not big or j["post"] is big) for j in jobs) and not structure_blocked(st, "story"):
        # the single-story Short of the top candidate: autoshort (the newsshort look) finds its own pictures and sets the story aside when it
        # finds none, so no old-look structure has to approve it. (Until 8 Dec 2026 this needed a breaking score, and since every structure of the
        # old look wanted a photo and facts the posts no longer carry, no Short went out from 14:56 to 22:00 UTC.)
        jobs.append({"structure": "story", "key": cands[0]["id"], "post": cands[0]})
    if big:  # ahead of the Checked and chart Shorts, which otherwise go first
        jobs.sort(key=lambda j: j.get("post") is not big)
    return jobs


def plain_ok(post):
    """A Short set on black (no photo shows) only for a breaking story: photo covers got 2 to 20 times the views of
    type-only ones (Kerem's phone, 2026-11-29: 131 and 85 against 7 and 49 on Reels, 1.2k and 167 against 37 on Shorts)."""
    return (post.get("score") or 0) >= desk.CONFIG.get("breaking_score", 14)


def structure_blocked(st, name, limit=3):
    """A structure that failed `limit` times today is not tried again today; the others still are."""
    day = f"{desk.now():%Y-%m-%d}"
    return ((st.get("failures") or {}).get(day) or {}).get(name, 0) >= limit


def note_refused(st, key, why):
    """A story set aside for today: candidates() skips it, and the structure is not counted as failed."""
    day = f"{desk.now():%Y-%m-%d}"
    st["refused"] = {day: {**((st.get("refused") or {}).get(day) or {}), key: str(why)[:200]}}  # only today's are kept
    st["build_error"] = f"{key}: {str(why)[-300:]}"


def note_failure(st, name, why):
    day = f"{desk.now():%Y-%m-%d}"
    st["failures"] = {day: {**((st.get("failures") or {}).get(day) or {})}}  # only today's counts are kept
    st["failures"][day][name] = st["failures"][day].get(name, 0) + 1
    st["build_error"] = f"{name}: {str(why)[-300:]}"


def plan_next(st=None):
    """The first job plan_jobs() would try, or None."""
    jobs = plan_jobs(st)
    return jobs[0] if jobs else None


def today_count(st=None):
    day = f"{desk.now():%Y-%m-%d}"
    return sum(1 for v in (st or _state()).get("attempted", {}).values() if (v.get("at") or "").startswith(day))


# when the two Shorts go out (UTC): Europe's evening and America's evening. Evening local time is the playbook's
# default until Studio data says otherwise (Buffer's best-time study is a correlation: buffer.com, read 2026-11-27).
WINDOWS = [[16, 19], [22, 25]]


def in_window(now=None):
    """Inside one of growth.shorts_windows: [start hour, end hour) in UTC, an end past 24 running into the next day."""
    h = (now or desk.now()).hour
    for a, b in cfg("shorts_windows", WINDOWS):
        if a <= h < b or (b > 24 and h < b - 24):
            return True
    return False


def due():
    """(True, "") when a Short should be made now, else (False, why)."""
    if not desk.growth("shorts"):
        return False, "switch off"
    if desk.paused():
        return False, "paused"
    st = _state()
    # the answer needs no footage: the video desk's scan (about four minutes) ran here on every tick until 15 Dec 2026, before the step had
    # even installed its build tools; it runs in `shorts run`, and here only when no story would be a candidate without a desk clip
    from . import videodesk
    with videodesk.quiet():
        first = (candidates() or [None])[0]
    rush = bool(first and (urgent(first) or bigstory.has_place(first)))
    if not in_window() and not rush:
        return False, "outside the posting windows"
    if today_count(st) >= min(per_day() + (URGENT_EXTRA if rush else 0), HARD_CAP):
        return False, "daily cap reached"
    last = max((v.get("at", "") for v in st.get("attempted", {}).values()), default="")
    # the spacing floor plus a fixed 0..30 minutes drawn from the last upload, so Shorts do not land on a beat
    wait = (URGENT_SPACING if rush else int(cfg("shorts_spacing_minutes", 180)) + desk.zlib.crc32(last.encode()) % 31) if last else 0
    if last and _dt(last) > desk.now() - timedelta(minutes=wait):
        return False, "spacing"
    with videodesk.quiet():
        nxt = plan_next(st)
    if not nxt and not plan_next(st):  # a story whose only picture is its desk clip
        return False, "no candidate"
    return True, ""


# upload

class Rejected(P.PlatformError):
    pass


def _http(method, url, headers=None, body=None, timeout=120):
    """(status, headers, body bytes). 308 is the resumable protocol's "keep going", not an error."""
    req = urllib.request.Request(url, data=body, method=method, headers=headers or {})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, dict(r.headers), r.read()
    except urllib.error.HTTPError as e:
        return e.code, dict(e.headers or {}), e.read()


def access_token(http=_http, env=None):
    env = os.environ if env is None else env
    need = ("YT_CLIENT_ID", "YT_CLIENT_SECRET", "YT_REFRESH_TOKEN")
    if not all(env.get(k) for k in need):
        raise P.Missing("YouTube secrets not set (scripts/youtube_token.py)")
    body = urllib.parse.urlencode({"client_id": env["YT_CLIENT_ID"], "client_secret": env["YT_CLIENT_SECRET"],
                                   "refresh_token": env["YT_REFRESH_TOKEN"], "grant_type": "refresh_token"}).encode()
    code, _, raw = http("POST", TOKEN_URL, {"Content-Type": "application/x-www-form-urlencoded"}, body)
    data = json.loads(raw or b"{}")
    if code != 200 or not data.get("access_token"):
        # the error code only ("invalid_grant": the refresh token was revoked or expired); never the body's tokens
        raise Rejected(f"token refresh refused ({code}): {data.get('error', '?')}")
    return data["access_token"]


def _header(headers, name):
    return next((v for k, v in headers.items() if k.lower() == name.lower()), None)


def upload(path, meta, token, http=_http, tries=3, notify=True):
    """videos.insert, resumable: open a session with the metadata, then send the bytes; after a broken transfer,
    ask how much arrived and send the rest. Returns the video id."""
    data = Path(path).read_bytes()
    size = len(data)
    auth = {"Authorization": f"Bearer {token}"}
    qs = urllib.parse.urlencode({"uploadType": "resumable", "part": "snippet,status",
                                 "notifySubscribers": "true" if notify else "false"})
    code, h, raw = http("POST", f"{UPLOAD_URL}?{qs}", {**auth, "Content-Type": "application/json; charset=UTF-8",
                                                       "X-Upload-Content-Length": str(size),
                                                       "X-Upload-Content-Type": "video/mp4"},
                        json.dumps(meta).encode())
    session = _header(h, "Location")
    if code != 200 or not session:
        raise Rejected(f"upload session refused ({code}): {_reason(raw)}")
    start = 0
    for _ in range(tries):
        chunk = data[start:]
        headers = {**auth, "Content-Type": "video/mp4", "Content-Length": str(len(chunk))}
        if start:
            headers["Content-Range"] = f"bytes {start}-{size - 1}/{size}"
        try:
            code, h, raw = http("PUT", session, headers, chunk, timeout=600)
        except (urllib.error.URLError, OSError):
            code, h, raw = 0, {}, b""
        if code in (200, 201):
            vid = json.loads(raw).get("id")
            if not vid:
                raise Rejected("upload finished without a video id")
            return vid
        if code and code < 500 and code != 308:
            raise Rejected(f"upload refused ({code}): {_reason(raw)}")
        # interrupted or a server error: ask where the transfer stands, then resume from there
        code, h, raw = http("PUT", session, {**auth, "Content-Length": "0", "Content-Range": f"bytes */{size}"}, b"")
        if code in (200, 201):
            return json.loads(raw).get("id")
        rng = _header(h, "Range")
        start = int(rng.rsplit("-", 1)[1]) + 1 if code == 308 and rng else 0
    raise Rejected("upload did not finish after retries")


PLAYLIST_URL = "https://www.googleapis.com/youtube/v3/playlists"
PLAYLIST_ITEMS_URL = "https://www.googleapis.com/youtube/v3/playlistItems"
PLAYLIST_STRUCTURES = {"brief": "Daily brief", "data": "Markets data", "replay": "Replay"}


def playlist_name(post, job):
    """The Short's playlist: its lane (desk.LANES), else its topic, else what the Short is (a brief, a data Short)."""
    kind = PLAYLIST_STRUCTURES.get((job or {}).get("structure"))
    name = kind or (desk.lane(post) or post.get("topic") if post else "") or "News"
    return f"BoardRead · {name}"


def add_to_playlist(vid, name, token, http=_http):
    """Put the uploaded video in its playlist, made public on first use and its id kept in state/yt-playlists.json.
    Owner, 12 Dec 2026: every upload field filled by the uploader. Needs the youtube.force-ssl permission
    (scripts/youtube_token.py); with the upload-only token the answer is a 403 and the upload stands as it is.
    Returns the playlist id, or the reason it was not added."""
    path = desk.STATE / "yt-playlists.json"
    ids = desk._load(path, {})
    auth = {"Authorization": f"Bearer {token}", "Content-Type": "application/json; charset=UTF-8"}
    try:
        pid = ids.get(name)
        if not pid:
            body = {"snippet": {"title": name[:150], "description": f"{name}: every BoardRead Short in it, newest first. "
                                "Written by AI from the sources each video lists.", "defaultLanguage": "en"},
                    "status": {"privacyStatus": "public"}}
            code, _, raw = http("POST", f"{PLAYLIST_URL}?part=snippet,status", auth, json.dumps(body).encode(), timeout=60)
            if code != 200:
                return f"not added: playlist not made ({code}: {_reason(raw)})"
            pid = json.loads(raw)["id"]
            ids[name] = pid
            desk._save(path, ids)
        item = {"snippet": {"playlistId": pid, "position": 0, "resourceId": {"kind": "youtube#video", "videoId": vid}}}
        code, _, raw = http("POST", f"{PLAYLIST_ITEMS_URL}?part=snippet", auth, json.dumps(item).encode(), timeout=60)
        if code != 200:
            return f"not added ({code}: {_reason(raw)})"
        return pid
    except Exception as e:  # noqa: BLE001  the video is up; a playlist failure never turns it into a failed upload
        return f"not added: {type(e).__name__}: {str(e)[:120]}"


def _reason(raw):
    try:
        err = json.loads(raw).get("error", {})
        return (err.get("errors") or [{}])[0].get("reason") or err.get("message", "")[:200]
    except (ValueError, AttributeError):
        return (raw or b"")[:200].decode(errors="replace")


# the run

FRAME_AT = (0.1, 0.5, 0.97)  # the first frame, the middle and the end, as shares of the length


def keep_copy(mp4, key):
    """A copy of the published Short in the media folder for the post review (craft review 2026-11-30: the brief of
    29 Nov could not be checked): the mp4, kept media_keep_days, and three key frames, kept with the thumbnails.
    Returns the folder name, or "" when it could not be written; a failure never touches the upload."""
    name = f"{desk.now():%Y-%m-%d-%H%M}-short-" + re.sub(r"[^a-z0-9-]+", "-", key.lower())[:60]
    try:
        d = desk.MEDIA / name
        d.mkdir(parents=True, exist_ok=True)
        shutil.copy(mp4, d / "short.mp4")
        secs = float(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0",
                                     str(mp4)], capture_output=True, text=True).stdout or 0)
        for i, share in enumerate(FRAME_AT, start=1):
            subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-ss", f"{max(secs * share, 0.05):.2f}", "-i", str(mp4),
                            "-frames:v", "1", "-vf", "scale=540:-2", str(d / f"frame{i}.jpg")], check=True, timeout=60)
        return name
    except Exception as e:  # noqa: BLE001
        print(f"shorts: no copy kept: {str(e)[:160]}")
        return ""


def autoshort_novoice():
    from . import autoshort
    return autoshort.NoVoice


def autoshort_wanted(job):
    """Every single-story Short takes the newsshort look (autoshort.py), voiced or silent (8 Dec 2026: the owner wants no old look
    uploaded). The brief, the number of the day and the last-time Short have no story of their own; the replay is rebuilt from a past Short."""
    return job.get("structure") not in ("brief", "data", "replay", "lasttime")


QA_FAILS = {"n": 0, "errors": 0}


def _judge_down(why):
    """`why` the first time in a run, "" from the second: the judge is down, not the Short."""
    from . import qa
    QA_FAILS["errors"] += 1
    if QA_FAILS["errors"] < qa.MAX_ERRORS:
        return why
    print(f"shorts: {why}; the Short goes up unjudged")
    return ""


def qa_gate(job, post, mp4):
    """The pre-publish QA gate for a built Short (qa.py): "" when it may go up, else the reasons. Dry-run and the switch off let the run
    go on as before. A fail moves this run to the next structure and a second one stops the run (a bad day costs two calls, not six);
    a judge that cannot look blocks one Short of the run, not two: a judge that is down never stops the channel."""
    from . import qa
    if not qa.enabled():
        return ""
    if QA_FAILS["n"] >= qa.ATTEMPTS and not qa.dry():
        return "the gate already failed two Shorts in this run; nothing more is built or judged"
    try:
        with tempfile.TemporaryDirectory() as work:
            meta = metadata_job(job)
            sn = meta.get("snippet", {})
            p = post or {}
            v = qa.gate_files(job["key"], [(f"short {q.stem}", q) for q in qa.video_frames(mp4, work, qa.VIDEO_SHARES)], caption=sn.get("description", ""),
                              headline=(p.get("headlines") or [sn.get("title", "")])[0], dek=p.get("dek", ""), post_id=p.get("id", job["key"]),
                              photo_file=p.get("photo_file", ""), credit=p.get("credit", ""), sources=p.get("sources") or [], body=p.get("body", ""),
                              categories=qa.commons_categories(p.get("photo_file", "")) if p.get("photo_file") else [])
    except Exception as e:  # noqa: BLE001
        print(f"shorts: qa gate could not look: {type(e).__name__}: {str(e)[:160]}")
        return "" if qa.dry() else _judge_down(f"the gate could not look ({type(e).__name__})")
    if qa.dry():
        return ""
    if v["verdict"] == "fail":
        QA_FAILS["n"] += 1
        return "; ".join(qa.r_text(r) for r in v["reasons"])[:300]
    return _judge_down(f"the judge could not look: {v.get('error', '')[:120]}") if v["verdict"] == "error" else ""


# a new story's build starts only this many seconds into the run: one build takes up to about 5 minutes, and the publish job,
# which holds the shared desk group, is cut at 15
NEXT_TRY_WITHIN = 300


def run(http=_http, render=build):
    """Make and upload one Short when due. Returns the video id or None. Never raises: a failed Short is logged and
    counted, never fatal to the publish run."""
    ok, why = due()
    if not ok:
        print(f"shorts: not now ({why})")
        return None
    from . import channel
    live = channel.feed(http)  # None: the desk's own record only, as before
    if live is not None:
        wait = channel.too_soon(channel.uploads(live))
        if wait:
            print(f"shorts: not now ({wait})")
            return None
    QA_FAILS["n"] = 0
    started = time.monotonic()
    st = _state()
    jobs = plan_jobs(st)
    day = f"{desk.now():%Y-%m-%d}"
    try:
        token = access_token(http)
    except P.Missing as e:
        print(f"shorts: {e}")
        return None
    except Rejected as e:
        print(f"shorts: {e}")
        return None
    last_layout = next((v.get("layout") for v in sorted(st.get("attempted", {}).values(), key=lambda v: v.get("at", ""),
                                                          reverse=True) if v.get("layout")), None)
    with tempfile.TemporaryDirectory() as tmp:
        # one structure failing (the gate refusing a frame, a render error) never stops the run: the next structure
        # is tried, the plain single-story Short last; failures are counted per structure (a refused brief at 00:00
        # stopped every Short on 28 Nov when they were counted per day)
        mp4 = job = None
        for n, job in enumerate(jobs):
            if n and time.monotonic() - started > NEXT_TRY_WITHIN:
                # 14 Dec 2026: refused stories tried one after another took the step to 14 minutes, the publish job hit its 15-minute
                # limit, and the run was cut before its Commit step; the next story waits for the next run instead
                print(f"shorts: {int(time.monotonic() - started)} s spent, the next story is tried next run")
                break
            post, info, clip = job.get("post"), {"structure": job["structure"]}, None
            if post and post["id"] in ((st.get("refused") or {}).get(day) or {}):
                continue  # another structure of this story was refused a moment ago: it fails the same way
            from . import autoshort as AS0
            if time_left() < BUILD_SECONDS and not (post and AS0.shared(post["id"])):
                print(f"shorts: {int(time_left())} s of the run left, no build is started; the next run makes it")
                break
            try:
                out = Path(tmp) / f"short-{job['structure']}.mp4"
                if post and not short_title(post):  # before the build, not after it: a title that cannot pass costs the story, not the run
                    raise PostRefused("title gate: " + "; ".join(title_problems(title(post), post["headlines"][0])))
                if live is not None:
                    for p in job.get("posts") or ([post] if post else []):
                        told = channel.covered(p["headlines"][0], channel.uploads(live))
                        if told:
                            why = f"already on the channel: {told['title'][:80]}"
                            if post:
                                raise PostRefused(why)
                            raise ValueError(why)
                if not post:
                    mp4, credit = build_plain(job, out, info=info)
                    info["layout"] = "plain"
                elif job["structure"] == "replay":
                    from . import replay
                    mp4, credit = replay.build(job, out, info=info)
                elif render is build and autoshort_wanted(job):
                    # the owner-approved look (8 Dec 2026): voiced, picture-led, built from the post alone (autoshort.py)
                    from . import autoshort
                    have = autoshort.shared(post["id"])  # the trial-Reel lane may have built this story's video already: one build, two posts
                    if have:
                        shutil.copy(have[0], out)
                        mp4, credit = out, (have[1].get("credit") or " | ".join(have[1].get("credits") or []))
                        info.update({k: v for k, v in have[1].items() if k not in ("credit", "credits")}, structure=job["structure"])
                        print(f"shorts: {post['id']}: the video built for its trial Reel is posted")
                    else:
                        mp4, credit = autoshort.build(post, out, structure=job["structure"], avoid=last_layout, info=info)
                elif render is build:
                    raise ValueError(f"no Short in the old look is uploaded (structure {job['structure']})")
                else:
                    mp4, credit = render(post, out)
                spec = CV.audit_file(mp4, "reel") if Path(mp4).stat().st_size else ["empty file"]
                if spec:
                    raise ValueError("; ".join(spec))
                from . import videogate
                rebuild = None
                if post and render is build and autoshort_wanted(job) and job["structure"] != "replay":
                    def rebuild(post=post, out=out, job=job):  # the registry entry is gone: a fresh build, not the shared file
                        from . import autoshort as AS
                        info2 = {"structure": job["structure"]}
                        mp4_, credit_ = AS.build(post, out, structure=job["structure"], avoid=last_layout, info=info2)
                        return mp4_, dict(info2, credit=credit_)
                try:
                    mp4_g, info_g = videogate.guard("short", post["id"] if post else job["key"], mp4, info, rebuild)
                except videogate.Refused as e:
                    if post:
                        raise PostRefused("video gate: " + "; ".join(e.reasons)[:200]) from e
                    raise ValueError("video gate: " + "; ".join(e.reasons)[:200]) from e
                if info_g is not info:  # rebuilt: the new file and the facts of the new build
                    mp4, info = mp4_g, info_g
                    credit = info.get("credit") or credit
                _check_report_clip(post, info)
                if not post:
                    metadata_job(job)  # a title that is held stops the job here, before the judge and the upload
                judged = QA_FAILS["n"]
                gate = qa_gate(job, post, mp4)
                if gate and post and QA_FAILS["n"] > judged:  # the judge saw a fault in this story's video
                    from . import autoshort as AS3
                    AS3.refuse(post["id"], gate)  # out of both lanes for a day
                    raise PostRefused("qa gate: " + gate)
                if gate:
                    raise ValueError("qa gate: " + gate)
                if post:
                    from . import covers as CO
                    job["claim"] = info.get("claim") or (CO.CLAIM[0] if info.get("hook_cover") else "")
                    from . import shortforms as SF2
                    post["series"] = SF2.SERIES.get(info.get("structure", ""), "")  # tagged on YouTube (E123)
                    if not short_title(post):
                        raise ValueError("title gate: " + "; ".join(title_problems(title(post), post["headlines"][0])))
                    newer = overtaken(post)  # looked at again: a build takes minutes, and a prepared video may be hours old
                    if newer:
                        raise PostRefused(f"overtaken by {newer['id']}: {newer['headlines'][0][:80]}")
                break
            except autoshort_novoice() as e:
                print(f"shorts: {post['id'] if post else job['structure']} waits for its voice: {e}")
                mp4 = None
            except PostRefused as e:
                from . import entities as E2
                if E2.unfinished(e):   # not looked for long enough, so not "no photo": the story stays open
                    print(f"shorts: {post['id']} waits: the picture lookups ran out of time")
                    mp4 = None
                    break
                note_refused(st, post["id"], e)
                _save(st)
                print(f"shorts: {post['id']} set aside for today, the next story is tried next run: {str(e)[-200:]}")
                mp4 = None
            except Exception as e:  # noqa: BLE001
                note_failure(st, job["structure"], e)
                if isinstance(e, CV.GateFail):
                    st.setdefault("gate_skipped", {})[job["key"]] = str(e)[:200]
                _save(st)
                print(f"shorts: {job['structure']} failed, trying the next: {str(e)[-200:]}")
                mp4 = None
        if mp4 is None:
            print("shorts: every structure failed this run")
            return None
        headline = post["headlines"][0] if post else metadata_job(job)["snippet"]["title"]
        rec = {"at": desk.now().isoformat(timespec="seconds"), "headline": headline, "structure": info["structure"],
               **({"narrated": True, "voice": info.get("voice", "")} if info.get("narrated") else {}),
               **({"voice_plan": info["voice_plan"]} if info.get("voice_plan") else {}),
               **({"hook_cover": info["hook_cover"]} if info.get("hook_cover") else {}),
               **({"layout": info["layout"]} if info.get("layout") else {}), **({"footage": clip["id"]} if clip else {}),
               # the story's own footage in the uploaded file, for the daily footage share (status.footage_share)
               **({"footage": info["footage"]} if info.get("footage") else {}),
               **({"footage_seconds": info["footage_seconds"]} if info.get("footage_seconds") is not None else {}),
               **({"lane": desk.lane(post)} if post and desk.lane(post) else {}),
               # E131: what the teardown's rules are re-tested on after 40 Shorts
               **({"claim": job.get("claim", ""), "claim_words": len((job.get("claim") or "").split()),
                   "title": metadata_job(job, credit)["snippet"]["title"], "recognised": recognised(post),
                   "consequence": bool(consequence(post))} if post else {})}
        if job["structure"] == "brief":
            rec["stories"] = [p["id"] for p in job["posts"]]
            rec["story_headlines"] = [p["headlines"][0] for p in job["posts"]]
        if live is not None:
            rows = channel.uploads(channel.feed(http) or live)  # again: a build takes minutes, and a hand upload may have gone
            wait = channel.too_soon(rows)
            if wait:
                print(f"shorts: {job['key']} built but not uploaded ({wait}); a later run makes it")
                return None
        rec["notify"] = bool(post and urgent(post) and channel.may_notify(channel.uploads(live)))  # the strongest only
        st.setdefault("attempted", {})[job["key"]] = rec
        st["last_structure"] = info["structure"]
        if job["structure"] == "data":
            st["data_day"] = day
            st.setdefault("data_used", []).append(job["key"][5:])
            st["data_used"] = st["data_used"][-60:]
        if job["structure"] == "brief":
            st["brief_day"] = day
        if job["structure"] == "replay":
            st["replay_day"] = day
        _save(st)  # on disk before the upload: never twice
        try:
            vid = upload(mp4, metadata_job(dict(job, narrated=info.get("narrated")), credit), token, http, notify=rec["notify"])
            rec["media"] = keep_copy(mp4, job["key"])
            if post and rec["media"]:
                from . import autoshort
                autoshort.register(post["id"], f"{rec['media']}/short.mp4", dict(info, credit=credit), lane="short")
        except Exception as e:  # noqa: BLE001
            rec["error"] = str(e)[:300]
            _save(st)
            print(f"shorts: {job['key']} failed, not retried: {rec['error'][:200]}")
            return None
    rec.update(video_id=vid, url=f"https://youtube.com/shorts/{vid}")
    rec["playlist"] = add_to_playlist(vid, playlist_name(post, job), token, http)
    _save(st)
    print(f"shorts: uploaded {job['key']} ({info['structure']}) as {rec['url']}; playlist: {rec['playlist']}")
    return vid
