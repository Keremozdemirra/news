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
STORY_DATE = "2026-12-06"  # the day the stories broke: any older picture is a file photo (newsshort.file_label)


def S(pic, callout=None, **override):
    """One shot: a picture (by index), an optional large figure, and framing overrides for a second look at the same picture. The
    name line and the "File photo" label come from the picture itself (newsshort.shot_strap), so every shot carries them."""
    return dict(pic=pic, callout=callout, **override)


def P(name, fx, fy, move="push", face=True, z=1.0, amt=0.12, **extra):
    """A picture: Commons file, focal point, camera; extras: who (the person whose face is in it) or place, role, fit, inset."""
    return dict(name=name, fx=fx, fy=fy, move=move, face=face, z=z, amt=amt, **extra)


OVAL = "Swearing-in ceremony for U.S. Attorney General Todd Blanche in the Oval Office, Monday, August 10, 2026 -%d.jpg"
STAN = "Jensen huang stanford %s.jpg"
SAVE = "Chuck Schumer at Stop the SAVE Act rally Washington DC 2026-03-18 %s.jpg"
CYR = "\u0412\u043b\u0430\u0434\u0438\u043c\u0438\u0440 \u041f\u0443\u0442\u0438\u043d "
# Commons' author or credit field does not name the institution the picture came from; the on-screen credit does (checker, 7 Dec).
CREDITS = {
    "2025 Todd Blanche official portrait (cropped).jpg": "Photo: US Department of Justice, Public domain, via Wikimedia Commons",
    "Flickr - USCapitol - Capitol Dome (1).jpg": "Photo: Architect of the Capitol, Public domain, via Wikimedia Commons",
    "View of the Reagan Library from the south.jpg": "Photo: Ronald Reagan Presidential Library, Public domain, via Wikimedia Commons",
    "John Ratcliffe official photo.jpg": "Photo: Office of the Director of National Intelligence, Public domain, via Wikimedia Commons",
}

# Each story: pictures (Commons file, focal point, camera, who/place), then sentences with one to three shots each. The hook is about
# three seconds; after it a picture or a different framing changes every two to four seconds, on a word of the voice. `read` lists
# the articles actually read for the script; the outro names only those outlets.
STORIES = {
    "1-huang-blanche": dict(
        id="2026-12-07-0821-1", topic="Business", headline="Attorney General Blanche says DOJ has no evidence Nvidia or Huang broke law",
        sources=["ABC News"], read=["ABC News, This Week interview (6 Dec)"],
        logo=("nvidia-white.svg", "Logo: Nvidia, Apache 2.0", "right:50px;top:470px;width:300px", (730, 470, 300, 55), "NVIDIA logo.svg"),
        checked="ABC News on This Week (6 Dec): no evidence of a crime by Nvidia or Huang, 'absolutely not'; multiple export-law investigations; Nvidia and Huang 'not the targets'; 'could change tomorrow'. 'Good corporate citizen' is attributed only as 'has called' (said at the 24 Nov briefing and repeated)",
        pics=[P(STAN % "2026-04-30 008", .46, .21, who="Jensen Huang", solo=True), P(STAN % "2026-04-30 036", .45, .25, who="Jensen Huang", solo=True),
              P(STAN % "2026-04-09 033", .45, .22, "pull", who="Jensen Huang", solo=True), P(STAN % "2026-04-30 009", .47, .22, "push", True, 1.0, .06, who="Jensen Huang", solo=True),
              P(OVAL % 4, .32, .38, "push", True, 1.3, .03, who="Todd Blanche", role="US attorney general", group=True, head=(.21,.33,.32,.50), others=[(.72,.0,.92,.45)]),
              P(OVAL % 3, .2, .4, "push", True, 1.12, .03, who="Todd Blanche", role="US attorney general", group=True, head=(.23,.27,.32,.44), others=[(.37,.62,.55,.85),(.66,.0,.90,.45)]),
              P(OVAL % 2, .2, .45, "push", True, 1.0, .05, who="Todd Blanche", role="US attorney general", group=True, head=(.11,.10,.25,.30), others=[(.80,.43,1.0,.65)]),
              P("US Department of Justice building with road.jpg", .4, .5, "drift_l", False, place="Justice Department, Washington"),
              P("DOJ building corner Washington DC 2025-02-07 13-25-05 1.jpg", .6, .45, "drift_r", False, place="Justice Department, Washington")],
        sentences=[
            ("No evidence Nvidia or Huang broke the law, Blanche says.", [S(0)]),
            ("Todd Blanche said so on ABC's This Week on Sunday.", [S(4)]),
            ("He has called Nvidia a good corporate citizen.", [S(5)]),
            ("Investigations into possible export violations are still open, and he said Nvidia and Huang are not the targets.", [S(7), S(8), S(1)]),
            ("He added that the conclusion rests on current evidence, and that it could change tomorrow.", [S(6), S(2)]),
            ("ABC News reported the story.", [S(3)])]),
    "2-schumer-retire": dict(
        id="2026-12-07-0748-3", topic="Politics", headline="Senate Democratic leader Chuck Schumer won't seek re-election in 2028",
        sources=["UPI"], read=["UPI (6 Dec), quoting the New York Times interview"],
        checked="UPI 6 Dec: announced he will retire in 2028, 'It's time to pass the torch' to the Times, 76, Senate Democrats re-elected him leader less than a week earlier after a challenge from Chris Van Hollen, New York State Assembly 1975-1980 (elected 1974, record)",
        pics=[P("Senator Chuck Schumer (cropped 4x5).jpg", .5, .17, "push", True, 1.0, .06, who="Chuck Schumer", solo=True),
              P("Chuck Schumer January 2016.jpg", .5, .2, "push", True, 1.0, .04, who="Chuck Schumer", group=True, head=(.17,.0,.83,.65), others=[(.58,.30,.97,.88)]),
              P("New York State Capitol Building.jpg", .5, .45, "push", False, place="New York State Capitol, Albany"),
              P("U.S. Capitol east front in 2020.jpg", .5, .45, "drift_r", False, place="U.S. Capitol"),
              P("Senate Democratic Leader Chuck Schumer (50519807298).jpg", .45, .5, "push", True, 1.0, .1, who="Chuck Schumer", group=True, head=(.44,.22,.60,.38), others=[(.60,.24,.73,.36),(.15,.40,.32,.52)]),
              P(SAVE % "11-22-23 1", .53, .42, "push", True, 1.0, .2, who="Chuck Schumer"),
              P(SAVE % "11-18-52 1", .7, .45, "drift_l", False, place="Stop the SAVE Act rally, Washington"),
              P("Senate Majority Leader Chuck Schumer (D-NY) (50932452778).jpg", .4, .3, "push", True, 1.0, .06, who="Chuck Schumer", solo=True),
              P("Charles Schumer (37916556572).jpg", .37, .40, "push", True, 1.0, .06, who="Chuck Schumer", solo=True, role="At the Capitol"),
              P("The New York Times Building at sunset, 2021-09-30.jpg", .5, .5, "push", False, place="The New York Times building, New York"),
              P("Russell Senate Office Building (53830790092).jpg", .5, .5, "drift_r", False, place="Russell Senate Office Building, Washington")],
        sentences=[
            ("Chuck Schumer won't seek re-election in 2028.", [S(0)]),
            ("It's time to pass the torch, he told The New York Times.", [S(8), S(9)]),
            ("Schumer is 76. He first won office in 1974, to the New York State Assembly.", [S(2, ("1974", "New York State Assembly seat"))]),
            ("Senate Democrats re-elected him as their leader less than a week earlier.", [S(3), S(10)]),
            ("He faced a challenge from Senator Chris Van Hollen in that vote.", [S(6)]),
            ("UPI reported the story, citing the Times interview.", [S(7)])]),
    "3-ratcliffe-putin": dict(
        id="2026-12-07-1005-2", topic="World", headline="CIA's Ratcliffe says Putin unlikely to consider peace before spring",
        sources=["CNBC"], read=["CNBC (7 Dec), Reagan National Defense Forum remarks of 5 Dec"],
        checked="CNBC 7 Dec: Ratcliffe at the Reagan National Defense Forum on 5 Dec; 'I think even he will be in a position to have to consider' diplomacy; Putin betting winter weakens Kyiv; Ukraine seen holding through winter; long-range strikes could bring Putin to the table; 'Putin was getting rosier assessments'. 'Unlikely before spring' is CNBC's paraphrase",
        pics=[P("John Ratcliffe official photo.jpg", .5, .5, "push", False, 1.0, .04, who="John Ratcliffe", cutout=True, solo=True),
              P(CYR + "(08-12-2025).jpg", .55, .25, "push", True, 1.0, .08, who="Vladimir Putin", solo=True, role="Russian president"),
              P("Moscow - 2026-3 - Kremlin at spring.jpg", .45, .5, "drift_r", False, place="The Kremlin, Moscow"),
              P("Aerial view of the Central Intelligence Agency headquarters, Langley, Virginia - Corrected and Cropped.jpg", .45, .5, "drift_r", False, place="CIA headquarters, Langley"),
              P(CYR + "(19-12-2025) (cropped 2).jpg", .5, .25, "push", True, 1.0, .05, who="Vladimir Putin", solo=True, role="Russian president"),
              P("John Ratcliffe at KETR (16593339912).jpg", .5, .3, "push", True, 1.0, .06, who="John Ratcliffe", solo=True),
              P("John Ratcliffe at KETR (16406958990).jpg", .5, .35, "push", True, 1.0, .06, who="John Ratcliffe", solo=True),
              P("Vice President JD Vance swears in John Ratcliffe.jpg", .49, .38, "push", True, 1.0, .03, who="John Ratcliffe", role="Sworn in as CIA director",
                group=True, head=(.45, .30, .53, .47), others=[(.25, .24, .37, .48), (.645, .42, .76, .60)]),  # Vance in profile, the officiant's wife
              P(CYR + "(2025-05-22) cropped.jpg", .5, .25, "push", True, 1.0, .05, who="Vladimir Putin", solo=True, role="Russian president"),
              P("Independence Square, Maidan Nezalezhnosti, Kiev (29826701728).jpg", .5, .5, "drift_l", False, place="Independence Square, Kyiv"),
              P("View of the Reagan Library from the south.jpg", .5, .5, "push", False, place="Reagan Presidential Library, Simi Valley")],
        sentences=[
            ("Ratcliffe thinks Putin is unlikely to consider peace before spring.", [S(0)]),
            ("Ratcliffe says Putin is betting that winter pressure will weaken Kyiv.", [S(1), S(2)]),
            ("He expects Ukraine to hold through the winter.", [S(3)]),
            ("If it does, he thinks Putin will have to consider diplomacy.", [S(4)]),
            ("He said Ukraine's long-range strikes on Russian cities could help bring Putin to the table.", [S(9), S(8)]),
            ("He also said Putin was getting rosier assessments than US intelligence reflected.", [S(5), S(6)]),
            ("CNBC reported his remarks at the Reagan National Defense Forum.", [S(10)])]),
    "4-f16-hormuz": dict(
        id="2026-12-07-1005-1", topic="World", headline="US says its own aircraft incorrectly targeted F-16 near Hormuz",
        sources=["Fox News"], read=["Fox News (6 Dec), CENTCOM statement"],
        checked="Fox News 6 Dec on CENTCOM's preliminary assessment: another US aircraft mistakenly targeted an F-16 near the Strait of Hormuz, pilot ejected Friday and is in good condition, IRGC drone and missile threats, investigation ongoing, Pentagon spokesman Parnell: 'friendly fire' retired for 'incorrect targeting'",
        pics=[P("F-16 Demo 2016-2.jpg", .5, .45, "push", False, 1.0, .1, place="F-16 Fighting Falcon"),
              P("F-16 (USAF) taking off at Ohakea.jpg", .4, .4, "drift_r", False, place="F-16 Fighting Falcon"),
              P("ISS-46 Gulf of Oman with Strait of Hormuz at night.jpg", .35, .45, "drift_r", False, place="Strait of Hormuz, from orbit"),
              P("STS004-37-716 - Strait of Hormuz.jpg", .5, .5, "push", False, 1.0, .1, place="Strait of Hormuz, from orbit"),
              P("F-16 (USAF) banking with minor condensation clouds.jpg", .5, .5, "push", False, 1.0, .05, place="F-16 Fighting Falcon", fit=True),
              P("F-16 Demo 2016-4.jpg", .5, .5, "pull", False, 1.0, .05, place="F-16 Fighting Falcon", fit=True),
              P("Aerial photograph of the Pentagon.jpg", .55, .5, "drift_r", False, place="The Pentagon"),
              P("Pentagon aerial 8a6cebe87b85fdcc9796dcff6146d6d8.jpg", .45, .6, "push", False, 1.0, .1, place="The Pentagon"),
              P("F-16 Demo 2016-14.jpg", .5, .5, "push", False, 1.0, .05, place="F-16 Fighting Falcon", fit=True)],
        sentences=[
            ("Central Command says another US aircraft incorrectly targeted an F-16.", [S(0)]),
            ("The jet went down near the Strait of Hormuz on Friday, and the pilot is in good condition.", [S(1), S(2)]),
            ("Central Command said the incident followed drone and missile threats from Iran's Revolutionary Guard toward commercial shipping and American forces.",
             [S(3), S(4), S(5)]),
            ("The Pentagon says it is dropping the term friendly fire, and will say incorrect targeting instead.", [S(6), S(7)]),
            ("Fox News reported the story.", [S(8)])]),
    "5-tiktok-trump": dict(
        id="2026-12-07-0821-3", topic="Politics", headline="NYT says TikTok's $300 million settlement was used for Trump's D.C. projects",
        sources=["CNBC"], read=["CNBC (7 Dec) on the New York Times report", "ABC News on the arch injunction (4 Dec)"],
        logo=("tiktok-white.svg", "Logo: TikTok, public domain", "left:64px;top:300px;width:330px", (64, 300, 330, 95), "TikTok logo.svg"), inset=0,
        checked="CNBC 7 Dec on the NYT report: TikTok agreed to direct $300 million to a National Park Service account used to collect donations for Trump's projects (DOJ spokesperson), linked to a proposed ballroom and triumphal arch; settlement of a children's-privacy lawsuit; Democrats ask about $345 million deposited in September. ABC News: Judge Chutkan's preliminary injunction against the arch",
        pics=[P("Official Presidential Portrait of President Donald J. Trump (2025).jpg", .5, .5, "push", False, 1.0, .03, who="Donald Trump", solo=True),
              P("Memorial Circle from Memorial Bridge Washington DC 2026-09-07 09-24-41.jpg", .3, .5, "drift_r", False, place="Memorial Circle, Washington", role="Planned arch site"),
              P("P20260519JB-0353 President Donald Trump visits Ballroom and East Wing construction.jpg", .39, .55, "drift_r", True, who="Donald Trump", role="At the ballroom site", group=True,
                head=(.335,.415,.405,.515), others=[(.10,.40,.275,.56)]),  # the Secret Service agent and the press at the left
              P("TikTok Headquarters.jpg", .45, .4, "push", False, place="TikTok headquarters"),
              P("2026-06-08 White House ballroom construction Washington DC 13-27-09.jpg", .5, .5, "push", False, 1.0, .15, place="White House ballroom construction"),
              P("2026-01-14 White House and Ballroom Construction Washington DC 13-20-50.jpg", .4, .6, "drift_r", False, place="The White House"),
              P("2026-06-08 Ballroom construction and UFC arena White House Washington DC 13-23-11.jpg", .4, .5, "drift_l", False, place="White House grounds"),
              P("2025-12-17 White House Ballroom construction Washington DC 11-27-41.jpg", .4, .5, "push", False, place="White House ballroom construction"),
              P("January 2025 Official Presidential Portrait of Donald J. Trump.jpg", .5, .3, "push", True, 1.0, .04, who="Donald Trump", solo=True)],
        sentences=[
            ("TikTok's $300 million settlement was reportedly used for Trump's D.C. projects, the Times says.", [S(0)]),
            ("A Justice Department spokesperson told the Times TikTok agreed to direct the money to a National Park Service donations account.", [S(5), S(6)]),
            ("The money is linked to the White House ballroom and a triumphal arch.", [S(2), S(1)]),
            ("Two federal judges have blocked the arch.", [S(1, None, move="pull", z=1.0, amt=0.1)]),
            ("TikTok agreed to pay in a settlement of a federal lawsuit over children's privacy.", [S(3), S(3, None, move="pull", z=1.0, amt=0.1)]),
            ("Democratic lawmakers are pressing for answers over $345 million in donations to that account.",
             [S(6, ("$345M", "In donations to the National Park Service")), S(7)]),
            ("CNBC reported the story, citing the New York Times.", [S(8)])]),
}


def spec_of(slug, folder):
    """The build spec: pictures fetched with their licences read again (wire copies and non-commercial notes are refused there), the
    file-photo label worked out from each picture's Commons date, credits matched to the institution the picture came from."""
    from aidaily import entities as E
    s = STORIES[slug]
    pics = []
    for i, d in enumerate(s["pics"]):
        path, credit = N.fetch_photo(d["name"], Path(folder) / f"{slug}-p{i}.jpg")
        meta = E._commons_info(d["name"]).get("extmetadata", {})
        credit = CREDITS.get(d["name"], re.sub(r"\s?https?://[^\s,]+", "", credit.replace("Unknown authorUnknown author", "Unknown author")))
        credit = credit.replace(" Marketing Communications Photography", "")
        if "\u041f\u0440\u0435\u0441\u0441-\u0441\u043b\u0443\u0436\u0431\u0430" in credit:  # the author field is Russian; the English name of the same office
            credit = "Photo: Presidential Press Service of Russia, CC BY 4.0, via Wikimedia Commons. Edited"
        pic = {k: v for k, v in d.items() if k not in ("name", "fit", "inset", "headroom", "cutout")}  # `head` stays: the whole head is kept in frame
        pic["edited"] = bool(d.get("fit") or d.get("inset") or d.get("headroom"))  # extended or composited: credited as edited
        pic.update(path=path, credit=credit, file=N.file_label(meta.get("DateTimeOriginal", {}).get("value", ""), STORY_DATE))
        if d.get("fit"):
            pic["path"] = N.fit_on_blur(path, Path(folder) / f"{slug}-fit{i}.jpg")
            pic.update(fx=.5, fy=.5, face=False)
        if d.get("cutout"):  # no frame of the photograph shows the person without a seal or another face: staged on a dark field, edited
            pic["path"] = N.cutout_on_dark(path, Path(folder) / f"{slug}-cut{i}.png")
            pic["edited"] = True
        if d.get("headroom"):
            pic["path"] = N.extend_top(path, Path(folder) / f"{slug}-head{i}.png", d["headroom"])
        if d.get("inset"):
            pic["path"] = N.inset_on_dark(path, Path(folder) / f"{slug}-inset{i}.png", ground_at=d["inset"] if d["inset"] in ("tl", "tr") else "tl")
        pics.append(pic)
    spec = dict(id=s["id"], headline=s["headline"], topic=s["topic"], sources=s["sources"], pics=pics,
                sentences=[dict(text=t, shots=shots) for t, shots in s["sentences"]])
    if s.get("inset") is not None:  # the hook portrait is set smaller on a dark field, as on the covers
        i = s["inset"]
        pics[i]["path"] = N.inset_on_dark(Path(folder) / f"{slug}-p{i}.jpg", Path(folder) / f"{slug}-inset.png")
    if s.get("logo"):
        name, credit, css, box, on_light = s["logo"]
        on_dark = LOGO_DIR / name
        if not on_dark.exists():
            sys.exit(f"logo file missing: {on_dark}")
        # both variants: the white-text file for a dark wall, Commons' dark-text file for a light one (chosen by the wall's brightness)
        spec["logo"] = dict(on_dark=str(on_dark), on_light=str(N.fetch_logo(on_light, Path(folder) / f"{slug}-logo-light.svg")),
                            css=css, box=box, credit=credit)
    return spec


DESCRIPTIONS = {
    "1-huang-blanche": "AG Blanche told ABC's This Week the DOJ has no evidence Nvidia or Huang broke the law, probes stay open, it could change tomorrow; sources line: ABC News (read).",
    "2-schumer-retire": "Chuck Schumer tells The New York Times he will not seek re-election in 2028; 1974 Assembly seat figure; Senate Democrats re-elected him a week earlier; sources line: UPI (read).",
    "3-ratcliffe-putin": "Ratcliffe thinks Putin is unlikely to consider peace before spring (CNBC, Reagan National Defense Forum); every picture labelled file photo with its year; sources line: CNBC (read).",
    "4-f16-hormuz": "Central Command's preliminary finding that another US aircraft incorrectly targeted an F-16 near Hormuz; whole jets, all labelled file photos; sources line: Fox News (read).",
    "5-tiktok-trump": "NYT says TikTok's $300 million settlement was reportedly used for Trump's D.C. projects (CNBC); NPS donations account, arch injunction, $345M figure; sources line: CNBC (read).",
}


def write_descriptions(out):
    """descriptions.txt beside the videos, each length read from the rendered file, never typed."""
    import subprocess
    lines = []
    for mp4 in sorted(Path(out).glob("[1-9]-*.mp4")):
        secs = float(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(mp4)],
                                    capture_output=True, text=True).stdout)
        lines.append(f"{mp4.name} ({secs:.1f} s): {DESCRIPTIONS.get(mp4.stem, '')}")
    (Path(out) / "descriptions.txt").write_text("\n".join(lines) + "\n")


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
        credits = [f"{p['credit']} ({p['file'] or 'event photo'})" for p in spec["pics"]]
        (out / f"{slug}.json").write_text(json.dumps(dict(id=spec["id"], seconds=info["seconds"], credits=credits, logo=info.get("logo"), checked=STORIES[slug]["checked"], read=STORIES[slug]["read"],
                                                           sentences=[s["text"] for s in spec["sentences"]], beats=info["beats"]), indent=1))
        print(slug, info["seconds"], "s")
    write_descriptions(out)


if __name__ == "__main__":
    main(sys.argv[1:])
