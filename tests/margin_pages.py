"""Every feed slide, data-carousel slide and reel cover the desk draws, built from real headlines, for the margin scan
(test_margins.py) and the scorecard check (scripts/scorecard_checks/b_photos.py, criterion 3a).

Real cases: the "$400M" card (2026-11-29-0906-1, ended at x=1069 of 1080), the longest and the shortest headlines the desk
has run, a 13-digit figure and a German compound, a one-newsroom and an eleven-newsroom sources slide, the 11-row close.
Photos are generated test patterns: the margin rule is about the layout, not the picture.
"""
import subprocess
from pathlib import Path
from unittest import mock

from aidaily import covers, feedlayouts as FL
from aidaily import templates as T

CREDIT = "Photo: A. Author, CC BY 4.0, via Wikimedia Commons"
# (headline, figure, cover headline): real headlines of the desk
CASES = [
    ("Louisiana port authority resumes $400 million financing for Hyundai-Posco mill", "$400M", ""),
    ("Fed holds rates", "", ""),
    ("Trump says he asked Putin to pull back all military aggression against Europe after talks", "$387M", ""),
    ("Clariant agrees to buy Ashland for $4.7 billion", "$4.7 billion", ""),
    ("UK adds £2.2bn to Ajax armored vehicle program after noise review", "£2.2bn", ""),
    ("Daiichi Life raises Challenger bid to A$12.40 per share", "A$12.40", ""),
    ("Iran's rial hits a record low against the US dollar", "3 million", ""),
    ("California investigates whether private equity raised youth sports costs", "$40bn", ""),
    ("Rindfleischetikettierungsüberwachungsaufgabenübertragungsgesetz repealed in Mecklenburg-Vorpommern", "$1,234,567,890,123", ""),
]
OUTLETS = ["Reuters", "Bloomberg", "Financial Times", "The Wall Street Journal", "CNBC", "Associated Press", "BBC", "The Guardian",
           "Axios", "Politico Europe", "Handelsblatt"]


def _photo(tmp, w, h):
    p = Path(tmp) / f"p{w}x{h}.jpg"
    if not p.exists():
        # noise on top of the pattern: a real photo has texture everywhere, which the JPG scan tells from a flat colour
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i", f"testsrc2=s={w}x{h}", "-vf", "noise=alls=24:allf=u",
                        "-frames:v", "1", str(p)], check=True)
    return p.as_uri()


def story(headline, figure, photo="", kind="company", extras=None, **kw):
    s = {"title": headline, "headline": headline, "topic": "Business", "category": "news", "source": "Reuters", "outlets": ["Reuters"],
         "timeline": [0], "published": "2026-11-29T10:00:00+00:00", "company": "Hyundai", "person": "Donald Trump",
         "dek": "The authority said the bonds close on 12 December.", "linkedin_post": "x", "figure": figure,
         "body": f"{headline}.\nThe authority said the financing resumes after a pause.",
         "_assets": {"photo": photo, "credit": CREDIT if photo else "", "file": "Own.jpg" if photo else "", "kind": kind,
                     "logo": "", "backer": "", "logos": [], "logo_names": [], "alt": "", "ticker": None},
         "_extras": extras or {"portrait": None, "scene": None, "pair": []}}
    s.update(kw)
    return s


def pages(tmp, quick=False):
    """[(label, html, fmt)] over every layout, long and short headlines, with and without a photo. quick: the cases that differ
    most (the $400M card, the long two-person headline, the German compound), for the test and the scorecard check."""
    land, port = _photo(tmp, 1600, 1200), _photo(tmp, 900, 1200)
    out = []
    with mock.patch.object(T, "domain", return_value="boardread.news"):
        for i, (head, fig, _) in enumerate(CASES):
            if quick and i not in (0, 2, 8):
                continue
            for photo in (land, ""):
                if quick and not photo and i != 2:
                    continue  # the photo-free covers differ little between headlines: case 2 stands for them
                extras = {"portrait": {"uri": port, "credit": CREDIT, "file": "P.jpg"}, "scene": {"uri": land, "credit": CREDIT, "file": "S.jpg"},
                          "pair": [("Donald Trump", {"uri": port, "credit": CREDIT, "file": "A.jpg"}),
                                   ("Vladimir Putin", {"uri": port, "credit": CREDIT, "file": "B.jpg"})]}
                s = story(head, fig, photo, "person" if photo else "company", extras)
                names = FL.NAMES if i == 2 else ("number", "type", "brief", "photo")
                for name in names:
                    out.append((f"feed {name} case{i}{' photo' if photo else ''}", FL.html(s, name), "feed"))
            s = story(head, fig, land)
            # post design v3: T.card draws the paper cover here (no photo), where the white figure card stood
            out.append((f"paper cover case{i}", T.card(s), "feed"))
            out.append((f"detail end case{i}", T.detail(s, s["body"], ["Reuters"], so_what="BoardRead check: the bonds are tax-exempt.",
                                                        label="BoardRead check", source="SEC", info="Baton Rouge, 29 Nov",
                                                        figure_line="The authority said the financing resumes.", end=True), "feed"))
            if i in ((0,) if quick else (0, 2, 8)):
                out.append((f"detail plain case{i}", T.detail(s, s["body"], ["Reuters"], end=False), "feed"))
                out.append((f"detail fill case{i}", T.detail(s, "Short report.", ["Reuters"], fill=True), "feed"))
            num = T.number_slide(s)
            if num:
                out.append((f"number slide case{i}", num, "feed"))
        s = story(CASES[0][0], "$400M", land)
        for n, names in (("one", ["Reuters"]), ("three", OUTLETS[:3]), ("eleven", OUTLETS)):
            for cta in ((True,) if quick else (False, True)):
                if quick and n == "three":
                    continue
                out.append((f"sources {n}{' cta' if cta else ''}", T.sources_slide(s, names, cta=cta), "feed"))
        pts = [(f"2026-{9 + (k // 30)}-{k % 28 + 1:02d}", 2.7 + k * 0.01) for k in range(60)]
        out.append(("data chart", T.feed_chart("Natural gas", pts, "$2.70 · 25 Aug 2026", "$3.30 · 24 Nov 2026", "Up 22.2% since 25 Aug 2026", "3 months",
                                              "1 Dec", "Source: U.S. Energy Information Administration."), "feed"))
        fx = [("EUR/USD", "1.0907", "▲ 0.0013 (0.1%)", "1 Dec"), ("USD/JPY", "159.87", "▲ 0.23 (0.1%)", "1 Dec"),
              ("GBP/USD", "1.3056", "▲ 0.0007 (0.06%)", "1 Dec"), ("EUR/GBP", "0.8354", "▲ 0.0005 (0.06%)", "1 Dec"),
              ("EUR/TRY", "55.4438", "▲ 0.0884 (0.2%)", "1 Dec")]
        re_ = [("ECB deposit rate", "2.50%", "unchanged since 16 Sep", ""), ("US 2-year", "4.74%", "▲ 0.05", "30 Nov"),
               ("US 10-year", "4.93%", "▼ 0.01", "30 Nov"), ("Brent", "$91.80", "▲ 0.60 (0.7%)", "27 Nov"), ("WTI", "$82.24", "▲ 0.82 (1.0%)", "27 Nov"),
               ("Natural gas", "$3.30", "▲ 0.02 (0.6%)", "27 Nov")]
        out.append(("data close", T.feed_close([("Currencies", fx), ("Rates and energy", re_)], "1 Dec",
                                               "Source: ECB, U.S. Treasury, U.S. Energy Information Administration. USD/JPY, GBP/USD calculated from ECB reference rates."), "feed"))
        # the 9:16 story frames: the Instagram bands top and bottom are theirs; the sides follow the same 72 px
        card = _photo(tmp, 1080, 1350)
        out.append(("story frame of a card", T.story_frame(card), "story"))
        out.append(("story markets", T.story_markets("Currencies.", fx, "1 Dec", "Source: ECB statistics.", more=True), "story"))
        out.append(("story chart", T.story_chart("Natural gas", pts, "$2.70 · 25 Aug 2026", "$3.30 · 24 Nov 2026", "Up 22.2% since 25 Aug 2026", "3 months",
                                                "1 Dec", "Source: U.S. Energy Information Administration."), "story"))
        out.append(("story number", T.story_number("$1,234,567,890,123", CASES[8][0], "1 Dec", photo=land, credit=CREDIT), "story"))
        out.append(("story follow", T.story_follow("@boardread", "The news that moves business.", "1 Dec"), "story"))
        for head, fig, _ in (CASES[:1] + CASES[8:]) if quick else (CASES[:5] + CASES[8:]):
            hook = head.upper()[:48]
            s = story(head, fig, land)
            for photo in (land, ""):
                out.append((f"reel cover {head[:18]}{' photo' if photo else ''}", covers.cover(s, hook, head, photo_uri=photo, credit=CREDIT if photo else "",
                                                                              when="29 Nov"), "story"))
    return out
