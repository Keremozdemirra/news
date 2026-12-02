"""Cover frames for Reels and Shorts, and the daily "Today" card. Kerem, 2026-11-28: "Ship all, fix type-only", then
"with images as much as possible": a photo cover whenever a licensed photo of the subject exists (make_cover).

Post design v3 (2 Dec 2026), the system of the feed covers (cards.py) on the 9:16 frame: the flat grey field, the tab
with the wordmark, the photo in a hard-edged window standing on the line, the claim hanging from the line in Newsreader,
the credit under it. Every word sits inside the band the Reels and Shorts players leave free (x 120 to 880, y 250 to
1500); the picture may run wider, since the players only draw over its right edge.
  - the claim is eight words or fewer from the headline (hooks.py), one plain line under it; the full headline is frame 2;
  - where the photo shows the story's subject (cardvideo.photo_fits) it is cropped on its focal point, its credit on
    the frame; with a cut-out of the subject (cutout.py, off until a tool runs where the desk publishes) the subject
    stands on the line instead.
"""
import re
import tempfile
from pathlib import Path

from . import templates as T

W, H = 1080, 1920
LEFT, RIGHT = 120, 880  # the Reels/Shorts safe width (reelcard.py)
INK, PAPER, GREY = T.BLACK, T.WHITE, T.GREY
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
          series=""):
    """A 1080x1920 cover in the system of the feed covers:
      - with a photo of the story's subject (cardvideo.photo_fits): the photo in a window standing on the line, cropped
        on its focal point (cutout_uri: the subject cut out, standing on the line instead), the claim hanging from the
        line, the plain line and the credit under it;
      - without one: the key number set large above the line when there is one (29 for "29 SEATS UNOPPOSED"), the claim
        below it. make_cover never ships this one: frame 0 of a video is a licensed photo.
    series names a recurring format beside the tab. key: the claim's key word, marked for the video's title, set like
    every other word (the system has no accent colour)."""
    said = T.e(hook)
    if key and key.lower() in hook.lower() and "\n" not in hook:
        i = hook.lower().index(key.lower())
        said = T.e(hook[:i]) + f'<span data-key>{T.e(hook[i:i + len(key)])}</span>' + T.e(hook[i + len(key):])
    mark = (f'<div data-text style="position:absolute;left:{LEFT}px;top:{TOP}px;display:flex"><span class="tab tall">{T.e(T.BRAND["name"])}</span>'
            + (f'<span class="tab tall" style="background:transparent;color:{INK};font-weight:700;letter-spacing:-0.01em">{T.e(series)}</span>' if series else "")
            + '</div>')
    pic_mode = bool(photo_uri or cutout_uri)
    top = TOP + 64 + 14   # under the 64 px tab; reelcard.WIN is this window
    art = ""
    if cutout_uri:
        art = (f'<img data-cutout data-kind="person" src="{cutout_uri}" style="position:absolute;left:{LEFT}px;width:{W - LEFT}px;top:{top}px;'
               f'height:{LINE_Y - top}px;object-fit:contain;object-position:42% bottom">')
    elif photo_uri:
        art = (f'<div style="position:absolute;left:{LEFT}px;top:{top}px;width:{W - LEFT - 72}px;height:{LINE_Y - top}px;overflow:hidden;background:{T.LINE}">'
               f'<img data-photo src="{photo_uri}" style="display:block;width:100%;height:100%;object-fit:cover;'
               f'object-position:{focus[0] * 100:.0f}% {focus[1] * 100:.0f}%"></div>')
    else:
        big = key_number(hook, story)
        if big:
            art = (f'<div data-fit data-max="420" data-min="120" data-lines="1" data-lh="1" data-art class="serif num" style="position:absolute;left:{LEFT}px;'
                   f'width:{RIGHT - LEFT}px;top:{top + 40}px;font-size:420px;font-weight:600;line-height:1;letter-spacing:-0.03em;white-space:nowrap">{T.e(big)}</div>')
    if "\n" in hook:
        # E124 variant B: the key word set large, the short claim under it
        big_word, rest = hook.split("\n", 1)
        claim = (f'<div data-fit data-max="200" data-min="96" data-lines="1" data-lh="1.0" class="serif" style="font-size:200px;'
                 f'font-weight:600;line-height:1;letter-spacing:-0.02em">{T.e(big_word)}</div>'
                 f'<div data-fit data-max="84" data-min="56" data-lines="3" data-lh="1.08" class="serif" style="margin-top:14px;'
                 f'font-size:84px;font-weight:600;line-height:1.08;letter-spacing:{T.HEAD_TRACK}">{T.e(rest)}</div>')
    else:
        claim = (f'<div data-fit data-max="{116 if len(hook) <= 40 else 96}" data-min="56" data-lines="{4 if line else 5}" data-lh="1.07" class="serif" '
                 f'style="font-size:116px;font-weight:600;line-height:1.07;letter-spacing:{T.HEAD_TRACK};text-wrap:balance">{said}</div>')
    line_html = (f'<div style="margin-top:22px;font-size:{42 if len(line) < 70 else 38}px;font-weight:500;line-height:1.2;color:{T.GREY}">{T.t(line)}</div>'
                 if line else "")
    cred = f'<div data-credit style="margin-top:18px;font-size:26px;line-height:1.3;color:{GREY}">{T.e(credit)}</div>' if credit else ""
    more = (f'<div style="margin-top:14px;font-size:30px;font-weight:500;color:{GREY}">Full story: '
            f'<span style="color:{INK};font-weight:700">{T.e(T.domain())}</span></div>')
    date = f'<div class="num" style="margin-top:14px;font-size:30px;font-weight:600;color:{GREY}">{T.e(when)}</div>' if when and not pic_mode else ""
    text = (f'<div data-text data-bottom="{BOTTOM}" style="position:absolute;left:{LEFT}px;width:{RIGHT - LEFT}px;top:{LINE_Y + 30}px">'
            f'{claim}{line_html}{cred}{date}{more}</div>')
    return _head() + (f'<div style="position:relative;width:{W}px;height:{H}px;overflow:hidden;background:{T.FIELD};color:{INK};'
                      f"font-family:{T.SANS}\">{mark}{art}<div data-bleed style=\"position:absolute;left:{LEFT}px;top:{LINE_Y}px;width:{W - LEFT - 72}px;"
                      f'height:3px;background:{INK}"></div>{text}</div>{FIT}</body></html>')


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
        f'<div class="serif num" style="font-size:{96 if fmt == "feed" else 112}px;font-weight:600;line-height:0.9;min-width:72px">{i}</div>'
        f'<div class="serif" style="font-size:{size}px;font-weight:600;line-height:1.12;letter-spacing:{T.HEAD_TRACK}">{T.t(t)}</div></div>'
        for i, t in enumerate(items[:4], start=1))
    return _head() + (
        f'<div style="position:relative;width:1080px;height:{h}px;overflow:hidden;background:{T.FIELD};color:{INK};padding:{pad_y}px {pad_x}px {max(pad_y, 72)}px;'
        f"box-sizing:border-box;font-family:{T.SANS};display:flex;flex-direction:column\">"
        f'<div data-text><span class="tab">{T.e(T.BRAND["name"])}</span></div>'
        f'<div class="serif" style="margin-top:26px;font-size:150px;font-weight:600;line-height:0.96;letter-spacing:-0.02em">Today</div>'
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
    from . import scenes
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
    for tag, subject, leader in chances:
        if not subject[0]:
            continue
        try:
            found = E.fresh_photo([subject], set(avoid), fetch=True, allow=head_ + " " + co, teams=sport)
        except Exception:  # noqa: BLE001  one failed lookup moves on to the next subject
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
        except Exception:  # noqa: BLE001
            found = (None, "", "")
    ph, credit, file_ = found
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
    else:
        got = cover_photo(post, story, fetch=fetch)
        if not got:
            print("cover: no licensed photo for frame 0; no cover")
            return None
        photo, credit = got[0].resolve().as_uri(), got[1]
        photo_kind = got[3]
    kind = f"photo-{template}"
    html = cover(story, hook, line, photo, credit_line(credit, photo_kind, story.get("topic", "")), "reel", focus,
                 when=when, key=key, series=series)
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
