"""Cover frames for Reels and Shorts, and the daily "Today" card. Kerem, 2026-11-28: "Ship all, fix type-only", then
"with images as much as possible": a photo cover whenever a licensed photo of the subject exists, the big-number
cover next, type alone last (make_cover).

The dark system of the feed (feedlayouts.py, grid study 2026-12-01): the near-black ground, the brand mark with its accent
full stop, a small accent kicker, a white sentence-case claim, a round logo badge on the photo when the story's subject has a
licensed logo, at most one accent word:
  - a kicker on every cover (the lane, else the topic), so the grid reads as one publication;
  - a claim of eight words or fewer from the headline (hooks.py), one plain line under it; the full headline is frame 2;
  - where the photo shows the story's subject (cardvideo.photo_fits), the subject cut out on flat black, its
    credit kept on the frame.
"""
import re
import tempfile
from pathlib import Path

from . import templates as T

W, H = 1080, 1920
LEFT, RIGHT = 120, 880  # the Reels/Shorts safe width (reelcard.py)
INK, PAPER, GREY = T.COVER_BG, T.WHITE, "#9aa0a8"
FIT = """<script>
document.fonts.ready.then(function(){document.querySelectorAll('[data-fit]').forEach(function(el){
  var max=+el.dataset.max,min=+el.dataset.min,lines=+el.dataset.lines,lh=parseFloat(el.dataset.lh);
  for(var s=max;s>=min;s-=4){el.style.fontSize=s+'px';var h=el.getBoundingClientRect().height;
    if(Math.round(h/(s*lh))<=lines&&el.scrollWidth<=el.clientWidth+1)break;}
  // a word wider than the frame even at the floor ("Bundesverfassungsgericht", a 13-digit figure) breaks inside itself
  // rather than running into the Reels button column
  if(el.scrollWidth>el.clientWidth+1)el.style.overflowWrap='anywhere';});
 // a photo starts below the text block, so no word ever sits on it
 document.querySelectorAll('[data-below]').forEach(function(img){var t=document.querySelector('[data-text]');
  if(t){var y=Math.ceil(t.getBoundingClientRect().bottom)+36;img.style.top=y+'px';img.style.height=(1920-y)+'px';
   // the round logo badge sits on the photo's upper edge, left, where a portrait has background
   document.querySelectorAll('[data-onphoto]').forEach(function(b){b.style.top=(y+28)+'px';});}});
 // a figure fills the box it is given: as tall as the box allows, never wider than the text width
 document.querySelectorAll('[data-fill]').forEach(function(el){var box=el.parentElement;
  var room=1500-box.getBoundingClientRect().top-parseFloat(getComputedStyle(box).paddingTop),wide=box.clientWidth;
  for(var s=Math.min(560,Math.floor(room/0.9));s>=60;s-=6){el.style.fontSize=s+'px';
    var r=el.getBoundingClientRect();if(r.width<=wide&&r.height+s*0.2<=room)break;}});});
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


def _chip(text, h=54):
    return (f'<span data-tag style="display:inline-block;height:{h}px;line-height:{h}px;padding:0 {round(h * 0.36)}px;'
            f'margin:0 14px 14px 0;background:{PAPER};color:{INK};font-size:28px;font-weight:700;letter-spacing:.5px;'
            f'border-radius:{round(h * T.CHIP_RADIUS) if hasattr(T, "CHIP_RADIUS") else round(h * 0.18)}px">{T.e(text)}</span>')


def _head():
    return T.head().replace("<body>", f'<body style="margin:0;background:{T.COVER_BG}">')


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
    """A 1080x1920 cover that fills the frame:
      - with a photo of the story's subject (cardvideo.photo_fits): the text in the upper half, the photo cropped
        on its focal point filling the lower half, its credit on the frame;
      - without one: the type fills it: the hook and the line set larger, "Full story" straight under the line, and
        below a thin rule the key number set huge when there is one (29 for "29 SEATS UNOPPOSED"), else the topic
        as a quiet large word.
    The series mark sits on top of every cover. cutout_uri: the subject cut out instead of the crop (off until a
    Linux tool is approved; Apple's Vision runs only on a Mac)."""
    label = series or story.get("topic") or "A BoardRead story"
    mark = (f'<div style="position:absolute;left:{LEFT}px;top:254px;font-size:34px;font-weight:800;letter-spacing:{T.TRACK};'
            f'color:{PAPER}">{T.e(T.BRAND["name"].rstrip("."))}<span style="color:{T.ACCENT}">.</span></div>')
    row = (f'<div style="display:flex;align-items:center;gap:16px;margin-bottom:26px;font-size:28px;font-weight:700;letter-spacing:0.2em;'
           f'text-transform:uppercase;color:{T.ACCENT}"><span style="display:inline-block;width:44px;height:6px;background:{T.ACCENT}"></span>'
           f'{T.e(label)}</div>')
    pic_mode = bool(photo_uri or cutout_uri)
    if pic_mode and "\n" in hook:
        # E124 variant B: the key word set huge, the short claim under it
        big, rest = hook.split("\n", 1)
        hook_html = (f'<div data-fit data-max="300" data-min="140" data-lines="1" data-lh="0.92" style="font-size:300px;'
                     f'font-weight:800;line-height:0.92;letter-spacing:-0.04em">{T.e(big)}</div>'
                     f'<div data-fit data-max="104" data-min="64" data-lines="3" data-lh="1.05" style="margin-top:20px;'
                     f'font-size:104px;font-weight:800;line-height:1.05;letter-spacing:-0.02em">{T.e(rest)}</div>')
    elif pic_mode:
        # the claim (E067/E070): a full sentence at the top, set large, one word in the accent colour
        said = T.e(hook)
        if key and key.lower() in hook.lower():
            i = hook.lower().index(key.lower())
            said = (T.e(hook[:i]) + f'<span data-key style="color:{T.ACCENT}">{T.e(hook[i:i + len(key)])}</span>'
                    + T.e(hook[i + len(key):]))
        hook_html = (f'<div data-fit data-max="132" data-min="72" data-lines="5" data-lh="1.06" style="font-size:132px;'
                     f'font-weight:700;line-height:1.06;letter-spacing:-0.02em;text-wrap:balance">{said}</div>')
    else:
        hook_html = (f'<div data-fit data-max="330" data-min="110" data-lines="3" data-lh="0.9" style="font-size:330px;'
                     f'font-weight:800;line-height:0.9;letter-spacing:-0.035em;text-transform:uppercase;text-wrap:balance">'
                     f'{T.e(hook)}</div>')
    size = 50 if pic_mode else (76 if len(line) < 70 else 66)
    line_html = f'<div style="margin-top:30px;font-size:{size}px;font-weight:500;line-height:1.13;color:#e9e9e7">{T.t(line)}</div>'
    more = (f'<div style="margin-top:22px;font-size:34px;font-weight:500;color:{GREY}">Full story: '
            f'<span style="color:{PAPER};font-weight:700">{T.e(T.domain())}</span></div>')
    cred = (f'<div data-credit style="margin-top:14px;font-size:22px;line-height:1.3;color:{GREY}">{T.e(credit)}</div>'
            if credit else "")
    pic, art = "", ""
    badge = ""
    a_ = story.get("_assets")
    if pic_mode and a_ and a_.get("logos"):
        from . import feedlayouts as FL
        inner = FL._badge(story, a_, size=128)
        if inner:
            badge = f'<div data-onphoto style="position:absolute;left:{LEFT - 6}px;top:1200px;display:flex">{inner}</div>'
    if pic_mode:
        if cutout_uri:
            pic = (f'<img src="{cutout_uri}" style="position:absolute;left:0;width:1080px;bottom:0;height:740px;'
                   f'object-fit:contain;object-position:center bottom">')
        else:
            pic = (f'<img data-below src="{photo_uri}" style="position:absolute;left:0;width:1080px;top:1180px;height:740px;'
                   f'object-fit:cover;object-position:{focus[0] * 100:.0f}% {focus[1] * 100:.0f}%">')
        body = f'<div>{row}</div>{hook_html}{line_html}{cred}{more}'
    elif not key_number(hook, story):
        # type-only, the last resort: the hook and the line fill the frame, centred in the space between the
        # chips and the date line; the date is the one true extra a type cover can always carry
        hook_html = hook_html.replace('data-max="330"', 'data-max="360"').replace('data-lines="3"', 'data-lines="4"')
        line_html = (f'<div style="margin-top:40px;font-size:{88 if len(line) < 70 else 76}px;font-weight:500;'
                     f'line-height:1.12;color:#e9e9e7">{T.t(line)}</div>')
        date = (f'<div style="border-top:3px solid {PAPER};padding-top:22px;display:flex;justify-content:space-between;'
                f'align-items:baseline;font-size:40px;font-weight:700;letter-spacing:.5px"><span>{T.e(when)}</span>'
                f'<span style="font-weight:500;color:{GREY}">{T.e(T.domain())}</span></div>') if when else ""
        body = (f'<div>{row}</div><div style="flex:1;min-height:0;display:flex;flex-direction:column;'
                f'justify-content:center">{hook_html}{line_html}</div>{date or more}')
    else:
        big = key_number(hook, story)
        word = big or (story.get("topic") or "")
        tone = PAPER if big else "#2f2f2f"  # the number is content; a topic word is only texture
        # the rule and the figure take whatever height is left above y 1500; FILL sizes the figure to it
        art = (f'<div style="margin-top:44px;border-top:3px solid {PAPER};padding-top:20px;flex:1;min-height:0;'
               f'display:flex;align-items:flex-start"><div data-fill style="font-size:100px;font-weight:800;line-height:0.86;'
               f'letter-spacing:-0.05em;color:{tone};white-space:nowrap">{T.e(word)}</div></div>') if word else ""
        body = f'<div>{row}</div>{hook_html}{line_html}{more}{art}'
    text = (f'<div data-text style="position:absolute;left:{LEFT}px;width:{RIGHT - LEFT}px;top:330px;'
            f'{"height:1170px;display:flex;flex-direction:column" if not pic_mode else ""}">{body}</div>')
    return _head() + (f'<div style="position:relative;width:{W}px;height:{H}px;overflow:hidden;color:{PAPER};'
                      f"font-family:'Libre Franklin',sans-serif\">{pic}{badge}{mark}{text}</div>{FIT}</body></html>")


def today_card(items, day_label, fmt="feed"):
    """The day's four stories as one numbered card: feed 1080x1350 (72 px margins, clear of the slide counter in the
    top right) or story 1080x1920 (250 px top and bottom)."""
    h, pad_y, pad_x = (1350, 72, 72) if fmt == "feed" else (1920, 250, 120)
    # whole headlines, never cut mid-phrase ("Thailand to ban exports of chemicals used", 2026-11-28): the type steps
    # down with the longest line so all four fit
    longest = max((len(t) for t in items[:4]), default=0)
    big = 64 if fmt != "feed" else 54
    size = big if longest <= 60 else big - 10 if longest <= 85 else big - 16
    rows = "".join(
        f'<div style="display:flex;gap:34px;align-items:flex-start;padding:26px 0;border-top:2px solid #2c2c2c">'
        f'<div style="font-size:{100 if fmt == "feed" else 120}px;font-weight:800;line-height:0.9;min-width:80px">{i}</div>'
        f'<div style="font-size:{size}px;font-weight:700;line-height:1.12;letter-spacing:-0.01em">{T.t(t)}</div></div>'
        for i, t in enumerate(items[:4], start=1))
    return _head() + (
        f'<div style="position:relative;width:1080px;height:{h}px;overflow:hidden;color:{PAPER};padding:{pad_y}px {pad_x}px;'
        f"box-sizing:border-box;font-family:'Libre Franklin',sans-serif;display:flex;flex-direction:column\">"
        f'<div style="display:flex;align-items:center;gap:16px;font-size:26px;font-weight:700;letter-spacing:0.2em;text-transform:uppercase;'
        f'color:{T.ACCENT}"><span style="display:inline-block;width:44px;height:6px;background:{T.ACCENT}"></span>A BoardRead story</div>'
        f'<div style="margin-top:18px;font-size:150px;font-weight:800;line-height:0.9;letter-spacing:-0.04em">Today</div>'
        f'<div style="margin:14px 0 40px;font-size:40px;font-weight:500;color:{GREY}">{T.e(day_label)}</div>'
        f'<div style="flex:1;display:flex;flex-direction:column;justify-content:space-evenly">{rows}</div>'
        f'<div style="display:flex;justify-content:space-between;align-items:baseline;border-top:2px solid #2c2c2c;padding-top:24px">'
        f'<span style="font-size:44px;font-weight:800;letter-spacing:{T.TRACK}">{T.e(T.BRAND["name"])}</span>'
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
