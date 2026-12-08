"""The feed layout family: which layout a story gets, that no two posts in a row share one, and that every rendered
layout keeps its text inside the 4:5 safe area."""
import json
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from aidaily import desk, render
from aidaily import feedlayouts as FL
from aidaily import templates as T

HAVE = shutil.which("ffmpeg") and (Path(render.CHROME).exists() if render.CHROME.startswith("/") else shutil.which(render.CHROME))
CREDIT = "Photo: A. Author, CC BY 4.0, via Wikimedia Commons"
FACTORY = "Industrial production line operating in a large modern factory.jpg"  # a vetted generic scene (scenes.json)


def shot(uri, f="A.jpg"):
    return {"uri": uri, "credit": CREDIT, "file": f}


def story(headline, photo="", kind="scene", extras=None, **kw):
    s = {"title": headline, "headline": headline, "topic": "World", "category": "news", "source": "Reuters",
         "outlets": ["Reuters"], "timeline": [0], "published": "2026-11-27T10:00:00+00:00",
         "_assets": {"photo": photo, "credit": CREDIT if photo else "", "file": "Own.jpg" if photo else "", "kind": kind,
                     "logo": "", "backer": "", "logos": [], "logo_names": [], "alt": "", "ticker": None},
         "_extras": extras or {"portrait": None, "scene": None, "pair": []}}
    s.update(kw)
    return s


class Names(unittest.TestCase):
    def test_a_thing_named_after_a_person_is_not_the_person(self):
        self.assertEqual(FL.people_named({"headline": "Trump Tower planned for Hanoi, sources say"}), [])

    def test_spellings_and_order(self):
        got = FL.people_named({"headline": "Trump says he asked Putin to pull back", "person": "Donald Trump"})
        self.assertEqual([n for n, _ in got], ["Donald Trump", "Vladimir Putin"])
        got = FL.people_named({"headline": "Zelenskyy compares Trump to an appeaser", "person": "Volodymyr Zelenskyy"})
        self.assertEqual([n for n, _ in got], ["Volodymyr Zelenskyy", "Donald Trump"])  # not Zelensky a second time

    def test_a_shared_surname_needs_the_full_name_unless_it_is_the_story_person(self):
        self.assertEqual(FL.people_named({"headline": "Duterte's ICC trial set to start"}), [])
        self.assertEqual(FL.people_named({"headline": "Duterte's ICC trial set to start", "person": "Rodrigo Duterte"})[0][0],
                         "Rodrigo Duterte")


class Choice(unittest.TestCase):
    def test_fits_follow_what_the_photos_support(self):
        # a generic archive scene does not fit the story: photo-free cards only
        generic = story("Fed holds rates", "file:///x.jpg", "scene")
        generic["_assets"]["file"] = FACTORY
        self.assertEqual(FL.fits(generic, fetch=False), ["type", "brief"])
        # a story with its own photo always shows it (Kerem, 2026-11-30: no social post without a visual)
        self.assertEqual(FL.fits(story("Nvidia opens a plant", "file:///x.jpg", "company"), fetch=False), ["photo"])
        pair = [("Donald Trump", shot("file:///a.jpg", "A.jpg")), ("Vladimir Putin", shot("file:///b.jpg", "B.jpg"))]
        s = story("Trump says he asked Putin to pull back", "file:///x.jpg", extras={"portrait": None, "scene": None, "pair": pair})
        self.assertEqual(FL.fits(s, fetch=False)[0], "split")
        place = {"portrait": shot("file:///p.jpg", "P.jpg"), "scene": shot("file:///s.jpg", "S.jpg"), "pair": []}
        self.assertEqual(FL.fits(story("Musk pledges shares", "file:///x.jpg", "company", place), fetch=False)[0], "place")

    def test_a_photo_that_does_not_fit_never_reaches_the_card(self):
        """2026-11-27: a factory floor ran small on 'Canada's Supreme Court largely upholds Quebec's religious symbols
        ban'. A topic-picked archive scene is 'low' and the card shows no photo and credits none."""
        s = story("Canada's Supreme Court largely upholds Quebec's religious symbols ban", "file:///x.jpg", "scene",
                  dek="The court said the province may keep the law.", topic="Politics")
        s["_assets"]["file"] = FACTORY
        self.assertEqual(FL.photo_fit(s), "low")
        for name in ("type", "brief"):
            self.assertNotIn("file:///x.jpg", FL.html(s, name))
            self.assertEqual(FL.credits(s, name), [])
        self.assertNotIn("photo", FL.fits(s, fetch=False))
        s["_assets"]["kind"] = "person"
        self.assertEqual(FL.photo_fit(s), "high")

    def test_a_company_photo_with_a_portrait_face_does_not_fit(self):
        """The Musinsa card showed a model (2026-11-27). A large face high in a company photo, when the story names
        no person, drops the photo; a warm facade read as skin (low, Google's Hyderabad office) does not."""
        s = story("Musinsa operating profit jumps 67%", "file://" + __file__, "company")
        with mock.patch.object(FL.focus, "detect_face", return_value=(0.6, 0.21, 0.36)):
            self.assertEqual(FL.photo_fit(s), "low")
        with mock.patch.object(FL.focus, "detect_face", return_value=(0.49, 0.58, 0.41)):
            self.assertEqual(FL.photo_fit(s), "high")
        with mock.patch.object(FL.focus, "detect_face", return_value=(0.6, 0.21, 0.36)):
            s["person"] = "Jo Man-ho"
            self.assertEqual(FL.photo_fit(s), "high")

    def test_a_wide_company_photo_leads_with_the_type_band(self):
        """A 4:5 cover cut the Verizon store's sign to "rizon" (2026-11-30); the type card shows the photo full width."""
        s = story("Verizon is in talks to buy Fidium", "file:///x.jpg", "company")
        with mock.patch.object(FL, "_aspect_of", return_value=1.6):
            self.assertEqual(FL.fits(s, fetch=False)[:2], ["type", "photo"])
        with mock.patch.object(FL, "_aspect_of", return_value=0.8):
            self.assertEqual(FL.fits(s, fetch=False)[0], "photo")

    def test_type_fills_the_card(self):
        short, long = "Fed holds rates", "Canada's Supreme Court largely upholds Quebec's religious symbols ban after a long fight"
        self.assertGreater(FL.fill_size(short, 936, 700), FL.fill_size(long, 936, 700))
        self.assertGreaterEqual(FL.fill_size(long, 936, 700), 90)

    def test_number_only_with_a_checkable_money_or_share_figure(self):
        # the number card is for a story without a photo of its own (it stays on the site)
        s = story("France enters recession after GDP falls 0.2% in third quarter", figure="0.2%")
        self.assertIn("number", FL.fits(s, fetch=False))
        self.assertNotIn("number", FL.fits(story("France enters recession after GDP falls 0.2%", "file:///x.jpg", figure="0.2%"), fetch=False))
        s = story("Calvert-Lewin signs new Leeds contract until 2029", figure="2029")
        self.assertNotIn("number", FL.fits(s, fetch=False))  # a year at 300 px says nothing

    def test_a_pictured_story_keeps_its_photo_even_after_a_photo_card(self):
        # 2026-11-30: rotating away from "photo" put type cards on stories that had their photo; now the photo stays
        # and the type cards rotate among the photo-less (site-only) stories
        self.assertEqual(FL.choose(story("Nvidia opens a plant", "file:///x.jpg", "company"), "photo", fetch=False), "photo")
        bare = [story("Fed holds rates"), story("France enters recession after GDP falls 0.2%", figure="0.2%")] * 3
        prev, seen = "", []
        for s in bare:
            prev = FL.choose(s, prev, fetch=False)
            seen.append(prev)
        self.assertTrue(all(a != b for a, b in zip(seen, seen[1:])), seen)

    def test_the_queue_carries_the_last_layout_forward_per_tier(self):
        rows = [({"tier": "instagram", "status": "published", "layout": "split", "publish_after": "2026-11-27T10:00:00+00:00"}, None),
                ({"tier": "instagram", "status": "queued", "layout": "type", "publish_after": "2026-11-27T12:00:00+00:00"}, None),
                ({"tier": "instagram", "kind": "story", "status": "queued", "publish_after": "2026-11-27T13:00:00+00:00"}, None),
                ({"tier": "web", "status": "web", "created": "2026-11-27T11:00:00+00:00"}, None)]
        with mock.patch.object(desk, "posts", return_value=rows):
            self.assertEqual(desk._last_layout("instagram"), "type")
            self.assertEqual(desk._last_layout("web"), "photo")  # before the layouts: the full-photo card

    def test_the_audit_holds_a_card_photo_without_credit_or_of_someone_unnamed(self):
        post = {"id": "a", "headlines": ["Trump says he asked Putin to pull back"], "layout": "split",
                "photos": [{"file": "A.jpg", "credit": CREDIT, "name": "Donald Trump"},
                           {"file": "B.jpg", "credit": "", "name": "Kim Jong Un"}]}
        problems = " | ".join(desk.audit(post))
        self.assertIn("'B.jpg' without a credit line", problems)
        self.assertIn("card shows Kim Jong Un", problems)
        self.assertNotIn("card shows Donald Trump", problems)


# measured once the page's headline fit has run (feedlayouts.FIT marks the body data-fitted): measured 300 ms after
# load, a busy machine caught the headline at its first estimate, before the fit, and failed main (2026-11-30)
SAFE = """<script>(function wait(n){const ready=!document.querySelector('[data-fill]')||document.body.hasAttribute('data-fitted');
if(!ready&&n<100){return setTimeout(()=>wait(n+1),50)}const r=[...document.querySelectorAll(
'[data-text],[data-credit],h1,[data-portrait]')].map(e=>{const b=e.getBoundingClientRect();return [e.tagName,b.left,b.top,b.right,b.bottom]});
document.body.setAttribute('data-rects',JSON.stringify(r))})(0)</script></body>"""


@unittest.skipUnless(HAVE, "needs ffmpeg and Chrome")
class SafeArea(unittest.TestCase):
    def rects(self, page, tmp):
        f = Path(tmp) / "p.html"
        f.write_text(page.replace("</body>", SAFE, 1))
        with tempfile.TemporaryDirectory() as profile:
            dom = subprocess.run([render.CHROME, "--headless=new", "--disable-gpu", f"--user-data-dir={profile}",
                                  "--window-size=1080,1350", "--virtual-time-budget=4000", "--dump-dom", f.as_uri()],
                                 capture_output=True, text=True, timeout=60).stdout
        m = re.search(r'data-rects="([^"]+)"', dom)
        self.assertIsNotNone(m, "page did not report its text boxes")
        return json.loads(m.group(1).replace("&quot;", '"'))

    def test_every_layout_keeps_text_inside_the_safe_area(self):
        with tempfile.TemporaryDirectory() as tmp:
            uris = []
            for i, size in enumerate(("1600x1200", "900x1200")):
                p = Path(tmp) / f"{i}.jpg"
                subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i", f"testsrc2=s={size}", "-frames:v", "1",
                                str(p)], check=True)
                uris.append(p.as_uri())
            long = "Trump says he asked Putin to pull back all military aggression against Europe after talks"
            pair = [("Donald Trump", shot(uris[1], "A.jpg")), ("Vladimir Putin", shot(uris[1], "B.jpg"))]
            extras = {"portrait": shot(uris[1], "P.jpg"), "scene": shot(uris[0], "S.jpg"), "pair": pair}
            s = story(long, uris[0], "person", extras, person="Donald Trump", figure="$387M",
                      dek="The retailers booked $387 million in refunds.")
            with mock.patch.object(T, "domain", return_value="boardread.news"):
                for name in FL.NAMES:
                    s["_assets"]["kind"] = "company"
                    for box in self.rects(FL.html(s, name), tmp):
                        tag, x1, y1, x2, y2 = box
                        with self.subTest(layout=name, element=tag):
                            self.assertGreaterEqual(x1, FL.FEED_SAFE - 1)
                            self.assertLessEqual(x2, 1080 - FL.FEED_SAFE + 1)
                            self.assertGreaterEqual(y1, FL.FEED_SAFE_Y - 1)
                            self.assertLessEqual(y2, 1350 - FL.FEED_SAFE_B + 1)



class EdgeCases(unittest.TestCase):
    """Edge-case renders of 2026-12-01: a name the serif subset lacks, a word wider than the column, a 13-digit figure."""

    def test_the_serif_subset_never_draws_a_letter_it_lacks(self):
        """"Đoković" came out as a c with a loose accent after it: the local Newsreader is Latin-1 only, holds the
        combining acute, and Chrome decomposed the letter. Its face is limited to what it holds; the rest comes from
        the full family."""
        head_ = FL._head()
        self.assertIn(T.FONTS, head_)                       # the full families, Newsreader among them
        self.assertIn("family=Newsreader", T.FONTS)
        self.assertIn(f"unicode-range:{T.NEWSREADER_RANGE}", head_)
        ranges = []
        for part in T.NEWSREADER_RANGE.split(","):
            a, _, b = part.removeprefix("U+").partition("-")
            ranges.append((int(a, 16), int(b or a, 16)))
        for ch in "ćčšžđĐşŞğİłŁőű\u0301\u030c":
            with self.subTest(ch=ch):
                self.assertFalse(any(a <= ord(ch) <= b for a, b in ranges))
        for ch in "aZéüøñ’—€":
            self.assertTrue(any(a <= ord(ch) <= b for a, b in ranges), ch)

    def test_the_headline_sits_in_a_column_below_the_line_so_a_caron_has_room(self):
        """The caron of "Šefčovič" touched the meta line above it (2026-11-30-1609-1). v3 hangs the headline under the line in a
        column of its own at line-height 1.07; the rendered check is in test_design_v3 (gate on "Šefčovič")."""
        window = story("Šefčovič says EU trade ministers met", "file:///x.jpg", "company")
        window["_frame"] = "window"
        html = FL.html(window, "photo")
        self.assertIn("Šefčovič says EU trade ministers met", html)
        self.assertIn('class="rule"', html)
        self.assertIn("data-fill", html)
        plate = FL.html(story("Šefčovič says EU trade ministers met", "file:///x.jpg", "company"), "photo")   # the plate has its own padding
        self.assertIn("Šefčovič says EU trade ministers met", plate)
        self.assertIn("data-lockup", plate)

    @unittest.skipUnless(HAVE, "needs ffmpeg and Chrome")
    def test_a_word_wider_than_the_column_stays_on_the_card(self):
        from aidaily import gate
        word = "Rindfleischetikettierungsüberwachungsaufgabenübertragungsgesetz"
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(T, "domain", return_value="boardread.news"):
            src = Path(tmp) / "p.jpg"
            subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i", "testsrc2=s=1600x1200", "-frames:v", "1",
                            str(src)], check=True)
            s = story(f"{word} repealed in Mecklenburg-Vorpommern", src.as_uri(), "person", person="Someone",
                      body=f"The law, the {word}, goes.")
            pages = {name: FL.html(s, name) for name in ("type", "brief", "photo")}
            pages["detail"] = T.detail(s, s["body"], ["Reuters"])
            s["figure"] = "$1,234,567,890,123"
            s["_assets"]["photo"] = ""
            pages["figure"] = T.card(s)
            for name, page in pages.items():
                with self.subTest(layout=name):
                    off = [p for p in gate.check(page, "feed") if "off the canvas" in p or "clipped" in p]
                    self.assertEqual(off, [])


class DetailFoot(unittest.TestCase):
    """Every slide of a news carousel keeps the desk's 72 px foot (2026-12-08-1028-1 was held with its foot at y 1293 of 1350)."""

    SENT = ("Lawmakers questioned Nvidia General Counsel Tim Teter about the terms Nvidia accepted when it bought Israeli firm Mellanox in 2020. "
            "China imposed undisclosed conditions on its approval, and they stay binding unless formally lifted. ")
    STORY = {"title": "Nvidia says it agreed not to move Mellanox tech to US", "headline": "Nvidia says it agreed not to move Mellanox tech to US",
             "topic": "Business", "company": "Nvidia", "published": "2026-12-08T10:28:35+00:00", "figure": "$6.9B", "source": "BBC"}

    def edges(self, page):
        import shutil
        from aidaily import desk, render as R
        if not (Path(R.CHROME).exists() or shutil.which("google-chrome")):
            self.skipTest("no Chrome")
        with tempfile.TemporaryDirectory() as tmp:
            png = Path(tmp) / "x.png"
            R.shoot(page, png, 1080, 1350)
            return [x for x in desk._gate(page, png, None, "", "") if "edge" in x or "clipped" in x or "overlap" in x]

    def test_the_heaviest_detail_slide_keeps_its_foot_on_both_endings(self):
        note = "BoardRead's 17th report on Nvidia in seven days. On 2 Dec: Nvidia general counsel Tim Teter answers House members' questions."
        fig = "Nvidia General Counsel Tim Teter told Congress the agreement was made to win China's 2020 approval of the $6.9 billion Mellanox deal."
        for end in (True, False):
            page = T.detail(self.STORY, (self.SENT * 3)[:520], ["BBC", "Mint", "Bloomberg", "CNBC"], so_what=note, label="Earlier on BoardRead",
                            source="BoardRead", end=end, info="Tuesday 8 December 2026 \u00b7 Washington", figure_line=fig)
            self.assertEqual(self.edges(page), [], f"end={end}")

    def test_the_sources_and_number_slides_keep_their_foot(self):
        for k in (1, 3, 8):
            page = T.sources_slide(self.STORY, ["Reuters", "Bloomberg", "Financial Times", "The Wall Street Journal", "Associated Press", "BBC", "CNBC", "Nikkei Asia"][:k], cta=True)
            self.assertEqual(self.edges(page), [], f"sources k={k}")
        page = T.number_slide(dict(self.STORY, outlets=["BBC", "Mint"]))
        if page:
            self.assertEqual(self.edges(page), [], "number")

    def test_the_report_may_shrink_below_the_headline_floor(self):
        self.assertIn('data-floor="24"', T.detail(self.STORY, "A report.", ["BBC"]))


if __name__ == "__main__":
    unittest.main()
