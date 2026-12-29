"""Cover frames for Reels and Shorts, and the daily "Today" card. Kerem, 2026-11-28: "Ship all, fix type-only", then
"with images as much as possible": a photo cover whenever a licensed photo of the subject exists (make_cover).

The system of the feed covers (cards.py) on the 9:16 frame: the photo full bleed under a soft black fade, the claim in white
Libre Franklin 800, "boardread." in plain type, the credit under it; the Today card is white type on black. Every word sits
inside the band the Reels and Shorts players leave free (x 120 to 880, y 250 to 1500); the picture may run wider, since the
players only draw over its right edge.
  - the claim is eight words or fewer from the headline (hooks.py), one plain line under it; the full headline is frame 2;
  - where the photo shows the story's subject (cardvideo.photo_fits) it is cropped on its focal point, its credit on
    the frame; with a cut-out of the subject (cutout.py, off until a tool runs where the desk publishes) the subject
    stands on the line instead.
"""
import re
import tempfile
from pathlib import Path

from . import templates as T
from . import focus as F
from . import relevance

W, H = 1080, 1920
LEFT, RIGHT = 120, 880  # the Reels/Shorts safe width (reelcard.py)
INK, GREY = T.TEXT, T.GREY
TOP, LINE_Y, BOTTOM = 318, 960, 1500  # the tab's top (inside the 4:5 crop the profile grid makes of a cover), the line, and
# the lowest a word may stand (the players draw their caption and buttons below it)
FIT = """<script>
document.fonts.ready.then(function(){document.querySelectorAll('[data-fit]').forEach(function(el){
  var max=+el.dataset.max,min=+el.dataset.min,lines=+el.dataset.lines,lh=parseFloat(el.dataset.lh);
  for(var s=max;s>=min;s-=4){el.style.fontSize=s+'px';var h=el.getBoundingClientRect().height;
    if(Math.round(h/(s*lh))<=lines&&el.scrollWidth<=el.clientWidth+1)break;}
  // a word wider than the frame even at the floor ("Bundesverfassungsgericht", a 13-digit figure) breaks inside itself
  // rather than running into the Reels button column
  if(el.scrollWidth>el.clientWidth+1)el.style.overflowWrap='anywhere';});
 // the block under the line ends above the band the player draws over: the claim steps down until it does
 document.querySelectorAll('[data-bottom]').forEach(function(t){var el=t.querySelector('[data-fit]');if(!el)return;
  var s=parseFloat(el.style.fontSize);while(t.getBoundingClientRect().bottom>+t.dataset.bottom&&s>44){s-=4;el.style.fontSize=s+'px';}});});
</script>"""


def chips(story):
    """Who, which sector, what kind of event: at most three short labels, each from the story's own fields."""
    from . import desk
    head = (story.get("headline") or story.get("title") or "").lower()
    out = [story.get("company") or story.get("person") or "", story.get("topic") or ""]
    event = next((t.lstrip("#").replace("interestrates", "rates") for k, t in desk.SUBJECT_TAGS if re.search(rf"\b{k}", head)), "")
    out.append(event.capitalize() if event else "")
    seen, labels = set(), []
    for x in out:
        if x and x.lower() not in seen and len(x) <= 24:
            seen.add(x.lower())
            labels.append(x)
    return labels[:3]


def _head():
    return T.head().replace("<body>", f'<body style="margin:0;background:{T.FIELD}">')


def key_number(hook, story):
    """The figure the cover can set large: the hook's own number ("29" from "29 SEATS UNOPPOSED"), else the headline's
    figure; "" when there is none."""
    # the unit stays with the figure: "$400 MILLION" read "$400" (audit 2026-12-02, the 0906-1 cover set a bare $400 under a
    # $400 million headline)
    f = T.FIGURE.search(hook)
    if f:
        return T.short_figure(f.group(0).strip())
    m = re.search(r"[$€£]?\d[\d.,]*%?", hook)
    if m:
        return m.group(0)
    return T._headline_figure(story) if story.get("headline") else ""


def cover(story, hook, line, photo_uri="", credit="", kind="reel", focus=(0.5, 0.35), cutout_uri="", when="", key="",
          series="", logo_html=""):
    """A 1080x1920 cover in the system of the feed covers (cards.plate_cover) on the 9:16 frame: the photo of the subject full
    bleed, framed as the video's first frame is (reelcard.frame_origin), a soft black fade rising from the bottom, the claim in
    white Libre Franklin 800 on it, a small grey label above it, "boardread." top left and boardread.news bottom right, the
    credit at the foot, and the company's logo beside the person (logo_html, from reelcard.logo). Every word sits inside the
    band the Reels and Shorts players leave free (x 120 to 880, y 250 to 1500); the picture runs wider.
      - the claim is eight words or fewer from the headline (hooks.py), one plain line under it; the full headline is frame 2;
      - without a photo (never shipped: make_cover has no cover then) the claim stands on a near-black field.
    series names a recurring format in the label. key: the claim's key word, marked for the video's title, set like every
    other word (the system has no accent colour). focus: the photo's focal point (fx, fy); cutout_uri is unused (no cut-outs)."""
    from . import cards
    from . import reelcard as RC
    said = T.e(hook)
    if key and key.lower() in hook.lower() and "\n" not in hook:
        i = hook.lower().index(key.lower())
        said = T.e(hook[:i]) + f'<span data-key>{T.e(hook[i:i + len(key)])}</span>' + T.e(hook[i + len(key):])
    pic = ""
    if photo_uri:
        pos, face_attr = f"{focus[0] * 100:.0f}% {focus[1] * 100:.0f}%", ""
        path = cards._path(photo_uri)
        dims = F.jpeg_size(path) if path else None
        if dims:
            ox, oy = RC.origin_share(dims[0], dims[1], focus[0], focus[1], kind_is_person(story, kind), 1920)
            pos = f"{ox * 100:.1f}% {oy * 100:.1f}%"
            face = cards._gate_face(path, dims) if kind_is_person(story, kind) else None
            face_attr = f' data-face="{face[0]:.3f},{face[1]:.3f},{face[2]:.3f}"' if face else ""
        pic = (f'<div class="fill" style="left:0;top:0;width:{W}px;height:{H}px"><img data-photo data-bleed data-kind="{T.e(kind_of(story, kind))}"{face_attr} '
               f'src="{photo_uri}" style="object-position:{pos}"></div>')
    label = " \u00b7 ".join(x for x in (series, story.get("topic") if story.get("topic") in T.TOPICS else "") if x)
    if "\n" in hook:
        # E124 variant B: the key word set large, the short claim under it
        big_word, rest = hook.split("\n", 1)
        claim = (f'<h1 class="c-head fdh" data-text data-fill data-max="200" data-lines="1" style="font-size:200px;margin:0;white-space:nowrap">{T.e(big_word)}</h1>'
                 f'<div class="fdh" data-text style="margin-top:14px;font-size:84px;line-height:1.06">{T.e(rest)}</div>')
    else:
        claim = (f'<h1 class="c-head fdh" data-text data-fill data-even data-steps="{COVER_STEPS}" data-max="60" data-lines="{4 if line else 5}" '
                 f'style="font-size:112px;margin:0">{said}</h1>')
    line_html = (f'<div data-text style="margin-top:22px;font-size:{40 if len(line) < 70 else 36}px;font-weight:500;line-height:1.2;color:#d6d6d6">{T.t(line)}</div>' if line else "")
    cr = re.sub(r"\.\s*Edited\b", ", edited", credit)   # one form on every frame: ", edited" after the licence
    body = (f'<div class="fdtop c-meta" data-text>{T.e(label)}</div>' if label else "") + claim + line_html
    # the credit as the caller built it (archive label, edited, logo credit), one row with the site
    foot = (f'<div class="fdrow" style="position:absolute;left:{LEFT}px;width:{RIGHT - LEFT}px;bottom:{H - RC.ROW_BOTTOM}px;margin:0">'
                + (f'<div class="cr fdcr" data-credit style="font-size:{RC.CREDIT_PX}px;line-height:1.3;max-width:560px">{T.e(cr)}</div>' if cr else "<div></div>")
                + f'<span class="fdsite" data-text style="font-size:26px">{T.e(T.domain())}</span></div>')
    inner = ((pic or f'<div style="position:absolute;inset:0;background:#0a0a0b"></div>') + RC._fade("lower") + logo_html + RC._mark()
             + RC._col("lower", body) + foot)
    from . import render
    return cards.page(inner, H, "#0a0a0b") + render.INK


COVER_STEPS = "116:2,104:3,92:3,84:4,72:4,60:5"   # the claim's sizes in the 760 px column (Libre Franklin 800), each with the lines it may take


def kind_is_person(story, kind):
    return (story.get("_assets") or {}).get("kind") == "person" if kind in ("reel", "photo") else kind == "person"


def kind_of(story, kind):
    return "person" if kind_is_person(story, kind) else "scene"


def today_card(items, day_label, fmt="feed"):
    """The day's four stories as one numbered card: feed 1080x1350 (72 px margins, clear of the slide counter in the
    top right) or story 1080x1920 (250 px top and bottom)."""
    h, pad_y, pad_x = (1350, 64, 72) if fmt == "feed" else (1920, 250, 120)
    # whole headlines, never cut mid-phrase ("Thailand to ban exports of chemicals used", 2026-11-28): the type steps
    # down with the longest line so all four fit
    longest = max((len(t) for t in items[:4]), default=0)
    big = 62 if fmt != "feed" else 54
    size = big if longest <= 60 else big - 8 if longest <= 85 else big - 14
    rows = "".join(
        f'<div style="display:flex;gap:30px;align-items:flex-start;padding:26px 0;border-top:1px solid {T.LINE}">'
        f'<div class="hd num" style="font-size:{96 if fmt == "feed" else 112}px;font-weight:800;line-height:0.9;min-width:72px">{i}</div>'
        f'<div class="hd" style="font-size:{size}px;font-weight:800;line-height:1.12;letter-spacing:{T.HEAD_TRACK}">{T.t(t)}</div></div>'
        for i, t in enumerate(items[:4], start=1))
    return _head() + (
        f'<div style="position:relative;width:1080px;height:{h}px;overflow:hidden;background:{T.FIELD};color:{INK};padding:{pad_y}px {pad_x}px {max(pad_y, 72)}px;'
        f"box-sizing:border-box;font-family:{T.SANS};display:flex;flex-direction:column\">"
        f'<div data-text><span class="mark" style="font-size:52px">{T.e(T.BRAND["name"])}</span></div>'
        f'<div class="hd" style="margin-top:26px;font-size:150px;font-weight:800;line-height:0.96;letter-spacing:-0.025em">Today</div>'
        f'<div class="num" style="margin:10px 0 30px;font-size:38px;font-weight:500;color:{GREY}">{T.e(day_label)}</div>'
        f'{T.rule(pad_x)}<div style="flex:1;display:flex;flex-direction:column;justify-content:space-evenly">{rows}</div>'
        f'<div style="display:flex;justify-content:flex-end;align-items:baseline;border-top:1px solid {T.LINE};padding-top:22px">'
        f'<span style="font-size:30px;color:{GREY}">{T.e(T.domain())}</span></div></div></body></html>')


def shorten_claim(claim, words=6, chars=45):
    """The claim's first clause when it is a sentence of six words or fewer and 45 characters, else "" (variant B
    then falls back to A): a cut mid-phrase would say something the claim does not."""
    first = re.split(r",|;| as | after | while | because ", claim)[0].strip()
    if len(first.split()) <= words and len(first) <= chars and len(first.split()) >= 3:
        return first
    return ""


CLAIM = ["", ""]  # the last cover's claim and highlighted word: the Short's title repeats the claim (E067)
LAST_KIND = [""]  # the kind of the last cover made (photo, number, type), recorded on the post
COVER_SECONDS = 1.3  # the cover holds the first 1.3 s, opaque over the running video, then fades to it


def credit_line(credit, kind="", topic=""):
    """The credit as every other frame of the video sets it: the archive label first (Commons holds no picture of
    today's event) and "Edited" after a CC BY licence, since the cover crops the photo. The first Short with a claim
    cover (ZbncuosURdw, 2026-11-30) carried the bare credit on frame 0 and the full one on every card after it."""
    from . import entities as E
    if not credit:
        return ""
    if re.search(r"\bCC BY\b", credit) and not credit.rstrip(".").endswith("Edited"):
        credit = credit.rstrip(".") + ". Edited"
    return f"{E.archive_label(kind, topic)} {credit}"


def cover_photo(post, story=None, fetch=True, avoid=()):
    """(path, credit) of a licensed photo of the story's own subject for a cover whose card photo is a stand-in, or
    None. Kerem, 2026-11-28: "with images as much as possible". Tried in order: the named person, the company the
    headline names, the named institution or ground (the same lookups as the card, but a photo used on a recent post
    may come back: a repeat beats no picture), then a hand-vetted view of a place the headline names. Never a
    ShareAlike or AI-made file. `avoid`: files to pass over for the subject's next photo (the cards' last 48 hours,
    which the desk refuses to repeat: the top hit came back and the story went without a picture)."""
    from . import entities as E
    from . import feedlayouts as FL
    from . import homeland, photoeye, scenes
    if not fetch:
        return None
    head_ = post["headlines"][0]
    co = post.get("company") or ""
    sport = post.get("topic") == "Sport"
    chances = [("person", (post.get("person", ""), True, post.get("person_role") or None), None),
               ("company", (co if co and T.in_headline(co, head_.lower()) else "", False), None),
               ("place", (post.get("venue", ""), False, None, "venue"), None)]
    iq = (post.get("image_query") or "").strip()
    if iq and not sport and iq.lower() != (post.get("venue") or "").lower():
        chances.append(("place", (iq, False, None, "venue-exact"), None))  # as the card's lookup does (templates.pick_photo)
    if not sport:  # every other entity the story names, then the company's leader (leaders.py)
        from . import leaders
        try:
            chances += leaders.more_subjects(dict(post, headline=head_), head_, co)
        except Exception:  # noqa: BLE001
            pass
    found, kind = (None, "", ""), ""
    post.pop("_leader", None)
    # the story's own countries, as the card's lookup sets them: left unset, the last story's stayed and "Supreme Court"
    # in a Thai story drew Connecticut's (28 December)
    E.HOME["groups"] = frozenset(homeland.story_home(dict(post, headline=head_)))

    def elsewhere(file_):
        """A place or thing of another country than the story's and the company's: worse than no picture (Brno for
        north-west England, Bangladesh's cooling towers for Nigeria's grid)."""
        try:
            want = set(E.HOME["groups"])
            if want and co:
                want |= set(T._company_home(co, E.HOME["groups"]))
            return homeland.wrong_country(file_, relevance.categories(file_), E._commons_info(file_), want)
        except Exception:  # noqa: BLE001  no answer is no evidence either way
            return ""
    for tag, subject, leader in chances:
        if not subject[0] or not T.about(subject, dict(post, headline=head_), sport):
            continue
        refused = set()
        for _ in range(3):
            try:
                found = E.fresh_photo([subject], set(avoid) | refused, fetch=True, allow=head_ + " " + co, teams=sport)
            except Exception:  # noqa: BLE001  one failed lookup moves on to the next subject
                found = (None, "", "")
            if not found[2] or (tag == "person" or not elsewhere(found[2])) and \
                    not photoeye.refuses(found[0], found[2], dict(post, headline=head_)):
                break
            refused.add(found[2])
            found = (None, "", "")
        if found[2]:
            kind = tag
            if leader:
                post["_leader"] = {"name": leader[0], "company": leader[1]}
            break
    if not found[2]:
        try:
            ph, credit, file_, _ = scenes.photo(head_ + " " + post.get("dek", ""), post.get("topic", ""), set(avoid), fetch=True,
                                                data=FL._places_only(head_), sport=sport, title=head_)
            found, kind = (ph, credit, file_), "place"
            if file_ and elsewhere(file_):
                found = (None, "", "")
        except Exception:  # noqa: BLE001
            found = (None, "", "")
    from . import desk
    if not found[2] and not sport and co and T.in_headline(co, head_.lower()) \
            and (post.get("score") or 0) >= desk.CONFIG["social_min_score"]:
        # a strong story with nothing yet: the company's own product or sign from its Commons category ("SK Hynix SOCAMM
        # module" for SK hynix's memory chips), run only when somebody looked at it and said yes
        refused = set()
        for _ in range(12):   # a company's category holds many products: pass over those the story is not about
            try:
                got = E.fresh_photo([(co, False, None, "brand")], set(avoid) | refused, fetch=True, allow=head_ + " " + co)
            except Exception:  # noqa: BLE001
                break
            if not got[2]:
                break
            # the product must be what the story is about: its title or category shares a word with the headline ("Hynix
            # memory products" for a memory chip; a vacuum cleaner is not Electrolux's card breach)
            shown = f"{got[2]} {E.BRAND_CAT.get(got[2], '')}"
            about = {w.rstrip("s") for w in re.findall(r"[a-z]{4,}", head_.lower())} - set(re.findall(r"[a-z]{4,}", co.lower()))
            if not about & {w.rstrip("s") for w in re.findall(r"[a-z]{4,}", shown.lower())}:
                refused.add(got[2])
                continue
            if photoeye.approves(got[0], got[2], dict(post, headline=head_)):
                found, kind = got, "company"
                break
            refused.add(got[2])
    ph, credit, file_ = found
    if file_ and photoeye.refuses(ph, file_, dict(post, headline=head_)):  # kept answers: only a scene view is a new look here
        return None
    if not file_ or not ph or not credit or "BY-SA" in credit or E.AI_MADE.search(file_):
        return None
    return Path(ph), E.clean_credit(credit), file_, kind


def make_cover(post, story, photo_path=None, ask=None, fetch=True, variant="A", series=""):
    """The first frame of a Reel or Short, or None: a licensed photo of the story's subject (the card's when it fits,
    else cover_photo) under a claim of eight words or fewer: the hook (hooks.gate and the faithfulness read), or the
    headline itself when the hook is refused and the headline is short enough. The rendered frame passes the visual
    gate, or there is no cover. LAST_KIND says which template it was (photo-hook, photo-headline)."""
    from . import cardvideo as CV
    from . import entities as E
    from . import gate as G
    from . import hooks as HK
    from . import render as R
    LAST_KIND[0], CLAIM[0], CLAIM[1] = "", "", ""
    if ask is None:
        from .copy import ask_text as ask
    try:
        claim, key, problems = HK.write(post, ask)
    except Exception as e:  # noqa: BLE001  no model: the headline is the claim when it is a sentence of the right length
        claim, key, problems = "", "", [f"no claim ({str(e)[:120]})"]
    template = "claim"
    if problems:
        head_ = post["headlines"][0]
        if not HK.CLAIM_CHARS[0] <= len(head_) <= HK.CLAIM_CHARS[1]:
            print(f"cover: claim refused ({problems[0][:120]}); the headline is not 30-95 characters")
            return None
        # the checked headline is the claim (E067): a full sentence that states what happened
        claim, key, template = head_, "", "headline"
    hook, line = claim, ""
    CLAIM[0], CLAIM[1] = claim, key
    if variant == "B" and key and key.lower() in claim.lower():
        # E124 test, variant B: the key word huge and the claim cut to six words or fewer; the full claim stays the title
        short = (HK.SHORT[0] if template == "claim" else "") or shorten_claim(claim)
        if short:
            hook, key, template = f"{key}\n{short}", key, template + "-b"
    story = dict(story, company=post.get("company", story.get("company", "")), person=post.get("person", story.get("person", "")))
    # frame 0 of a video is a licensed photo (Kerem, 2026-11-29/30): the card's when it shows the story, else the
    # cover search; with neither there is no cover, never a number or type frame
    photo, credit, focus, kind, when = "", "", (0.5, 0.35), "photo", ""
    if photo_path and CV.photo_fits(story):
        fx, fy, _, _ = CV.reel_focus(story)
        photo, credit, focus = Path(photo_path).resolve().as_uri(), E.clean_credit((story.get("_assets") or {}).get("credit", "")), (fx, fy)
        photo_kind = (story.get("_assets") or {}).get("kind", "")
        pstory = story
    else:
        got = cover_photo(post, story, fetch=fetch)
        if not got:
            print("cover: no licensed photo for frame 0; no cover")
            return None
        photo, credit = got[0].resolve().as_uri(), got[1]
        photo_kind = got[3]
        pstory = dict(story, _assets=dict(story.get("_assets") or {}, photo=photo, credit=credit, file=got[2], kind=photo_kind))
        try:
            fx, fy, _, _ = CV.reel_focus(pstory)
            focus = (fx, fy)
        except Exception:  # noqa: BLE001  no readable photo geometry: the framing prior stands
            pass
    kind = f"photo-{template}"
    # the logo beside the person, as on the feed covers; a failure costs the logo, never the cover
    logo_html, logo_credit = "", ""
    try:
        from . import reelcard as RC
        logo_html, logo_credit = RC.logo(pstory)
    except Exception as e:  # noqa: BLE001
        print(f"cover: no logo ({str(e)[:100]})")
    line_credit = credit_line(credit, photo_kind, story.get("topic", ""))
    if logo_credit:
        line_credit = f"{line_credit} \u00b7 {logo_credit}"
    html = cover(pstory, hook, line, photo, line_credit, "reel", focus, when=when, key=key, series=series, logo_html=logo_html)
    with tempfile.TemporaryDirectory() as tmp:
        png = Path(tmp) / "cover.png"
        R.shoot(html, png, W, H)
        problems = G.check(html, "reel", png=png)
    if problems:
        print(f"cover: refused by the gate ({problems[0][:120]})")
        return None
    print(f"cover: {kind}")
    LAST_KIND[0] = kind
    return html
