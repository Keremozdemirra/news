"""The public-domain footage tier (E046): US federal footage that a Short or a feed video may play before it falls back to stills.

pdclips.json lists clips a person watched frame by frame, each with the agency, the licence, the page of the licence
terms (read 2026-11-30) and the page of the clip. broll.load() appends them to its own library, so broll.pick() ranks
them the same way (the headline must be about the clip's subject, one clip at most twice a day, nothing with a person
on screen, "Archive footage from before this event" on screen beside the credit).

Rules for a clip to be listed here:
  - made by a US federal agency (NASA, NOAA, USGS and the like), whose own terms say the work is not under US copyright;
    third-party material that an agency hosts (a contractor's launch video, a partner's footage) is not listed;
  - no person is the subject. An official speaking in an official context is allowed by the brief, but no such clip is
    listed yet, so `people` is false on every clip and broll.fits() refuses any clip that says otherwise;
  - at most ~100 s long and cut at the second it starts (`start`) so burned-in captions, logos and slates stay out;
  - the EU's audiovisual service is not listed: its reuse terms allow editorial use with a credit, but it has no machine
    readable licence per clip and most of its footage shows people, so each clip would need a person's check first.

Switch: desk.json video.footage_pd (default true) as well as video.footage.
"""
import json
from pathlib import Path

DATA = Path(__file__).with_name("pdclips.json")
REQUIRED = ("id", "source", "agency", "url", "licence", "terms", "page", "date", "start", "seconds", "people", "match", "checked")
FEDERAL = ("nasa", "noaa", "usgs", "usda", "dvids")


def problems(clip):
    out = [f"missing {k}" for k in REQUIRED if k not in clip]
    if clip.get("source") not in FEDERAL:
        out.append(f"source {clip.get('source')!r} is not a US federal source")
    if clip.get("people"):
        out.append("a person is on screen")
    if clip.get("seconds", 0) - clip.get("start", 0) < 8:
        out.append("under 8 usable seconds")
    if not str(clip.get("url", "")).startswith("https://"):
        out.append("url is not https")
    return out


def clips(on=None):
    """The listed clips that pass problems(), or none when the switch is off."""
    if on is None:
        from . import desk
        on = (desk.CONFIG.get("video") or {}).get("footage_pd", True)
    if not on:
        return []
    return [c for c in json.loads(DATA.read_text())["clips"] if not problems(c)]
