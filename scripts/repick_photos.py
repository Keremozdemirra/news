"""Pick a post's photo again under today's rules and re-render its card, detail slide and thumbnails, keeping its
checked copy, status and schedule.

usage: python3 scripts/repick_photos.py [--audit] [--dry] [--keep-photo] [--logos-only] [ID ...]
--logos-only renders the card and slide again from the photo already stored for the post, with its credit and photo
record untouched, and only the logos changed: one without a stored source is dropped, and so is every one on a
lawsuit, death, fraud or layoffs story. Nothing is fetched for the photo, so a photo the audit would hold now (a
scene that does not fit, a licence that changed) stays as the reader saw it and is for repick --audit to decide.
--keep-photo renders the card and slide again with the photo the post has (after a headline correction)
--audit takes every queued, web or held post whose scene photo audit now holds (a scene that does not fit the
article, a retired one, another sport's). Run `scripts/media.sh pull` first and `scripts/media.sh push` after.
"""
import argparse
import json
import sys
import urllib.parse
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from aidaily import desk, entities as E, photometa, render as R, templates as T  # noqa: E402



def failing():
    out = []
    for p, path in desk.posts():
        # any photo, scene or credit message; a post already on social keeps its post there, only its site copy changes
        if p.get("status") in ("queued", "web", "held", "published") and p.get("kind") != "story" and any(
                w in x for x in desk.audit(p) for w in ("photo", "scene", "credit", "ShareAlike", "retired")):
            out.append(p["id"])
    return out


def repick(pid, dry=False, keep=False, logos_only=False, refused="", skip=()):
    """`refused`: why somebody who looked at the photo turned it down (photoeye.py); it goes even when no other photo passes.
    `skip`: candidates the audit already held in this call."""
    path = desk.QUEUE / pid / "post.json"
    post = json.loads(path.read_text())
    head_ = post["headlines"][0]
    sport = post.get("topic") == "Sport"
    story = {"title": head_, "headline": head_, "dek": post.get("dek", ""), "topic": post.get("topic", ""),
             "summary": " ".join(x for x in (post.get("dek", ""), post.get("body", "")) if x),
             "category": (post.get("categories") or ["news"])[0], "published": post.get("created"),
             "source": (post.get("sources") or [""])[0], "newsrooms": post.get("sources") or [],
             "person": post.get("person") or "", "company": post.get("company") or "", "score": post.get("score", 0),
             "figure": post.get("figure", ""), "linkedin_post": post.get("body", ""), "lane": "sport" if sport else "",
             "person_role": post.get("person_role") or "", "image_query": post.get("image_query") or "",
             "orgs": post.get("orgs") or [], "venue": post.get("venue") or ""}
    T.USED.clear()
    T.USED.update(desk.used_photos() - {post.get("photo_file")})
    T.USED.add(post.get("photo_file"))  # never the photo being replaced
    T.USED.update(skip)
    if logos_only:
        ph = desk.MEDIA / pid / "photo.jpg"
        if not ph.exists():
            print(f"{pid}: no stored photo.jpg; left as it is")
            return False
        credit, file_, kind, alt = post.get("credit", ""), post.get("photo_file", ""), post.get("photo_kind", ""), post.get("photo_alt", "")
    elif keep:
        # the photo the record names, fetched again: a hand-edited record (2312-2: CC0 stadium in post.json, BY-SA Rodgers
        # still on the card) gets its card drawn from the record, with the credit read from Commons now
        file_, kind, alt = post["photo_file"], post.get("photo_kind", ""), post.get("photo_alt", "")
        info = E._commons_info(file_, width=1600)
        ok, credit = E.photo_ok(info)
        if not ok:
            print(f"{pid}: {file_!r} fails the licence check; left as it is")
            return False
        ph = E._fetched(info, credit, file_)[0]
    elif len(skip) > 3:
        ph, credit, file_, kind, alt = None, "", "", "", ""   # four candidates held: the page goes without a photo
    else:
        ph, credit, file_, kind, alt = T.pick_photo(story, head_.lower(), story["company"], fetch=True, sport=sport)
    if not file_:
        # a photo the relevance gate (aidaily/relevance.py) now rejects is dropped rather than kept: the card goes out
        # as a type card, never with a wrong picture. Any other post is left as it is.
        wrong = [x for x in desk.audit(post) if x.startswith("photo ") and ("names [" in x or "shows [" in x or "does not show" in x
                                                                          or "is of a person" in x or "landscape" in x or "does not mention" in x)]
        if refused:
            wrong = [refused]
        if not (wrong and post.get("photo_file")):
            print(f"{pid}: no photo passes; left as it is")
            return False
        print(f"{pid}: {post.get('photo_file')!r} is wrong for the story ({wrong[0]}); card redrawn without a photo")
        ph, credit, file_, kind, alt = None, "", "", "", ""
    # a logo without a stored source is dropped, and so is every logo on a lawsuit, death, fraud or layoffs story (E028)
    crit = bool(photometa.critical(" ".join(post.get("headlines") or []))) and photometa.on("logo_gate")
    names = [] if crit else [n for n in post.get("logo_names") or [] if E.logo(n) and E.logo_meta(n)]
    logos = [E.logo(n) for n in names]
    story["_assets"] = {"logo": logos[0].as_uri() if logos else "", "backer": "", "ticker": post.get("ticker"),
                        "logos": [x.as_uri() for x in logos], "logo_names": names, "logo_meta": [E.logo_meta(n) for n in names],
                        "photo": ph.as_uri() if ph else "", "credit": credit, "file": file_, "kind": kind, "alt": alt}
    if logos_only:
        new = dict(post, logo_names=names, logo_meta=story["_assets"]["logo_meta"])
        problems = photometa.logo_problems(new)
    else:
        new = dict(post, photo_file=file_, credit=credit, credit_file=file_, photo_kind=kind, photo_alt=alt or "", photo_alt_file=file_,
                   photo_meta=photometa.build(file_, credit) if file_ else {}, logo_names=names, logo_meta=story["_assets"]["logo_meta"])  # the old photo's alt never describes the new one
        # the first of `photos` is the same picture under its own record (the site's credits page reads it)
        rest = (post.get("photos") or [])[1:]
        if post.get("photos"):
            new["photos"] = ([dict(post["photos"][0], file=file_, credit=credit, meta=new["photo_meta"])] if file_ else []) + rest
        if refused and not (post.get("media_id") or post.get("permalink") or post.get("platforms")):
            for k in ("video", "ig_stills"):   # a clip made from the refused photo; one already sent stays on its record
                new.pop(k, None)
        if file_ and not dry:
            photometa.seal(new)   # Commons' own record of the new file, which the audit reads
        # only what the photo decides: an old post's other notes (a caption from before the SOURCE flag) are not this fix's
        # "no photo" is the point of dropping a wrong one
        problems = [x for x in desk.audit(new) if any(w in x for w in ("photo", "scene", "credit")) and not (not file_ and x == "no photo")
                    and not (refused and x.startswith("video:"))]
    print(f"{pid}: {post.get('photo_file')!r} -> {file_!r} ({kind}), logos {post.get('logo_names') or []} -> {names}"
          f"{' HELD: ' + '; '.join(problems) if problems else ''}")
    if problems and refused and file_:
        return repick(pid, dry, refused=refused, skip={*skip, file_})
    if dry or problems:
        return False
    img = desk.MEDIA / pid
    img.mkdir(parents=True, exist_ok=True)
    # the slide keeps the text it was checked with: an old post's report was written to stand alone, before the rule
    # that the slide prints the dek and then a report that never repeats it
    text = post.get("body") or post.get("dek", "")
    for name, html in (("card", T.card(story)), ("detail", T.detail(story, text, post.get("sources") or []))):
        png = img / f"{name}.png"
        R.shoot(html, png, 1080, 1350)
        R.jpeg(png)
        png.unlink()
    R.thumb(img / "card.jpg", img / "thumb.jpg", 540)
    if not logos_only:
        if ph:
            R.thumb(Path(urllib.parse.unquote(urllib.parse.urlparse(ph.as_uri()).path)), img / "photo.jpg", 1400)
        else:
            (img / "photo.jpg").unlink(missing_ok=True)
    if file_ and not logos_only:
        photometa.seal(new, img)   # again, with the checksum of the picture the page now shows
    desk._save(path, new)
    return True


if __name__ == "__main__":
    a = argparse.ArgumentParser()
    a.add_argument("ids", nargs="*")
    a.add_argument("--audit", action="store_true")
    a.add_argument("--dry", action="store_true")
    a.add_argument("--keep-photo", action="store_true")
    a.add_argument("--logos-only", action="store_true")
    args = a.parse_args()
    for pid in (failing() if args.audit else []) + args.ids:
        repick(pid, dry=args.dry, keep=args.keep_photo, logos_only=args.logos_only)
