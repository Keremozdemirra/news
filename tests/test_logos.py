"""Logos: only the company's own, and set bare (no tile, no padding, no corner) at one optical size."""
import json
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from aidaily import entities as E
from aidaily import render
from aidaily import templates as T

HAVE_CHROME = Path(render.CHROME).exists() if render.CHROME.startswith("/") else bool(shutil.which(render.CHROME))


def wikidata(hits, entities):
    """A stand-in for entities._get: search hits by query, then entity JSON by id."""
    def get(url, raw=False):
        if "wbsearchentities" in url:
            return {"search": hits}
        qid = re.search(r"EntityData/(Q\d+)\.json", url).group(1)
        return {"entities": {qid: entities[qid]}}
    return get


def ent(label, site=""):
    claims = {"P856": [{"mainsnak": {"datavalue": {"value": site}}}]} if site else {}
    return {"labels": {"en": {"value": label}}, "claims": claims}


class Match(unittest.TestCase):
    def test_openaire_is_not_openai(self):
        """2026-11-27: the OpenAIRE logo went on 'OpenAI countersues Apple' because 'OpenAIRE' starts with 'OpenAI'."""
        hits = [{"id": "Q1", "label": "OpenAIRE", "description": "network of open access repositories and service providers"},
                {"id": "Q2", "label": "OpenAI", "description": "American artificial intelligence research company"}]
        with mock.patch.object(E, "_get", wikidata(hits, {"Q1": ent("OpenAIRE", "https://www.openaire.eu"),
                                                           "Q2": ent("OpenAI", "https://openai.com")})):
            self.assertEqual(E.company_entity("OpenAI")[0], "OpenAI")
        with mock.patch.object(E, "_get", wikidata(hits[:1], {"Q1": ent("OpenAIRE", "https://www.openaire.eu")})):
            with self.assertRaises(LookupError):
                E.company_entity("OpenAI")  # not certain: no logo

    def test_a_longer_label_needs_the_name_as_its_own_website(self):
        hits = [{"id": "Q3", "label": "Disney+", "description": "American video streaming service"},
                {"id": "Q4", "label": "Disney Interactive Studios", "description": "American video game developer"},
                {"id": "Q5", "label": "Meta Platforms", "description": "American technology company"}]
        es = {"Q3": ent("Disney+", "https://www.disneyplus.com"), "Q4": ent("Disney Interactive Studios", "https://disney.com/games"),
              "Q5": ent("Meta Platforms", "https://www.meta.com/")}
        with mock.patch.object(E, "_get", wikidata(hits[:2], es)):
            with self.assertRaises(LookupError):
                E.company_entity("Disney")
        with mock.patch.object(E, "_get", wikidata(hits[2:], es)):
            self.assertEqual(E.company_entity("Meta")[0], "Meta Platforms")

    def test_a_song_or_a_game_series_is_no_company(self):
        hits = [{"id": "Q6", "label": "Fifa", "description": "vocal track by Angelique Kidjo; studio recording"},
                {"id": "Q7", "label": "FIFA", "description": "association football video game series"}]
        with mock.patch.object(E, "_get", wikidata(hits, {"Q6": ent("Fifa"), "Q7": ent("FIFA")})):
            with self.assertRaises(LookupError):
                E.company_entity("Fifa")

    def test_a_domain_from_the_copy_must_be_the_entitys(self):
        hits = [{"id": "Q2", "label": "OpenAI", "description": "American artificial intelligence research company"}]
        with mock.patch.object(E, "_get", wikidata(hits, {"Q2": ent("OpenAI", "https://openai.com")})):
            self.assertEqual(E.company_entity("OpenAI", "openai.com")[0], "OpenAI")
            with self.assertRaises(LookupError):
                E.company_entity("OpenAI", "openaire.eu")


class SignAlready(unittest.TestCase):
    def test_no_chip_for_a_brand_whose_sign_the_photo_shows(self):
        """Verizon, 2026-11-30: a store photo with the Verizon sign and a Verizon chip on top of it."""
        with tempfile.NamedTemporaryFile("w", suffix=".svg", delete=False) as f:
            f.write('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 200 50"><rect width="200" height="50" fill="#cd040b"/></svg>')
        uri = Path(f.name).as_uri()
        story = {"title": "Verizon is in talks to buy Fidium", "headline": "Verizon is in talks to buy Fidium", "topic": "Business",
                 "company": "Verizon", "category": "business", "published": "2026-11-27T18:56:00+00:00", "source": "FT", "outlets": ["FT"], "timeline": [0],
                 "_assets": {"photo": "file:///x.jpg", "logo": uri, "logos": [uri], "logo_names": ["Verizon"], "credit": "Photo: A, CC0",
                             "file": "Verizon store sign in Burlington.jpg", "kind": "company", "alt": "", "ticker": None}}
        with mock.patch.object(T, "domain", return_value="boardread.news"):
            self.assertNotIn("data-logo", T.card(story))
                        # a photo of the premises says no name until its logo does; on a plate cover the logo stands only when the file is the
            # company's own (its name in the file's name), since a logo over a building of unknown owner would claim it
            for name, shown in (("A modern Verizon retail store in Burlington.jpg", True), ("Office building in Burlington.jpg", False)):
                story["_assets"]["file"] = name
                self.assertEqual("data-logo" in T.card(story), shown, name)


class Logo(unittest.TestCase):
    def logos(self, tmp):
        wide = Path(tmp) / "wide.svg"
        wide.write_text('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 270 72"><rect width="270" height="72"/></svg>')
        square = Path(tmp) / "square.svg"
        square.write_text('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 80 98"><rect width="80" height="98"/></svg>')
        return wide.as_uri(), square.as_uri()

    def test_a_logo_is_set_bare_at_an_optical_size(self):
        with tempfile.TemporaryDirectory() as tmp:
            a, b = (T._logo_chip(u, 110) for u in self.logos(tmp))
        for logo in (a, b):
            self.assertIn("data-logo", logo)
            for boxed in ("padding", "border-radius", "background", "data-chip"):
                self.assertNotIn(boxed, logo)  # v3: the logo stands on the field with no tile
        # optical size: the square symbol is as tall as the box; the long wordmark is shorter, never wider than 5 boxes
        box = 110
        self.assertEqual(T.logo_size(80 / 98, box)[1], box)
        w, h = T.logo_size(270 / 72, box)
        self.assertLess(h, box)
        self.assertLessEqual(w, box * 5)
        self.assertEqual(T._logo_chip("", 110), "")

    @unittest.skipUnless(HAVE_CHROME, "needs Chrome")
    def test_rendered_logos_have_no_tile(self):
        with tempfile.TemporaryDirectory() as tmp:
            uris = self.logos(tmp)
            page = T.head() + ('<div style="display:flex;gap:18px">' + "".join(T._logo_chip(u, 110) for u in uris) + "</div>"
                               + """<script>window.addEventListener('load',()=>{document.body.setAttribute('data-r',JSON.stringify(
[...document.querySelectorAll('[data-logo]')].map(c=>{const s=getComputedStyle(c);const b=c.getBoundingClientRect();
return [Math.round(b.height),s.backgroundColor,s.paddingTop,s.borderRadius]})))})</script></body></html>""")
            f = Path(tmp) / "c.html"
            f.write_text(page)
            with tempfile.TemporaryDirectory() as profile:
                dom = subprocess.run([render.CHROME, "--headless=new", "--use-mock-keychain", "--mute-audio", "--disable-gpu", f"--user-data-dir={profile}",
                                      "--virtual-time-budget=3000", "--dump-dom", f.as_uri()], capture_output=True, text=True,
                                     timeout=60).stdout
        rows = json.loads(re.search(r'data-r="([^"]+)"', dom).group(1).replace("&quot;", '"'))
        self.assertEqual(len(rows), 2)
        for h, bg, pad, rad in rows:
            self.assertLessEqual(h, 110)
            self.assertEqual((bg, pad, rad), ("rgba(0, 0, 0, 0)", "0px", "0px"))  # no tile, no padding, square corners


if __name__ == "__main__":
    unittest.main()
