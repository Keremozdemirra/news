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

FILE = ("File photo", "")
LOGO_TIKTOK = "tiktok"

# pic: (Commons file name, focal x, focal y, camera, is a face, base zoom, zoom travel)
STORIES = {
    "1-huang-blanche": dict(
        id="2026-12-07-0821-1", topic="Business", headline="Attorney General Blanche says DOJ has no evidence Nvidia or Huang broke law",
        sources=["Bloomberg", "CNBC", "TechCrunch"],
        checked="ABC This Week (6 Dec): no evidence of a crime by Nvidia or Huang, 'absolutely not'; multiple export-law investigations; Nvidia and Huang 'not the targets'; 'good corporate citizen up to this point'; 'could change tomorrow'",
        pics=[("Jensen huang stanford 2026-04-30 008.jpg", .46, .21, "push", True, 1.0, .12),
              ("2025 Todd Blanche official portrait (cropped).jpg", .5, .34, "push", True, 1.0, .05),
              ("US Department of Justice building with road.jpg", .4, .5, "drift_l", False, 1.0, .12),
              ("Jensen huang stanford 2026-04-30 011.jpg", .47, .22, "drift_r", True, 1.0, .12),
              ("Jensen huang stanford 2026-04-30 036.jpg", .45, .25, "push", True, 1.0, .12)],
        sentences=[
            ("The attorney general says there is no evidence Nvidia or Jensen Huang broke the law.", 0, None, None),
            ("Todd Blanche said so on ABC's This Week on Sunday.", 1, ("Todd Blanche", "US attorney general"), None),
            ("He called Nvidia a good corporate citizen up to this point.", 1, None, None),
            ("Investigations into possible export violations are still open, and he said Nvidia and Huang are not the targets.", 2, ("Justice Department", "Washington"), None),
            ("He added that the conclusion rests on current evidence, and that it could change tomorrow.", 3, None, None),
            ("Bloomberg, CNBC and TechCrunch reported the story.", 4, None, None)]),
    "2-schumer-retire": dict(
        id="2026-12-07-0748-3", topic="Politics", headline="Senate Democratic leader Chuck Schumer won't seek re-election in 2028",
        sources=["The New York Times", "NPR", "The Guardian"],
        checked="NYT interview of 6 Dec as reported by The Hill, UPI, Times of Israel: 'It's time to pass the torch'; record: 76, first won office 1974, office confirmed, fended off a bid to oust him",
        pics=[("Senator Chuck Schumer (cropped 4x5).jpg", .5, .17, "push", True, 1.0, .06),
              ("Chuck Schumer January 2016.jpg", .5, .2, "push", True, 1.0, .04),
              ("Flickr - USCapitol - Capitol Dome (1).jpg", .7, .3, "drift_l", False, 1.0, .12),
              ("Chuck Schumer at Stop the SAVE Act rally Washington DC 2026-03-18 11-22-23 1.jpg", .53, .42, "push", True, 1.0, .2)],
        sentences=[
            ("Senate Democratic leader Chuck Schumer says he will not seek re-election in 2028.", 0, None, None),
            ("It's time to pass the torch, he told The New York Times.", 1, None, None),
            ("Schumer is 76 and first won office in 1974.", 2, FILE, ("1974", "First won office")),
            ("His office confirmed the plans.", 2, None, None),
            ("He had fended off a bid to oust him as Democratic leader before announcing the decision.", 3, ("Chuck Schumer", "Stop the SAVE Act rally, March"), None),
            ("The New York Times, NPR and The Guardian reported it, among others.", 3, None, None)]),
    "3-ratcliffe-putin": dict(
        id="2026-12-07-1005-2", topic="World", headline="CIA's Ratcliffe says Putin unlikely to consider peace before spring",
        sources=["CNBC", "The Guardian"],
        checked="CNBC 7 Dec: Putin unlikely to consider a peace deal before spring, betting winter pressure weakens Kyiv; Ukraine expected to hold; long-range strikes could bring Putin to the table; record: Kremlin view rosier than US intelligence",
        pics=[("John Ratcliffe observing the United States strikes on Iranian nuclear sites, June 2025.jpg", .43, .33, "push", True, 1.0, .1),
              ("Владимир Путин (08-03-2024) (cropped) (higher res) 2.jpg", .5, .2, "push", True, 1.0, .05),
              ("Aerial view of the Central Intelligence Agency headquarters, Langley, Virginia - Corrected and Cropped.jpg", .45, .5, "drift_r", False, 1.0, .12),
              ("John Ratcliffe official photo.jpg", .45, .2, "push", True, 1.0, .05),
              ("John Ratcliffe at KETR (16593339912).jpg", .5, .3, "push", True, 1.0, .06)],
        sentences=[
            ("The CIA director, John Ratcliffe, says Putin is unlikely to consider peace before spring.", 0, None, None),
            ("He says Putin is betting that winter pressure will weaken Kyiv.", 1, ("Vladimir Putin", "Russian president"), None),
            ("Ratcliffe expects Ukraine to hold through the winter.", 2, ("CIA headquarters", "Langley, file photo"), None),
            ("If it does, he says, Putin may have to consider diplomacy.", 2, None, None),
            ("He said Ukraine's long-range strikes on Russian cities could help bring Putin to the table.", 3, ("John Ratcliffe", "File photo, 2020"), None),
            ("He also says the Kremlin's view of the war is rosier than that of US intelligence.", 4, ("John Ratcliffe", "File photo, 2015"), None),
            ("CNBC and The Guardian reported his remarks.", 4, None, None)]),
    "4-f16-hormuz": dict(
        id="2026-12-07-1005-1", topic="World", headline="US says its own aircraft incorrectly targeted F-16 near Hormuz",
        sources=["Le Monde in English", "CNBC", "The New York Times", "The Guardian"],
        checked="CENTCOM preliminary assessment (6 Dec): loss due to incorrect targeting by another US aircraft; pilot rescued after emergency ejection, good condition; IRGC drone and missile threats; Pentagon retiring 'friendly fire'",
        pics=[("F-16 Demo 2016-2.jpg", .5, .45, "push", False, 1.0, .1),
              ("F-16 (USAF) taking off at Ohakea.jpg", .45, .4, "drift_r", False, 1.0, .12),
              ("ISS-46 Gulf of Oman with Strait of Hormuz at night.jpg", .35, .45, "drift_r", False, 1.0, .12),
              ("Aerial photograph of the Pentagon.jpg", .55, .5, "push", False, 1.0, .1)],
        sentences=[
            ("Central Command says another US aircraft incorrectly targeted an F-16 near Hormuz.", 0, ("File photo", ""), None),
            ("The jet went down on Friday, and the pilot is in good condition.", 1, FILE, None),
            ("Central Command said the downing followed drone and missile threats against commercial shipping and American forces.", 2, ("Strait of Hormuz", "From orbit, file photo"), None),
            ("It said those threats came from Iran's Revolutionary Guard.", 2, None, None),
            ("The Pentagon says it is dropping the term friendly fire, and will say incorrect targeting instead.", 3, ("The Pentagon", "File photo"), None),
            ("Le Monde, CNBC, The New York Times and The Guardian reported the story.", 3, None, None)]),
    "5-tiktok-trump": dict(
        id="2026-12-07-0821-3", topic="Politics", headline="NYT says TikTok's $300 million settlement funded Trump's D.C. projects",
        sources=["The New York Times", "The Verge", "CNBC"], logo=LOGO_TIKTOK,
        checked="CNBC 7 Dec on the NYT report: $300 million routed to a National Park Service donations account per a DOJ spokesperson; ballroom and triumphal arch; settlement of a children's-privacy lawsuit; Democrats ask about $345 million deposited",
        pics=[("January 2025 Official Presidential Portrait of Donald J. Trump.jpg", .5, .22, "push", True, 1.0, .05),
              ("Memorial Circle from Memorial Bridge Washington DC 2026-09-07 09-24-41.jpg", .3, .5, "drift_r", False, 1.0, .12),
              ("P20260519JB-0268 President Donald Trump visits Ballroom and East Wing construction.jpg", .5, .5, "drift_l", False, 1.0, .12),
              ("TikTok Headquarters.jpg", .45, .4, "push", False, 1.0, .12),
              ("2026-06-08 White House ballroom construction Washington DC 13-27-09.jpg", .5, .5, "push", False, 1.0, .15)],
        sentences=[
            ("The New York Times says TikTok's $300 million settlement paid for Trump's projects in Washington.", 0, None, None),
            ("The money went to projects including the stalled triumphal arch.", 1, ("Memorial Circle", "Planned arch site"), None),
            ("And the White House ballroom.", 2, ("White House ballroom", "Construction site, May"), None),
            ("TikTok agreed to pay it to settle a federal lawsuit over children's privacy.", 3, ("TikTok headquarters", ""), None),
            ("A Justice Department spokesperson told the Times the money went to a National Park Service donations account.", 3, None, None),
            ("Democratic lawmakers are pressing for answers over $345 million deposited in that account.", 4, None, ("$345M", "Deposited in the donations account")),
            ("The New York Times, The Verge and CNBC reported the story.", 4, None, None)]),
}


def spec_of(slug, folder):
    """The build spec: pictures fetched with their licences read again, the credit text kept for the description."""
    s = STORIES[slug]
    pics = []
    for i, (name, fx, fy, move, face, z, amt) in enumerate(s["pics"]):
        path, credit = N.fetch_photo(name, Path(folder) / f"{slug}-p{i}.jpg")
        credit = re.sub(r"\s?https?://\S+", "", credit.replace("Unknown authorUnknown author", "Unknown author"))
        credit = credit.replace(" Marketing Communications Photography", "")
        if "Пресс-служба" in credit:  # the author field is Russian; the English name of the same office
            credit = "Photo: Presidential Press Service of Russia, CC BY 4.0, via Wikimedia Commons. Edited"
        pics.append(dict(path=path, credit=credit, fx=fx, fy=fy, move=move, face=face, z=z, amt=amt))
    spec = dict(id=s["id"], headline=s["headline"], topic=s["topic"], sources=s["sources"], pics=pics,
                sentences=[dict(text=t, pic=p, strap=st, callout=c) for t, p, st, c in s["sentences"]])
    if s.get("logo"):
        svg = E.logo(s["logo"])
        if svg:
            spec["logo"] = dict(svg=str(svg), css="right:56px;top:420px;width:300px")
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
        (out / f"{slug}.json").write_text(json.dumps(dict(id=spec["id"], seconds=info["seconds"], credits=credits, checked=STORIES[slug]["checked"],
                                                           sentences=[s["text"] for s in spec["sentences"]], beats=info["beats"]), indent=1))
        print(slug, info["seconds"], "s")


if __name__ == "__main__":
    main(sys.argv[1:])
