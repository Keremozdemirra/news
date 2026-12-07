#!/usr/bin/env python3
"""Render the 7 Dec 2026 Short samples for the owner's review: five real queue posts, each a full-bleed news Short
(aidaily/newsshort.py). Nothing is uploaded or posted; the output folder is the owner's to open.

  python3 scripts/newsshort_samples.py OUT_DIR [slug ...]

Pictures are fetched from Wikimedia Commons by file name with their licence read again (CC0, CC BY or public domain);
the voice is ElevenLabs through the key in the environment or the keychain item voice.api_key() reads. Set
BOARDREAD_TTS_CACHE to a folder to keep each sentence's speech, so a re-render of an unchanged script costs no characters.
Each script sentence was checked against the record and the newsrooms' latest reports on 7 Dec; `checked` says where.
"""
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from aidaily import entities as E  # noqa: E402
from aidaily import newsshort as N  # noqa: E402
from aidaily import voice as VO  # noqa: E402

# Brand marks made for a dark ground (Nvidia: Apache 2.0; TikTok: public domain from Commons "TikTok logo.svg"), kept with the covers.
LOGO_DIR = Path.home() / "Desktop/Everything/boardread/previews/covers-1207/src"
FILE = ("File photo", "")


def S(pic, strap=None, callout=None, **override):
    """One shot: a picture (by index), an optional name line or "File photo" label, an optional large figure, and framing overrides
    for a second look at the same picture."""
    return dict(pic=pic, strap=strap, callout=callout, **override)


def P(name, fx, fy, move="push", face=True, z=1.0, amt=0.12):
    return (name, fx, fy, move, face, z, amt)


OVAL = "Swearing-in ceremony for U.S. Attorney General Todd Blanche in the Oval Office, Monday, August 10, 2026 -%d.jpg"
STAN = "Jensen huang stanford %s.jpg"
SAVE = "Chuck Schumer at Stop the SAVE Act rally Washington DC 2026-03-18 %s.jpg"

# Each story: pictures (Commons file, focal point, camera), then sentences with one to three shots each. The hook is about three
# seconds; after it a picture or a different framing changes every two to four seconds, on a word of the voice.
STORIES = {
    "1-huang-blanche": dict(
        id="2026-12-07-0821-1", topic="Business", headline="Attorney General Blanche says DOJ has no evidence Nvidia or Huang broke law",
        sources=["Bloomberg", "CNBC", "TechCrunch"], logo=("nvidia-white.svg", "Logo: Nvidia, Apache 2.0", "right:50px;top:470px;width:300px", (730, 470, 300, 55), "NVIDIA logo.svg"),
        checked="ABC This Week (6 Dec): no evidence of a crime by Nvidia or Huang, 'absolutely not'; multiple export-law investigations; Nvidia and Huang 'not the targets'; 'good corporate citizen up to this point'; 'could change tomorrow'",
        pics=[P(STAN % "2026-04-30 008", .46, .21), P(STAN % "2026-04-30 011", .47, .22, "drift_r"),
              P(STAN % "2026-04-30 036", .45, .25), P(STAN % "2026-04-09 033", .45, .22, "pull"),
              P(STAN % "2026-04-30 009", .47, .22, "push", True, 1.0, .06),
              P("2025 Todd Blanche official portrait (cropped).jpg", .5, .34, "push", True, 1.0, .05),
              P(OVAL % 3, .27, .4, "drift_r"), P(OVAL % 2, .2, .45, "drift_r"),
              P("US Department of Justice building with road.jpg", .4, .5, "drift_l", False),
              P("DOJ building corner Washington DC 2025-02-07 13-25-05 1.jpg", .6, .45, "drift_r", False)],
        sentences=[
            ("No evidence Nvidia or Huang broke the law, Blanche says.", [S(0)]),
            ("Todd Blanche said so on ABC's This Week on Sunday.", [S(5, ("Todd Blanche", "US attorney general"))]),
            ("He called Nvidia a good corporate citizen up to this point.", [S(6, ("Todd Blanche", "Oval Office, August")), S(1)]),
            ("Investigations into possible export violations are still open, and he said Nvidia and Huang are not the targets.",
             [S(8, ("Justice Department", "Washington")), S(9), S(2)]),
            ("He added that the conclusion rests on current evidence, and that it could change tomorrow.", [S(7, ("Todd Blanche", "Oval Office, August")), S(3)]),
            ("Bloomberg, CNBC and TechCrunch reported the story.", [S(4)])]),
    "2-schumer-retire": dict(
        id="2026-12-07-0748-3", topic="Politics", headline="Senate Democratic leader Chuck Schumer won't seek re-election in 2028",
        sources=["The New York Times", "NPR", "The Guardian"],
        checked="NYT interview of 6 Dec as reported by The Hill, UPI, Times of Israel: 'It's time to pass the torch'; record: 76, first won office 1974, office confirmed, fended off a bid to oust him",
        pics=[P("Senator Chuck Schumer (cropped 4x5).jpg", .5, .17, "push", True, 1.0, .06), P("Chuck Schumer January 2016.jpg", .5, .2, "push", True, 1.0, .04),
              P("Flickr - USCapitol - Capitol Dome (1).jpg", .7, .3, "drift_l", False), P("U.S. Capitol east front in 2020.jpg", .5, .45, "drift_r", False),
              P("Senate Democratic Leader Chuck Schumer (50519807298).jpg", .45, .5, "push", True, 1.0, .1),
              P(SAVE % "11-22-23 1", .53, .42, "push", True, 1.0, .2), P(SAVE % "11-18-52 1", .7, .45, "drift_l", False),
              P("Senate Majority Leader Chuck Schumer (D-NY) (50932452778).jpg", .4, .3, "push", True, 1.0, .06)],
        sentences=[
            ("Chuck Schumer won't seek re-election in 2028.", [S(0)]),
            ("It's time to pass the torch, he told The New York Times.", [S(1)]),
            ("Schumer is 76 and first won office in 1974.", [S(2, FILE, ("1974", "First won office"))]),
            ("His office confirmed the plans.", [S(3, FILE)]),
            ("He had fended off a bid to oust him as Democratic leader before announcing the decision.",
             [S(4, ("Chuck Schumer", "File photo, 2020")), S(5, ("Chuck Schumer", "Stop the SAVE Act rally, March"))]),
            ("The New York Times, NPR and The Guardian reported it, among others.",
             [S(6, ("Stop the SAVE Act rally", "Washington, March")), S(7, ("Chuck Schumer", "File photo, 2021"))])]),
    "3-ratcliffe-putin": dict(
        id="2026-12-07-1005-2", topic="World", headline="CIA's Ratcliffe says Putin unlikely to consider peace before spring",
        sources=["CNBC", "The Guardian"],
        checked="CNBC 7 Dec: Putin unlikely to consider a peace deal before spring, betting winter pressure weakens Kyiv; Ukraine expected to hold; long-range strikes could bring Putin to the table; record: Kremlin view rosier than US intelligence",
        pics=[P("John Ratcliffe observing the United States strikes on Iranian nuclear sites, June 2025.jpg", .43, .33, "push", True, 1.0, .1),
              P("\u0412\u043b\u0430\u0434\u0438\u043c\u0438\u0440 \u041f\u0443\u0442\u0438\u043d (08-03-2024) (cropped) (higher res) 2.jpg", .5, .2, "push", True, 1.0, .05),
              P("Moscow - 2026-3 - Kremlin at spring.jpg", .45, .5, "drift_r", False),
              P("Aerial view of the Central Intelligence Agency headquarters, Langley, Virginia - Corrected and Cropped.jpg", .45, .5, "drift_r", False),
              P("\u0412\u043b\u0430\u0434\u0438\u043c\u0438\u0440 \u041f\u0443\u0442\u0438\u043d (08-12-2025).jpg", .55, .25, "push", True, 1.0, .08),
              P("John Ratcliffe official photo.jpg", .45, .2, "push", True, 1.0, .05),
              P("\u0412\u043b\u0430\u0434\u0438\u043c\u0438\u0440 \u041f\u0443\u0442\u0438\u043d (19-12-2025) (cropped 2).jpg", .5, .25, "push", True, 1.0, .05),
              P("John Ratcliffe at KETR (16593339912).jpg", .5, .3, "push", True, 1.0, .06),
              P("John Ratcliffe at KETR (16406958990).jpg", .5, .35, "push", True, 1.0, .06)],
        sentences=[
            ("Putin unlikely to consider peace before spring, the CIA says.", [S(0, ("File photo, June 2025", ""))]),
            ("He says Putin is betting that winter pressure will weaken Kyiv.", [S(1, ("Vladimir Putin", "Russian president")), S(2, ("The Kremlin", "Moscow, file photo"))]),
            ("Ratcliffe expects Ukraine to hold through the winter.", [S(3, ("CIA headquarters", "Langley, file photo"))]),
            ("If it does, he says, Putin may have to consider diplomacy.", [S(4, ("Vladimir Putin", "Russian president"))]),
            ("He said Ukraine's long-range strikes on Russian cities could help bring Putin to the table.",
             [S(5, ("John Ratcliffe", "File photo, 2020")), S(6, ("Vladimir Putin", "Russian president"))]),
            ("He also says the Kremlin's view of the war is rosier than that of US intelligence.",
             [S(7, ("John Ratcliffe", "File photo, 2015")), S(8, ("John Ratcliffe", "File photo, 2015"))]),
            ("CNBC and The Guardian reported his remarks.", [S(8, None, None, move="pull", z=1.0, amt=0.08)])]),
    "4-f16-hormuz": dict(
        id="2026-12-07-1005-1", topic="World", headline="US says its own aircraft incorrectly targeted F-16 near Hormuz",
        sources=["Le Monde in English", "CNBC", "The New York Times", "The Guardian"],
        checked="CENTCOM preliminary assessment (6 Dec): loss due to incorrect targeting by another US aircraft; pilot rescued after emergency ejection, good condition; IRGC drone and missile threats; Pentagon retiring 'friendly fire'",
        pics=[P("F-16 Demo 2016-2.jpg", .5, .45, "push", False, 1.0, .1), P("F-16 (USAF) taking off at Ohakea.jpg", .4, .4, "drift_r", False),
              P("ISS-46 Gulf of Oman with Strait of Hormuz at night.jpg", .35, .45, "drift_r", False), P("STS004-37-716 - Strait of Hormuz.jpg", .5, .5, "push", False, 1.0, .1),
              P("F-16 (USAF) banking with minor condensation clouds.jpg", .5, .45, "push", False, 1.0, .1), P("F-16 (USAF) rolling upside-down.jpg", .5, .45, "drift_l", False),
              P("Aerial photograph of the Pentagon.jpg", .55, .5, "drift_r", False),
              P("Pentagon aerial 8a6cebe87b85fdcc9796dcff6146d6d8.jpg", .45, .6, "push", False, 1.0, .1),
              P("USAF F-16 Demonstration Team at Oshkosh 2024.jpg", .5, .45, "drift_l", False)],
        sentences=[
            ("Central Command says another US aircraft incorrectly targeted an F-16.", [S(0, FILE)]),
            ("The jet went down near the Strait of Hormuz on Friday, and the pilot is in good condition.", [S(1, FILE), S(2, ("Strait of Hormuz", "From orbit, file photo"))]),
            ("Central Command said the downing followed drone and missile threats against commercial shipping and American forces.",
             [S(3, ("Strait of Hormuz", "From orbit, file photo")), S(4, FILE), S(5, FILE)]),
            ("It said those threats came from Iran's Revolutionary Guard.", [S(2, ("Strait of Hormuz", "From orbit, file photo"), None, move="push", z=1.1, amt=0.1)]),
            ("The Pentagon says it is dropping the term friendly fire, and will say incorrect targeting instead.", [S(6, ("The Pentagon", "File photo")), S(7, ("The Pentagon", "Archive photo"))]),
            ("Le Monde, CNBC, The New York Times and The Guardian reported the story.", [S(8, FILE)])]),
    "5-tiktok-trump": dict(
        id="2026-12-07-0821-3", topic="Politics", headline="NYT says TikTok's $300 million settlement funded Trump's D.C. projects",
        sources=["The New York Times", "The Verge", "CNBC"], logo=("tiktok-white.svg", "Logo: TikTok", "left:64px;top:300px;width:330px", (64, 300, 330, 95), "TikTok logo.svg"), inset=0,
        checked="CNBC 7 Dec on the NYT report: $300 million routed to a National Park Service donations account per a DOJ spokesperson; ballroom and triumphal arch; settlement of a children's-privacy lawsuit; Democrats ask about $345 million in donations to the National Park Service",
        pics=[P("Official Presidential Portrait of President Donald J. Trump (2025).jpg", .5, .5, "push", False, 1.0, .03),
              P("Memorial Circle from Memorial Bridge Washington DC 2026-09-07 09-24-41.jpg", .3, .5, "drift_r", False),
              P("P20260519JB-0353 President Donald Trump visits Ballroom and East Wing construction.jpg", .65, .45, "drift_l"),
              P("TikTok Headquarters.jpg", .45, .4, "push", False),
              P("2026-06-08 White House ballroom construction Washington DC 13-27-09.jpg", .5, .5, "push", False, 1.0, .15),
              P("2026-01-14 White House and Ballroom Construction Washington DC 13-20-50.jpg", .4, .6, "drift_r", False),
              P("2026-06-08 Ballroom construction and UFC arena White House Washington DC 13-23-11.jpg", .4, .5, "drift_l", False),
              P("2025-12-17 White House Ballroom construction Washington DC 11-27-41.jpg", .4, .5, "push", False),
              P("January 2025 Official Presidential Portrait of Donald J. Trump.jpg", .5, .3, "push", True, 1.0, .04)],
        sentences=[
            ("TikTok's $300 million settlement paid for Trump's projects, the Times says.", [S(0)]),
            ("The money went to projects including the stalled triumphal arch.", [S(1, ("Memorial Circle", "Planned arch site"))]),
            ("And the White House ballroom.", [S(2, ("Donald Trump", "Ballroom site, May"))]),
            ("TikTok agreed to pay it to settle a federal lawsuit over children's privacy.", [S(3, ("TikTok headquarters", "")), S(3, None, None, move="pull", z=1.0, amt=0.1)]),
            ("A Justice Department spokesperson told the Times the money went to a National Park Service donations account.",
             [S(4, ("White House ballroom", "Construction site, June")), S(5, ("The White House", "File photo, January"))]),
            ("Democratic lawmakers are pressing for answers over $345 million deposited in that account.",
             [S(6, None, ("$345M", "In donations to the National Park Service")), S(7, ("White House ballroom", "Construction site, December"))]),
            ("The New York Times, The Verge and CNBC reported the story.", [S(8, ("Donald Trump", "File photo"))])]),
}


def spec_of(slug, folder):
    """The build spec: pictures fetched with their licences read again, the credit text kept for the description."""
    s = STORIES[slug]
    pics = []
    for i, (name, fx, fy, move, face, z, amt) in enumerate(s["pics"]):
        path, credit = N.fetch_photo(name, Path(folder) / f"{slug}-p{i}.jpg")
        credit = re.sub(r"\s?https?://\S+", "", credit.replace("Unknown authorUnknown author", "Unknown author"))
        credit = credit.replace(" Marketing Communications Photography", "")
        if "\u041f\u0440\u0435\u0441\u0441-\u0441\u043b\u0443\u0436\u0431\u0430" in credit:  # the author field is Russian; the English name of the same office
            credit = "Photo: Presidential Press Service of Russia, CC BY 4.0, via Wikimedia Commons. Edited"
        pics.append(dict(path=path, credit=credit, fx=fx, fy=fy, move=move, face=face, z=z, amt=amt))
    spec = dict(id=s["id"], headline=s["headline"], topic=s["topic"], sources=s["sources"], pics=pics,
                sentences=[dict(text=t, shots=shots) for t, shots in s["sentences"]])
    if s.get("inset") is not None:  # the hook portrait is set smaller on a dark field, as on the covers
        i = s["inset"]
        pics[i]["path"] = N.inset_on_dark(pics[i]["path"], Path(folder) / f"{slug}-inset.png")
    if s.get("logo"):
        name, credit, css, box, on_light = s["logo"]
        on_dark = LOGO_DIR / name
        if not on_dark.exists():
            sys.exit(f"logo file missing: {on_dark}")
        # both variants: the white-text file for a dark wall, Commons' dark-text file for a light one (chosen by the wall's brightness)
        spec["logo"] = dict(on_dark=str(on_dark), on_light=str(N.fetch_logo(on_light, Path(folder) / f"{slug}-logo-light.svg")),
                            css=css, box=box, credit=credit)
    return spec


def main(argv):
    out = Path(argv[0])
    out.mkdir(parents=True, exist_ok=True)
    key = VO.api_key()
    if not key:
        sys.exit("no ElevenLabs key in the environment or the keychain")
    work = out / "work"
    work.mkdir(exist_ok=True)
    for slug in (argv[1:] or STORIES):
        spec = spec_of(slug, work)
        info = N.build(spec, out / f"{slug}.mp4", key, tmp=work / slug, keep=False)
        credits = [p["credit"] for p in spec["pics"]]
        (out / f"{slug}.json").write_text(json.dumps(dict(id=spec["id"], seconds=info["seconds"], credits=credits, logo=info.get("logo"), checked=STORIES[slug]["checked"],
                                                           sentences=[s["text"] for s in spec["sentences"]], beats=info["beats"]), indent=1))
        print(slug, info["seconds"], "s")


if __name__ == "__main__":
    main(sys.argv[1:])
