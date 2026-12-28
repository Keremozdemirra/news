"""Draw a queued, unsent feed post's card images again when they were rendered before the current cover system.

A post is queued hours before it goes out. When the cover system changes in between (templates.RENDER_VERSION is bumped),
the queue would still send the old look; this redraws the post's images from what the post record and its stored photo
keep: headline, cover line, dek, report, sources, logos, credit, layout. It never touches a post that is anywhere past
"queued", and a failure of any kind keeps the old images.
"""
import json
import shutil
import urllib.parse
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

from . import templates as T

# layouts whose card needs more than the record keeps (two photos, the pair or the place and its person): left as drawn
NOT_REDRAWABLE = {"split", "place"}
MAX_TRIES = 2        # a post that failed twice keeps its old images and is not tried every run
SKIP_KINDS = {"story", "reel", "data", "short", "digest"}   # one-frame posts built whole at queue time (stamped, never redrawn)


def site_post_due(post, desk=None):
    """True for a fresh site post that a platform may still take with its own card: one a platform would be offered, drawn before the
    current look. Its card is what Telegram, Threads and Facebook carry."""
    if desk is None:
        from . import desk
    if post.get("status") != "web" or post.get("kind") or not post.get("photo_file") or (post.get("layout") or "photo") in NOT_REDRAWABLE:
        return False
    if int(post.get("render_version") or 1) >= T.RENDER_VERSION or int(post.get("restyle_tries") or 0) >= MAX_TRIES:
        return False
    out = desk._stamp(post.get("published", ""))
    if not out or desk.now() - out > timedelta(hours=desk.publish_age_hours()) or not desk.social_allowed(post):
        return False
    return any(desk.CONFIG.get("platforms", {}).get(n) and (post.get("score") or 0) >= desk.social_floor(n)
               and not (post.get("platforms") or {}).get(n) for n in ("telegram", "threads", "facebook"))


def stale(post):
    """Why this post is not redrawn ("" when it is due): only a queued, unsent feed post with an older render."""
    if post.get("status") != "queued":
        return "not queued"
    if post.get("kind") in SKIP_KINDS:
        return f"a {post.get('kind')} post is built whole"
    # a post the slot fill took from the site carries the site's `published` time: that is not a send
    if post.get("media_id") or post.get("permalink") or (post.get("published") and not post.get("slot_fill")) or post.get("attempted"):
        return "already sent or being sent"  # `attempted` is written to disk before the Instagram call: mid-publish
    if int(post.get("render_version") or 1) >= T.RENDER_VERSION:
        # a card drawn before its cut-out reached this runner (the macOS job's artifact, scripts/make_cutouts.py) is drawn once more
        return "" if _cutout_due(post) else "current"
    if int(post.get("restyle_tries") or 0) >= MAX_TRIES:
        return "gave up after repeated failures"
    return ""


def _cutout_due(post):
    """True when the post's person photo now has a cut-out in the cache and its card was not drawn with it: the logo edit
    stands between the photo and the person, which needs one."""
    from . import cutout, desk
    if post.get("cutout_drawn") or int(post.get("restyle_tries") or 0) >= MAX_TRIES:
        return False
    if post.get("photo_kind") != "person" or (post.get("layout") or "photo") not in ("photo", "number") or not post.get("logo_names"):
        return False
    photo = desk.MEDIA / post.get("id", "") / "photo.jpg"
    try:
        return photo.exists() and cutout.make(photo) is not None
    except Exception:  # noqa: BLE001
        return False


def _story(post, photo, logos, names):
    from . import entities as E
    head_ = post["headlines"][0]
    story = {"title": head_, "headline": head_, "dek": post.get("dek", ""), "topic": post.get("topic", ""),
             "summary": " ".join(x for x in (post.get("dek", ""), post.get("body", "")) if x),
             "category": (post.get("categories") or ["news"])[0], "published": post.get("created"),
             "source": (post.get("sources") or [""])[0], "newsrooms": post.get("sources") or [],
             "person": post.get("person") or "", "company": post.get("company") or "", "score": post.get("score", 0),
             "figure": post.get("figure", ""), "linkedin_post": post.get("body", ""),
             "lane": "sport" if post.get("topic") == "Sport" else "", "person_role": post.get("person_role") or "",
             "image_query": post.get("image_query") or "", "orgs": post.get("orgs") or [], "venue": post.get("venue") or "",
             "photo_file": post.get("photo_file", ""), "photo_kind": post.get("photo_kind", ""),
             **({"cover": post["cover"]} if post.get("cover") else {}), **({"share_for": post["share_for"]} if post.get("share_for") else {}),
             "contribution": post.get("contribution"), "so_what": post.get("consequence", ""), "so_what_pass": post.get("so_what_pass", "")}
    story["_assets"] = {"logo": logos[0].as_uri() if logos else "", "backer": "", "ticker": E.proven(post.get("company"), post.get("ticker")),
                        "logos": [x.as_uri() for x in logos], "logo_names": names, "logo_meta": [E.logo_meta(n) for n in names],
                        "photo": photo.resolve().as_uri() if photo else "", "credit": post.get("credit", ""),
                        "file": post.get("photo_file", ""), "kind": post.get("photo_kind", ""), "alt": post.get("photo_alt", "")}
    return story


def _fetch_photo(post, dest, R):
    """The post's photo into `dest` (at the size the first draw keeps: at 1400 px a wide photo
    could not fill the card and stood as a strip over black): the Commons file its record names, else another picture of its subject
    from the picker, which the record then takes (photo_file, credit, kind, alt, photo_meta). False when there is none."""
    from . import desk as D, entities as E, photometa
    from . import render as R_
    R = R or R_
    path, credit = E.stored_photo(post["photo_file"])
    if path and credit:
        R.thumb(path, dest, D.PHOTO_MAX, quality=92)
        return True
    from . import covers
    ask = {"headlines": post["headlines"], "dek": post.get("dek", ""), "company": post.get("company", ""), "person": post.get("person", ""),
           "person_role": post.get("person_role", ""), "venue": post.get("venue", ""), "topic": post.get("topic", ""),
           "orgs": post.get("orgs", []), "image_query": post.get("image_query", "")}
    try:
        found = covers.cover_photo(ask, avoid={post["photo_file"]})
    except Exception:  # noqa: BLE001
        return False
    if not found:
        return False
    ph, credit, file_, kind = found
    meta = photometa.build(file_, credit)
    if not meta or not credit:
        return False
    R.thumb(Path(ph), dest, D.PHOTO_MAX, quality=92)
    post.update(photo_file=file_, credit=credit, credit_file=file_, photo_kind=kind, photo_alt="", photo_alt_file=file_, photo_meta=meta)
    return True


def redraw(post, path, desk=None, R=None, scratch=False):
    """Draw the post's images again. Returns (True, "") when they were replaced, else (False, why); on False the old
    images and the old record are as they were (the failure count aside).
    scratch: draw them from the record alone, with no card.jpg to replace and no stored photo (the publish job has neither,
    8 Dec 2026: "no card.jpg to replace" left a render-4 card to go out). The post's own photo is fetched again from Commons
    through the licence gate (entities.stored_photo); when that fails, the picker looks for another (covers.cover_photo) and
    the record takes it; with none, the post is not redrawn."""
    from . import cards as CD, desk as D, entities as E, feedlayouts as FL, render as R_
    desk, R = desk or D, R or R_
    pid = post["id"]
    img = desk.MEDIA / pid
    layout = post.get("layout") or "photo"
    if layout in NOT_REDRAWABLE:
        return False, f"layout {layout} needs more than the record keeps"
    if scratch:
        img.mkdir(parents=True, exist_ok=True)
    elif not (img / "card.jpg").exists():
        return False, "no card.jpg to replace"
    photo = img / "photo.jpg"
    if scratch and post.get("photo_file") and not photo.exists():
        got = _fetch_photo(post, photo, R)
        if not got:
            return False, "its photo and the picker's other photos could not be fetched"
    if post.get("photo_file") and layout in ("photo", "number") and not photo.exists():
        return False, "its stored photo is not in the cache"  # the photo, credit and headline stay as they were drawn
    if post.get("photo_file") and not post.get("credit"):
        return False, "its photo has no credit on the record"  # a credit is never made up here
    names = [n for n in post.get("logo_names") or [] if E.logo(n) and E.logo_meta(n)]
    if post.get("logo_names") and not names:
        return False, "its logos are not in the cache"
    logos = [E.logo(n) for n in names]
    story = _story(post, photo if photo.exists() and post.get("photo_file") else None, logos, names)
    tmp = img / ".restyle"
    shutil.rmtree(tmp, ignore_errors=True)
    tmp.mkdir(parents=True)
    try:
        # the slide of newsroom names is gone (owner, 10 Dec 2026): the caption names them
        cards = [c for c in post.get("cards") or ["card.jpg", "detail.jpg"] if c != "sources.jpg"]
        if post.get("cards"):
            post["cards"] = cards
        extras = [c[:-4] for c in cards if c not in ("card.jpg", "detail.jpg")]
        web = post.get("tier") == "web"
        m = {"source": story["source"], "url": (post.get("urls") or [""])[0], "headline": story["headline"],
             "score": post.get("score", 0), "category": story["category"]}
        pages = {}
        pages["card"] = FL.html(story, layout)
        if "detail.jpg" in cards:
            # detail_text asks extra_slides which later slides the post has: the record already says
            with mock.patch.object(desk, "extra_slides", lambda *a: [(n, "") for n in extras]):
                text = desk.detail_text(m, story, web, 0)
                fig = desk.detail_figure_line(story, extras)
            if fig:
                text = " ".join(text.replace(fig, "").split())
            note_label, note, note_src = desk.detail_note(story)
            detail_args = dict(so_what=note, label=note_label, source=note_src, end=not extras, info=desk.detail_info(story), figure_line=fig)
            pages["detail"] = T.detail(story, text, desk.outlets(m, story), **detail_args)
            pages["_detail_args"] = (text, detail_args)
        if "number" in extras:
            pages["number"] = T.number_slide(story)
        detail_text_args = pages.pop("_detail_args", None)
        if not all(pages.values()):
            return False, "a slide the record cannot rebuild"
        for name, page in pages.items():
            png = tmp / f"{name}.png"
            R.shoot(page, png, 1080, 1350)
            problems = desk._gate(page, png, story if name == "card" else None, layout if name == "card" else "", "")
            if name == "card" and CD.mark_only(problems) and CD.deepen_top(page):
                page = CD.deepen_top(page)  # a bright sky under the wordmark: the deeper top wash (desk._card does the same)
                R.shoot(page, png, 1080, 1350)
                problems = desk._gate(page, png, story, layout, "")
            if name == "card" and problems and CD.framing(story, layout) == "plate" and CD.visual(story, layout) == "photo":
                # the same retry as the build (desk._card): the photo in its window with nothing on it, when the words or
                # the wordmark land on a face over the full photo (JD Vance's portrait, 28 December)
                story["_frame"] = "window"
                page = FL.html(story, layout)
                R.shoot(page, png, 1080, 1350)
                problems = desk._gate(page, png, story, layout, "")
                if problems:
                    story.pop("_frame")
            if name == "detail" and detail_text_args and any(x.startswith("empty band") for x in problems):
                # a short report leaves the slide half white: it is set again, grown until the slide is full, as the queue step does
                # (a post whose photo was dropped was held for this: "visual gate on detail: empty band 18%", 8 Dec 2026)
                page = T.detail(story, detail_text_args[0], desk.outlets(m, story), fill=True, **detail_text_args[1])
                R.shoot(page, png, 1080, 1350)
                problems = desk._gate(page, png, None, "", "")
            problems = desk.holding_gate(post, problems)
            if problems:
                return False, f"visual gate on {name}: {'; '.join(problems)[:200]}"
            R.jpeg(png)
            png.unlink()
        R.thumb(tmp / "card.jpg", tmp / "thumb.jpg", 540)
        if (img / "story.jpg").exists():  # the card on the 9:16 canvas, drawn from the new card
            desk.story_frame(tmp, "Breaking" if (post.get("score") or 0) >= desk.CONFIG["breaking_score"] else "New post")
        # every file drawn: swap them in. os.replace is atomic per file; the record is saved last
        for f in tmp.glob("*.jpg"):
            f.replace(img / f.name)
        return True, ""
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def run(limit=6, desk=None, R=None):
    """Redraw every due queued post, then the site posts a platform may still take, best first (a few a run: each takes seconds of
    Chrome). Returns how many were redrawn."""
    from . import desk as D
    desk = desk or D
    done = 0
    rows = desk.posts()
    site = sorted((r for r in rows if site_post_due(r[0], desk)), key=lambda r: -(r[0].get("score") or 0))
    for post, path in [r for r in rows if not stale(r[0])] + site:
        if done >= limit:
            break
        pid = post["id"]
        try:
            ok, why = redraw(post, path, desk, R)
            if not ok:   # no card or photo to draw over: draw from the record with the current renderer
                ok, why2 = redraw(post, path, desk, R, scratch=True)
                why = why if ok else f"{why}; from scratch: {why2}"
        except Exception as e:  # noqa: BLE001  a redraw never costs a post: the old images stay
            ok, why = False, f"{type(e).__name__}: {str(e)[:160]}"
        fresh = json.loads(Path(path).read_text())
        for k in ("photo_file", "credit", "credit_file", "photo_kind", "photo_alt", "photo_alt_file", "photo_meta", "cards"):
            if ok and k in post:   # a scratch redraw may have taken another photo: the record follows the picture drawn
                fresh[k] = post[k]          # read again: nothing else may have moved it meanwhile
        if fresh.get("status") != post.get("status") or fresh.get("attempted") or fresh.get("media_id"):
            print(f"restyle: {pid}: sent or being sent while redrawn; record untouched")
            continue
        if ok:
            fresh.update(render_version=T.RENDER_VERSION, gate_version=desk.gate_version(),
                         restyled=datetime.now(timezone.utc).isoformat(timespec="seconds"))
            if _cutout_due(dict(post, cutout_drawn=False, restyle_tries=0)):
                fresh["cutout_drawn"] = True   # drawn with its cut-out: not again
            fresh.pop("restyle_tries", None)
            fresh.pop("restyle_note", None)
            done += 1
            print(f"restyle: {pid}: images redrawn in render {T.RENDER_VERSION}")
        else:
            fresh.update(restyle_tries=int(fresh.get("restyle_tries") or 0) + 1, restyle_note=why)
            print(f"restyle: {pid}: old images kept ({why})")
            if fresh.get("slot_fill"):
                # taken from the site for an Instagram slot on the promise of a redraw: without one it goes back to the site
                # rather than out in the old look
                fresh.update(status="web", tier="web")
                for k in ("publish_after", "slot_fill"):
                    fresh.pop(k, None)
                print(f"restyle: {pid}: back on the site, not sent in the old look")
        desk._save(Path(path), fresh)
    return done
